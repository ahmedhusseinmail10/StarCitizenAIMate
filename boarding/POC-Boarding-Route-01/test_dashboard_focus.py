import itertools
import sys
import threading
import unittest
from unittest.mock import Mock, patch

import approach_demo as app


class DashboardFocusTests(unittest.TestCase):
    def run_acquisition(self, arguments, windows):
        run = Mock(route_name="board_lower_turret", focus_timeout=30.)
        run.source.hwnd = 71
        run.port.cancel.is_set.return_value = False
        run.port.cancel.wait.return_value = False
        with patch.object(sys, "argv", ["approach_demo.py", "attempt", *arguments]), \
                patch.object(app, "dpi"), patch.object(app, "TurnCapture") as capture, \
                patch.object(app, "down", return_value=False), patch.object(app, "time") as clock, \
                patch.object(app, "foreground", side_effect=windows), patch.object(app, "user") as user, \
                patch.object(app, "bounds", side_effect=app.Halt("Test reached crop check")) as bounds:
            clock.monotonic.side_effect = itertools.count(0, .25)
            app.Run.execute(run)
        run.port.pulse.assert_not_called()
        capture.return_value.read.assert_not_called()
        return run, user, bounds

    def test_dashboard_waits_for_user_and_resets_focus_interval(self):
        windows = itertools.chain([11, 71, 11, 71], itertools.repeat(71))
        run, user, bounds = self.run_acquisition(["--wait-for-game", "--lower-turret"], windows)
        user.SetForegroundWindow.assert_not_called()
        bounds.assert_called_once_with(run.source, run.hud)
        self.assertGreaterEqual(run.port.cancel.wait.call_count, 6)

    def test_dashboard_times_out_without_game_focus(self):
        run, user, bounds = self.run_acquisition(["--wait-for-game"], itertools.repeat(11))
        user.SetForegroundWindow.assert_not_called()
        bounds.assert_not_called()
        run.log.assert_any_call("HALTED", "Halt: Game did not retain focus for acquisition")

    def test_direct_launch_still_requests_focus(self):
        windows = itertools.chain([11], itertools.repeat(71))
        run, user, bounds = self.run_acquisition([], windows)
        user.SetForegroundWindow.assert_called_once()
        bounds.assert_called_once_with(run.source, run.hud)

    def test_minimized_window_can_be_restored_before_shared_deadline(self):
        cancel = Mock()
        cancel.is_set.return_value = False
        source = Mock(hwnd=71)
        with patch.object(app, "game", side_effect=[app.Halt("Need visible window"), source]), \
                patch.object(app, "down", return_value=False), patch.object(app, "user") as user, \
                patch.object(app, "time") as clock:
            clock.monotonic.side_effect = [10, 11, 14]
            self.assertEqual(app.dashboard_source(cancel), (source, 26))
        cancel.wait.assert_called_once_with(.15)
        user.SetForegroundWindow.assert_not_called()

    def test_source_wait_can_be_cancelled_before_a_window_exists(self):
        cancel = threading.Event()
        with patch.object(app, "down", return_value=False), \
                patch.object(app, "game", side_effect=app.Halt("Need visible window")) as game, \
                patch.object(cancel, "wait", side_effect=lambda _: cancel.set()):
            with self.assertRaisesRegex(app.Halt, "Stopped before game acquisition"):
                app.dashboard_source(cancel)
        game.assert_called_once()

    def test_window_never_restored_times_out(self):
        with patch.object(app, "down", return_value=False), \
                patch.object(app, "game", side_effect=app.Halt("Need visible window")), \
                patch.object(app, "time") as clock:
            clock.monotonic.side_effect = [10, 40]
            with self.assertRaisesRegex(app.Halt, "Return to a visible Star Citizen window"):
                app.dashboard_source(threading.Event())
