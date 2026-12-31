"""Research API only. One foreground epoch per explicitly started session."""
import _winapi
from contextlib import ExitStack
import json
import math
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from windows import Foreground, Job
sys.path.insert(0, str(HERE.parent / "mission_file_replay"))
from observe import OCR_REASONS


def require(ok):
    if not ok:
        raise ValueError("invalid worker protocol or clock")


def _start_worker():
    return subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "worker.py")],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            bufsize=0, creationflags=subprocess.CREATE_NO_WINDOW)


class Observer:

    def __init__(self, reader, duration_s, *, selection_s=None):
        require(type(duration_s) in (int, float) and math.isfinite(duration_s) and 0 < duration_s <= 60)
        require(selection_s is None or (type(selection_s) in (int, float) and 0 < selection_s <= 10))
        self.reader = str(reader)
        self.duration_ns = int(duration_s * 1e9)
        self.selection_ns = None if selection_s is None else int(selection_s * 1e9)
        self.selection_finished = threading.Event()
        self.bound_at = None
        self.lock = threading.Lock()
        self.retired = threading.Event()
        self.thread = self.job = None
        self.timer = None
        self._rows = []
        self.status = "idle"
        self.reaped = False
        self.reap_ms = None
        self.teardown_failed = False
        self.termination_failed = False
        self.startup_unconfirmed = False
        self.worker_acquisition_unconfirmed = False
        self.host_stop_requested = False
        self.phase = "idle"

    def start(self):
        with self.lock:
            if self.thread or self.retired.is_set():
                raise ValueError("session cannot restart")
            launching = None
            try:
                now = time.perf_counter_ns()
                self.deadline = now + (self.duration_ns if self.selection_ns is None else self.selection_ns)
                self.thread = threading.Thread(target=self._run, name="foreground observer")
                if self.selection_ns is None:
                    self.timer = threading.Timer(self.duration_ns / 1e9, self._timeout)
                else:
                    self.phase = "waiting_for_foreground"
                    self.timer = threading.Timer(0, self._watch_selection_session)
                self.timer.daemon = True
                if self.host_stop_requested:
                    raise KeyboardInterrupt
                launching = self.timer
                self.timer.start()
                launching = self.thread
                self.thread.start()
                launching = None
                if self.host_stop_requested:
                    raise KeyboardInterrupt
                return
            except BaseException as exc:
                interrupted = not isinstance(exc, Exception)
                # An interrupt inside Thread.start can precede publication of
                # ident even after Windows accepted the native thread launch.
                self.startup_unconfirmed = interrupted and launching is not None and launching.ident is None
                self._retire("startup_interrupted" if interrupted else "startup_failure")
                self._cancel_timer()
                failure = exc
        # A timer already entering its callback needs the retirement lock to exit.
        # If a supervisor actually started, its own finally block owns teardown.
        if self.thread is None or self.thread.ident is None:
            timer_closed = False
            try:
                if self.timer is not None and self.timer.ident is not None:
                    self.timer.join(1)
                timer_closed = self.timer is None or not self.timer.is_alive()
            except BaseException:
                self.teardown_failed = True
            finally:
                self.reap_ms = (time.perf_counter_ns()-self.retired_at)/1e6
                self.reaped = timer_closed and not self.teardown_failed and not self.startup_unconfirmed
        raise failure

    def _cancel_timer(self):
        if self.timer is not None:
            try:
                self.timer.cancel()
            except BaseException:
                self.teardown_failed = True

    def _timeout(self):
        with self.lock:
            self._retire("deadline")

    def _watch_selection_session(self):
        self.selection_finished.wait(max(0, self.deadline-time.perf_counter_ns()) / 1e9)
        with self.lock:
            if self.retired.is_set():
                return
            if self.bound_at is None:
                self._retire("selection_timeout")
                return
            remaining = max(0, self.deadline-time.perf_counter_ns()) / 1e9
        if not self.retired.wait(remaining):
            self._timeout()

    def _retire(self, reason):
        if not self.retired.is_set():
            self.status = reason
            self.retired_at = time.perf_counter_ns()
            self.retired.set()
            self.selection_finished.set()
            if self.job:
                try:
                    self.job.terminate()
                except BaseException:
                    self.termination_failed = True
                    self.teardown_failed = True

    def stop(self):
        with self.lock:
            self._retire("stopped")

    def wait(self, seconds):
        if self.thread and self.thread.ident is not None:
            try:
                self.thread.join(seconds)
            except BaseException:
                self.teardown_failed = True
                self.reaped = False
                raise
        return self.reaped and not self.teardown_failed and (self.thread is None or not self.thread.is_alive())

    @property
    def rows(self):
        with self.lock:
            return [row.copy() for row in self._rows]

    def _allowed(self, at_ns):
        if at_ns >= self.deadline:
            selecting = self.selection_ns is not None and self.bound_at is None
            self._retire("selection_timeout" if selecting else "deadline")
        return not self.retired.is_set()

    def _initial_target(self, focus):
        if self.selection_ns is None:
            return focus.snapshot()
        while not self.retired.is_set():
            target = focus.snapshot()
            with self.lock:
                now = time.perf_counter_ns()
                if not self._allowed(now):
                    return None
                if target is not None:
                    self.bound_at = now
                    self.deadline = now + self.duration_ns
                    self.phase = "bootstrap"
                    self.selection_finished.set()
                    return target
            self.retired.wait(.025)
        return None

    def _loop(self, proc, focus, target):
        buf = bytearray()
        handle = msvcrt.get_osfhandle(proc.stdout.fileno())
        phase = "ready"
        previous = None
        while not self.retired.is_set():
            # Pump the independent focus listener even when a helper produces no output.
            if focus.snapshot() != target:
                raise InterruptedError("focus changed")
            with self.lock:
                if not self._allowed(time.perf_counter_ns()):
                    return
            if proc.poll() is not None:
                raise OSError("worker exited")
            count, _ = _winapi.PeekNamedPipe(handle, 0)
            if count:
                require(len(buf) + count <= 4096)
                buf.extend(os.read(proc.stdout.fileno(), count))
            if b"\n" not in buf:
                self.retired.wait(.005)
                continue
            line, _, buf = buf.partition(b"\n")
            msg = json.loads(line)
            require(type(msg) is list and msg)
            if focus.snapshot() != target:
                raise InterruptedError("focus changed")
            with self.lock:
                now = time.perf_counter_ns()
                if not self._allowed(now):
                    return
                reply = None
                if phase == "ready" and msg == ["ready"]:
                    self.phase = phase = "capture"
                    issued = now
                    launch = None
                    ocr_calls = 0
                    reply = b"sample\n"
                elif phase == "capture" and msg == ["launch", "capture"] and launch is None:
                    launch = now
                    reply = b"grant\n"
                elif phase == "capture" and msg[0] == "captured":
                    require(launch is not None and len(msg) == 5 and all(type(t) is int for t in msg[1:]))
                    before, acquired, received, decoded = msg[1:]
                    require(issued <= before <= launch <= acquired <= received <= decoded <= now)
                    if now - acquired >= 500_000_000:
                        self._retire("stale")
                        return
                    self.phase = phase = "ocr"
                    ocr_grant = now
                    reply = b"ocr\n"
                elif phase == "ocr" and msg == ["launch", "ocr"]:
                    if now - acquired >= 500_000_000:
                        self._retire("stale")
                        return
                    ocr_calls += 1
                    if ocr_calls == 1:
                        first_ocr_launch = now
                    last_ocr_launch = now
                    self.phase = "ocr" if ocr_calls == 1 else "ocr_retry"
                    reply = b"grant\n"
                elif phase == "ocr" and msg[0] == "result":
                    require(len(msg) == 5 and ocr_calls > 0)
                    _, begin, end, state, reason = msg
                    require(type(begin) is int and type(end) is int and
                            ocr_grant <= begin <= first_ocr_launch <= last_ocr_launch <= end <= now)
                    require(type(state) is str and type(reason) is str and reason in OCR_REASONS.get(state, ()))
                    if now - acquired >= 500_000_000:
                        self._retire("stale")
                        return
                    self._rows.append(dict(scope="foreground_banner_observation", sample=len(self._rows),
                                          focus_basis="sampled checks and delivered foreground/focus events",
                                          hwnd=target[0], pid=target[1], thread_id=target[2],
                                          process_created=target[3], viewport=(980, 525),
                                          focus_epoch=target[-1], capture_start_ns=acquired,
                                          previous_start_gap_ns=None if previous is None else acquired-previous,
                                          capture_call_ns=received-before, decode_ns=decoded-received,
                                          ocr_ns=end-begin, publication_age_ns=now-acquired, ocr_calls=ocr_calls,
                                          state=state, reason=reason, sender="unknown", party="unknown",
                                          offer_id="unknown", outcome="unknown"))
                    previous = acquired
                    self.phase = phase = "ready"
                else:
                    raise ValueError("unexpected worker message")
                if reply:
                    proc.stdin.write(reply)

    def _run(self):
        proc = focus = job = None
        attached = False
        try:
            with self.lock:
                if self.retired.is_set():
                    return
            focus = Foreground()
            target = self._initial_target(focus)
            if target is None:
                raise InterruptedError("unqualified foreground")
            job = Job()
            # Worker bootstrap has no child-launch path before its blocking stdin read.
            with self.lock:
                if not self._allowed(time.perf_counter_ns()):
                    return
            # Launching this inert bootstrap can block in Windows. Keep Stop's
            # lock free. It cannot start a sample until the separate grant below.
            self.worker_acquisition_unconfirmed = True
            try:
                proc = _start_worker()
            except OSError as exc:
                # Popen reports ordinary creation failures synchronously.
                # An interrupted call gives no such negative receipt.
                if not isinstance(exc, InterruptedError):
                    self.worker_acquisition_unconfirmed = False
                raise
            finally:
                if proc is not None:
                    self.worker_acquisition_unconfirmed = False
            job.attach(proc)
            attached = True
            with self.lock:
                self.job = job
                initial = (json.dumps([job.name, self.reader, *target[:4]])+"\n").encode()
                require(len(initial) <= 2048)
                if not self._allowed(time.perf_counter_ns()):
                    return
                proc.stdin.write(initial)
            self._loop(proc, focus, target)
        except KeyboardInterrupt:
            with self.lock:
                self._retire("supervisor_interrupted")
        except InterruptedError:
            with self.lock:
                self._retire("supervisor_interrupted" if self.worker_acquisition_unconfirmed else "focus_or_operator_stop")
        except Exception:
            with self.lock:
                self._retire("worker_or_boundary_failure")
        finally:
            empty = False
            try:
                with ExitStack() as cleanup:
                    cleanup.callback(self.timer.join)
                    if focus:
                        cleanup.callback(focus.close)
                    if proc:
                        cleanup.callback(proc._handle.Close)
                        cleanup.callback(proc.stdout.close)
                        cleanup.callback(proc.stdin.close)
                    if job:
                        cleanup.callback(job.close)
                    with self.lock:
                        self.job = None
                        self._retire("finished")
                        self._cancel_timer()
                    if attached:
                        job.terminate()
                    elif proc:
                        proc.kill()
                    if proc:
                        proc.wait(timeout=1)
                    limit = self.retired_at + 1_000_000_000
                    while job and job.active() and time.perf_counter_ns() < limit:
                        time.sleep(.002)
                    empty = (not job or job.active() == 0) and (not proc or proc.poll() is not None)
            except BaseException:
                self.teardown_failed = True
            finally:
                self.reap_ms = (time.perf_counter_ns()-self.retired_at)/1e6
                self.reaped = (empty and not self.teardown_failed and not self.startup_unconfirmed
                               and not self.worker_acquisition_unconfirmed)
