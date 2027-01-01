"""Console entry regressions with generated protocol workers and fake focus only."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import signal
import subprocess
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller
import operator_trial as console
import test_observer as fixtures


class Terminal(StringIO):
    def isatty(self):
        return True


class OperatorTests(unittest.TestCase):
    def test_worker_creation_and_handle_acquisition_verdicts(self):
        # No OS worker. The marker models creation separately from delivery of
        # a process handle, so an empty job cannot settle the interrupted case.
        for mode, status, confirmed in (
                ("interrupted", "supervisor_interrupted", False),
                ("interrupted_syscall", "supervisor_interrupted", False),
                ("failed", "worker_or_boundary_failure", False),
                ("no_handle", "worker_or_boundary_failure", False),
                ("before_call", "worker_or_boundary_failure", True),
                ("returned", "finished", True),
                ("attach_interrupted", "supervisor_interrupted", True)):
            with self.subTest(mode=mode):
                created = []
                proc = Mock()
                proc.poll.return_value = 0
                job = Mock()
                job.name = "generated-job"
                job.active.return_value = 0
                if mode == "attach_interrupted":
                    job.attach.side_effect = KeyboardInterrupt
                def spawn():
                    if mode == "failed":
                        raise FileNotFoundError("generated creation failure")
                    created.append("synthetic worker")
                    if mode == "no_handle":
                        return None
                    if mode == "interrupted":
                        raise KeyboardInterrupt("before handle delivery")
                    if mode == "interrupted_syscall":
                        raise InterruptedError("before handle delivery")
                    return proc
                session = controller.Observer("unused", 3)
                output = Terminal()
                with redirect_stdout(output), patch.object(console, "Observer", return_value=session), \
                        patch.object(controller, "Foreground", fixtures.FakeForeground), \
                        patch.object(controller, "Job", return_value=job) as make_job, \
                        patch.object(controller, "_start_worker", side_effect=spawn) as launch, patch.object(session, "_loop") as loop:
                    if mode == "before_call":
                        make_job.side_effect = PermissionError("generated setup failure before launch")
                    code = console.trial("unused", 3)
                self.assertEqual(launch.call_count, int(mode != "before_call"))
                self.assertEqual(created, [] if mode in ("failed", "before_call") else ["synthetic worker"])
                self.assertEqual((session.status, session.rows), (status, []))
                self.assertEqual((session.reaped, session.wait(0), code), (confirmed, confirmed, 2 if confirmed else 3))
                if mode in ("interrupted", "interrupted_syscall", "failed", "before_call", "no_handle"):
                    job.attach.assert_not_called()
                    proc.kill.assert_not_called()
                    proc.wait.assert_not_called()
                    proc.stdin.write.assert_not_called()
                else:
                    job.attach.assert_called_once_with(proc)
                    proc.wait.assert_called_once()
                    if mode == "attach_interrupted":
                        proc.kill.assert_called_once()
                        proc.stdin.write.assert_not_called()
                    else:
                        proc.stdin.write.assert_called_once()
                        job.terminate.assert_called_once()
                self.assertEqual(loop.call_count, int(mode == "returned"))
                self.assertIn(f"worker_acquisition_unconfirmed={not confirmed}", output.getvalue())
                self.assertIn("teardown=" + ("confirmed" if confirmed else "UNCONFIRMED"), output.getvalue())

    def test_spawn_errors_without_handle_with_and_without_stop(self):
        for error in (OSError("spawn"), PermissionError("spawn"), TimeoutError("spawn"), SystemExit(17)):
            for stop in (False, True):
                with self.subTest(error=type(error).__name__, stop=stop):
                    session = controller.Observer("unused", 5)
                    job = Mock()
                    job.active.return_value = 0
                    proc = Mock()
                    created = []
                    stop_seen = []
                    def spawn():
                        created.append(proc)  # Private to the double; never returned.
                        if stop:
                            session.host_stop_requested = True
                            stop_seen.append(session.retired.wait(2))
                        raise error
                    out = Terminal()
                    with redirect_stdout(out), patch.object(console, "Observer", return_value=session), \
                            patch.object(controller, "Foreground", fixtures.FakeForeground), \
                            patch.object(controller, "Job", return_value=job), \
                            patch.object(controller, "_start_worker", spawn), patch.object(session, "_loop") as loop, \
                            patch.object(threading, "excepthook") as escaped:
                        code = console.trial("unused", 5)
                    if isinstance(error, SystemExit):
                        escaped.assert_called_once()
                        self.assertIs(escaped.call_args.args[0].exc_value, error)
                        reason = "supervisor_exited"
                    else:
                        escaped.assert_not_called()
                        reason = "worker_or_boundary_failure"
                    self.assertEqual(session.status, "stopped" if stop else reason)
                    self.assertEqual(created, [proc])
                    self.assertEqual(stop_seen, [True] if stop else [])
                    self.assertEqual(proc.mock_calls, [])
                    job.attach.assert_not_called()
                    job.terminate.assert_not_called()
                    loop.assert_not_called()
                    self.assertEqual((session.reaped, session.wait(0), code), (False, False, 3))
                    self.assertIn("teardown=UNCONFIRMED", out.getvalue())
                    self.assertIn("worker_acquisition_unconfirmed=True", out.getvalue())

    def test_missing_dependency_exits_as_setup_failure(self):
        # -S hides the installed site packages in this fresh interpreter.
        result = subprocess.run([sys.executable, "-I", "-B", "-S", console.__file__],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("dependency", result.stderr)
        self.assertNotIn("Type "+console.START, result.stdout)

    def test_escaping_host_stop_error_preserves_independent_wait(self):
        stop, wait = controller.Observer.stop, controller.Observer.wait
        outcomes = []
        def stop_error(session):
            stop(session)
            raise OSError("generated Stop error")
        def record_wait(session, seconds):
            outcomes.append(wait(session, seconds))
            return outcomes[-1]
        with patch.object(controller.Observer, "stop", stop_error), patch.object(controller.Observer, "wait", record_wait):
            code, out, starts, _ = self.run_console("active_stop")
        self.assertEqual((code, starts, outcomes), (3, 1, [True]))
        self.assertIn("retired: stopped", out)
        self.assertIn("teardown=UNCONFIRMED", out)
        self.assertIn("stop_error=True controller_wait=confirmed", out)

    def test_contained_job_termination_error_is_reported(self):
        terminate = controller.Job.terminate
        attempts = []
        def fail_once(job):
            attempts.append(True)
            if len(attempts) == 1:
                raise OSError("generated termination error")
            terminate(job)
        with patch.object(controller.Job, "terminate", fail_once):
            code, out, starts, _ = self.run_console("active_stop")
        self.assertGreaterEqual(len(attempts), 2)
        self.assertEqual((code, starts), (3, 1))
        self.assertIn("teardown=UNCONFIRMED cleanup_error=True", out)
        self.assertIn("stop_error=True controller_wait=unconfirmed", out)

    def test_stop_failure_before_retirement_retries_and_keeps_error(self):
        stop = controller.Observer.stop
        calls = []
        def fail_once(session):
            calls.append(session.retired.is_set())
            if len(calls) == 1:
                raise OSError("generated early Stop error")
            stop(session)
        with patch.object(controller.Observer, "stop", fail_once):
            code, out, _, _ = self.run_console("host_stop")
        self.assertEqual((calls, code), ([False, False], 3))
        self.assertIn("retired: stopped", out)
        self.assertIn("stop_error=True controller_wait=confirmed", out)

    def run_console(self, mode, response=console.START, seconds=1.5, choice="30"):
        out = Terminal()
        target = fixtures.FakeForeground()
        samples = starts = 0
        session = None

        def snapshot():
            nonlocal samples
            samples += 1
            if mode == "supervisor_interrupt" or (mode == "interrupt_after_row" and session.rows):
                raise KeyboardInterrupt("generated supervisor interruption")
            if mode == "setup_failure":
                raise OSError("generated setup error")
            if mode == "escape":
                raise InterruptedError("operator Stop")
            if mode == "host_stop" and samples == 2:
                # Deliver to the console's installed handler; no keyboard input.
                signal.raise_signal(signal.SIGINT)
            if mode in ("timeout", "host_stop", "bad_teardown") or samples == 1:
                return None
            if mode == "loss" and samples == 6:
                target.away_and_back()
            if mode == "active_stop" and samples == 6:
                signal.raise_signal(signal.SIGINT)
            return target.snapshot()

        def close():
            if mode == "bad_teardown":
                raise OSError("generated close error")

        def spawn():
            nonlocal starts
            starts += 1
            self.assertEqual(starts, 1)
            return subprocess.Popen([sys.executable, "-I", "-B", fixtures.__file__, "--fixture", "fast"],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    bufsize=0, creationflags=subprocess.CREATE_NO_WINDOW)

        focus = SimpleNamespace(snapshot=snapshot, close=close)
        def short_session(reader, interval, *, selection_s):
            nonlocal session
            self.assertEqual((interval, selection_s), (int(choice), 10))
            session = controller.Observer(reader, seconds, selection_s=seconds)
            return session

        with redirect_stdout(out), patch.object(sys, "stdin", Terminal(choice+"\n"+response+"\n")), \
                patch.object(sys, "argv", ["operator_trial.py"]), patch.object(console, "Observer", short_session), \
                patch.object(controller, "Foreground", return_value=focus) as listener, \
                patch.object(controller, "_start_worker", spawn):
            code = console.main()
        self.assertLessEqual(listener.call_count, 1)
        return code, out.getvalue(), starts, samples

    def test_cancel_before_listener_or_worker(self):
        code, out, starts, samples = self.run_console("cancel", "")
        self.assertEqual((code, starts, samples), (1, 0, 0))
        self.assertIn("Cancelled before start", out)
        for choice in ("", "61", "-1"):
            self.assertEqual(self.run_console("cancel", choice=choice)[2:], (0, 0))

    def test_supervisor_interrupt_reports_failure_even_with_history(self):
        for mode, expected_count in (("supervisor_interrupt", 0), ("interrupt_after_row", 1)):
            with self.subTest(mode=mode), patch.object(threading, "excepthook") as escaped, \
                    patch.object(controller, "Job", wraps=controller.Job) as jobs:
                code, out, starts, _ = self.run_console(mode)
                self.assertEqual((starts, jobs.call_count), (expected_count, expected_count))
                self.assertIn(f"rows={expected_count}\n", out)
                self.assertIn("controller_wait=confirmed", out)
                self.assertIn("retired: supervisor_interrupted", out)
                self.assertEqual(code, 2)
                escaped.assert_not_called()

    def test_noninteractive_or_arguments_rejected_before_prompt(self):
        for args, stream in ((["entry", "--helper=elsewhere"], Terminal()), (["entry"], StringIO())):
            with self.subTest(args=args), patch.object(sys, "argv", args), patch.object(sys, "stdin", stream), \
                    redirect_stdout(Terminal()), patch.object(console, "trial") as start:
                self.assertEqual(console.main(), 2)
                start.assert_not_called()

    def test_target_timeout_host_stop_escape_and_setup_error(self):
        for mode, reason in (("timeout", "selection_timeout"), ("host_stop", "stopped"),
                             ("escape", "focus_or_operator_stop"), ("setup_failure", "worker_or_boundary_failure")):
            with self.subTest(mode=mode):
                code, out, starts, _ = self.run_console(mode, seconds=.8)
                self.assertEqual((code, starts), (2, 0))
                self.assertIn("retired: "+reason, out)
                self.assertIn("teardown=confirmed", out)
                self.assertIn("rows=0", out)

    def test_selection_cutoff_and_separate_full_observation_interval(self):
        target = (19, 23, 24, 25, 1)
        for clock in (999, 1000, 1001):
            with self.subTest(clock=clock):
                s = controller.Observer("unused", 60, selection_s=10)
                s.deadline = 1000
                with patch.object(controller.time, "perf_counter_ns", return_value=clock):
                    bound = s._initial_target(SimpleNamespace(snapshot=lambda: target))
                if clock < 1000:
                    self.assertEqual((bound, s.bound_at, s.deadline), (target, clock, clock+60_000_000_000))
                else:
                    self.assertEqual((bound, s.bound_at, s.status), (None, None, "selection_timeout"))

    def test_loss_after_binding_never_reacquires(self):
        code, out, starts, samples = self.run_console("loss")
        self.assertEqual((code, starts, samples), (2, 1, 6))
        self.assertIn("retired: focus_or_operator_stop", out)
        self.assertIn("rows=0", out)

    def test_host_stop_after_qualifying_target(self):
        code, out, starts, _ = self.run_console("active_stop")
        self.assertIn(code, (0, 2))  # Retirement can precede the first row.
        self.assertEqual(starts, 1)
        self.assertIn("retired: stopped", out)
        self.assertIn("teardown=confirmed", out)

    def test_single_run_prints_cited_history(self):
        code, out, starts, _ = self.run_console("observe", seconds=.8)
        self.assertEqual((code, starts), (0, 1))
        self.assertIn("retired: deadline", out)
        self.assertIn("teardown=confirmed", out)
        rows = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
        self.assertTrue(rows)
        for index, row in enumerate(rows):
            self.assertEqual((row["sample"], row["hwnd"], row["pid"], row["focus_epoch"]), (index, 19, 23, 0))
            self.assertGreater(row["capture_start_ns"], 0)
            self.assertEqual(row["scope"], "foreground_banner_observation")
            self.assertTrue(all(row[key] == "unknown" for key in ("sender", "party", "offer_id", "outcome")))
        self.assertIn(console.CAPTURE, out)
        self.assertIn(console.READER, out)
        self.assertIn(console.HELPER, out)

    def test_unconfirmed_teardown_is_explicit(self):
        code, out, starts, _ = self.run_console("bad_teardown", seconds=.15)
        self.assertEqual((code, starts), (3, 0))
        self.assertIn("teardown=UNCONFIRMED cleanup_error=True", out)
        self.assertIn("stop_error=False controller_wait=unconfirmed", out)

    def test_console_start_interruption_reports_retirement_and_cleanup(self):
        original = threading.Thread.start
        for mode in ("interrupt", "host_signal", "cancel_error"):
            def interrupt(thread):
                original(thread)
                if thread.name == "foreground observer":
                    if mode == "host_signal":
                        signal.raise_signal(signal.SIGINT)
                    else:
                        raise KeyboardInterrupt

            previous = signal.getsignal(signal.SIGINT)
            with self.subTest(mode=mode), patch.object(threading.Thread, "start", interrupt):
                if mode == "cancel_error":
                    with patch.object(threading.Timer, "cancel", side_effect=OSError("generated cancel error")):
                        code, out, starts, samples = self.run_console("observe")
                    self.assertEqual(code, 3)
                    self.assertIn("teardown=UNCONFIRMED cleanup_error=True", out)
                else:
                    code, out, starts, samples = self.run_console("observe")
                    self.assertEqual(code, 2)
                    self.assertIn("teardown=confirmed", out)
                self.assertIn("retired: startup_interrupted", out)
                self.assertEqual((starts, samples), (0, 0))
                self.assertEqual(signal.getsignal(signal.SIGINT), previous)

    def test_console_wait_exception_is_unconfirmed(self):
        wait = controller.Observer.wait
        def interrupted_wait(session, seconds):
            self.assertTrue(wait(session, seconds))
            raise KeyboardInterrupt("generated wait interruption")
        with patch.object(controller.Observer, "wait", interrupted_wait):
            code, out, starts, _ = self.run_console("escape")
        self.assertEqual((code, starts), (3, 0))
        self.assertIn("teardown=UNCONFIRMED cleanup_error=True", out)
        self.assertIn("stop_error=False controller_wait=error", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
