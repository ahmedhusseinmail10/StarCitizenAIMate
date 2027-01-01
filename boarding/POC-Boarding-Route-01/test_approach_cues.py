import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

from PIL import Image, ImageChops

import approach_demo as app
import route
from boarding_marker import saved_name_box
from leg import collar_approach
from rear_legs import rear_pair


class ApproachCues(unittest.TestCase):
    def test_name_outside_ocr_strip_still_requires_a_distance(self):
        eyes = app.Eyes()
        self.addCleanup(eyes.reader.close)
        with Image.open(route.ROOT/"AIMate-boarding-rm7fju2m-range.png") as source:
            view = ImageChops.offset(source,round(.12*source.width),0)
        x, _, distance = app.MarkerReader().read(view,(.5,.5),eyes.reader)
        self.assertAlmostEqual(x,.739,places=3)
        self.assertEqual(distance,115.5)
        l,t,r,b = saved_name_box(view)
        masked = view.copy()
        masked.paste(0,(l-16,b,r+16,b+65))
        self.assertIsNone(app.MarkerReader().read(masked,(.5,.5),eyes.reader))
        # Two complete ship-name labels are ambiguous even if one has a range.
        view.paste(view.crop((l,t,r,b)),(l-650,t))
        self.assertIsNone(saved_name_box(view))

    def test_both_collars_can_guide_the_rear_approach_without_shoes(self):
        with Image.open(route.ROOT/"rear-gear-head-on.jpg") as source:
            frame=source.copy()
        w,h=frame.size
        for left,right in ((.26,.39),(.61,.74)):
            frame.paste(0,(int(w*left),int(h*.35),int(w*right),int(h*.52)))
        self.assertIsNone(rear_pair(frame))
        cue=collar_approach(frame)
        self.assertEqual(cue[0],"collars")
        self.assertAlmostEqual(cue[1],.5,delta=.025)
        frame.paste(0,(0,int(h*.28),w//2,int(h*.34)))
        self.assertIsNone(collar_approach(frame))

    def test_two_offset_hull_lights_corroborate_both_collars_at_reported_stop(self):
        with Image.open(route.ROOT/"rear-56m.jpg") as frame:
            cue=collar_approach(frame)
            self.assertIsNotNone(cue)
            self.assertAlmostEqual(cue[1],.54,delta=.012)
            # Either collar or either lamp going missing invalidates this cue.
            for x,y in ((.368,.329),(.648,.343),(.543,.382),(.597,.379)):
                with self.subTest(x=x):
                    hidden=frame.copy()
                    hidden.paste(0,(int((x-.029)*frame.width),int((y-.018)*frame.height),
                                    int((x+.029)*frame.width),int((y+.018)*frame.height)))
                    self.assertIsNone(collar_approach(hidden))

    def test_alternating_rear_cues_must_confirm_the_same_direction(self):
        with Image.open(route.ROOT/"rear-56m.jpg") as frame:
            pair=("rear-pair",.54,.325)
            offset=("collars",.63,.28)
            aligned=("collars",.539,.28)
            run=Mock()
            with patch.object(route,"live",return_value=(1,frame)), \
                 patch.object(route,"rear_gear",side_effect=[pair,offset,pair,aligned,None,None]), \
                 patch.object(route,"ready_to_call",return_value=True), \
                 patch.object(route,"refreshed",return_value=1), \
                 patch.object(route,"walk") as walk:
                route.approach_leg(run,None,None,56.4,None)
            walk.assert_called_once_with(run,1,2.4)
            run.port.pulse.assert_not_called()

    def test_rear_priority_centers_walks_then_tracks_front(self):
        with ExitStack() as stack:
            def frame(name):
                return stack.enter_context(Image.open(route.ROOT/name)).convert("RGB")
            def center(im):
                x, _ = rear_pair(im)
                return ImageChops.offset(im,round((.5-x)*im.width),0)
            far = frame("far-overlap-handoff.jpg")
            views = [far,center(far),center(frame("overlapping-far-halt.png")),
                     center(frame("fb0036fb-6827-49dd-9f52-cb7e379c92ea.png")),
                     frame("front-leg-restart.jpg"),frame("near.jpg")]
            # The far view already shows ELEVATOR. It must still steer between
            # the two rear feet while they are visible.
            self.assertIsNotNone(route.locate(far,route.references()))
            run=Mock()
            calls=[]
            def advance(action,*args):
                calls.append(action)
            run.port.pulse.side_effect=advance
            stack.enter_context(patch.object(route,"live",side_effect=lambda *args:(1,views[len(calls)])))
            stack.enter_context(patch.object(route,"refreshed",return_value=1))
            stack.enter_context(patch.object(route,"walk",side_effect=lambda *args:advance("W")))
            route.approach_leg(run,None,None,53.,None)
            self.assertEqual(calls,["aim","W","W","W","W"])
            self.assertEqual(sum(c.args[0]=="REAR LEGS" for c in run.log.call_args_list),4)
