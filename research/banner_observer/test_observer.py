"""Generated controller/worker trials. Never construct Foreground or launch live capture."""
import ast
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch
from ctypes import WinDLL
from ctypes import wintypes as W
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import controller
import windows
import worker


def helper(stage):
    subprocess.run([sys.executable, "-I", "-B", "-c", "import time;time.sleep(30)", stage],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True)


def fixture(mode):
    if mode == "actual":
        # Drive the actual pinned worker and classifier. Replace only native
        # foreground acquisition and the capture call; no window is selected.
        from PIL import Image
        def generated(helper_path, hwnd, pid, frequency):
            before = time.perf_counter_ns()
            argv = [str(helper_path), str(hwnd), str(pid), "--prompt"]
            sys.audit("subprocess.Popen", argv[0], subprocess.list2cmdline(argv), None, None)
            # An exclusive read-only open must fail while the original capture
            # executable is pinned at this exact path. No write access requested.
            import local_io as io
            h = io.open_handle(str(helper_path), 0x80000000, 0, None, 3, 0, None)
            if h != io.INVALID:
                io.close_handle(h)
                raise AssertionError("helper unpinned at capture grant")
            if io.C.get_last_error() != 32:
                raise AssertionError("expected sharing violation")
            acquired = time.perf_counter_ns()
            image = Image.new("RGB", (980, 525), "white")
            return image, (before, acquired, acquired, time.perf_counter_ns())
        with patch.object(worker, "Foreground", FakeForeground), patch.object(worker, "grab", generated):
            worker.run()
        return
    job, reader, hwnd, pid, _, _ = json.loads(input())
    windows.require_worker_job(job)
    now = time.perf_counter_ns
    while True:
        worker.send("ready")
        assert input() == "sample"
        before = now()
        worker.send("launch", "capture")
        assert input() == "grant"
        acquired = now()
        if mode == "capture":
            helper(mode)
        if mode == "exit":
            subprocess.run([sys.executable, "-I", "-B", "-c", "raise SystemExit(4)"], check=True)
        if mode == "stale":
            time.sleep(.51)
        worker.send("captured", before, -1 if mode == "bad_time" else acquired, now(), now())
        assert input() == "ocr"
        begin = now()
        if mode == "end_before_launch":
            reported_end = now()
            time.sleep(.020)
        worker.send("launch", "ocr")
        assert input() == "grant"
        if mode == "begin_after_launch":
            begin = now()
        if mode == "ocr":
            helper(mode)
        if mode in ("retry", "end_before_retry", "valid_retry"):
            reported_end = now()
            time.sleep(.020)
            worker.send("launch", "ocr")
            assert input() == "grant"
            if mode == "retry":
                helper(mode)
        if mode == "stale_ocr":
            time.sleep(.51)
        end = reported_end if mode in ("end_before_launch", "end_before_retry") else now()
        worker.send("result", begin, end, "unknown", "bearing_missing")


class FakeForeground:
    def __init__(self):
        self.hwnd = 19
        self.epoch = 0
        self.guard = threading.Lock()

    def snapshot(self):
        with self.guard:
            return self.hwnd, 23, 24, 25, self.epoch

    def away_and_back(self):
        # Both transitions between polls; use production event callback logic.
        with self.guard:
            self.hwnd = 55
            windows.Foreground.changed(self)
            self.hwnd = 19
            windows.Foreground.changed(self)

    def close(self):
        pass


