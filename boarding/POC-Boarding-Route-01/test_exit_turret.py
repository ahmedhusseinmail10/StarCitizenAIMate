import itertools
import os
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from PIL import Image

import approach_demo as app
import boarding_inputs
import exit_turret_route as route


class ExitInput(unittest.TestCase):
    def test_y_uses_keyboard_scan_and_release_flags(self):
        events = []
        def collect(count, pointer, size):
            event = pointer._obj
            events.append((event.kind, event.data.key.vk, event.data.key.scan, event.data.key.flags))
            return 1
        with patch.object(boarding_inputs, "send", side_effect=collect):
            boarding_inputs.boarding_event("Y", True)
            boarding_inputs.boarding_event("Y", False)
        self.assertEqual(events, [(1, 0, 0x15, 8), (1, 0, 0x15, 10)])

    def test_one_unbroken_hold_and_no_other_inputs(self):
        send = Mock()
        port = app.ExitTurretPort(lambda: True, 15, send)
        elapsed = [100.]
        def wait(seconds):
            elapsed[0] += seconds
        with patch("boarding_inputs.time.monotonic", side_effect=lambda: elapsed[0]), \
                patch("boarding_inputs.down", return_value=False), patch("inputs.down", return_value=False), \
                patch.object(port.cancel, "wait", side_effect=wait):
            port.pulse("Y", 100.)
            self.assertGreaterEqual(elapsed[0]-100., 1.5)
            for key in ("W", "F", "click"):
                with self.assertRaises(app.Halt):
                    port.pulse(key, elapsed[0])
        self.assertEqual(send.call_args_list, [call("Y", True), call("Y", False)])
        self.assertFalse(port.owned)

    def test_losing_focus_after_press_releases_y(self):
        send = Mock()
        port = app.ExitTurretPort(lambda: not send.called, 15, send)
        with patch("boarding_inputs.down", return_value=False), patch("inputs.down", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "focus lost"):
                port.pulse("Y", time.monotonic())
        self.assertEqual(send.call_args_list, [call("Y", True), call("Y", False)])
        self.assertFalse(port.owned)

    def test_cancel_and_user_held_y_never_acquire_key(self):
        port = app.ExitTurretPort(lambda: True, 15, Mock())
        with patch("boarding_inputs.down", return_value=True), patch("inputs.down", return_value=False):
            with self.assertRaisesRegex(app.Halt, "already held"):
                port.pulse("Y", time.monotonic())
        port.stop()
        with self.assertRaises(RuntimeError):
            port.pulse("Y", time.monotonic())
        port.send_event.assert_not_called()


class ExitRoute(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.run = SimpleNamespace(port=Mock(), log=Mock(), directory=None)
        self.run.port.cancel.wait.return_value = False
        self.stream = object()
        self.frame = stack.enter_context(patch.object(route, "live"))
        stack.enter_context(patch.object(route, "connected"))
        stack.enter_context(patch.object(route, "seated_hud", side_effect=lambda f: True if f == "seat" else None))
        stack.enter_context(patch.object(route, "exit_control", side_effect=lambda f: f == "seat"))
        stack.enter_context(patch.object(route, "on_foot", side_effect=lambda f: f == "foot"))
        stack.enter_context(patch.object(route, "scene", side_effect=lambda f: f))
        stack.enter_context(patch.object(route, "stationary", return_value=True))
        stack.enter_context(patch.object(route.time, "monotonic", side_effect=itertools.count()))

    def test_confirm_seat_hold_once_ignore_animation_until_on_foot(self):
        frames = ("seat", "seat", "seat", "seat", "animation", "foot", "animation", "foot", "foot", "foot")
        self.frame.side_effect = [(n, f) for n, f in enumerate(frames)]
        route.exit_turret(self.run, self.stream)
        self.run.port.pulse.assert_called_once_with("Y", 2)
        self.assertEqual(self.run.log.call_args.args[0], "COMPLETE")

    def test_unknown_or_on_foot_never_receives_y(self):
        self.frame.side_effect = itertools.cycle([(10,"foot"),(11,"animation"),(12,"seat")])
        with self.assertRaisesRegex(app.Halt, "not visible"):
            route.exit_turret(self.run, self.stream)
        self.run.port.pulse.assert_not_called()

    def test_changed_dispatch_frame_never_receives_y(self):
        self.frame.side_effect = itertools.cycle([(1,"seat"),(2,"seat"),(3,"foot")])
        with self.assertRaisesRegex(app.Halt, "not visible"):
            route.exit_turret(self.run, self.stream)
        self.run.port.pulse.assert_not_called()

    def test_seat_hud_staying_up_never_repeats_y_or_completes(self):
        self.frame.return_value = (10, "seat")
        with self.assertRaisesRegex(app.Halt, "could not be confirmed"):
            route.exit_turret(self.run, self.stream)
        self.run.port.pulse.assert_called_once_with("Y", 10)
        self.assertNotIn("COMPLETE", [c.args[0] for c in self.run.log.call_args_list])


FRAMES = Path(os.getenv("PERSEUS_FRAME_DIR", "G:/AIMate-Workspace/Datasets/Perseus-Dataset-001/frames")) / "lower"


@unittest.skipUnless(FRAMES.is_dir(), "Saved Perseus gameplay is unavailable")
class RecordedHud(unittest.TestCase):
    def test_upper_turret_uses_the_same_powered_controls(self):
        upper = FRAMES.parent / "upper"
        if not upper.is_dir():
            self.skipTest("Upper-turret recording is unavailable")
        for number, seated in ((10776, True), (12123, True), (14817, False)):
            with Image.open(upper / f"{number:08}.jpg") as source:
                view = source.crop((0,116,3840,2160))
                self.assertEqual(bool(route.seated_hud(view)), seated)
                self.assertEqual(route.on_foot(view), not seated)

    def test_turret_and_on_foot_controls_across_resolution_and_crop(self):
        for number, seated, foot in ((6210,False,True), (7019,True,False), (11999,True,False), (13498,False,True)):
            with Image.open(FRAMES / f"{number:08}.jpg") as source:
                for size in ((3840,2044),(1920,1022),(960,511)):
                    with self.subTest(number=number, size=size):
                        frame = source.crop((0,116,3840,2160)).resize(size, Image.Resampling.BILINEAR)
                        self.assertEqual(route.exit_control(frame), seated)
                        self.assertEqual(route.on_foot(frame), foot)
