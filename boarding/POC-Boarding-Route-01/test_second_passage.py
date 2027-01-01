import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import approach_demo
import upper_turret_route as route
from second_passage import second_passage_landmark, torpedo_door_sidestep


FIXTURES = Path(__file__).with_name("test-fixtures")
GUIDE = route.TRAINING / "guided-20270101-150633"


class SecondPassageTests(unittest.TestCase):
    def test_offset_at_second_corner_gets_one_right_step_then_walks(self):
        run = Mock()
        run.upper_station_resume = None
        run.port.cancel.wait.return_value = False
        commands = []
        with Image.open(GUIDE / "view-0042.jpg") as wall, \
             Image.open(FIXTURES / "second-grating-behind-rail.jpg") as offset, \
             Image.open(GUIDE / "view-0047.jpg") as centered:
            current = wall

            def turn(_run, _stream, stage, direction, **kwargs):
                nonlocal current
                self.assertEqual((stage, direction), ("turn at end", -1))
                current = offset
                return True

            def pulse(key, stamp, *args):
                nonlocal current
                commands.append(key)
                if key == "aim":
                    current = centered
                elif key == "W":
                    raise route.Halt("walking to the middle door")

            def refresh(_run, _stream, frame, check_frame):
                self.assertTrue(check_frame(frame))
                if not commands:
                    self.assertFalse(check_frame(wall))
                return 2.

            run.port.pulse.side_effect = pulse
            with patch.object(route, "quarter_turn", side_effect=turn), \
                 patch.object(route, "live", side_effect=lambda *_: (1., current)), \
                 patch.object(route, "refreshed", side_effect=refresh):
                with self.assertRaisesRegex(route.Halt, "walking to the middle door"):
                    route.navigate(run, None)
        self.assertEqual(commands, ["D", "aim", "W"])

    def test_turn_from_corner_and_follow_grating_across_missing_signs(self):
        positions = (
            ("second-walkway-start.jpg", "turn at end", "side-walkway", (.56, .65)),
            ("second-grating-approach.jpg", "side walkway", "side-walkway", (.38, .53)),
            ("second-grating-near.jpg", "side walkway", "side-walkway", (.38, .53)),
            ("second-corridor-oblique.jpg", "turn right", "turret-corridor", (.55, .77)),
        )
        for filename, stage, expected, (left, right) in positions:
            with self.subTest(filename=filename), Image.open(FIXTURES / filename) as frame:
                with patch.object(route, "observe", return_value=()):
                    hit = route.landmark(stage, frame)
                self.assertIsNotNone(hit)
                self.assertEqual(hit.name, expected)
                self.assertTrue(left < hit.x < right, hit)
                self.assertIsNone(second_passage_landmark("start", frame))

    def test_beside_open_door_starts_turn_before_any_station_interaction(self):
        with Image.open(route.TRAINING / "test-fixtures" / "beside-open-torpedo-bay.jpg") as frame:
            hit = second_passage_landmark("side walkway", frame)
            self.assertIsNotNone(hit)
            self.assertEqual(hit.name, "torpedo-turn")
            self.assertIsNone(second_passage_landmark("upper station", frame))

    def test_at_outer_railing_aims_for_grating_before_turning_into_the_door(self):
        with Image.open(FIXTURES / "second-grating-behind-rail.jpg") as frame:
            hit = route.landmark("turn at end", frame)
            self.assertEqual((hit.name, hit.reference), ("side-walkway", "corner-right-of-rail"))
            self.assertTrue(.64 < hit.x < .72 and .63 < hit.y < .74, hit)
            self.assertIsNone(second_passage_landmark("turn right", frame))
            for left, right in ((0, .52), (.55, 1)):
                with self.subTest(hidden=(left, right)):
                    masked = frame.copy()
                    masked.paste("black", (round(left*frame.width), 0, round(right*frame.width), frame.height))
                    self.assertIsNone(second_passage_landmark("turn at end", masked))

    def test_closed_torpedo_door_tracks_the_label_and_emergency_stencil_through_the_turn(self):
        cases = (("closed-torpedo-right.jpg", .68, .75), ("closed-torpedo-left.jpg", .23, .30))
        for filename, left, right in cases:
            with self.subTest(filename=filename), Image.open(FIXTURES / filename) as frame:
                hit = route.landmark("turn right", frame)
                self.assertEqual((hit.name, hit.reference), ("torpedo-bay", "closed-torpedo-bay"))
                self.assertTrue(left < hit.x < right and .49 < hit.y < .60, hit)
                self.assertIsNone(second_passage_landmark("side walkway", frame))
                for start, end in ((0, .45), (.47, 1)):
                    masked = frame.copy()
                    masked.paste("black", (0, round(start*frame.height), frame.width, round(end*frame.height)))
                    self.assertIsNone(second_passage_landmark("turn right", masked))

    def test_walk_to_closed_door_then_acquire_the_open_threshold(self):
        with Image.open(FIXTURES / "torpedo-close-clipped.jpg") as near, \
             Image.open(FIXTURES / "torpedo-open-threshold.jpg") as open_door:
            hit = second_passage_landmark("torpedo bay", near)
            self.assertEqual((hit.name, hit.reference), ("torpedo-bay", "closed-torpedo-bay"))
            self.assertTrue(.49 < hit.x < .55 and 1.95 < hit.apparent_scale < 2.45, hit)
            self.assertIsNone(torpedo_door_sidestep(near, hit))
            opened = second_passage_landmark("torpedo bay", open_door)
            self.assertEqual((opened.name, opened.reference), ("turret-corridor", "open-torpedo-threshold"))
            self.assertTrue(.55 < opened.x < .66, opened)
            self.assertIsNone(torpedo_door_sidestep(open_door, hit))

    def test_lateral_check_rejects_turning_view_and_disagreement_on_dispatch(self):
        with Image.open(FIXTURES / "closed-torpedo-right.jpg") as oblique, \
             Image.open(FIXTURES / "closed-torpedo-left.jpg") as past_door:
            for frame in (oblique, past_door):
                hit = second_passage_landmark("torpedo bay", frame)
                self.assertIsNone(torpedo_door_sidestep(frame, hit))
        # Reproject both door markings together into a translated frontal pose.
        from second_passage import ASSETS
        with Image.open(ASSETS / "closed-torpedo-bay.jpg") as panel:
            for offset, expected in ((105, "A"), (340, "D")):
                frame = Image.new("RGB", (960, 512))
                frame.paste(panel, (offset, 105))
                hit = second_passage_landmark("torpedo bay", frame)
                self.assertEqual(torpedo_door_sidestep(frame, hit), expected)
                self.assertIsNone(torpedo_door_sidestep(frame, replace(hit, x=hit.x+.05)))

    def test_wrong_way_first_bridge_and_seated_views_are_rejected(self):
        for number in (1, 24, 35, 40, 42, 45, 57, 80):
            with self.subTest(number=number), Image.open(GUIDE / f"view-{number:04}.jpg") as frame:
                for stage in ("side walkway", "turn right", "corridor"):
                    self.assertIsNone(second_passage_landmark(stage, frame))

    def test_either_wall_or_railing_alone_cannot_confirm_the_passage(self):
        with Image.open(FIXTURES / "second-walkway-start.jpg") as source:
            for start, end in ((0,.57),(.60,1.)):
                with self.subTest(hidden=(start,end)):
                    cropped = source.copy()
                    cropped.paste("black", (int(cropped.width*start),0,int(cropped.width*end),cropped.height))
                    self.assertIsNone(second_passage_landmark("turn at end",cropped))

    def test_explicit_wrong_door_beats_recognized_geometry(self):
        with Image.open(FIXTURES / "second-walkway-start.jpg") as frame:
            wrong = route.Landmark("wrong-door",.5,.5,1.,"main-deck-letters")
            with patch.object(route,"observe",return_value=(wrong,)):
                self.assertIsNone(route.landmark("turn at end",frame))
