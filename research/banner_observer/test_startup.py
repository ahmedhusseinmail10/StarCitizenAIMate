"""Generated thread startup failures before any foreground access."""
from pathlib import Path
import sys
import subprocess
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller
import test_observer as fixtures


class Startup(unittest.TestCase):
    def test_failed_job_cancellation_stays_unconfirmed_after_reap(self):
        harness = fixtures.Trials()
        self.addCleanup(harness.doCleanups)
        # Generated protocol mode never opens the supplied reader.
        with patch.object(fixtures, "READER", "unused", create=True):
            observer, _ = harness.session("fast")
        harness.until(lambda: observer.rows)
        terminate = observer.job.terminate
        attempts = []
        def fail_once():
            attempts.append(True)
            if len(attempts) == 1:
                raise OSError("generated termination failure")
            terminate()
        with patch.object(observer.job, "terminate", fail_once):
            observer.stop()
            self.assertFalse(observer.wait(2))
        self.assertGreaterEqual(len(attempts), 2)
        self.assertFalse(observer.thread.is_alive())
        self.assertTrue(observer.teardown_failed)
        self.assertFalse(observer.reaped)
        self.assertIsNotNone(observer.reap_ms)

    def test_cancel_requested_before_any_thread_launch(self):
        observer = controller.Observer("unused", 1)
        observer.host_stop_requested = True
        with patch.object(threading.Thread, "start") as launch:
            with self.assertRaises(KeyboardInterrupt):
                observer.start()
            launch.assert_not_called()
        self.assertTrue(observer.wait(0))
        self.assertEqual(observer.status, "startup_interrupted")
        self.assertFalse(observer.startup_unconfirmed)

    def test_timer_construction_before_launch(self):
        for error, status in ((RuntimeError("no timer"), "startup_failure"),
                              (KeyboardInterrupt("no timer"), "startup_interrupted")):
            with self.subTest(status=status):
                observer = controller.Observer("unused", 1)
                with patch.object(threading, "Timer", side_effect=error), \
                        patch.object(controller, "Foreground") as focus:
                    with self.assertRaises(type(error)) as caught:
                        observer.start()
                    self.assertIs(caught.exception, error)
                    self.assertEqual(observer.status, status)
                    self.assertIsNone(observer.timer)
                    self.assertTrue(observer.wait(0))
                    self.assertIsNotNone(observer.reap_ms)
                    focus.assert_not_called()

    def test_interrupt_at_timer_or_supervisor_launch(self):
        for timer, after in ((True, False), (True, True), (False, False)):
            with self.subTest(timer=timer, after=after):
                observer = controller.Observer("unused", .5)
                start = threading.Thread.start
                def interrupt(thread):
                    if isinstance(thread, threading.Timer) == timer:
                        if after:
                            start(thread)
                        raise KeyboardInterrupt
                    return start(thread)
                with patch.object(threading.Thread, "start", interrupt), \
                        patch.object(controller, "Foreground") as focus:
                    with self.assertRaises(KeyboardInterrupt):
                        observer.start()
                    self.assertEqual(observer.status, "startup_interrupted")
                    self.assertTrue(observer.retired.is_set())
                    self.assertEqual(observer.startup_unconfirmed, not after)
                    self.assertEqual(observer.wait(1), after)
                    self.assertFalse(observer.timer.is_alive())
                    focus.assert_not_called()

    def test_late_supervisor_ident_cannot_reopen_or_confirm_uncertain_start(self):
        observer = controller.Observer("unused", 1)
        start = threading.Thread.start
        def interrupt(thread):
            if thread is observer.thread:
                raise KeyboardInterrupt
            return start(thread)
        with patch.object(controller, "Foreground") as focus, patch.object(controller, "_start_worker") as spawn:
            with patch.object(threading.Thread, "start", interrupt), self.assertRaises(KeyboardInterrupt):
                observer.start()
            self.assertFalse(observer.wait(0))
            start(observer.thread)  # Model native launch becoming visible late.
            self.assertFalse(observer.wait(2))
            self.assertFalse(observer.thread.is_alive())
            self.assertFalse(observer.reaped)
            self.assertEqual((observer.status, observer.rows), ("startup_interrupted", []))
            focus.assert_not_called()
            spawn.assert_not_called()

    def test_cancel_failure_stays_unconfirmed_and_preserves_original_error(self):
        for after in (False, True):
            with self.subTest(after=after):
                observer = controller.Observer("unused", .1)
                start = threading.Thread.start
                error = KeyboardInterrupt("primary interruption")
                def interrupt(thread):
                    if thread is observer.thread:
                        if after:
                            start(thread)
                        raise error
                    return start(thread)
                with patch.object(threading.Thread, "start", interrupt), \
                        patch.object(threading.Timer, "cancel", side_effect=OSError("cancel failed")), \
                        patch.object(controller, "Foreground") as focus:
                    with self.assertRaises(KeyboardInterrupt) as caught:
                        observer.start()
                    self.assertIs(caught.exception, error)
                    self.assertFalse(observer.wait(2))
                    self.assertTrue(observer.teardown_failed)
                    self.assertFalse(observer.reaped)
                    self.assertFalse(observer.timer.is_alive())
                    self.assertEqual(observer.status, "startup_interrupted")
                    self.assertIsNotNone(observer.reap_ms)
                    focus.assert_not_called()

    def test_interrupt_after_supervisor_start_cannot_grant(self):
        observer = controller.Observer("unused", 3)
        start = threading.Thread.start
        granted = threading.Event()
        replies = []

        def interrupt(thread):
            start(thread)
            if thread is observer.thread:
                raise KeyboardInterrupt("after supervisor start")

        def inert_worker():
            proc = subprocess.Popen([sys.executable, "-I", "-B", fixtures.__file__, "--fixture", "fast"],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    bufsize=0, creationflags=subprocess.CREATE_NO_WINDOW)
            write = proc.stdin.write
            def record(data):
                if data in (b"sample\n", b"grant\n"):
                    replies.append(data)
                    if data == b"grant\n":
                        granted.set()
                return write(data)
            proc.stdin.write = record
            return proc

        with patch.object(threading.Thread, "start", interrupt), \
                patch.object(controller, "Foreground", fixtures.FakeForeground), \
                patch.object(controller, "_start_worker", inert_worker):
            try:
                with self.assertRaisesRegex(KeyboardInterrupt, "after supervisor"):
                    observer.start()
                if not observer.retired.is_set():
                    granted.wait(1)
                self.assertEqual(replies[:2], [])
                self.assertEqual(observer.status, "startup_interrupted")
                self.assertTrue(observer.wait(2))
                self.assertEqual(observer.rows, [])
            finally:
                observer.stop()
                observer.wait(2)

    def test_timer_and_supervisor_start_failures(self):
        for fail_timer in (True, False):
            with self.subTest(fail_timer=fail_timer):
                observer = controller.Observer("unused", 1)
                start = threading.Thread.start
                def fail(thread):
                    if isinstance(thread, threading.Timer) == fail_timer:
                        raise RuntimeError("generated start failure")
                    return start(thread)

                with patch.object(threading.Thread, "start", fail), \
                        patch.object(controller, "Foreground") as focus, \
                        patch.object(controller, "_start_worker") as spawn:
                    with self.assertRaisesRegex(RuntimeError, "generated start failure"):
                        observer.start()
                    try:
                        self.assertTrue(observer.wait(0))
                        self.assertTrue(observer.timer.finished.is_set())
                        self.assertFalse(observer.timer.is_alive())
                        self.assertFalse(observer.thread.is_alive())
                        self.assertTrue(observer.retired.is_set())
                        self.assertEqual((observer.status, observer.rows), ("startup_failure", []))
                        self.assertFalse(observer.teardown_failed)
                        self.assertIsNotNone(observer.reap_ms)
                        observer.stop()
                        self.assertEqual(observer.status, "startup_failure")
                        with self.assertRaisesRegex(ValueError, "restart"):
                            observer.start()
                        focus.assert_not_called()
                        spawn.assert_not_called()
                    finally:
                        observer.timer.cancel()
                        if observer.timer.ident is not None:
                            observer.timer.join()


if __name__ == "__main__":
    unittest.main(verbosity=2)
