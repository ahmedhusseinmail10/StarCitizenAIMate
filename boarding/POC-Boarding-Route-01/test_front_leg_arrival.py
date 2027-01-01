"""Start at the failed side-search handoff and follow the leg until close."""
import unittest
import time
from contextlib import ExitStack
from unittest.mock import Mock, patch

from PIL import Image, ImageChops, ImageDraw
import approach_demo
import route


class FrontLegArrivalTests(unittest.TestCase):
    def test_dispatch_preempts_a_new_f_on_either_side_of_a_native_frame(self):
        with Image.open(route.ROOT/"test-fixtures/front-foot-below-elevator.png") as sample, \
             Image.open(route.ROOT/"left-down-f.png") as prompt:
            initial=sample.resize((3840,2044)).convert("RGB")
            marker=route.side_marker(initial)
            inactive=prompt.convert("RGB")
            # Leave the bezel and DOWN word intact, with just its F unlit.
            ImageDraw.Draw(inactive).polygon([(82,47),(137,67),(133,83),(82,64)],fill=(12,19,23))
            for x in (430,2800):
                before=initial.copy()
                before.paste(inactive,(x,610))
                after=before.copy()
                after.paste(prompt,(x,610))
                with self.subTest(x=x),patch.object(route,"live",return_value=(1,after)), \
                     self.assertRaises(route.SceneChanged):
                    route.strafe_dispatch_stamp(None,None,before,marker)
            with patch.object(route,"call_prompt",side_effect=AssertionError("slow dispatch read")), \
                 patch.object(route,"live",side_effect=lambda *_:(time.monotonic(),initial.copy())):
                stamp=route.strafe_dispatch_stamp(None,None,initial,marker)
                self.assertLess(time.monotonic()-stamp,.35)

    def test_single_side_correction_follows_the_confirmed_grounded_foot(self):
        from leg import near_approach
        with Image.open(route.ROOT/"test-fixtures/front-foot-below-elevator.png") as sample:
            for offset,key in ((-103,"A"),(84,"D")):
                with self.subTest(key=key),ExitStack() as s:
                    view=ImageChops.offset(sample,offset,0)
                    x,_=near_approach(view)
                    run=Mock()
                    run.port.supports_boarding_adjustments=True
                    s.enter_context(patch.object(route,"ready_to_call",side_effect=[False,(400,100)]))
                    s.enter_context(patch.object(route,"live",side_effect=[(1,view),(2,view.copy()),(3,view.copy()),(4,view)]))
                    self.assertEqual(route.follow_approach(run,None,None,None,None,x),(view,(400,100)))
                    self.assertFalse(route.try_front_strafe(run,None,view,x))
                    run.port.pulse.assert_called_once_with(key,3)

    def test_side_correction_yields_to_call_descent_or_collapsing_lip(self):
        with Image.open(route.ROOT/"test-fixtures/front-foot-below-elevator.png") as sample:
            offset=ImageChops.offset(sample,84,0)
            for cue in ("call","down","moving"):
                with self.subTest(cue=cue),ExitStack() as s:
                    run=Mock()
                    run.port.supports_boarding_adjustments=True
                    later=offset.copy()
                    if cue=="moving":
                        # Remove the mechanical lip while leaving word, foot and shaft in place.
                        later.paste(0,(694,155,839,217))
                    s.enter_context(patch.object(route,"live",return_value=(2,later)))
                    s.enter_context(patch.object(route,"call_prompt",return_value=(300,300) if cue=="call" else None))
                    s.enter_context(patch.object(route,"lift_is_down",return_value=cue=="down"))
                    result=route.try_front_strafe(run,None,offset,.582)
                    if cue=="call":self.assertEqual(result,(later,(300,300)))
                    elif cue=="down":self.assertEqual(result,(later,None))
                    else:self.assertIs(result,True)
                    run.port.pulse.assert_not_called()
            with patch.object(route,"live") as capture:
                run=Mock()
                self.assertFalse(route.try_front_strafe(run,None,offset,.582))
                run.port.supports_boarding_adjustments=True
                self.assertFalse(route.try_front_strafe(run,None,sample,.512))
                capture.assert_not_called()

    def test_reaches_call_size_before_label_passes_overhead(self):
        with ExitStack() as stack:
            frames=[stack.enter_context(Image.open(route.ROOT/"test-fixtures"/(name+".jpg")))
                    for name in ("front-strut-before-call","front-strut-call-size","front-strut-overhead")]
            before,close,overhead=frames
            self.assertIsNone(route.close_panel_approach(before,.50))
            self.assertAlmostEqual(route.close_panel_approach(close,.50),.515,delta=.01)
            self.assertAlmostEqual(route.close_panel_approach(overhead,.50),.573,delta=.01)
            self.assertTrue(route.front_lift_visible(close,.50))
            stack.enter_context(patch.object(route,"live",side_effect=[(1,before),(2,close)]))
            stack.enter_context(patch.object(route,"refreshed",return_value=1))
            stack.enter_context(patch.object(route,"ready_to_call",return_value=False))
            stack.enter_context(patch.object(route,"locate",return_value=("approach",.50,.64,.8,.8,.8)))
            walk=stack.enter_context(patch.object(route,"walk"))
            run=Mock()
            self.assertEqual(route.follow_approach(run,None,None,None,None,.50),(close,None))
            walk.assert_called_once_with(run,1,.90)
            run.port.pulse.assert_not_called()

    def test_close_strut_requires_an_independent_arm_and_the_prior_bearing(self):
        with Image.open(route.ROOT/"test-fixtures/front-strut-overhead.jpg") as src:
            self.assertIsNone(route.close_panel_approach(src,.26))
            alone=src.copy()
            # Cover both upper arm joints. Keep the whole collar and lower shaft.
            alone.paste(0,(0,0,alone.width,round(alone.height*.47)))
            self.assertIsNone(route.close_panel_approach(alone,.53))
        for name in ("lowered-rails.jpg","room-inside.jpg","upper.png","front-leg-restart.jpg"):
            with self.subTest(name=name),Image.open(route.ROOT/name) as frame:
                self.assertIsNone(route.close_panel_approach(frame,.50))

    def test_early_close_pose_walks_on_shaft_bearing_until_the_lift_is_overhead(self):
        from leg import near_approach
        with ExitStack() as stack:
            # The side controls are masked in this crop of the failed side-00
            # view. ELEVATOR sits to the right of both the shaft and the foot.
            pose=stack.enter_context(Image.open(route.ROOT/"test-fixtures/front-foot-below-elevator.png"))
            raised=stack.enter_context(Image.open(route.ROOT/"near.jpg"))
            self.assertAlmostEqual(near_approach(pose)[0],.512,delta=.006)
            self.assertAlmostEqual(near_approach(pose)[1],.78)
            self.assertFalse(route.ready_to_call(pose))
            self.assertTrue(route.under_lift(raised))
            run=Mock()
            walk=stack.enter_context(patch.object(route,"walk"))
            stack.enter_context(patch.object(route,"refreshed",return_value=1))
            stack.enter_context(patch.object(route,"live",side_effect=[(1,pose),(2,raised)]))
            route.follow_approach(run,None,None,None,None,front_bearing=.50)
            walk.assert_called_once_with(run,1,.90)
            run.port.pulse.assert_not_called()

    def test_final_foot_steps_end_if_the_call_position_never_appears(self):
        with ExitStack() as stack:
            pose=stack.enter_context(Image.open(route.ROOT/"test-fixtures/front-foot-below-elevator.png"))
            # A changing background alone must not authorize any further W
            # once the two final advances toward the same foot are spent.
            scenes=iter([route.scene(pose)+delta for delta in (0,8,16)])
            stack.enter_context(patch.object(route,"scene",side_effect=lambda _:next(scenes)))
            stack.enter_context(patch.object(route,"live",return_value=(1,pose)))
            stack.enter_context(patch.object(route,"refreshed",return_value=1))
            walk=stack.enter_context(patch.object(route,"walk"))
            run=Mock()
            with self.assertRaisesRegex(route.ApproachLost,"Two final steps"):
                route.follow_approach(run,None,None,None,None,front_bearing=.5)
            self.assertEqual([call.args for call in walk.call_args_list],[(run,1,.90)]*2)
            run.port.pulse.assert_not_called()

    def test_high_off_center_leg_adjusts_both_axes_before_one_short_step(self):
        frame=Image.new("L",(64,48))
        run=Mock()
        actions=[]
        # The player starts with ELEVATOR high in the view and the leg on
        # the right. Apply the recorded camera response to each adjustment.
        x,y=.562,.092
        def aim(name,stamp,dx,dy):
            nonlocal x,y
            self.assertEqual(name,"aim")
            actions.append(name)
            self.assertGreater(dx,0)
            self.assertLess(dy,0)
            x-=dx*.00055
            y-=dy*.00103
        run.port.pulse.side_effect=aim
        with ExitStack() as stack:
            stack.enter_context(patch.object(route,"live",return_value=(1,frame)))
            stack.enter_context(patch.object(route,"rear_gear",return_value=None))
            stack.enter_context(patch.object(route,"locate",side_effect=lambda *_:("middle",x,1.,19,20,.62)))
            stack.enter_context(patch.object(route,"ready_to_call",
                                            side_effect=lambda _: (32,16) if "W" in actions else None))
            stack.enter_context(patch.object(route,"word_match",side_effect=lambda *_:(.91,x,y,1)))
            stack.enter_context(patch.object(route,"refreshed",return_value=1))
            def walk(run,stamp,hold):
                self.assertAlmostEqual(hold,.90)
                self.assertLess(abs(x-.5),.045)
                self.assertGreater(y,.13)
                actions.append("W")
            stack.enter_context(patch.object(route,"walk",side_effect=walk))
            result=route.approach_leg(run,None,None,None,None)
        self.assertEqual(actions,["aim","W"])
        self.assertEqual(result,(frame,(32,16)))

    def test_arrival_reuses_only_current_frame_features_and_prioritizes_the_call(self):
        frame=Image.new("L",(64,48))
        with patch.object(route,"call_prompt",return_value=(16,12)), \
             patch.object(route,"features") as extract:
            self.assertEqual(route.ready_to_call(frame),(16,12))
            extract.assert_not_called()
        with patch.object(route,"call_prompt",return_value=None), \
             patch.object(route,"near_geometry",return_value=False), \
             patch.object(route,"features",side_effect=[object(),object()]) as extract, \
             patch.object(route,"agrees",return_value=False) as matches:
            self.assertFalse(route.ready_to_call(frame))
            self.assertFalse(route.ready_to_call(frame.copy()))
        self.assertEqual(extract.call_count,2)
        descriptors=[args.args[2] for args in matches.call_args_list]
        self.assertEqual(descriptors[:3],[descriptors[0]]*3)
        self.assertEqual(descriptors[3:],[descriptors[3]]*3)
        self.assertIsNot(descriptors[0],descriptors[3])

    def test_perspective_change_needs_marker_shaft_and_foot_to_relock(self):
        from leg_track import LegTrack
        with Image.open(route.ROOT/"front-leg-restart.jpg") as previous, Image.open(route.ROOT/"approach-before-call.jpg") as frame:
            tracker=LegTrack()
            self.assertIsNotNone(tracker.observe(previous))
            for bounds in ((.42,.35,.49,.41),(.40,.50,.49,.67),(.37,.67,.52,.76)):
                hidden=frame.copy()
                hidden.paste(0,tuple(round(v*n) for v,n in zip(bounds,frame.size*2)))
                self.assertIsNone(tracker.observe(hidden))
            hit=tracker.observe(frame)
            self.assertTrue(tracker.reacquired)
            self.assertAlmostEqual(hit[1],.449,delta=.005)

    def test_hangar_background_cannot_establish_arrival(self):
        with Image.open(route.ROOT/"approach-before-call.jpg") as frame:
            self.assertFalse(route.agrees(frame,"near.jpg"))
            self.assertFalse(route.ready_to_call(frame))
        for name in ("near.jpg","call-side.jpg","call-offset.jpg"):
            with self.subTest(name=name), Image.open(route.ROOT/name) as frame:
                self.assertTrue(route.ready_to_call(frame))

    def test_failed_pose_steers_walks_through_a_delayed_frame_and_arrives(self):
        with ExitStack() as stack:
            reported=stack.enter_context(Image.open(route.ROOT/"approach-before-call.jpg"))
            aligned=ImageChops.offset(reported,round(reported.width*.049),0)
            larger=aligned.crop((80,44,aligned.width-80,aligned.height-44)).resize(aligned.size)
            close=stack.enter_context(Image.open(route.ROOT/"near.jpg"))
            frames=iter([reported,aligned,aligned,larger,close])
            run=Mock()
            actions=[]
            run.port.pulse.side_effect=lambda action,stamp,x,y:actions.append((action,x,y))
            stack.enter_context(patch.object(route,"live",side_effect=lambda *_:(1,next(frames))))
            stack.enter_context(patch.object(route,"refreshed",return_value=1))
            stack.enter_context(patch.object(route,"walk",side_effect=lambda r,s,t:actions.append(("W",t))))
            route.approach_leg(run,None,None,None,None)
            self.assertEqual(actions[0][0],"aim")
            self.assertLess(actions[0][1],0)
            self.assertEqual(actions[1:],[("W",.90),("W",.90)])
