"""One Board Ship trigger, with retained views advanced only by expected inputs."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock,patch

from PIL import Image,ImageChops
import approach_demo as app
import route
from boarding_pace import shows_elevator


class BoardingReplay(unittest.TestCase):
    def test_retry_looks_down_from_the_stopped_side_view(self):
        from leg import recover_leg_view

        fixtures = route.ROOT/"test-fixtures"
        with Image.open(fixtures/"upper-front-strut-left.jpg") as view:
            dx, dy = recover_leg_view(view)
            self.assertLess(dx, 0)
            self.assertGreater(dy, 0)
            for box in ((.29,.55,.37,.61), (.18,.85,.34,1), (.49,.74,.71,.96)):
                with self.subTest(hidden=box):
                    masked = view.copy()
                    x0, y0, x1, y1 = box
                    masked.paste(0, (round(x0*view.width), round(y0*view.height),
                                     round(x1*view.width), round(y1*view.height)))
                    self.assertIsNone(recover_leg_view(masked))
        with Image.open(fixtures/"upper-front-strut-center.jpg") as centered:
            cx, cy = recover_leg_view(centered)
            self.assertLess(abs(cx), abs(dx))
            self.assertGreater(cy, 0)

    def test_retry_keeps_lowering_view_after_centering_on_clipped_foot(self):
        from leg import FILES, recover_leg_view

        fixture = route.ROOT/"test-fixtures"/"upper-front-strut-recentered.jpg"
        with Image.open(fixture) as centered:
            dx, dy = recover_leg_view(centered)
            self.assertLess(abs(dx), 50)
            self.assertGreater(dy, 100)
            no_band = centered.copy()
            no_band.paste(0, (round(.38*centered.width), round(.63*centered.height),
                              round(.53*centered.width), round(.79*centered.height)))
            self.assertIsNone(recover_leg_view(no_band))
        with Image.open(route.ROOT/(FILES[1]+".png")) as full_leg:
            self.assertIsNone(recover_leg_view(full_leg))

    def test_retry_can_recover_view_at_end_of_failed_side_sweep(self):
        from leg import recover_leg_view

        with Image.open(route.ROOT/"approach-foot-clipped.jpg") as view:
            dx,dy=recover_leg_view(view)
            self.assertLess(dx,0)
            self.assertGreater(dy,0)
            # Keep the marker visible but hide the corroborating strut.
            hidden=view.copy()
            hidden.paste(0,(0,round(view.height*.86),view.width,view.height))
            self.assertIsNone(recover_leg_view(hidden))
        with Image.open(route.ROOT/"approach-before-call.jpg") as visible_foot:
            self.assertIsNone(recover_leg_view(visible_foot))

    def test_fresh_trigger_waits_for_named_range_even_with_visible_gear(self):
        with ExitStack() as stack:
            picture=stack.enter_context(Image.open(route.ROOT/"rear-gear-head-on.jpg"))
            rect=(0,116,*picture.size)
            stream=Mock()
            stream.read.side_effect=lambda _: (time.monotonic(),picture,rect)
            run=Mock(focus_timeout=30., route_name="board_ship")
            run.directory=Path(stack.enter_context(TemporaryDirectory()))
            run.retired.value=0
            run.source.hwnd=1
            run.port.cancel.wait.side_effect=lambda _: time.sleep(.005) or False
            run.port.cancel.is_set.return_value=False
            marker=Mock(box=None,reason="No named range")
            marker.read.return_value=None
            stack.enter_context(patch.object(app,"MarkerReader",return_value=marker))
            stack.enter_context(patch.object(app,"Capture",return_value=stream))
            stack.enter_context(patch.object(app,"Eyes"))
            stack.enter_context(patch.object(app,"dpi"))
            stack.enter_context(patch.object(app,"down",return_value=False))
            stack.enter_context(patch.object(app,"foreground",return_value=1))
            stack.enter_context(patch.object(app,"bounds",return_value=(rect,None)))
            stack.enter_context(patch.object(app,"client_rect",return_value=(0,0,*picture.size)))
            app.Run.execute(run)
            run.port.pulse.assert_not_called()
            reasons=[call.args[1] for call in run.log.call_args_list if call.args[0]=="HALTED"]
            self.assertEqual(len(reasons),1)
            self.assertIn("ship name and distance",reasons[0])

    def test_live_head_on_pair_requires_both_feet(self):
        from rear_legs import rear_pair
        with Image.open(route.ROOT/"rear-gear-head-on.jpg") as frame:
            bearing,gap=rear_pair(frame)
            self.assertAlmostEqual(bearing,.5,delta=.01)
            self.assertAlmostEqual(gap,.351,delta=.02)
            for left,right in ((.26,.39),(.61,.74)):
                hidden=frame.copy()
                hidden.paste(0,(int(frame.width*left),int(frame.height*.30),
                                int(frame.width*right),int(frame.height*.50)))
                self.assertIsNone(rear_pair(hidden))

    def test_slow_ocr_requires_two_fresh_inputs(self):
        from range_observation import RangeConsensus
        import numpy as np
        pixels=np.arange(144,dtype="float32").reshape(12,12)
        votes=RangeConsensus()
        self.assertIsNone(votes.feed(1,10,10.2,(.5,.5),60,pixels))
        self.assertEqual(votes.feed(2,12,12.1,(.5,.5),60,pixels),60)
        self.assertIsNone(votes.feed(2,12,12.1,(.5,.5),60,pixels))
        self.assertIsNone(votes.feed(3,14,14.5,(.5,.5),60,pixels))

    def test_trigger_from_hangar_to_interior(self):
        with ExitStack() as stack:
            def frame(name):
                return stack.enter_context(Image.open(route.ROOT/name)).convert("RGB")

            distant=frame("AIMate-boarding-rm7fju2m-range.png")
            start_chat=frame("../POC008-B1/AIMate-POC008-B1-Spatial-Intelligence/data/old-0248.jpg")
            start_chat=start_chat.resize((3840,2160)).crop((0,116,3840,2160))
            near=frame("near.jpg")
            before_call=frame("approach-before-call.jpg")
            # The real stopped view has the front foot at 45% of frame width.
            # Represent the result of turning left by moving the scene right.
            centered_foot=ImageChops.offset(before_call,round(.052*before_call.width),0)
            room_step=frame("room-step.jpg")
            reported_stop=frame("rear-56m.jpg")
            head_on=frame("rear-gear-head-on.jpg")
            # Reproduce the 31.8% rear-foot separation just before the halt.
            w,h=head_on.size
            narrower=head_on.copy()
            dx,dy=round(.05*w),round(.05*h)
            narrower.paste(head_on.resize((w-2*dx,h-2*dy)),(dx,dy))
            rear=frame("far-overlap-handoff.jpg")
            rear_center,_=route.rear_pair(rear)
            aligned=ImageChops.offset(rear,round((.5-rear_center)*rear.width),0)
            wider=frame("fb0036fb-6827-49dd-9f52-cb7e379c92ea.png")
            wider_center,_=route.rear_pair(wider)
            wider=ImageChops.offset(wider,round((.5-wider_center)*wider.width),0)
            # At this magnification both shoe centers have left the picture,
            # but the inside edges of both shoes are still visible.
            w,h=wider.size
            clipped=wider.crop((w//6,h//6,w-w//6,h-h//6)).resize(wider.size,Image.Resampling.BILINEAR)
            self.assertGreater(route.rear_pair(clipped)[1],1.)
            # Both rear views show ELEVATOR above a much smaller front foot.
            # On the next retained view only the front shaft and foot remain.
            first_walk=ImageChops.offset(distant,-456,0)
            single_front=frame("front-leg-restart.jpg")
            self.assertTrue(shows_elevator(aligned) and shows_elevator(wider))
            self.assertLess(route.rear_pair(narrower)[1],route.rear_pair(reported_stop)[1])
            self.assertLess(route.rear_pair(aligned)[1],route.rear_pair(wider)[1])
            self.assertIsNone(route.rear_pair(single_front))
            approach_views=[start_chat,distant,first_walk,narrower,reported_stop,rear,aligned,wider,clipped,single_front,
                            before_call,centered_foot]
            # At this pose the raised lift housing and the front leg under
            # ELEVATOR are identifiable before either side panel comes into view.
            self.assertTrue(route.under_lift(near))
            self.assertIsNone(route.call_prompt(near))
            views=approach_views+[near,
                   frame("lowered-side.jpg"),frame("personnel-lift-console.jpg"),
                   frame("upper-oblique.jpg"),frame("room.jpg"),room_step,
                   frame("room-inside.jpg")]
            actions=["F12","aim","W","W","W","aim","W","W","W","W","aim","W","F",
                     "aim","select UP","aim","W","W"]
            index=0
            wheel_notches=[]
            approach_holds=[]
            delayed_rear_reads=0
            rect=(0,116,3840,2044)
            stream=Mock()
            stream.ref.used=0
            stream.report="offline replay"
            first_read = True
            def read(cancel):
                nonlocal first_read,delayed_rear_reads
                if first_read:
                    first_read = False
                    raise app.Halt("No fresh, visually consistent game frame. Startup mismatch")
                stream.ref.used+=1
                if delayed_rear_reads:
                    delayed_rear_reads-=1
                    return time.monotonic(),aligned,rect
                return time.monotonic(),views[index],rect
            stream.read.side_effect=read
            run=Mock(focus_timeout=30., route_name="board_ship")
            run.rect=None
            run.retired.value=0
            run.source.hwnd=1
            run.port.cancel.wait.side_effect=lambda _: time.sleep(.005) or False
            run.port.cancel.is_set.return_value=False
            run.directory=Path(stack.enter_context(TemporaryDirectory()))
            run.eligible.return_value=True
            run.port.check.side_effect=lambda: self.assertEqual(run.rect,rect)
            def advance(action,*args):
                nonlocal index,delayed_rear_reads
                if action=="wheel-up":
                    self.assertEqual(index,1)
                    wheel_notches.append(action)
                    return
                self.assertEqual(action,actions[index])
                if views[index] is before_call:
                    self.assertLess(args[1],0,"The front foot is to the left")
                if action=="W":
                    if index<len(approach_views):
                        approach_holds.append(run.port.walk_seconds)
                    if views[index] is aligned:
                        # Two fresh captures can still show the previous pose
                        # immediately after W. No extra key should be sent.
                        delayed_rear_reads=2
                    run.port.last_pulse=(round(run.port.walk_seconds*1000),True)
                index+=1
            run.port.pulse.side_effect=advance
            stack.enter_context(patch.object(app,"Capture",return_value=stream))
            stack.enter_context(patch.object(app,"dpi"))
            stack.enter_context(patch.object(app,"foreground",return_value=1))
            stack.enter_context(patch.object(app,"bounds",return_value=(rect,None)))
            stack.enter_context(patch.object(app,"down",return_value=False))
            stack.enter_context(patch.object(app,"client_rect",return_value=(0,0,3840,2160)))
            stack.enter_context(patch.object(route,"client_rect",return_value=(0,0,3840,2160)))
            stack.enter_context(patch.object(app,"pointer",return_value=(.504,.480)))
            # Physical F+click ordering has its own held-button replay test.
            stack.enter_context(patch("select_up.chord",side_effect=lambda *args:advance("select UP")))
            app.Run.execute(run)
            errors=[call.args for call in run.log.call_args_list if call.args[0]=="HALTED"]
            self.assertEqual(errors,[],str((index,[c.args for c in run.log.call_args_list[-8:]])))
            self.assertEqual(index,len(actions))
            self.assertEqual(len(wheel_notches),24)
            self.assertEqual(len(approach_holds),8)
            self.assertGreater(min(approach_holds[:6]),1,
                               "The named approach and all rear-gear views should use long holds")
            self.assertEqual(approach_holds[6:],[.90,.90],
                                 "Short steps start with the single front leg")
            self.assertIn("COMPLETE",[call.args[0] for call in run.log.call_args_list])
            run.finish.assert_called_once()
