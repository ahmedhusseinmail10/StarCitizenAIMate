"""Headless route regressions. Uses retained game views and synthetic dispatch only."""
import unittest
from unittest.mock import Mock,patch
from pathlib import Path
from PIL import Image
import approach_demo
import route

class VisualTests(unittest.TestCase):
    def test_lowered_rails_and_frontal_lift_states(self):
        with Image.open(route.ROOT/"lowered-rails.jpg") as rails:
            self.assertTrue(route.lowered_side(rails))
        with Image.open(route.ROOT/"lower-console-front.jpg") as lower:
            self.assertTrue(route.at_personnel_console(lower))
            self.assertFalse(route.upper_arrival(lower))
            original = route.panel(lower)
        with Image.open(route.ROOT/"upper-front.jpg") as upper:
            self.assertTrue(route.upper_arrival(upper))
            self.assertTrue(route.open_at_button(upper,original))
            self.assertFalse(route.at_personnel_console(upper))

    def test_minimap_faces_interior_after_turn(self):
        for name, expected in (("room.jpg",True),("room-step.jpg",True),
                               ("upper-front.jpg",False),("upper-turn-wall.jpg",False),
                               ("lower-console-front.jpg",False)):
            with self.subTest(name=name), Image.open(route.ROOT/name) as im:
                self.assertEqual(route.map_faces_interior(im),expected)

    def test_restart_at_reported_position(self):
        self.assertTrue(approach_demo.close_stage(11.5, []))
        self.assertFalse(approach_demo.close_stage(60, []))
        with Image.open(route.ROOT/"approach-11m.png") as im:
            self.assertEqual(route.locate(im,route.references())[0],"middle")
            self.assertFalse(route.agrees(im,"near.jpg"))

    def test_dispatch_refresh(self):
        with Image.open(route.ROOT/"approach-11m.png") as im:
            with patch.object(route,"live",return_value=(123,im.copy())):
                self.assertEqual(route.refreshed(Mock(),Mock(),im),123)
            with patch.object(route,"live",return_value=(124,Image.new("RGB",im.size))):
                with self.assertRaises(route.Halt):route.refreshed(Mock(),Mock(),im)

    def test_leg_rechecks_changed_view_before_walk(self):
        with Image.open(route.ROOT/"front-leg-restart.jpg") as im:
            run=Mock()
            with patch.object(route,"live",return_value=(1,im)), patch.object(route,"ready_to_call",side_effect=[False,False,True]), patch.object(route,"refreshed",side_effect=[route.SceneChanged(im),3]), patch.object(route,"walk") as walk:
                route.approach_leg(run,None,None,None,None)
            walk.assert_called_once_with(run,3,.90)
            run.port.pulse.assert_not_called()
            with patch.object(route,"live",return_value=(1,im)), patch.object(route,"agrees",return_value=False), patch.object(route,"refreshed",side_effect=route.Halt("Game focus lost")), patch.object(route,"walk") as walk:
                with self.assertRaisesRegex(route.Halt,"focus lost"):
                    route.approach_leg(run,None,None,None,None)
            walk.assert_not_called()

    def test_high_marker_and_tracking_without_word(self):
        with Image.open(route.ROOT/"high-marker.png") as im:
            refs=route.references()
            first=route.locate(im,refs)
            self.assertEqual(first[0],"middle")
            hidden=im.copy()
            hidden.paste(0,(0,0,im.width,90))
            self.assertIsNone(route.locate(hidden,refs))
            run=Mock()
            with patch.object(route,"live",side_effect=[(1,im),(2,hidden),(3,im)]), \
                 patch.object(route,"ready_to_call",side_effect=[False,False,True]), \
                 patch.object(route,"walk") as walk, \
                 patch.object(route,"refreshed",return_value=2):
                route.approach_leg(run,Mock(),Mock(),None,None)
            run.port.pulse.assert_called_once_with("aim",2,0,-125)
            walk.assert_called_once_with(run,2,.90)
            marker_only=im.copy()
            marker_only.paste(0,(0,90,im.width,im.height))
            self.assertIsNone(route.locate(marker_only,refs))
            with patch.object(route,"live",return_value=(1,marker_only)), \
                 patch.object(route,"agrees",return_value=False):
                with self.assertRaisesRegex(route.Halt,"bearing lost"):
                    route.approach_leg(run,Mock(),Mock(),None,None)
            self.assertEqual(run.port.pulse.call_count,1)

    def test_wordless_leg_after_step_and_partial_negatives(self):
        with Image.open(route.ROOT/"high-marker.png") as im:
            im=im.copy()
        im.paste(0,(0,0,im.width,90))
        enlarged=im.crop((210,118,3570,1902)).resize(im.size)
        fit=route.structure(enlarged)
        self.assertEqual(fit[0],"middle")
        self.assertGreater(fit[2],route.structure(im)[2])
        for bounds in [(0,0,im.width,600),(0,600,im.width,im.height)]:
            partial=im.copy()
            partial.paste(0,bounds)
            self.assertIsNone(route.structure(partial))
        with Image.open(route.ROOT/"room.jpg") as wrong:
            self.assertIsNone(route.structure(wrong))

    def test_close_start_requires_second_geometry_fit(self):
        with Image.open(route.ROOT/"high-marker.png") as im:
            run=Mock()
            with patch.object(route,"agrees",return_value=False), \
                 patch.object(route,"locate",return_value=None), \
                 patch.object(route,"live",return_value=(1,im)), \
                 patch.object(route,"reacquire",side_effect=[("middle",.49,1.1),None]*5):
                with self.assertRaisesRegex(route.Halt,"bearing lost"):
                    route.approach_leg(run,Mock(),Mock(),None,None)
            run.port.pulse.assert_not_called()

    def test_two_actual_halts_can_resume(self):
        frames=[Image.open(route.ROOT/name) for name in ("halt-szs.png","halt-yb3.png")]
        try:
            run=Mock()
            with patch.object(route,"live",side_effect=[(1,frames[0]),(2,frames[1]),(3,frames[1])]), \
                 patch.object(route,"ready_to_call",side_effect=[False,True]), \
                 patch.object(route,"refreshed",return_value=2):
                route.approach_leg(run,Mock(),Mock(),None,None)
            run.port.pulse.assert_called_once_with("aim",2,0,-68)
        finally:
            for frame in frames:frame.close()

    def test_high_marker_and_confirmed_leg_take_one_step_then_wait_for_progress(self):
        with Image.open(route.ROOT/"high-marker.png") as im:
            run=Mock()
            run.port.cancel.wait.return_value=False
            with patch.object(route,"live",return_value=(1,im)), \
                 patch.object(route,"walk") as walk, \
                 patch.object(route,"refreshed",return_value=2):
                with self.assertRaisesRegex(route.Halt,"No apparent progress"):
                    route.approach_leg(run,Mock(),Mock(),None,None)
            self.assertEqual(run.port.pulse.call_args_list[0].args,("aim",2,0,-125))
            self.assertEqual(run.port.pulse.call_count,6)
            self.assertEqual([call.args[2] for call in walk.call_args_list],[.90,.18])

    def test_overlapping_labels_match_leg_in_both_real_views(self):
        from leg import locate_leg
        for name in ("overlapping-far.png","overlapping-far-halt.png"):
            with self.subTest(name=name), Image.open(route.ROOT/name) as im:
                fit=route.locate(im,route.references())
                self.assertEqual(fit[0],"far-leg")
                self.assertTrue(.54<fit[1]<.57)
                for box in ((.52,.504,.57,.56),(.57,.32,.68,.48)):
                    covered=im.copy()
                    covered.paste(0,tuple(int(v*n) for v,n in zip(box,im.size*2)))
                    self.assertIsNone(locate_leg(covered,route.references()))
                    other_cue=route.locate(covered,route.references())
                    if other_cue:
                        self.assertEqual(other_cue[0],"collars")

    def test_rear_legs_walk_and_handoff(self):
        from contextlib import ExitStack
        from PIL import ImageChops
        names=("far-overlap-handoff.jpg","overlapping-far-halt.png",
               "fb0036fb-6827-49dd-9f52-cb7e379c92ea.png")
        views=[]
        gaps=[]
        for name in names:
            with Image.open(route.ROOT/name) as source:
                frame=source.convert("RGB")
            bearing,_=route.rear_pair(frame)
            frame=ImageChops.offset(frame,round((.5-bearing)*frame.width),0)
            gaps.append(route.rear_pair(frame)[1])
            views.extend([frame,frame])
        self.assertTrue(gaps[0]<gaps[1]<gaps[2])
        covered=frame.copy()
        covered.paste(0,(0,0,int(.4*frame.width),frame.height))
        self.assertIsNone(route.rear_pair(covered))
        run=Mock()
        with ExitStack() as stack:
            close=stack.enter_context(Image.open(route.ROOT/"near.jpg"))
            views.extend([covered,covered,close,close])
            for name in ("locate","reacquire","prompt"):
                stack.enter_context(patch.object(route,name,return_value=None))
            stack.enter_context(patch("leg_track.LegTrack.observe",return_value=None))
            stack.enter_context(patch.object(route,"live",side_effect=enumerate(views)))
            stack.enter_context(patch.object(route,"ready_to_call",side_effect=lambda image:image is close))
            stack.enter_context(patch.object(route,"refreshed",return_value=1))
            walk=stack.enter_context(patch.object(route,"walk"))
            route.approach_leg(run,None,None,None,None)
        self.assertEqual(walk.call_count,3)
        run.port.pulse.assert_called_once_with("aim",1,0,-34)

    def test_close_leg_handoff_on_run_started_at_range(self):
        from contextlib import ExitStack
        with Image.open(route.ROOT/"high-marker.png") as source:
            frame=source.copy()
        frame.paste(0,(0,0,frame.width,90))
        run=Mock()
        with ExitStack() as stack:
            first=("mid-leg",.5,1,.9,.9,.9)
            stack.enter_context(patch.object(route,"live",return_value=(1,frame)))
            stack.enter_context(patch.object(route,"locate",side_effect=[first,None]))
            stack.enter_context(patch.object(route,"agrees",return_value=False))
            stack.enter_context(patch.object(route,"prompt",return_value=None))
            stack.enter_context(patch("leg_track.LegTrack.observe",return_value=None))
            near=("near",.5,1.7,28,30,.62)
            confirm=stack.enter_context(patch.object(route,"reacquire",side_effect=[near,near]))
            rear=stack.enter_context(patch.object(route,"rear_gear",return_value=None))
            stack.enter_context(patch.object(route,"refreshed",return_value=1))
            walk=stack.enter_context(patch.object(route,"walk"))
            route.approach_leg(run,None,None,53.1,None)
        self.assertEqual(confirm.call_count,2)
        rear.assert_called_once_with(frame)
        walk.assert_called_once()
        run.port.pulse.assert_not_called()

    def test_stationary_restart_walks_toward_oblique_front_leg(self):
        from leg_track import LegTrack
        with Image.open(route.ROOT/"front-leg-restart.jpg") as im:
            fit=LegTrack().observe(im)
            self.assertAlmostEqual(fit[1],.536,delta=.01)
            run=Mock()
            with patch.object(route,"live",return_value=(1,im)), patch.object(route,"ready_to_call",side_effect=[False,True]), patch.object(route,"refreshed",return_value=2), patch.object(route,"walk") as walk:
                route.approach_leg(run,None,None,None,None)
            walk.assert_called_once_with(run,2,.90)
            for bounds in ((.47,.49,.58,.63),(.44,.63,.64,.71)):
                covered=im.copy()
                covered.paste(0,tuple(int(v*n) for v,n in zip(bounds,im.size*2)))
                self.assertIsNone(LegTrack().observe(covered))

    def test_restart_at_lowered_personnel_console(self):
        with Image.open(route.ROOT/"personnel-lift-console.jpg") as im:
            run=Mock()
            blank=Image.new("RGB",im.size)
            panel_only=blank.copy()
            bounds=tuple(int(v*n) for v,n in zip((.45,.34,.56,.62),im.size*2))
            panel_only.paste(im.crop(bounds),bounds)
            self.assertFalse(route.at_personnel_console(panel_only))
            covered=im.copy()
            covered.paste(0,bounds)
            self.assertFalse(route.at_personnel_console(covered))
            with patch.object(route,"live",side_effect=[(1,blank),(2,im)]), patch.object(route,"enter_lowered") as lift, patch.object(route,"interior") as finish:
                self.assertFalse(route.resume_at_console(run,None,None,im))
                lift.assert_not_called()
                self.assertTrue(route.resume_at_console(run,None,None,im))
                lift.assert_called_once_with(run,None,None)
                finish.assert_called_once_with(run,None,None)

    def test_hovered_up_clicks_once_with_f_held(self):
        import ctypes
        import threading
        import time
        import tempfile
        from select_up import chord
        from contextlib import ExitStack
        rect=(0,116,3840,2044)
        cursor=[]
        events=[]
        states=set()
        def send(key,pressed):
            events.append((key,pressed))
            if pressed:states.add(key)
            else:states.discard(key)
        def set_pointer(x,y):
            cursor[:]=[x,y]
            return True
        def get_pointer(p):
            p._obj.x,p._obj.y=cursor
            return True
        with Image.open(route.ROOT/"hover-console.jpg") as held, tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            run=Mock()
            run.port.lock=threading.RLock()
            run.port.owned=set()
            run.port.cancel.wait.return_value=False
            run.port.send_event.side_effect=send
            run.directory=Path(directory)
            stack.enter_context(patch("vision.screen_pixels",return_value=held))
            stack.enter_context(patch("vision.dpi"))
            stack.enter_context(patch("inputs.down",side_effect=lambda vk: ("F" if vk==70 else "click") in states))
            stack.enter_context(patch.object(ctypes.windll.user32,"SetCursorPos",side_effect=set_pointer))
            stack.enter_context(patch.object(ctypes.windll.user32,"GetCursorPos",side_effect=get_pointer))
            chord(run,None,rect,time.monotonic(),(.5,.5))
            self.assertEqual(events,[("F",True),("click",True),("click",False),("F",False)])
            self.assertFalse(run.port.owned)
            left=(rect[2]-held.width)//2
            top=rect[1]+(rect[3]-held.height)//2
            self.assertLess(abs(cursor[0]-left-362),4)
            self.assertLess(abs(cursor[1]-top-315),4)

    def test_far_handoff_after_range_disappears(self):
        with Image.open(route.ROOT/"far-overlap-handoff.jpg") as im:
            for dx,dy in ((0,0),(-145,36),(110,-88)):
                moved=Image.new("RGB",im.size)
                moved.paste(im,(dx,dy))
                fit=route.locate(moved,route.references())
                self.assertEqual(fit[0],"far-leg")
                self.assertAlmostEqual(fit[1],(2138+dx)/3840,delta=.01)
            for box in ((2048,1100,2230,1142),(2010,1142,2155,1235),(2140,980,2270,1098)):
                hidden=im.copy()
                hidden.paste(0,box)
                self.assertIsNone(route.locate(hidden,route.references()))

    def test_intermediate_leg_on_actual_halt(self):
        with Image.open(route.ROOT/"AIMate-boarding-i2bx_a6r.png") as im:
            refs=route.references()
            fit=route.locate(im,refs)
            self.assertEqual(fit[0],"mid-leg")
            self.assertTrue(.51<fit[1]<.54)
            for box in ((.48,.462,.56,.54),(.45,.542,.60,.61)):
                covered=im.copy()
                covered.paste(0,tuple(int(v*n) for v,n in zip(box,im.size*2)))
                self.assertIsNone(route.locate(covered,refs))

    def test_changed_perspective_requires_ship_and_leg(self):
        with Image.open(route.ROOT/"AIMate-boarding-hidtl_zk.png") as im:
            refs=route.references()
            self.assertEqual(route.locate(im,refs)[0],"mid-leg")
            for box in ((.48,.45,.58,.55),(.43,.55,.64,.65),(.58,.32,.75,.46)):
                covered=im.copy()
                covered.paste(0,tuple(int(v*n) for v,n in zip(box,im.size*2)))
                self.assertIsNone(route.locate(covered,refs))

    def test_rolling_steps(self):
        from leg_track import LegTrack
        tracker=LegTrack()
        with Image.open(route.ROOT/"AIMate-boarding-hidtl_zk.png") as start:
            self.assertIsNotNone(tracker.observe(start))
        with Image.open(route.ROOT/"AIMate-boarding-mjpful4b.png") as after:
            last=tracker.observe(after)[2]
            for k in range(1,5):
                # Authored successive enlargements and lateral shifts of the real post-step view.
                frame=after.crop((100*k,45*k,after.width-70*k,after.height-45*k)).resize(after.size)
                fit=tracker.observe(frame)
                self.assertGreater(fit[2],last*1.015)
                last=fit[2]
            steady=tracker.observe(frame)
            self.assertAlmostEqual(steady[2],last,delta=.005)
            self.assertIsNone(tracker.observe(Image.new("RGB",frame.size)))

    def test_settling_replaces_moving_pair(self):
        run=Mock();run.port.cancel.wait.return_value=False
        frames=[Image.new("RGB",(100,100),c) for c in ("red","blue","blue")]
        with patch.object(route,"live",side_effect=list(enumerate(frames))):
            self.assertEqual(route.settled_side(run,None)[0],2)
        run.port.pulse.assert_not_called()

    def test_call_once_and_verify(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            run=Mock();run.directory=Path(d);run.rect=(0,0,100,100)
            run.port.cancel.wait.return_value=False
            im=Image.new("RGB",(100,100))
            with patch.object(route,"settled_side",return_value=(1,im)), \
                 patch.object(route,"call_face",return_value=(50,50)), \
                 patch.object(route,"client_rect",return_value=run.rect), \
                 patch.object(route,"panel",side_effect=[None,(1,1,1,1),(1,1,1,1)]), \
                 patch.object(route,"glyph",return_value=.9), \
                 patch.object(route,"refreshed",return_value=2), \
                 patch.object(route,"live",return_value=(3,im)):
                route.call_lift(run,None,None)
            run.port.pulse.assert_called_once_with("F",2)

    def test_left_context_prompt(self):
        from left_prompt import prompt
        with Image.open(route.ROOT/"left-down-f.png") as ref:
            frame=Image.new("RGB",(3840,2044))
            frame.paste(ref,(1400,170))
            self.assertIsNotNone(prompt(frame))
            frame.paste(0,(1400,170,1458,308))
            self.assertIsNone(prompt(frame))
        with Image.open(route.ROOT/"call-side.jpg") as side:
            self.assertIsNone(prompt(side))

    def test_prompt_handoff_on_either_side(self):
        from tempfile import TemporaryDirectory
        with Image.open(route.ROOT/"left-down-f.png") as ref, TemporaryDirectory() as d:
            for x in (360,3270):
                with self.subTest(x=x):
                    frame=Image.new("RGB",(3840,2044))
                    frame.paste(ref,(x,900))
                    run=Mock();run.directory=Path(d);run.rect=(0,0,*frame.size)
                    run.port.cancel.wait.return_value=False
                    with patch.object(route,"live",return_value=(1,frame)), patch.object(route,"agrees",return_value=False), patch.object(route,"settled_side",return_value=(2,frame)), patch.object(route,"client_rect",return_value=run.rect), patch.object(route,"refreshed",return_value=3), patch.object(route,"panel",side_effect=[None,(1,1,1,1),(1,1,1,1)]), patch.object(route,"glyph",return_value=.9):
                        route.approach_leg(run,None,None,None,None)
                        route.call_lift(run,None,None)
                    run.port.pulse.assert_called_once_with("F",3)
            legend=Image.new("RGB",(3840,2044))
            legend.paste(ref,(3450,1800))
            self.assertIsNone(route.prompt(legend))

    def test_upper_oblique_requires_interior_and_open(self):
        with Image.open(route.ROOT/"upper-oblique.jpg") as im:
            self.assertTrue(route.upper_arrival(im))
            for box in ((.73,.10,.98,.92),(.46,.34,.55,.60)):
                hidden=im.copy()
                hidden.paste(0,tuple(int(v*n) for v,n in zip(box,im.size*2)))
                self.assertFalse(route.upper_arrival(hidden))
        with Image.open(route.ROOT/"lowered-side.jpg") as im:
            self.assertFalse(route.upper_arrival(im))

    def test_ascent_capture_mismatch_then_visual_turn_and_walk(self):
        import tempfile,time,threading
        with Image.open(route.ROOT/"upper-oblique.jpg") as upper, Image.open(route.ROOT/"room.jpg") as room, tempfile.TemporaryDirectory() as folder:
            run=Mock()
            run.directory=Path(folder)
            run.rect=(0,116,*upper.size)
            run.port.cancel.wait.return_value=False
            box=route.panel(upper)
            stream=Mock()
            stream.ref.rect=run.rect
            stream.ref.error=None
            stream.ref.used=0
            stream.ref.lock=threading.Lock()
            data=upper.convert("RGB").tobytes()
            def mismatch(cancel):
                stream.ref.frames=[(stream.ref.used+1,time.monotonic(),data)]
                raise route.Halt("No fresh, visually consistent game frame. mismatch")
            stream.read.side_effect=mismatch
            with patch.object(route,"screen_pixels",return_value=upper):
                route.verify_upper(run,stream,box)
            self.assertEqual(stream.read.call_count,2)
            run.port.pulse.assert_not_called()
            with patch.object(route,"settled_side",side_effect=[(1,upper),(2,room)]), patch.object(route,"refreshed",return_value=1), patch.object(route,"finish_walk") as walk:
                route.interior(run,stream,None)
            run.port.pulse.assert_called_once_with("aim",1,400,0)
            walk.assert_called_once_with(run,stream)
            with Image.open(route.ROOT/"personnel-lift-console.jpg") as lower:
                self.assertFalse(route.open_at_button(lower,route.panel(lower)))
                mismatch_frame=(stream.ref.used+1,time.monotonic(),data)
                stream.ref.frames=[mismatch_frame]
                with patch.object(route,"screen_pixels",return_value=lower):
                    self.assertFalse(route.paired_open(run,stream,box))

    def test_logged_range_after_third_hold(self):
        from range_observation import StepRangeOCR
        from marker20 import meters
        reader=Mock()
        adapter=StepRangeOCR(reader,127.4,3000)
        for token,expected in [("5.5m",None),("\u2014-115.5m",115.5),
                               ("*115.5m",115.5),("115.5m",115.5),
                               ("*-115.5m",115.5),(".5m",None),
                               ("*11535m",None),("\u2014-a15.Srn",None),("-115.5m",None)]:
            reader.words.return_value=[dict(word=token,box=(70,10,130,40))]
            self.assertEqual(meters(adapter.words(None),200,80),expected)
        reader.words.return_value=[dict(word="*115.5m",box=(0,10,130,40))]
        self.assertIsNone(meters(adapter.words(None),200,80))

    def test_start_from_saved_115m_halt(self):
        from boarding_marker import BoardingMarkerReader
        eyes=approach_demo.Eyes()
        try:
            reader=BoardingMarkerReader()
            with Image.open(route.ROOT/"AIMate-boarding-rm7fju2m-range.png") as image:
                for _ in range(2):
                    self.assertEqual(reader.read(image,(.5,.5),eyes.reader)[2],115.5)
                    self.assertIn("two colour reads",reader.reason)
                blank=Image.new("RGB",image.size)
                self.assertIsNone(reader.read(blank,(.5,.5),eyes.reader))
        finally:
            eyes.reader.close()

    def test_disagreeing_colour_reads_do_not_confirm(self):
        from boarding_marker import color_distance
        reader=Mock()
        reader.words.side_effect=[[{"word":v,"box":(230,15,315,75)}] for v in ("5.5m","115.5m")]
        self.assertIsNone(color_distance(Image.new("RGB",(600,300)),(100,50,250,78),reader))

    def test_lowered_panel_and_no_panel(self):
        root=Path(__file__).resolve().parent.parent/"POC-Boarding-Player-Call-20261231"
        with Image.open(root/"before.jpg") as im:self.assertIsNone(route.panel(im))
        with Image.open(root/"after-4.jpg") as im:
            self.assertGreater(route.glyph(im,route.panel(im)),.70)

    def test_open_distinct_from_up(self):
        root=Path(__file__).resolve().parent
        with Image.open(root/"open-ref.jpg") as im:
            self.assertGreater(route.glyph_match(im,route.panel(im)),.76)
        with Image.open(root.parent/"POC-Boarding-Enter-Platform-20261231"/"step-6.jpg") as im:
            self.assertLess(route.glyph_match(im,route.panel(im)),.76)

    def test_geometry_gates(self):
        for name in route.REGIONS:
            with self.subTest(name=name),Image.open(route.ROOT/name) as im:
                self.assertTrue(route.agrees(im,name))
                self.assertFalse(route.agrees(Image.new("RGB",im.size),name))
        with Image.open(route.ROOT/"call-side.jpg") as im:self.assertFalse(route.agrees(im,"room.jpg"))

    def test_leg_stages(self):
        refs=route.references()
        for name,stage in zip(("fb0036fb-6827-49dd-9f52-cb7e379c92ea","a1e8ff69-3a85-4ee4-96ed-3738a57bb080"),("approach","near")):
            with Image.open(route.ROOT/(name+".png")) as im:self.assertEqual(route.locate(im,refs)[0],stage)
        self.assertIsNone(route.locate(Image.new("RGB",(1920,1080)),refs))

    def test_order_and_stop_at_every_handoff(self):
        names=("approach_leg","call_lift","enter","ascent","interior")
        for fail in range(6):
            calls=[]
            def action(n):
                def go(*args):
                    calls.append(n)
                    if len(calls)==fail+1:raise route.Halt("uncertain")
                return go
            with patch.multiple(route,**{n:action(n) for n in names}):
                if fail<5:
                    with self.assertRaises(route.Halt):route.complete_route(Mock(),Mock(),Mock(),55,3.9)
                else:route.complete_route(Mock(),Mock(),Mock(),55,3.9)
            self.assertEqual(calls,list(names[:fail+1]))
if __name__=="__main__":unittest.main()
