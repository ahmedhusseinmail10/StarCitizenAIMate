import itertools
import sys
import time
import unittest
from contextlib import ExitStack
from types import ModuleType
from unittest.mock import Mock, patch

import approach_demo as app


class LowerTurretWorkerTests(unittest.TestCase):
    action = "board_lower_turret"
    module = "lower_turret_route"

    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.rect=(0,116,3840,2044)
        self.source=Mock(hwnd=71)
        self.log=Mock()
        for name in ("Lifetime","dpi","Eyes","MarkerReader","StartingSpeed"):
            stack.enter_context(patch.object(app,name))
        stack.enter_context(patch.object(app,"bounds",return_value=(self.rect,None)))
        stack.enter_context(patch.object(app,"down",return_value=False))
        stack.enter_context(patch("inputs.down",return_value=False))
        self.focus=stack.enter_context(patch.object(app,"foreground",return_value=71))
        self.clock=stack.enter_context(patch.object(app,"time"))
        self.clock.monotonic.side_effect=itertools.count()
        self.stream=stack.enter_context(patch.object(app,"TurnCapture")).return_value
        self.stream.read.return_value=(1,object(),self.rect)
        self.run=app.Run(self.source,11,self.log,self.action)
        self.runner=ModuleType(self.module)
        self.runner.navigate=Mock()
        stack.enter_context(patch.dict(sys.modules,{self.module:self.runner}))

    def test_only_navigation_runs_after_fresh_game_capture(self):
        self.run.execute()
        self.runner.navigate.assert_called_once_with(self.run,self.stream)
        self.stream.read.assert_called_once_with(self.run.port.cancel)
        self.stream.close.assert_called_once()
        self.assertTrue(self.run.port.cancel.is_set())
        app.Eyes.assert_not_called()
        app.MarkerReader.assert_not_called()
        app.StartingSpeed.assert_not_called()
        self.assertEqual(self.log.call_args.args[0],"END")

    def test_changed_capture_or_stop_does_not_enter_navigation(self):
        self.stream.read.return_value=(1,object(),(0,0,1280,720))
        self.run.execute()
        self.runner.navigate.assert_not_called()
        self.assertTrue(self.run.port.cancel.is_set())
        self.assertIn("HALTED",[call.args[0] for call in self.log.call_args_list])
        self.stream.reset_mock()
        self.run.execute()
        self.stream.read.assert_not_called()

    def test_clicks_wheel_and_unrelated_keys_are_refused_before_dispatch(self):
        for name in ("click","wheel-up","F12","fire"):
            with self.subTest(name=name),patch.object(self.run.port,"send_event") as send:
                with self.assertRaises(app.Halt):
                    self.run.port.pulse(name,0)
                send.assert_not_called()
                self.assertFalse(self.run.port.owned)

    def test_foreground_and_deadline_gate_the_navigation_port(self):
        self.run.rect=self.rect
        self.run.attempt_deadline=20
        self.clock.monotonic.side_effect=[12,21]
        self.assertTrue(self.run.eligible())
        self.assertFalse(self.run.eligible())
        self.focus.return_value=900
        self.assertFalse(self.run.eligible())

    def test_focus_loss_during_forward_step_releases_owned_key(self):
        self.run.rect=self.rect
        events=[]
        def record(name,pressed):
            events.append((name,pressed))
            if pressed:self.focus.return_value=900
        with patch.object(self.run.port,"send_event",side_effect=record):
            with self.assertRaisesRegex(RuntimeError,"focus lost"):
                self.run.port.pulse("W",time.monotonic())
        self.assertEqual(events,[("W",True),("W",False)])
        self.assertFalse(self.run.port.owned)


class UpperTurretWorkerTests(LowerTurretWorkerTests):
    action = "board_upper_turret"
    module = "upper_turret_route"
