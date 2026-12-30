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
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller
import operator_trial as console
import test_observer as fixtures


class Terminal(StringIO):
    def isatty(self):
        return True


class OperatorTests(unittest.TestCase):
    def run_console(self, mode, response=console.START, seconds=1.5, choice="30"):
        out = Terminal()
        target = fixtures.FakeForeground()
        samples = starts = 0

        def snapshot():
            nonlocal samples
            samples += 1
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
            self.assertEqual((interval, selection_s), (int(choice), 10))
            return controller.Observer(reader, seconds, selection_s=seconds)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
