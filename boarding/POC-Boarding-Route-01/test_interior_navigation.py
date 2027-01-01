"""Offline upper-landing checks using retained compass strips and game frames."""
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageChops, ImageDraw

import approach_demo
import boarding_navigation as navigation
import route


class InteriorNavigationTests(unittest.TestCase):
    def test_forward_progress_with_a_stationary_medical_tooltip(self):
        # Two retained floor crops span the actual step that stopped at the lift.
        with Image.open(route.ROOT/"interior-walk-tooltip.jpg") as crop:
            w,h=crop.width,crop.height//2
            before,after=Image.new("L",(1440,768)),Image.new("L",(1440,768))
            before.paste(crop.crop((0,0,w,h)),(120,294))
            after.paste(crop.crop((0,h,w,2*h)),(120,294))
        clear=after.copy()
        ImageDraw.Draw(clear).rectangle((1160,270,1440,440),fill="black")
        self.assertTrue(route.advanced_inside(before,after))
        self.assertTrue(route.advanced_inside(before,clear))
        self.assertFalse(route.advanced_inside(after,clear))
        self.assertFalse(route.advanced_inside(before,before))
        self.assertFalse(route.advanced_inside(before,ImageChops.offset(before,28,11)))
        self.assertFalse(route.advanced_inside(after,before))

    def test_compass_crops_and_wraparound(self):
        for name, angle in (("compass-turn.png",101),("compass-inside.png",180)):
            with self.subTest(name=name), Image.open(route.ROOT/name) as im:
                self.assertAlmostEqual(navigation.read_compass(im),angle,delta=3)
        self.assertAlmostEqual(navigation.signed_angle(navigation.compass_angle([(.30,.5,"330"),(.68,.5,"30")])),0,delta=2)
        self.assertIsNone(navigation.compass_angle([(.5,.5,"180")]))
        self.assertIsNone(navigation.compass_angle([(.3,.5,"60"),(.7,.5,"30")]))

    def test_compass_obstruction_or_focus_loss_never_reads_pixels(self):
        run = Mock()
        with patch.object(navigation,"client_rect",return_value=(0,0,3840,2160)), \
             patch.object(navigation,"unobstructed",side_effect=navigation.Covered("covered")), \
             patch.object(navigation,"screen_pixels") as pixels:
            self.assertIsNone(navigation.read_navigation_heading(run))
            pixels.assert_not_called()
            run.port.check.side_effect = RuntimeError("focus lost")
            with self.assertRaisesRegex(RuntimeError,"focus lost"):
                navigation.read_navigation_heading(run)
            pixels.assert_not_called()

    def test_map_follows_turn_and_does_not_guess_in_hangar(self):
        for name,angle in (("upper-front.jpg",-174),("upper-turn-wall.jpg",148),("room.jpg",0)):
            with self.subTest(name=name), Image.open(route.ROOT/name) as im:
                self.assertAlmostEqual(navigation.map_bearing(im),angle,delta=5)
        with Image.open(route.ROOT/"lower-console-front.jpg") as hangar:
            self.assertIsNone(navigation.map_bearing(hangar))

    def test_compass_guides_turn_after_minimap_drops_out(self):
        with ExitStack() as stack:
            upper = stack.enter_context(Image.open(route.ROOT/"upper-front.jpg"))
            wall = stack.enter_context(Image.open(route.ROOT/"upper-turn-wall.jpg"))
            room = stack.enter_context(Image.open(route.ROOT/"room.jpg"))
            run = Mock()
            run.navigation_heading.side_effect = [0,200]
            # Initial target is 186. Current 200 needs a small negative correction.
            stack.enter_context(patch.object(route,"settled_side",side_effect=[(1,upper),(2,wall),(3,room)]))
            stack.enter_context(patch.object(navigation,"map_bearing",side_effect=[-174,None]))
            stack.enter_context(patch.object(route,"refreshed",return_value=4))
            walk = stack.enter_context(patch.object(route,"finish_walk"))
            route.interior(run,None,None)
            self.assertEqual([c.args[2:] for c in run.port.pulse.call_args_list],[(-400,0),(-112,0)])
            walk.assert_called_once()

    def test_forward_motion_and_destination(self):
        with ExitStack() as stack:
            room, step, inside, upper = [
                stack.enter_context(Image.open(route.ROOT/name))
                for name in ("room.jpg","room-step.jpg","room-inside.jpg","upper-front.jpg")
            ]
            self.assertTrue(route.advanced_inside(room,step))
            self.assertTrue(route.advanced_inside(step,inside))
            self.assertFalse(route.advanced_inside(step,step))
            self.assertFalse(route.advanced_inside(step,ImageChops.offset(step,55,0)))
            self.assertFalse(route.advanced_inside(inside,step))
            self.assertFalse(route.inside_view(upper))
            self.assertTrue(route.inside_view(inside))

    def test_missing_final_interior_does_not_report_success(self):
        with ExitStack() as stack:
            room, step, inside, upper = [
                stack.enter_context(Image.open(route.ROOT/name))
                for name in ("room.jpg","room-step.jpg","room-inside.jpg","upper-front.jpg")
            ]
            run = Mock()
            run.directory = Path(stack.enter_context(TemporaryDirectory()))
            stack.enter_context(patch.object(route,"settled_side",side_effect=[(1,room),(2,step),(3,inside),(4,upper)]))
            stack.enter_context(patch.object(route,"live",side_effect=[(1,room),(2,step)]))
            stack.enter_context(patch.object(route,"refreshed",return_value=5))
            stack.enter_context(patch.object(route,"walk"))
            with self.assertRaisesRegex(route.Halt,"final ship interior"):
                route.finish_walk(run,None)
            self.assertFalse(any(c.args[0]=="COMPLETE" for c in run.log.call_args_list))

    def test_arrival_recognizes_closed_door_from_fixed_cabin_features(self):
        with Image.open(route.ROOT/"test-fixtures"/"closed-lower-deck-arrival.jpg") as final:
            self.assertTrue(route.inside_view(final))
            self.assertTrue(route.at_cabin_wall(final))
            for left, right in ((0, .44), (.61, 1)):
                with final.copy() as occluded:
                    ImageDraw.Draw(occluded).rectangle(
                        (round(left*final.width), 0, round(right*final.width), final.height), fill="black")
                    self.assertFalse(route.at_cabin_wall(occluded))
        for name in ("room.jpg", "room-step.jpg", "upper-front.jpg", "near.jpg"):
            with self.subTest(name=name), Image.open(route.ROOT/name) as short_of_destination:
                self.assertFalse(route.at_cabin_wall(short_of_destination))

    def test_final_view_back_at_doorway_or_first_step_does_not_report_arrival(self):
        with ExitStack() as stack:
            room, step, inside = [
                stack.enter_context(Image.open(route.ROOT/name))
                for name in ("room.jpg","room-step.jpg","room-inside.jpg")
            ]
            for label,final in (("doorway",room),("first step",step),("inside",inside)):
                with self.subTest(label=label), ExitStack() as replay:
                    run=Mock()
                    run.directory=Path(replay.enter_context(TemporaryDirectory()))
                    replay.enter_context(patch.object(route,"settled_side",
                        side_effect=[(1,room),(2,step),(3,inside),(4,final)]))
                    replay.enter_context(patch.object(route,"live",side_effect=[(1,room),(2,step)]))
                    replay.enter_context(patch.object(route,"refreshed",return_value=5))
                    walking=replay.enter_context(patch.object(route,"walk"))
                    if label=="inside":
                        route.finish_walk(run,None)
                        run.log.assert_called_once_with("COMPLETE","You are inside the ship. AIMate estimates you walked 5 m.")
                    else:
                        with self.assertRaisesRegex(route.Halt,"last step"):
                            route.finish_walk(run,None)
                        self.assertFalse(any(c.args[0]=="COMPLETE" for c in run.log.call_args_list))
                    self.assertEqual(walking.call_count,2)
