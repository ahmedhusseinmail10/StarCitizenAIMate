"""Lift calls replayed on retained views, with a simulated controller clock."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image,ImageChops
import approach_demo
import route


class LiftCallRetries(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        fixtures = route.ROOT / "test-fixtures"
        self.raised, self.descending, self.down = (
            self.stack.enter_context(Image.open(fixtures/f"call-response-{state}.jpg"))
            for state in ("raised", "descending", "down")
        )
        self.run = Mock()
        self.run.directory = Path(self.stack.enter_context(TemporaryDirectory()))

    def test_under_the_raised_lift_requires_both_the_marker_and_closed_lip(self):
        self.assertTrue(route.under_lift(self.raised))
        blank = Image.new("RGB", self.raised.size)
        x,y = route.side_marker(self.raised)
        for top,bottom in ((-.009,.01),(.024,.102)):
            hidden = self.raised.copy()
            box = tuple(round(q*n) for q,n in zip((x-.06,y+top,x+.06,y+bottom), hidden.size*2))
            hidden.paste(blank.crop(box),box)
            self.assertFalse(route.under_lift(hidden))
        for frame in self.descending, self.down:
            self.assertIsNotNone(route.side_marker(frame))
            self.assertFalse(route.under_lift(frame))
        with Image.open(route.ROOT/"approach-before-call.jpg") as distant:
            self.assertFalse(route.under_lift(distant))

    def test_f_without_panel_lettering_from_under_the_lift(self):
        self.run.port.cancel.wait.return_value = False
        with Image.open(route.ROOT/"lowered-rails.jpg") as down, \
             patch.object(route,"call_prompt",return_value=None), \
             patch.object(route,"live",side_effect=[(1,self.raised),(2,self.raised),(3,down),(4,down)]):
            route.call_lift(self.run,None,None)
        self.run.port.pulse.assert_called_once_with("F",2)

    def test_no_press_when_lift_moves_before_geometric_call(self):
        with patch.object(route,"live",return_value=(2,self.descending)):
            with self.assertRaises(route.SceneChanged):
                route.call_stamp(self.run,None,self.raised,True)
        self.run.port.pulse.assert_not_called()

    def test_already_lowered_handoff_needs_two_consecutive_fresh_views(self):
        with Image.open(route.ROOT/"lowered-rails.jpg") as down, \
             patch.object(route,"live",side_effect=[(1,down),(2,self.raised),(3,down),(4,down)]) as live:
            route.call_lift(self.run,None,None)
        self.assertEqual(live.call_count,4)
        self.run.port.pulse.assert_not_called()

    def replay(self, observations, *, initial_prompt=True, unreadable_after=False, stop_at=None,
               lose_focus_at=None, dispatch_view=None):
        # Each fresh observation takes one second of simulated game time.
        # Deliver the actual raised/moving pictures to the production motion
        # comparison. No keyboard or capture device is opened.
        now=0
        presses=[]
        def wait(_):
            nonlocal now
            now+=1
            return stop_at is not None and now>=stop_at
        def capture(*_):
            if lose_focus_at is not None and now>=lose_focus_at:
                raise route.Halt("Lost game focus")
            frame=observations[min(now-1,len(observations)-1)]
            if frame is None:
                raise route.Halt("No fresh, visually consistent game frame.")
            return now,frame
        self.run.port.cancel.wait.side_effect=wait
        self.run.port.pulse.side_effect=lambda *action:presses.append(action)
        def check_dispatch(run,stream,im,call_target,check_frame):
            fresh=dispatch_view if dispatch_view is not None and now>=6 else capture()[1]
            if not check_frame(fresh):raise route.SceneChanged(fresh)
            return now
        with patch.object(route,"time") as clock, patch.object(route,"live",side_effect=capture), \
             patch.object(route,"lift_is_down",side_effect=lambda view:view is self.down), \
             patch.object(route,"call_prompt",return_value=None if unreadable_after else (90,80)), \
             patch.object(route,"refreshed",side_effect=check_dispatch):
            clock.monotonic.side_effect=lambda:now
            route.watch_call(self.run,None,self.raised,(90,80) if initial_prompt else True)
        return presses

    def test_retries_unchanged_lift_then_stops_at_descent(self):
        result=self.replay([self.raised]*12+[self.descending]*4+[self.down]*2)
        self.assertEqual(result,[("aim",4,-12,0),("F",6),("aim",10,24,0),("F",12)])

    def test_persistent_f_during_the_animation_never_resends(self):
        result=self.replay([self.raised,self.descending,self.descending,self.raised,self.raised,
                            self.raised,self.down,self.down])
        self.assertEqual(result,[])

    def test_persistent_side_prompt_alone_cannot_repeat_without_raised_geometry(self):
        with patch.object(route,"side_marker",return_value=None):
            with self.assertRaisesRegex(route.Halt,"after 1 call"):
                self.replay([self.raised])
        self.run.port.pulse.assert_not_called()

    def test_prompt_only_start_can_reacquire_physical_geometry_for_retry(self):
        original=route.side_marker
        readings=0
        def marker(frame):
            nonlocal readings
            readings+=1
            return None if readings==1 else original(frame)
        with patch.object(route,"side_marker",side_effect=marker):
            result=self.replay([self.raised]*6+[self.down]*2)
        self.assertEqual(result,[("aim",4,-12,0),("F",6)])

    def test_reacquires_raised_lip_and_leg_after_missing_frame_and_f(self):
        result=self.replay([self.raised,None]+[self.raised]*4+[self.descending,self.down,self.down],
                           unreadable_after=True)
        self.assertEqual(result,[("aim",4,-12,0),("F",6)])

    def test_keeps_retrying_a_verified_raised_lift_past_three_calls(self):
        result=self.replay([self.raised]*24+[self.descending]*2+[self.down]*2)
        self.assertEqual([c[1] for c in result if c[0]=="F"],[6,12,18,24])
        position=0
        for action in result:
            if action[0]=="aim":
                position+=action[2]
                self.assertLessEqual(abs(position),12)

    def test_descent_after_the_look_preempts_another_call(self):
        result=self.replay([self.raised]*4+[self.descending]*5+[self.down]*2)
        self.assertEqual(result,[("aim",4,-12,0)])

    def test_reacquires_the_same_raised_housing_after_a_small_camera_shift(self):
        # A 12-count turn on the recorded camera shifts the image by about 24 px.
        shifted=ImageChops.offset(self.raised,24,0)
        result=self.replay([self.raised]*4+[shifted]*2+[self.down]*2)
        self.assertEqual(result,[("aim",4,-12,0),("F",6)])

    def test_motion_on_dispatch_frame_preempts_another_call(self):
        result=self.replay([self.raised]*7+[self.down]*2,dispatch_view=self.descending)
        self.assertEqual(result,[("aim",4,-12,0)])

    def test_route_deadline_stop_and_focus_loss(self):
        self.run.attempt_deadline=16
        with self.assertRaisesRegex(route.Halt,"after 3 calls"):
            self.replay([self.raised])
        self.assertEqual([c.args for c in self.run.port.pulse.call_args_list if c.args[0]=="F"],
                         [("F",6),("F",12)])
        for options in ({"stop_at":2},{"lose_focus_at":2}):
            self.run.port.pulse.reset_mock()
            with self.assertRaises(route.Halt):
                self.replay([self.raised],**options)
            self.run.port.pulse.assert_not_called()