class Trials(unittest.TestCase):
    def session(self, mode, seconds=5):
        focus = FakeForeground()
        s = controller.Observer(READER, seconds)
        self.enterContext(patch.object(controller, "Foreground", return_value=focus))
        def start_fixture():
            return subprocess.Popen([sys.executable, "-I", "-B", __file__, "--fixture", mode],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    bufsize=0, creationflags=subprocess.CREATE_NO_WINDOW)
        self.enterContext(patch.object(controller, "_start_worker", start_fixture))
        s.start()
        self.addCleanup(s.wait, 2)
        self.addCleanup(s.stop)
        return s, focus

    def until(self, predicate, seconds=3):
        limit = time.monotonic() + seconds
        while time.monotonic() < limit:
            result = predicate()
            if result:
                return result
            time.sleep(.004)
        self.fail("fixture condition timed out")

    def child(self, mode):
        for p in windows.psutil.Process().children(recursive=True):
            try:
                if p.cmdline()[-2:] == ["import time;time.sleep(30)", mode]:
                    k = WinDLL("kernel32", use_last_error=True)
                    open_process = windows.bind(k, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
                    handle = open_process(0x100000, False, p.pid)  # SYNCHRONIZE only
                    if handle:
                        close = windows.bind(k, "CloseHandle", W.BOOL, W.HANDLE)
                        self.addCleanup(close, handle)
                        wait = windows.bind(k, "WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
                        return lambda ms: wait(handle, ms)
            except windows.psutil.NoSuchProcess:
                continue

    def ended(self, s):
        self.assertTrue(s.wait(2), s.status)
        self.assertLess(s.reap_ms, 1000)
        with self.assertRaises(ValueError):
            s.start()

    def test_stop_during_each_active_child(self):
        for mode in ("capture", "ocr", "retry"):
            with self.subTest(mode=mode):
                s, _ = self.session(mode)
                child = self.until(lambda: self.child(mode))
                self.assertEqual(child(0), 258)
                start = time.perf_counter_ns()
                s.stop()
                stop_ms = (time.perf_counter_ns() - start)/1e6
                self.ended(s)
                self.assertEqual(child(500), 0)  # independently retained process object is signalled
                verified_ms = (time.perf_counter_ns() - start)/1e6
                print(f"Stop {mode}: return {stop_ms:.1f} ms, reap {s.reap_ms:.1f} ms, verified {verified_ms:.1f} ms")
                self.assertLess(stop_ms, 1000)
                self.assertLess(verified_ms, 1000)
                self.assertEqual((s.rows, s.status), ([], "stopped"))

    def test_away_back_during_blocked_capture_and_ocr(self):
        for mode in ("capture", "ocr"):
            with self.subTest(mode=mode):
                s, focus = self.session(mode)
                child = self.until(lambda: self.child(mode))
                initial = focus.snapshot()
                focus.away_and_back()
                final = focus.snapshot()
                self.assertEqual(initial[:-1], final[:-1])
                self.assertEqual(final[-1], initial[-1] + 2)
                self.ended(s)
                self.assertEqual((s.rows, s.status, child(500)), ([], "focus_or_operator_stop", 0))

    def test_deadline_exit_stale_and_invalid_time(self):
        s, _ = self.session("capture", 1.2)
        child = self.until(lambda: self.child("capture"))
        self.ended(s)
        self.assertEqual((s.status, child(500), s.rows), ("deadline", 0, []))
        for mode, expected in (("exit", "worker_or_boundary_failure"), ("stale", "stale"),
                               ("stale_ocr", "stale"),
                               ("bad_time", "worker_or_boundary_failure")):
            s, _ = self.session(mode)
            self.ended(s)
            self.assertEqual((s.status, s.rows), (expected, []))

    def test_timings_gaps_and_real_ocr_generated_pixels(self):
        s, _ = self.session("fast")
        self.until(lambda: len(s.rows) >= 2)
        s.stop()
        self.ended(s)
        first, second = s.rows[:2]
        self.assertIsNone(first["previous_start_gap_ns"])
        self.assertEqual(second["previous_start_gap_ns"], second["capture_start_ns"]-first["capture_start_ns"])
        s, _ = self.session("actual")
        self.until(lambda: s.rows)
        s.stop()
        self.ended(s)
        row = s.rows[0]
        self.assertEqual((row["state"], row["reason"], row["ocr_calls"]), ("unknown", "bearing_missing", 1))
        self.assertTrue(all(row[k] == "unknown" for k in ("sender", "party", "offer_id", "outcome")))
        self.assertNotIn("lane", row)

    def test_reported_interval_contains_every_ocr_launch_grant(self):
        for mode in ("end_before_launch", "begin_after_launch", "end_before_retry", "valid_retry"):
            with self.subTest(mode=mode):
                s, _ = self.session(mode)
                self.until(lambda: s.rows or s.retired.is_set())
                s.stop()
                self.ended(s)
                if mode == "valid_retry":
                    self.assertEqual(s.rows[0]["ocr_calls"], 2)
                else:
                    self.assertEqual([row["ocr_calls"] for row in s.rows], [])
                    self.assertEqual(s.status, "worker_or_boundary_failure")

    def test_wait_does_not_confirm_blocked_or_failed_focus_teardown(self):
        closing, release = threading.Event(), threading.Event()
        def fail_close(_focus):
            closing.set()
            release.wait(3)
            raise OSError("generated focus close failure")
        with patch.object(FakeForeground, "close", fail_close):
            s, _ = self.session("capture")
            self.until(lambda: self.child("capture"))
            s.stop()
            try:
                self.assertTrue(closing.wait(2))
                self.assertFalse(s.wait(0))
                self.assertFalse(s.reaped)
            finally:
                release.set()
            self.assertFalse(s.wait(2))
            self.assertFalse(s.thread.is_alive())
            self.assertTrue(s.teardown_failed)
            self.assertFalse(s.reaped)
            self.assertIsNotNone(s.reap_ms)

    def test_retirement_while_spawn_has_not_returned(self):
        for reason in ("stopped", "deadline"):
            entered, release = threading.Event(), threading.Event()
            def blocked_spawn():
                entered.set()
                release.wait(3)
                raise OSError("generated spawn failure")
            with self.subTest(reason=reason), patch.object(controller, "Foreground", FakeForeground), \
                    patch.object(controller, "_start_worker", blocked_spawn), patch.object(controller, "Job") as jobs:
                jobs.return_value.active.return_value = 0
                s = controller.Observer(READER, .2 if reason == "deadline" else 3)
                s.start()
                try:
                    self.assertTrue(entered.wait(1))
                    if reason == "stopped":
                        s.stop()
                    self.assertTrue(s.retired.wait(1))
                    self.assertFalse(s.wait(0))
                    self.assertFalse(s.reaped)
                    self.assertEqual((s.status, s.rows), (reason, []))
                finally:
                    release.set()
                    s.wait(2)
                self.assertFalse(s.thread.is_alive())
                self.assertFalse(s.reaped)
                self.assertTrue(s.worker_acquisition_unconfirmed)
                jobs.return_value.attach.assert_not_called()

    def test_worker_clock_and_subprocess_boundary(self):
        self.assertEqual(worker.capture_start(b"capture_qpc 2 1000", 1000, 1, 2000000), 2000000)
        for data in (b"capture_qpc -1 1000", b"capture_qpc 1 0", b"capture_qpc 1 10",
                     b"capture_qpc 1000 1000", b"extra capture_qpc 1 1000"):
            with self.assertRaises(ValueError):
                worker.capture_start(data, 1000, 1, 2000000)
        for cmd in ("other.exe", "capture.exe --self-test", "ocr.exe --unknown"):
            with self.assertRaises(ValueError):
                worker.launch_gate("subprocess.Popen", (None, cmd, None, None), "capture.exe", "ocr.exe", 1, 2)
        for args in (("different.exe", "capture.exe 1 2 --prompt", None, None),
                     ("capture.exe", "capture.exe 1 99 --prompt", None, None),
                     ("capture.exe", "capture.exe 1 2", None, None),
                     (None, "ocr.exe", "other", None), (None, "ocr.exe", None, {})):
            with self.assertRaises(ValueError):
                worker.launch_gate("subprocess.Popen", args, "capture.exe", "ocr.exe", 1, 2)
        capture = Path(READER).parents[1] / "installer" / "WindowSample.exe"
        with worker.capture_helper(READER) as pinned:
            self.assertEqual(pinned, capture)
        with patch.object(worker.observe, "local_stream", return_value=BytesIO(b"replacement")):
            with self.assertRaisesRegex(ValueError, "capture pin mismatch"), worker.capture_helper(READER):
                self.fail("replacement yielded")

    def test_capture_call_contract_on_generated_bmp(self):
        from PIL import Image
        path = Path(READER).parents[1] / "installer" / "WindowSample.exe"
        for size in ((980, 525), (979, 525)):
            bitmap = BytesIO()
            with Image.new("RGB", size, "white") as im:
                im.save(bitmap, format="BMP")
            def response(argv, **kwargs):
                self.assertEqual(argv, [str(path), "19", "23", "--prompt"])
                self.assertEqual(kwargs["executable"], str(path))
                self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
                self.assertTrue(kwargs["check"])
                self.assertFalse(kwargs.get("shell", False))
                return SimpleNamespace(stdout=bitmap.getvalue(),
                                       stderr=f"capture_qpc {time.perf_counter_ns()} 1000000000".encode())
            with patch.object(worker.subprocess, "run", side_effect=response):
                if size == (980, 525):
                    frame, times = worker.grab(path, 19, 23, 10**9)
                    with frame:
                        self.assertEqual((frame.size, frame.mode), (size, "RGB"))
                        self.assertEqual(list(times), sorted(times))
                else:
                    with self.assertRaisesRegex(ValueError, "viewport"):
                        worker.grab(path, 19, 23, 10**9)

    def test_operator_escape_and_stop_before_start(self):
        # Use the actual snapshot guard with generated key state, no OS keyboard query.
        f = windows.Foreground.__new__(windows.Foreground)
        f.pump = lambda: None
        f.key = lambda vk: 0x8000 if vk == 27 else 0
        with self.assertRaisesRegex(InterruptedError, "operator"):
            f.snapshot()
        s = controller.Observer(READER, 1)
        s.stop()
        with self.assertRaises(ValueError):
            s.start()
        self.assertEqual(s.rows, [])

    def qualified_window(self):
        # Exercise the native policy without loading user32 or reading the desktop.
        f = windows.Foreground.__new__(windows.Foreground)
        f.pump = lambda: None
        f.key = lambda _: 0
        f.front = lambda: 42
        f.visible = lambda _: True
        f.iconic = lambda _: False
        f.epoch = 7
        f.title = lambda _, buf, n: setattr(buf, "value", "Star Citizen")
        f.kind = lambda _, buf, n: setattr(buf, "value", "CryENGINE")
        def thread(hwnd, pid):
            pid._obj.value = 48
            return 50
        def gui(tid, ptr):
            ptr._obj.active = ptr._obj.focus = 42
            return True
        f.thread, f.gui = thread, gui
        return f

    def dpi_double(self, f, logical=(1536, 864), physical=(3840, 2160)):
        state = SimpleNamespace(context=71, reads=[])
        def switch(value):
            previous = state.context
            state.context = value
            return previous
        def rect(hwnd, ptr):
            state.reads.append(state.context)
            ptr._obj.right, ptr._obj.bottom = physical if state.context == -4 else logical
            return True
        f.set_dpi = switch
        f.get_dpi = lambda: state.context
        f.same_dpi = lambda a, b: a == b
        f.rect = rect
        return state

    def test_physical_client_selection_at_virtualized_scale(self):
        f = self.qualified_window()
        proc = SimpleNamespace(exe=lambda: "StarCitizen.exe", create_time=lambda: 100.0)
        with patch.object(windows.psutil, "Process", return_value=proc):
            for logical, physical, qualifies in [((1536, 864), (3840, 2160), True),
                                                 ((3840, 2160), (9600, 5400), False)]:
                with self.subTest(logical=logical, physical=physical):
                    state = self.dpi_double(f, logical, physical)
                    self.assertEqual(f.snapshot() is not None, qualifies)
                    self.assertEqual((state.reads, state.context), ([-4], 71))

    def test_native_qualification_with_generated_query_results(self):
        f = self.qualified_window()
        self.dpi_double(f)
        process = SimpleNamespace(exe=lambda: "StarCitizen.exe", create_time=lambda: 100.0)
        with patch.object(windows.psutil, "Process", return_value=process):
            self.assertEqual(f.snapshot(), (42, 48, 50, 100.0, 7))
            for name, fake in [("visible", lambda _: False), ("iconic", lambda _: True),
                               ("gui", lambda *args: True),
                               ("kind", lambda *args: None), ("title", lambda *args: None)]:
                with self.subTest(name=name), patch.object(f, name, fake):
                    self.assertIsNone(f.snapshot())
            with patch.object(process, "exe", return_value="unrelated.exe"):
                self.assertIsNone(f.snapshot())
            with patch.object(f, "pump", side_effect=lambda: f.changed()):
                self.assertIsNone(f.snapshot())

    def test_dpi_interrupt_immediately_after_setter_return(self):
        f = self.qualified_window()
        state = self.dpi_double(f)
        setter = f.set_dpi.__code__
        measure = f.physical_client_size.__code__
        returned = False
        def interrupt(frame, event, arg):
            nonlocal returned
            if frame.f_code is setter and event == "return":
                returned = True
            if returned and frame.f_code is measure and event == "line":
                raise KeyboardInterrupt("after DPI setter returned")
            return interrupt
        original = sys.gettrace()
        try:
            sys.settrace(interrupt)
            with self.assertRaisesRegex(KeyboardInterrupt, "after DPI setter returned"):
                f.physical_client_size(42)
        finally:
            sys.settrace(original)
        self.assertEqual((state.context, state.reads), (71, []))

    def test_dpi_interrupt_before_setter_token_is_received(self):
        f = self.qualified_window()
        state = self.dpi_double(f)
        switch = f.set_dpi
        def interrupt(value):
            old = switch(value)
            if value == -4:
                raise KeyboardInterrupt("DPI setter interrupted")
            return old
        f.set_dpi = interrupt
        with self.assertRaisesRegex(KeyboardInterrupt, "DPI setter interrupted"):
            f.physical_client_size(42)
        self.assertEqual((state.context, state.reads), (71, []))

    def test_first_interrupt_at_dpi_cleanup_entry(self):
        f = self.qualified_window()
        state = self.dpi_double(f)
        measure = f.physical_client_size.__code__
        tree = ast.parse((HERE / "windows.py").read_text())
        method = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == measure.co_name)
        line = next(n.finalbody[0].lineno for n in ast.walk(method) if isinstance(n, ast.Try) and n.finalbody)
        def interrupt(frame, event, arg):
            if frame.f_code is measure and event == "line" and frame.f_lineno == line:
                raise KeyboardInterrupt("first interrupt at cleanup entry")
            return interrupt
        original = sys.gettrace()
        try:
            sys.settrace(interrupt)
            with self.assertRaisesRegex(KeyboardInterrupt, "first interrupt at cleanup entry"):
                f.physical_client_size(42)
        finally:
            sys.settrace(original)
        self.assertEqual((state.reads, state.context), ([-4], 71))

    def test_rejected_restore_token_never_used(self):
        f = self.qualified_window()
        state = self.dpi_double(f)
        switch = f.set_dpi
        requests = []
        def wrong_token(value):
            requests.append(value)
            old = switch(value)
            return 99 if value == -4 else old
        f.set_dpi = wrong_token
        with self.assertRaises(OSError):
            f.physical_client_size(42)
        self.assertEqual((requests, state.context, state.reads), ([-4, 71], 71, []))

    def test_dpi_or_geometry_failure_yields_no_size(self):
        f = self.qualified_window()
        for fault in ("initial", "enter", "verify_entry", "rect_failed", "empty", "bad_origin", "interrupt",
                      "restore", "verify_restored", "unexpected_displaced"):
            with self.subTest(fault=fault):
                state = self.dpi_double(f)
                transitions = []
                switch, get, rect = f.set_dpi, f.get_dpi, f.rect
                def change(value):
                    transitions.append(value)
                    if fault == "enter" or (fault == "restore" and value == 71):
                        return None
                    old = switch(value)
                    return 99 if fault == "unexpected_displaced" and value == 71 else old
                def read_context():
                    if (fault == "initial" or fault == "verify_entry" and state.context == -4
                            or fault == "verify_restored" and transitions == [-4, 71]):
                        return None
                    return get()
                def read_rect(hwnd, ptr):
                    rect(hwnd, ptr)
                    if fault == "interrupt":
                        raise InterruptedError("generated interruption")
                    if fault == "bad_origin":
                        ptr._obj.left = 10
                    if fault == "empty":
                        ptr._obj.bottom = 0
                    return fault != "rect_failed"
                f.set_dpi, f.get_dpi, f.rect = change, read_context, read_rect
                with self.assertRaises(OSError):
                    f.snapshot()
                expected = {"initial": [], "enter": [-4]}
                self.assertEqual(transitions, expected.get(fault, [-4, 71]))
                self.assertEqual(state.context, -4 if fault == "restore" else 71)
                self.assertEqual(state.reads, [] if fault in ("initial", "enter", "verify_entry") else [-4])

    def test_stop_and_focus_loss_around_physical_measurement(self):
        f = self.qualified_window()
        state = self.dpi_double(f)
        with patch.object(f, "key", return_value=0x8000), self.assertRaises(InterruptedError):
            f.snapshot()
        self.assertEqual((state.reads, state.context), ([], 71))
        rect = f.rect
        def lose_focus(hwnd, ptr):
            f.changed()
            return rect(hwnd, ptr)
        proc = SimpleNamespace(exe=lambda: "StarCitizen.exe", create_time=lambda: 100.0)
        with patch.object(f, "rect", lose_focus), patch.object(windows.psutil, "Process", return_value=proc):
            self.assertIsNone(f.snapshot())
        self.assertEqual((state.reads, state.context), ([-4], 71))

    def test_unavailable_physical_context_retires_before_worker_launch(self):
        f = self.qualified_window()
        self.dpi_double(f)
        with patch.object(controller, "Foreground", return_value=f), patch.object(f, "set_dpi", return_value=None), \
                patch.object(f, "close"), patch.object(controller, "_start_worker") as launch:
            session = controller.Observer(READER, 1, selection_s=1)
            session.start()
            self.assertTrue(session.wait(2))
            self.assertEqual((session.status, session.rows), ("worker_or_boundary_failure", []))
            launch.assert_not_called()

    def test_static_native_and_import_boundary(self):
        texts = [(HERE / n).read_text() for n in ("windows.py", "controller.py", "worker.py")]
        for text in texts:
            for forbidden in ("runtime_game_actions", "runtime_key_edges", "runtime_settings",
                              "SendInput", "SetWindowsHookEx", "mouse_event", "keybd_event", "pyautogui"):
                self.assertNotIn(forbidden, text)
        native = {node.args[1].value for node in ast.walk(ast.parse(texts[0]))
                  if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "bind"
                  and isinstance(node.args[1], ast.Constant)}
        self.assertEqual(native, set("GetForegroundWindow GetWindowTextW GetClassNameW GetWindowThreadProcessId "
            "GetGUIThreadInfo IsWindowVisible IsIconic GetClientRect GetAsyncKeyState PeekMessageW SetWinEventHook "
            "SetThreadDpiAwarenessContext GetThreadDpiAwarenessContext AreDpiAwarenessContextsEqual "
            "UnhookWinEvent AssignProcessToJobObject TerminateJobObject QueryInformationJobObject CloseHandle "
            "CreateJobObjectW SetInformationJobObject OpenJobObjectW IsProcessInJob".split()))
        self.assertFalse(any(n.startswith(("runtime_game_actions", "runtime_settings", "aimate_boarding_runtime"))
                             for n in sys.modules))


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        fixture(sys.argv[2])
    else:
        READER = sys.argv.pop(1)
        unittest.main(verbosity=2)
