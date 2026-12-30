"""Generated thread startup failures before any foreground access."""
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller


class Startup(unittest.TestCase):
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
