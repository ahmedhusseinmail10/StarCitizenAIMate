"""Offline regression coverage for the elevator call and entry handoffs."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import approach_demo
import entry
import route
import select_up


class LiftHandoffTests(unittest.TestCase):
    def call_frame(self, name, left, size=(3840,2044)):
        frame = Image.new("RGB",(3840,2044))
        with Image.open(route.ROOT/name) as control:
            frame.paste(control,(left,800))
        return frame.resize(size)

    def test_side_survey_reacquires_both_panels_from_a_high_camera(self):
        # Last retained stopped view placed the pin 33% across and 60% down.
        # The previously successful call had it near the top, on either side.
        for temporarily_hidden in (False,True):
            with self.subTest(temporarily_hidden=temporarily_hidden):
                sweep=route.CallSurvey()
                x,y=.329,.603
                seen=[]
                for step in range(40):
                    visible=not temporarily_hidden or step%3==0
                    delta=sweep.next_move((x,y) if visible else None)
                    if delta is None:break
                    dx,dy=delta
                    self.assertLessEqual(abs(dx),320)
                    self.assertLessEqual(abs(dy),190)
                    if step==0:
                        self.assertLess(dx,0)
                        self.assertGreater(dy,0)
                    x-=dx/2000
                    y-=dy/960
                    sweep.moved(delta)
                    seen.append((x,y))
                self.assertTrue(any(x>.71 and y<.14 for x,y in seen))
                self.assertTrue(any(x<.29 and y<.14 for x,y in seen))
                self.assertEqual(sweep.index,len(sweep.goals))

    def test_elevator_word_localizes_camera_pitch_in_recorded_near_views(self):
        for name,x,y in (("approach-before-call.jpg",.457,.383),
                         ("near.jpg",.548,.058),("call-side.jpg",.443,.058)):
            with self.subTest(view=name),Image.open(route.ROOT/name) as ref:
                mx,my=route.side_marker(ref)
                self.assertAlmostEqual(mx,x,delta=.01)
                self.assertAlmostEqual(my,y,delta=.01)

    def test_close_leg_search_looks_up_then_checks_each_side_before_walking(self):
        at_leg=Image.new("RGB",(96,64))
        visible=at_leg.copy()
        run=Mock()
        run.port.cancel.wait.return_value=False
        cue=(74,16)
        with tempfile.TemporaryDirectory() as directory:
            run.directory=Path(directory)
            with patch("leg.close_panel_approach",return_value=.5), \
                 patch("leg.near_approach") as advance, \
                 patch.object(route,"attempt_position_calls",return_value=False) as try_position, \
                 patch.object(route,"live",return_value=(0,at_leg)), \
                 patch.object(route,"lift_is_down",return_value=False), \
                 patch.object(route,"under_lift",return_value=False), \
                 patch.object(route,"call_prompt",side_effect=lambda frame:cue if frame is visible else None), \
                 patch.object(route,"side_marker",return_value=None), \
                 patch.object(route,"clipped_call_edge",return_value=None), \
                 patch.object(route,"settled_side",side_effect=[(0,at_leg),(1,at_leg),(2,at_leg),(3,visible)]), \
                 patch.object(route,"refreshed",return_value=4), \
                 patch.object(route,"call_stamp",return_value=5), \
                 patch.object(route,"watch_call") as observe:
                route.call_lift(run,None,None,(at_leg,None))
            self.assertEqual(try_position.call_count,4)
            advance.assert_not_called()
            self.assertEqual([call.args for call in run.port.pulse.call_args_list],
                             [("aim",4,0,-64),("aim",4,-90,-32),("aim",4,180,0),("F",5)])
            observe.assert_called_once_with(run,None,visible,cue)

    def test_side_camera_settles_before_call_and_verifies_descent(self):
        with tempfile.TemporaryDirectory() as directory:
            run=Mock()
            run.directory=Path(directory)
            run.port.cancel.wait.return_value=False
            start=Image.new("RGB",(3840,2044))
            with Image.open(route.ROOT/"lowered-rails.jpg") as lower:
                call=self.call_frame("left-down-f.png",750)
                with patch.object(route,"live",side_effect=[(1,start),(2,start),
                                                            (4,call),(5,lower),(6,lower)]), \
                     patch.object(route,"settled_side",return_value=(3,call)) as settled:
                    route.call_lift(run,None,None)
                settled.assert_called_once_with(run,None)
                actions=[c.args[0] for c in run.port.pulse.call_args_list]
                self.assertEqual(actions,["aim","F"])
                self.assertEqual(run.port.pulse.call_args_list[-1].args,("F",4))

    def test_either_side_calls_without_centering_and_waits_for_lift(self):
        for name,left,size in (("left-down-f.png",400,(3840,2044)),
                               ("right-down-f.png",3030,(1920,1022)),
                               ("../POC008-Live-83/old-panel-full.png",380,(2560,1363))):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                run=Mock()
                run.directory=Path(directory)
                run.port.cancel.wait.return_value=False
                before=self.call_frame(name,left,size)
                with Image.open(route.ROOT/"lowered-rails.jpg") as image:
                    lowered=image.resize(size)
                # One unchanged observation after the call is normal while the
                # car starts moving. It must never cause a second press.
                with patch.object(route,"live",side_effect=[(1,before),(2,before),(3,before),
                                                            (4,lowered),(5,lowered)]):
                    route.call_lift(run,None,None)
                run.port.pulse.assert_called_once_with("F",2)

    def test_prompt_from_approach_calls_before_disk_write_or_lift_search(self):
        for name, left in (("left-down-f.png",420),("right-down-f.png",2970)):
            with self.subTest(side=name), tempfile.TemporaryDirectory() as directory:
                view = self.call_frame(name,left)
                hit = route.call_prompt(view)
                self.assertIsNotNone(hit)
                run = Mock()
                run.directory = Path(directory)
                run.port.cancel.wait.return_value = False
                def sent(key,stamp):
                    self.assertEqual((key,stamp),("F",2))
                    self.assertEqual(list(run.directory.iterdir()),[])
                run.port.pulse.side_effect = sent
                with Image.open(route.ROOT/"lowered-rails.jpg") as lowered, \
                     patch.object(route,"live",side_effect=[(2,view),(3,lowered),(4,lowered)]), \
                     patch.object(route,"approach_leg",return_value=(view,hit)), \
                     patch.object(route,"call_prompt",side_effect=AssertionError("Discarded approach sighting")), \
                     patch.object(route,"enter") as enter, patch.object(route,"ascent") as ascent, \
                     patch.object(route,"interior") as interior:
                    route.complete_route(run,None,None,50,4)
                run.port.pulse.assert_called_once()
                for stage in (enter,ascent,interior):
                    stage.assert_called_once()

    def test_sighting_relocated_on_fresh_frame_is_rechecked_before_call(self):
        with tempfile.TemporaryDirectory() as directory:
            before = self.call_frame("left-down-f.png",750)
            shifted = self.call_frame("left-down-f.png",820)
            run=Mock()
            run.directory=Path(directory)
            run.port.cancel.wait.return_value=False
            with Image.open(route.ROOT/"lowered-rails.jpg") as lowered, \
                 patch.object(route,"live",side_effect=[(2,shifted),(3,shifted),(4,lowered),(5,lowered)]):
                route.call_lift(run,None,None,(before,route.call_prompt(before)))
            run.port.pulse.assert_called_once_with("F",3)

    def test_retry_with_a_visible_call_panel_continues_past_the_lift(self):
        view = self.call_frame("right-down-f.png", 2750)
        with tempfile.TemporaryDirectory() as directory:
            run = Mock()
            run.directory = Path(directory)
            run.port.cancel.wait.return_value = False
            with Image.open(route.ROOT/"lowered-rails.jpg") as down, \
                 patch.object(route,"live",side_effect=[(11,view),(12,down),(13,down)]), \
                 patch.object(route,"approach_leg") as approach, \
                 patch.object(route,"enter") as enter, patch.object(route,"ascent") as ascent, \
                 patch.object(route,"interior") as interior:
                route.complete_route(run,None,None,None,None,(view,route.call_prompt(view)))
            approach.assert_not_called()
            run.port.pulse.assert_called_once_with("F",11)
            for stage in (enter,ascent,interior):
                stage.assert_called_once()

    def test_close_but_short_handoff_rechecks_foot_before_side_search(self):
        short=Image.new("RGB",(3840,2044))
        call=self.call_frame("left-down-f.png",820)
        run=Mock()
        run.port.cancel.wait.return_value=False
        with tempfile.TemporaryDirectory() as directory, Image.open(route.ROOT/"lowered-rails.jpg") as down:
            run.directory=Path(directory)
            hit=route.call_prompt(call)
            self.assertIsNotNone(hit)
            with patch.object(route,"live",side_effect=[(1,short),(2,call),(3,down),(4,down)]), \
                 patch("leg.near_approach",return_value=(.52,.78)) as measured, \
                 patch.object(route,"approach_leg",return_value=(call,hit)) as track, \
                 patch.object(route.CallSurvey,"next_move") as search:
                route.call_lift(run,None,None)
            measured.assert_called_once_with(short)
            track.assert_called_once_with(run,None,None,None,None)
            search.assert_not_called()
            run.port.pulse.assert_called_once_with("F",2)

    def test_single_backstep_at_clipped_leg_yields_to_an_emerging_call(self):
        close=Image.new("RGB",(96,64))
        visible=close.copy()
        hit=(70,15)
        for prompt_in_confirmation,expected in ((False,["S","F"]),(True,["F"])):
            with self.subTest(prompt_in_confirmation=prompt_in_confirmation), tempfile.TemporaryDirectory() as directory:
                run=Mock()
                run.port.supports_boarding_adjustments=True
                run.directory=Path(directory)
                run.port.cancel.wait.return_value=False
                # If S is sent, the leg is still oversized afterwards. A
                # second backward step must never be authorized by that pose.
                settled=[(1,visible)] if prompt_in_confirmation else [(1,close),(2,close),(3,visible)]
                with patch("leg.close_panel_approach",return_value=.5), \
                     patch("leg.overshot_panel_approach",return_value=.50), \
                     patch.object(route,"under_lift",return_value=False), \
                     patch.object(route,"lift_is_down",return_value=False), \
                     patch.object(route,"call_prompt",side_effect=lambda im:hit if im is visible else None), \
                     patch.object(route,"side_marker",return_value=None), \
                     patch.object(route,"stationary",return_value=True), \
                     patch.object(route,"settled_side",side_effect=settled), \
                     patch.object(route,"refreshed",return_value=3), \
                     patch.object(route,"call_stamp",return_value=4), \
                     patch.object(route,"attempt_position_calls",return_value=False), \
                     patch.object(route,"live",return_value=(4,visible)), \
                     patch.object(route,"watch_call"):
                    route.call_lift(run,None,None,(close,None))
                self.assertEqual([call.args[0] for call in run.port.pulse.call_args_list],expected)

    def test_call_revalidates_local_target_and_ignores_key_legend(self):
        im=self.call_frame("left-down-f.png",750)
        hit=route.prompt(im)
        hidden=im.copy()
        hidden.paste(0,(750,800,960,950))
        with patch.object(route,"live",return_value=(2,hidden)):
            with self.assertRaises(route.SceneChanged):
                route.refreshed(Mock(),None,im,call_target=hit)
        # The illuminated DOWN sign and bezel can remain while only F vanishes.
        hidden=im.copy()
        x,y=map(round,hit)
        hidden.paste((10,20,35),(x-8,y-8,x+9,y+9))
        with patch.object(route,"live",return_value=(2,hidden)):
            with self.assertRaises(route.SceneChanged):
                route.refreshed(Mock(),None,im,call_target=hit)
        hud=Image.new("RGB",(3840,2044))
        with Image.open(route.ROOT/"right-down-f.png") as ref:
            hud.paste(ref,(3400,1800))
        self.assertIsNone(route.prompt(hud))
        with Image.open(route.ROOT/"call-offset.jpg") as raised:
            self.assertFalse(route.lowered_side(raised))

    def test_entry_waits_for_view_to_change_after_one_step(self):
        run=Mock()
        run.port.cancel.wait.return_value=False
        run.port.last_pulse=(320,True)
        frame=Image.new("RGB",(960,512))
        far=(.5,.5,.022,.072)
        near=(.5,.5,.08,.22)
        def read(*_):
            return time.monotonic(),frame,(0,0,*frame.size)
        with tempfile.TemporaryDirectory() as directory:
            run.directory=Path(directory)
            with patch("compass_leg.paired",side_effect=read), \
                 patch.object(entry,"panel",side_effect=[far,far,far,near]), \
                 patch.object(entry,"glyph",return_value=.9):
                entry.survey(run,None,None)
            self.assertEqual([call.args[0] for call in run.port.pulse.call_args_list],["W"])

    def test_entry_from_recorded_off_axis_positions(self):
        # Initial panel boxes and approximate movement gains from two real runs.
        # Only the response to each requested input is simulated.
        for start,center_width in (((.611,.764,.0177),.0177),((.829,.631,.0219),.0146)):
            with self.subTest(start=start), tempfile.TemporaryDirectory() as directory:
                x,y,width=start
                run=Mock()
                run.directory=Path(directory)
                run.port.cancel.wait.return_value=False
                frame=Image.new("L",(64,48))
                walks=[]
                def pulse(action,stamp,dx=0,dy=0):
                    nonlocal x,y,width
                    if action=="aim":
                        x-=dx*.00055
                        y-=dy*.00103
                        if not walks:
                            width=center_width
                        return
                    self.assertEqual(action,"W")
                    self.assertLessEqual(abs(x-.5),.03)
                    hold=run.port.walk_seconds
                    old=width
                    width=1/(1/width-38*hold)
                    x=.5+(x-.5)*width/old
                    y+=6*max(0,width-max(.03,old))
                    walks.append(hold)
                    run.port.last_pulse=(round(hold*1000),True)
                run.port.pulse.side_effect=pulse
                with patch("compass_leg.paired",return_value=(1,frame,(0,0,64,48))), \
                     patch.object(entry,"panel",side_effect=lambda *_args,**_kwargs:(x,y,width,width*3)), \
                     patch.object(entry,"glyph",return_value=.90):
                    entry.survey(run,None,None)
                self.assertGreaterEqual(width,.055)
                self.assertLessEqual(run.port.pulse.call_count,8)
                self.assertTrue(.45 < walks[0] <= .62)
                self.assertLess(walks[-1],.18)

    def test_entry_does_not_walk_when_up_disappears_on_dispatch_frame(self):
        run=Mock()
        run.port.cancel.wait.return_value=False
        picture=Image.new("L",(64,48))
        box=(.5,.5,.018,.057)
        with tempfile.TemporaryDirectory() as directory, \
             patch("compass_leg.paired",return_value=(1,picture,(0,0,64,48))), \
             patch.object(entry,"panel",side_effect=[box,None]*36), \
             patch.object(entry,"glyph",return_value=.9):
            run.directory=Path(directory)
            with self.assertRaisesRegex(route.Halt,"Entry observation budget"):
                entry.survey(run,None,None)
        run.port.pulse.assert_not_called()

    def test_small_grounded_platform_allows_approach_only_while_present(self):
        from contextlib import ExitStack
        far=(.502,.51,.011,.032)
        near=(.502,.58,.059,.18)
        frame=Image.new("RGB",(96,64))
        for visible_at_dispatch in (True,False):
            with self.subTest(visible_at_dispatch=visible_at_dispatch), ExitStack() as s:
                run=Mock()
                run.directory=Path(s.enter_context(tempfile.TemporaryDirectory()))
                run.port.cancel.wait.return_value=False
                run.port.last_pulse=(620,True)
                boxes=iter([far,far,far if visible_at_dispatch else None,near])
                s.enter_context(patch("compass_leg.paired",return_value=(1,frame,(0,0,*frame.size))))
                s.enter_context(patch("route.lowered_platform",return_value=True))
                s.enter_context(patch("entry.panel",side_effect=lambda *_,**__:next(boxes)))
                s.enter_context(patch("entry.glyph",side_effect=lambda _,box:.60 if box==far else .90))
                s.enter_context(patch("entry.button_word",return_value=None))
                def dispatch(run,stream,confirmed,check_frame):
                    if not check_frame(frame):raise route.SceneChanged(frame)
                    return 3
                s.enter_context(patch("route.refreshed",side_effect=dispatch))
                entry.survey(run,None,None)
                if visible_at_dispatch:
                    run.port.pulse.assert_called_once_with("W",3)
                else:
                    run.port.pulse.assert_not_called()

    def test_local_ocr_backs_up_up_and_open_templates(self):
        with Image.open(route.ROOT.parent/"POC-Boarding-Enter-Platform-20261231"/"step-2.jpg") as lower:
            box=route.panel(lower)
            rect=(0,0,*lower.size)
            self.assertEqual(select_up.button_word(lower,box),"up")
            with patch.object(select_up,"glyph",return_value=.4), \
                 patch("compass_leg.paired",side_effect=[(1,lower,rect),(2,lower,rect)]):
                self.assertEqual(select_up.fresh_up(Mock(),None)[0],2)
        with Image.open(route.ROOT/"upper-front.jpg") as upper:
            self.assertEqual(select_up.button_word(upper,route.panel(upper)),"open")

    def test_hover_word_reacquired_at_half_resolution(self):
        run=Mock()
        run.port.cancel.wait.return_value=False
        with Image.open(route.ROOT/"hover-console.jpg") as ref:
            native=ref.resize((round(ref.width/2),round(ref.height/2)))
        rect=(0,58,1920,1022)
        with patch("vision.screen_pixels",return_value=native):
            _,_,_,(x,y)=select_up.checked_target(run,None,rect)
        self.assertAlmostEqual(x,(rect[2]-native.width)/2+181,delta=4)
        self.assertAlmostEqual(y,(rect[3]-native.height)/2+157,delta=4)


if __name__=="__main__":
    unittest.main()
