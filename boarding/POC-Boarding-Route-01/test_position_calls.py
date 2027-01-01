"""Offline replays for calling the Perseus lift at its close front strut."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageChops
import approach_demo
import route


class PositionCalls(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        def image(name):
            return self.stack.enter_context(Image.open(route.ROOT/"test-fixtures"/name))
        self.close=image("front-strut-call-size.jpg")
        self.overhead=image("front-strut-overhead.jpg")
        self.distant=image("front-strut-before-call.jpg")
        self.down=image("call-response-down.jpg")
        self.moving=image("call-response-descending.jpg")
        self.run=Mock()
        self.run.directory=Path(self.stack.enter_context(TemporaryDirectory()))
        self.actions=[]
        self.now=0
        self.run.port.pulse.side_effect=lambda *action:self.actions.append(action)
        self.run.port.cancel.wait.side_effect=self.wait
        clock=self.stack.enter_context(patch.object(route,"time"))
        clock.monotonic.side_effect=lambda:self.now

    def wait(self,seconds):
        self.now+=seconds
        return False

    def capture(self,get_frame):
        def read(*_):
            self.now+=.10
            return self.now,get_frame()
        self.stack.enter_context(patch.object(route,"live",side_effect=read))

    def test_only_close_geometry_can_authorize_the_first_f(self):
        self.capture(lambda:self.close)
        with patch.object(route,"finish_position_calls",return_value=True) as watch:
            self.assertFalse(route.attempt_position_calls(self.run,None,self.distant))
            self.assertTrue(route.attempt_position_calls(self.run,None,self.close))
            self.assertEqual([a[0] for a in self.actions],["F"])
            self.assertAlmostEqual(watch.call_args.args[3],.514,places=2)

    def test_changed_pose_before_first_or_dispatch_frame(self):
        for frames in ([self.distant],[self.close,self.moving],[self.close,self.down]):
            with patch.object(route,"live",side_effect=[(i,im) for i,im in enumerate(frames)]):
                self.assertFalse(route.attempt_position_calls(self.run,None,self.close))
        self.assertEqual(self.actions,[])

    def test_repeated_positional_f_and_bounded_looks_without_a_label(self):
        # Approximate the projection shift of each commanded look using the
        # route's measured camera counts. Keep the recognition methods real.
        def view():
            if sum(a[0]=="F" for a in self.actions)>=3:return self.down
            yaw=sum(a[2] for a in self.actions if a[0]=="aim")
            pitch=sum(a[3] for a in self.actions if a[0]=="aim")
            return ImageChops.offset(self.close,round(-yaw*self.close.width/2000),
                                     round(-pitch*self.close.height/960))
        self.capture(view)
        self.assertTrue(route.attempt_position_calls(self.run,None,self.close))
        self.assertEqual([a[0] for a in self.actions],["F","aim","F","aim","F"])
        self.assertEqual([a[2:] for a in self.actions if a[0]=="aim"],[(0,-64),(-90,-32)])

    def test_lip_motion_suppresses_all_later_f(self):
        self.capture(lambda:self.down if self.now>=8 else self.close)
        with patch.object(route,"raised_marker",return_value=(.5,.1)), \
             patch.object(route,"registered_lip_score",return_value=.45):
            self.assertTrue(route.attempt_position_calls(self.run,None,self.close))
        self.assertEqual([a[0] for a in self.actions],["F"])

    def test_stale_capture_and_stop_cease_immediately(self):
        for error in ("No fresh, visually consistent game frame.","Lost game focus"):
            with patch.object(route,"live",side_effect=route.Halt(error)),self.assertRaises(route.Halt):
                route.attempt_position_calls(self.run,None,self.close)
        self.assertEqual(self.actions,[])
        self.capture(lambda:self.close)
        self.run.port.cancel.wait.return_value=True
        self.run.port.cancel.wait.side_effect=None
        with self.assertRaises(route.Halt):
            route.attempt_position_calls(self.run,None,self.close)
        self.assertEqual([a[0] for a in self.actions],["F"])

    def test_bounded_sweep_when_the_lift_never_descends(self):
        self.capture(lambda:self.close)
        with patch.object(route,"lift_is_down",return_value=False), \
             patch.object(route,"raised_marker",return_value=None),self.assertRaisesRegex(route.Halt,"5 calls"):
            route.attempt_position_calls(self.run,None,self.close)
        self.assertEqual([a[0] for a in self.actions].count("aim"),4)
        self.assertEqual([a[0] for a in self.actions].count("F"),5)

    def test_prompt_first_then_missing_pin_falls_back_to_position_once(self):
        self.capture(lambda:self.close)
        with patch.object(route,"lift_is_down",return_value=False),patch.object(route,"side_marker",return_value=None), \
             patch.object(route,"under_lift",return_value=False),patch.object(route,"finish_position_calls",return_value=True) as sweep:
            route.watch_call(self.run,None,self.close,(120,90))
        self.assertEqual(sweep.call_count,1)
        self.assertEqual(self.actions,[])

    def test_lowered_carriage_and_upper_open_are_distinct(self):
        self.assertTrue(route.lowered_housing(self.down,route.panel(self.down,wide=True)))
        self.assertTrue(route.lift_is_down(self.down))
        for name in ("upper-front.jpg","upper-oblique.jpg"):
            with Image.open(route.ROOT/name) as frame:
                self.assertFalse(route.lowered_housing(frame,route.panel(frame,wide=True)))
                self.assertFalse(route.lift_is_down(frame))
        self.assertFalse(route.lift_is_down(self.moving))

    def test_distant_lowered_platform_after_a_single_exterior_call(self):
        with Image.open(route.ROOT/"test-fixtures/lowered-platform-frontal.jpg") as sample:
            frame=Image.new("RGB",(1920,1022))
            frame.paste(sample,(740,407))
        box=route.panel(frame,wide=True)
        self.assertTrue(route.lowered_platform(frame,box))
        self.assertTrue(route.lowered_side(frame))
        # The first native frames after F showed motion, then the deployed
        # deck stayed visible while UP was still too small for reliable OCR.
        views=iter((self.moving,frame,frame))
        self.capture(lambda:next(views))
        with patch.object(route,"glyph",return_value=0),patch.object(route,"button_word",return_value=None):
            route.watch_call(self.run,None,self.distant,(950,200))
        self.assertEqual(self.actions,[])
        self.assertEqual(self.run.log.call_args.args[0],"OPEN")
        for bounds in ((461,214,516,293),(376,303,459,351),(430,360,681,414)):
            with self.subTest(bounds=bounds):
                occluded=frame.copy()
                occluded.paste(0,tuple(2*v for v in bounds))
                self.assertFalse(route.lowered_platform(occluded,box))
        # Keep the intact deck and grounded foot out of alignment with the
        # panel/rail, as they are before the carriage reaches the ground.
        offset=frame.copy()
        offset.paste(0,(752,605,920,705))
        offset.paste(frame.crop((752,605,920,705)),(752,690))
        self.assertFalse(route.lowered_platform(offset,box))
        for name in ("upper-oblique.jpg","upper-front.jpg","call-side.jpg"):
            with self.subTest(name=name),Image.open(route.ROOT/name) as other:
                self.assertFalse(route.lowered_platform(other,route.panel(other,wide=True)))

if __name__=="__main__":
    unittest.main()
