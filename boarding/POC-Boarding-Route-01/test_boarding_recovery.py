"""Recovery uses fresh stage evidence and dispatches only bounded game input."""
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

from PIL import Image

import approach_demo
import route
from boarding_recovery import search_nearby


class BoardingRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.run = Mock()
        self.run.port.cancel.wait.return_value = False
        self.run.port.last_pulse = (180, True)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.settled = self.stack.enter_context(patch.object(route, "settled_side"))
        self.refresh = self.stack.enter_context(patch.object(route, "refreshed", return_value=9))

    def test_one_step_then_look_right_left_up_down_and_stop_on_detection(self):
        with Image.open(route.ROOT/"front-leg-restart.jpg") as leg, \
             Image.open(route.ROOT/"right-call-live.jpg") as call:
            self.settled.side_effect = [(i,leg) for i in range(6)] + [(7,call)]
            found = search_nearby(self.run,None,route.call_prompt,can_step=lambda im: im is leg)
        self.assertIs(found[0],call)
        self.assertEqual([c.args for c in self.run.port.pulse.call_args_list],[
            ("W",9),("aim",9,95,0),("aim",9,-190,0),
            ("aim",9,95,-62),("aim",9,0,124)])
        self.assertEqual(self.run.port.walk_seconds,.18)

    def test_new_cue_before_dispatch_preempts_the_step_and_camera_search(self):
        self.settled.side_effect = [(1,"foot"),(2,"panel")]
        self.assertEqual(search_nearby(self.run,None,lambda im: im=="panel",lambda _: True),
                         ("panel",True))
        self.run.port.pulse.assert_not_called()

    def test_unconfirmed_step_searches_stationary_and_restores_direction(self):
        self.settled.side_effect = [(1,"foot"),(2,"unknown")] + [(3,"unknown")]*5
        self.assertIsNone(search_nearby(self.run,None,lambda _: None,lambda im: im=="foot"))
        calls = [c.args for c in self.run.port.pulse.call_args_list]
        self.assertEqual([args[0] for args in calls], ["aim"]*5)
        self.assertEqual((sum(args[2] for args in calls),sum(args[3] for args in calls)),(0,0))

    def test_view_change_discards_walk_and_preempts_search_if_target_appears(self):
        self.settled.side_effect = [(1,"foot"),(2,"foot"),(3,"down")]
        self.refresh.side_effect = route.SceneChanged("changing lift")
        found = search_nearby(self.run,None,lambda frame: frame=="down",lambda _:True)
        self.assertEqual(found,("down",True))
        self.run.port.pulse.assert_not_called()

    def test_stop_or_focus_loss_preempts_recovery_moves(self):
        self.settled.return_value = 1,"unknown"
        self.run.port.cancel.wait.return_value = True
        with self.assertRaisesRegex(route.Halt,"Stopped"):
            search_nearby(self.run,None,lambda _:None)
        self.run.port.pulse.assert_called_once_with("aim",9,95,0)
        self.run.port.reset_mock()
        self.refresh.side_effect = route.Halt("Game focus lost")
        with self.assertRaisesRegex(route.Halt,"focus lost"):
            search_nearby(self.run,None,lambda _:None,lambda _:True)
        self.run.port.pulse.assert_not_called()

    def test_approach_recovers_once_and_returns_a_call_sighting(self):
        with Image.open(route.ROOT/"right-call-live.jpg") as call:
            self.settled.return_value = 1,call
            with patch.object(route,"follow_approach",side_effect=route.ApproachLost("Front leg lost",.50)) as track:
                frame, hit = route.approach_leg(self.run,None,None,17.,4.)
            self.assertIs(frame,call)
            self.assertIsNotNone(hit)
            track.assert_called_once()
            self.run.port.pulse.assert_not_called()

    def test_approach_can_retry_tracking_once_but_never_recovers_a_hard_halt(self):
        gear = ("mid-leg",.51,1.24,.86,.92,.93)
        self.settled.return_value = 1,self.stack.enter_context(Image.open(route.ROOT/"front-leg-restart.jpg"))
        with patch.object(route,"ready_to_call",return_value=False), \
             patch.object(route,"locate",return_value=gear), \
             patch.object(route,"follow_approach",side_effect=[
                route.ApproachLost("Front leg lost",.52), route.ApproachLost("Lost again",.51)]) as track:
            with self.assertRaisesRegex(route.Halt,"Lost again"):
                route.approach_leg(self.run,None,None,17.,4.)
            self.assertEqual(track.call_count,2)
        self.settled.reset_mock()
        with patch.object(route,"follow_approach",side_effect=route.Halt("Focus lost")):
            with self.assertRaisesRegex(route.Halt,"Focus lost"):
                route.approach_leg(self.run,None,None,17.,4.)
        self.settled.assert_not_called()

    def test_already_lowered_lift_preempts_recovery_step(self):
        lowered=self.stack.enter_context(Image.open(route.ROOT/"lowered-rails.jpg"))
        self.settled.return_value=1,lowered
        with patch.object(route,"follow_approach",side_effect=route.ApproachLost("Lost leg",.50)) as track:
            self.assertIsNone(route.approach_leg(self.run,None,None,17.,4.))
        track.assert_called_once()
        self.run.port.pulse.assert_not_called()

    def test_named_range_handoff_can_search_before_first_gear_sighting(self):
        blank = Image.new("RGB",(640,360))
        self.settled.return_value = 1,blank
        self.stack.enter_context(patch.object(route,"live",return_value=(1,blank)))
        for name in ("rear_gear","locate","reacquire","ready_to_call","named_elevator"):
            self.stack.enter_context(patch.object(route,name,return_value=None))
        tracker = self.stack.enter_context(patch("leg_track.LegTrack"))
        tracker.return_value.observe.return_value = None
        with self.assertRaisesRegex(route.Halt,"Landing gear search exhausted"):
            route.approach_leg(self.run,None,None,21.,4.)
        self.assertEqual([c.args[0] for c in self.run.port.pulse.call_args_list],["aim"]*7)
        self.run.port.reset_mock()
        with self.assertRaisesRegex(route.Halt,"Elevator bearing lost"):
            route.approach_leg(self.run,None,None,None,None)
        self.run.port.pulse.assert_not_called()
