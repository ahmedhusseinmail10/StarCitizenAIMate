import threading
import time
import unittest
from collections import deque
from contextlib import ExitStack
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PIL import Image, ImageChops
import approach_demo
import inputs
import route
from boarding_pace import (ApproachPace, gear_expansion, rear_gear, rear_hold,
                           settled_expansion, settled_progress, shows_elevator)
from leg import ROOT
from range_observation import maximum_range_change
from rear_legs import rear_pair


class BoardingPaceTests(unittest.TestCase):
    def test_front_hold_continues_past_distant_label_and_releases_on_fresh_call_cue(self):
        # Two distinct crops arrive after W starts. Rear-gear and distant
        # marker decisions belong to earlier stages and must not shorten W.
        size=(64,48)
        ref=SimpleNamespace(used=0,lock=threading.Lock(),frames=deque(maxlen=2),rect=(0,0,*size))
        events=[]
        def publish(seq):
            with ref.lock:
                ref.frames.append((seq,time.monotonic(),Image.new("RGB",size,(seq,0,0)).tobytes()))
        def send(key,pressed):
            events.append((key,pressed))
            if pressed:publish(1)
        seen=[]
        def lift(view):
            seq=view.getpixel((0,0))[0]
            seen.append(seq)
            if seq==1:publish(2)
            return seq==2
        port=inputs.Port(lambda:True,send)
        port.walk_seconds=.90
        pace=ApproachPace()
        with patch.object(inputs,"down",side_effect=lambda k:k==87 and len(events)==1), \
             patch("boarding_pace.rear_gear",side_effect=AssertionError("rear stage")), \
             pace.watch(SimpleNamespace(port=port),SimpleNamespace(ref=ref),.90,front_lift=lift):
            port.pulse("W",time.monotonic())
        self.assertEqual(seen,[1,2])
        self.assertEqual(events,[("W",True),("W",False)])
        self.assertLess(port.last_pulse[0],850)
        self.assertIn("Lift call cue",pace.recheck)
        self.assertIsNone(port.walk_interrupt)

    def test_real_delayed_render_with_no_new_gear_fit_and_stationary_controls(self):
        with Image.open(ROOT/"rear-struts-before.jpg") as early, \
             Image.open(ROOT/"rear-struts-after.jpg") as late:
            start,settled=early.copy(),late.copy()
        pose=rear_gear(start)
        self.assertTrue(settled_progress(start,pose,settled,None))
        self.assertFalse(settled_progress(start,pose,start,None))
        self.assertFalse(settled_expansion(start,ImageChops.offset(start,57,-4),*pose[1:3]))
        w,h=start.size
        for image in (start,settled):
            image.paste(0,(w//2,0,w,h))
        self.assertFalse(settled_expansion(start,settled,*pose[1:3]))

    def test_switching_cues_compares_the_same_landmarks(self):
        start=Image.new("RGB",(80,48))
        shoes=("rear-pair",.52,.414)
        collars=("collars",.51,.326)
        with patch("boarding_pace.collar_approach",return_value=collars):
            self.assertTrue(settled_progress(start,shoes,start,("collars",.52,.375)))
            self.assertFalse(settled_progress(start,shoes,start,("collars",.52,.325)))
            self.assertFalse(settled_progress(start,shoes,start,("collars",.73,.401)))

    def test_physical_expansion_is_independent_of_collar_width(self):
        with Image.open(ROOT/"rear-56m.jpg") as source:
            start=source.resize((1280,681))
        w,h=start.size
        _,bearing,spacing=rear_gear(start)
        scale=1/1.06
        advancing=start.transform(start.size,Image.Transform.AFFINE,
                                  (scale,0,w*(1-scale)*.5,0,scale,h*(1-scale)*.48),
                                  Image.Resampling.BILINEAR)
        self.assertTrue(gear_expansion(start,advancing,bearing,spacing))
        self.assertFalse(gear_expansion(start,start,bearing,spacing))
        self.assertFalse(gear_expansion(start,ImageChops.offset(start,18,-3),bearing,spacing))
        one_sided=start.copy()
        one_sided.paste(0,(w//2,0,w,h))
        advancing.paste(0,(w//2,0,w,h))
        self.assertFalse(gear_expansion(one_sided,advancing,bearing,spacing))

    def test_late_motion_after_release_is_checked_without_another_press(self):
        size=(80,48)
        ref=SimpleNamespace(used=0,lock=threading.Lock(),frames=deque(maxlen=2),rect=(0,0,*size))
        events=[]
        def publish():
            seq=ref.frames[-1][0]+1 if ref.frames else 1
            ref.frames.append((seq,time.monotonic(),bytes(size[0]*size[1]*3)))
        def send(key,is_down):
            events.append((key,is_down))
            if is_down:publish()
        port=inputs.Port(lambda:True,send)
        port.walk_seconds=8
        stationary_frames=[]
        def fresh(_):
            self.assertEqual(events,[("W",True),("W",False)])
            stationary_frames.append(1)
            return time.monotonic(),Image.new("RGB",size,(len(stationary_frames),0,0)),ref.rect
        def gear(frame):
            value=frame.getpixel((0,0))[0]
            if value==0:publish()
            return "collars",.5,.281 if value<2 else .291
        with TemporaryDirectory() as directory:
            run=SimpleNamespace(port=port,directory=Path(directory))
            cadence=ApproachPace()
            with patch.object(inputs,"down",side_effect=lambda k:k==87 and len(events)==1), \
                 patch("boarding_pace.rear_gear",side_effect=gear):
                with cadence.watch(run,SimpleNamespace(ref=ref,read=fresh),8,following_rear=True):
                    port.pulse("W",time.monotonic())
            self.assertIn("confirmed after W release",cadence.recheck)
            self.assertEqual(len(stationary_frames),2)
            for phase in ("before","last","settled"):
                self.assertTrue((run.directory/f"rear-watch-{phase}.jpg").is_file())

    def test_named_approach_uses_measured_speed(self):
        cadence = ApproachPace()
        self.assertEqual(cadence.named_hold(140,None),4)
        self.assertEqual(cadence.named_hold(105,6.9),8)
        self.assertLess(cadence.named_hold(45,6.9),4)

    def test_range_envelope_uses_actual_hold_and_measured_speed(self):
        self.assertGreaterEqual(maximum_range_change(4000),4*7.5)
        self.assertLess(maximum_range_change(4000,4),4*7.5)
        self.assertLess(maximum_range_change(420,7.5),6)

    def test_foreground_route_stays_fast_through_marker_then_slows_at_front_leg(self):
        run=Mock()
        run.approach_pace=ApproachPace()
        holds=[]
        with ExitStack() as stack:
            views=[]
            for name in ("far-overlap-handoff.jpg","fb0036fb-6827-49dd-9f52-cb7e379c92ea.png"):
                im=stack.enter_context(Image.open(ROOT/name))
                x,_=rear_pair(im)
                im=ImageChops.offset(im,round((.5-x)*im.width),0)
                self.assertTrue(shows_elevator(im))
                views.append(im)
            views.extend(stack.enter_context(Image.open(ROOT/name)) for name in ("front-leg-restart.jpg","near.jpg"))
            missing=views[1].copy()
            width,height=missing.size
            missing.paste(0,(0,0,round(.31*width),height))
            missing.paste(0,(round(.70*width),0,width,height))
            self.assertIsNone(rear_gear(missing))
            self.assertTrue(shows_elevator(missing))
            missed_once=False
            def read(*_):
                nonlocal missed_once
                if len(holds)==1 and not missed_once:
                    missed_once=True
                    return 1,missing
                return 1,views[len(holds)]
            stack.enter_context(patch.object(route,"live",side_effect=read))
            stack.enter_context(patch.object(route,"refreshed",return_value=1))
            stack.enter_context(patch.object(route,"walk",side_effect=lambda run,stamp,hold:holds.append(hold)))
            route.approach_leg(run,None,None,None,None)
        self.assertEqual(holds,[2.4,2.4,.90])
        self.assertTrue(missed_once)

    def test_mid_hold_watcher_walks_past_visible_words_until_gear_disappears(self):
        scenes=[]
        size=(1920,1022)
        # Missing shoe detail can still leave two collars and both hull
        # lights visible. The in-motion observer should keep W held.
        with Image.open(ROOT/"rear-gear-head-on.jpg") as source:
            masked=source.copy()
        w,h=masked.size
        for left,right in ((.26,.39),(.61,.74)):
            masked.paste(0,(int(w*left),int(h*.35),int(w*right),int(h*.52)))
        scenes.append(masked.convert("RGB").resize(size).tobytes())
        for name in ("far-overlap-handoff.jpg","fb0036fb-6827-49dd-9f52-cb7e379c92ea.png","front-leg-restart.jpg"):
            with Image.open(ROOT/name) as view:
                pair=rear_pair(view)
                if pair:
                    view=ImageChops.offset(view,round((.5-pair[0])*view.width),0)
                if name=="fb0036fb-6827-49dd-9f52-cb7e379c92ea.png":
                    obscured=view.copy()
                    w,h=obscured.size
                    obscured.paste(0,(0,0,round(w*.35),h))
                    obscured.paste(0,(round(w*.65),0,w,h))
                    scenes.append(obscured.convert("RGB").resize(size).tobytes())
                scenes.append(view.convert("RGB").resize(size).tobytes())
        scenes.append(scenes[-1])
        ref = SimpleNamespace(used=1, lock=threading.Lock(), frames=deque(),rect=(0,0,*size))
        stream = SimpleNamespace(ref=ref)
        events=[]
        samples=[]
        def publish(index):
            with ref.lock:
                ref.frames.append((2+index,time.monotonic(),scenes[index]))
        def send(name, pressed):
            events.append((name,pressed))
            if pressed:publish(0)
        def inspect(view):
            result=rear_gear(view)
            samples.append(result[0] if result else None)
            if len(samples)<len(scenes):publish(len(samples))
            return result
        port=inputs.Port(lambda:True,send)
        port.walk_seconds=4
        cadence=ApproachPace()
        with patch.object(inputs,"down",side_effect=lambda k:k==87 and events==[("W",True)]), \
             patch("boarding_pace.rear_gear",side_effect=inspect):
            with cadence.watch(SimpleNamespace(port=port),stream,4,following_rear=True):
                port.pulse("W",time.monotonic())
        self.assertEqual(samples,["collars","rear-pair",None,"rear-pair",None,None])
        self.assertEqual(events,[("W",True),("W",False)])
        self.assertIn("Rear gear left view",cadence.recheck)
        self.assertTrue(port.last_pulse[1])
        self.assertLess(port.last_pulse[0],3000)
        self.assertIsNone(port.walk_interrupt)

    def test_detector_exception_ends_hold_and_reports_observation_failure(self):
        import cv2
        from policy import Halt
        ref=SimpleNamespace(used=0,lock=threading.Lock(),frames=deque(),rect=(0,0,8,6))
        events=[]
        def send(name, pressed):
            events.append((name,pressed))
            if pressed:
                ref.frames.append((1,time.monotonic(),bytes(8*6*3)))
        port=inputs.Port(lambda:True,send)
        port.walk_seconds=4
        cadence=ApproachPace()
        with patch.object(inputs,"down",side_effect=lambda k:k==87 and len(events)==1):
            with patch("boarding_pace.rear_gear",side_effect=cv2.error("Invalid pixels")):
                with self.assertRaisesRegex(Halt,"Could not check landing gear"):
                    with cadence.watch(SimpleNamespace(port=port),SimpleNamespace(ref=ref),4):
                        port.pulse("W",time.monotonic())
        self.assertEqual(events,[("W",True),("W",False)])
        self.assertLess(port.last_pulse[0],1500)

    def test_stale_frame_after_a_miss_and_new_off_center_fix_release_w(self):
        for reappear in (False,True):
            with self.subTest(reappear=reappear):
                ref=SimpleNamespace(used=0,lock=threading.Lock(),frames=deque(maxlen=2),
                                    rect=(0,0,8,6))
                events=[]
                observations=[]
                def publish(seq,stamp):
                    with ref.lock:
                        ref.frames.append((seq,stamp,bytes(8*6*3)))
                def send(name,pressed):
                    events.append((name,pressed))
                    if pressed:publish(1,time.monotonic())
                def observe(view):
                    observations.append(time.monotonic())
                    if len(observations)==1:
                        publish(2,time.monotonic()-(0 if reappear else 2))
                        return None
                    return ("rear-pair",.61,.38)
                port=inputs.Port(lambda:True,send)
                port.walk_seconds=8
                cadence=ApproachPace()
                with patch.object(inputs,"down",side_effect=lambda k:k==87 and len(events)==1), \
                     patch("boarding_pace.rear_gear",side_effect=observe):
                    with cadence.watch(SimpleNamespace(port=port),SimpleNamespace(ref=ref),8,following_rear=True):
                        port.pulse("W",time.monotonic())
                self.assertEqual(events,[("W",True),("W",False)])
                self.assertLess(port.last_pulse[0],800)
                self.assertEqual(len(observations),2 if reappear else 1)
                self.assertIn("off center" if reappear else "fresh frame",cadence.recheck)

    def test_monitored_walk_continues_past_unmonitored_cap_and_stops_on_stagnation(self):
        from policy import Halt
        self.assertEqual(rear_hold(None),2.4)
        for progressing in (True,False):
            with self.subTest(progressing=progressing):
                ref=SimpleNamespace(used=0,lock=threading.Lock(),frames=deque(maxlen=2),rect=(0,0,8,6))
                stream=SimpleNamespace(ref=ref)
                events=[]
                seq=0
                started=None
                def publish():
                    nonlocal seq
                    seq+=1
                    with ref.lock:
                        ref.frames.append((seq,time.monotonic(),bytes(8*6*3)))
                def send(name,pressed):
                    nonlocal started
                    events.append((name,pressed))
                    if pressed:
                        started=time.monotonic()
                        publish()
                def detect(_):
                    elapsed=time.monotonic()-started
                    publish()
                    if progressing and elapsed>=2.65:return None
                    return ("rear-pair",.5,.34+(.025*elapsed if progressing else 0))
                cadence=ApproachPace()
                port=inputs.Port(lambda:True,send)
                port.walk_seconds=rear_hold(stream)
                self.assertEqual(port.walk_seconds,8)
                with ExitStack() as stack:
                    stack.enter_context(patch.object(inputs,"down",side_effect=lambda k:k==87 and len(events)==1))
                    stack.enter_context(patch("boarding_pace.rear_gear",side_effect=detect))
                    if not progressing:
                        stack.enter_context(self.assertRaisesRegex(Halt,"did not spread"))
                    with cadence.watch(SimpleNamespace(port=port),stream,port.walk_seconds,following_rear=True):
                        port.pulse("W",time.monotonic())
                self.assertEqual(events,[("W",True),("W",False)])
                if progressing:
                    self.assertGreater(port.last_pulse[0],2400)
                    self.assertIn("left view",cadence.recheck)
                self.assertLess(port.last_pulse[0],4500)

    def test_focus_loss_still_releases_a_long_hold(self):
        events=[]
        port=inputs.Port(lambda: not events,lambda *args:events.append(args))
        port.walk_seconds=8
        with patch.object(inputs,"down",return_value=False), self.assertRaises(RuntimeError):
            port.pulse("W",time.monotonic())
        self.assertEqual(events,[("W",True),("W",False)])


if __name__=="__main__":
    unittest.main()
