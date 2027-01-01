"""Retained side views from the failed boarding run, with selective occlusions."""
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

import approach_demo
import route
from route import call_prompt


class GrazingCallTests(unittest.TestCase):
    def test_right_call_during_front_approach(self):
        # Four native observations. The right-hand bezel changes from nearly
        # horizontal to tilted as the camera gets closer to the ship.
        cases = (
            ((2830,630), (2986,720), [(136,95),(112,87),(177,85),(205,93)],
             [(86,86),(68,79),(163,76),(187,82)]),
            ((2830,630), (2987,725), [(136,100),(112,92),(177,90),(205,98)],
             [(86,91),(68,84),(163,81),(187,87)]),
            ((2580,470), (2771,642), [(155,196),(211,169),(233,146),(176,173)],
             [(218,169),(264,146),(302,111),(254,133)]),
            ((2840,360), (2969,476), [(83,146),(141,118),(171,89),(112,117)],
             [(146,120),(195,96),(244,51),(195,74)]),
        )
        path = Path(__file__).with_name("test-fixtures") / "right-overhead-approach.png"
        with Image.open(path) as sheet:
            for index, (origin, expected, letter, word) in enumerate(cases):
                for cover in (None, letter, word):
                    with self.subTest(index=index, cover=cover):
                        crop = sheet.crop((0, index*240, 350, (index+1)*240))
                        if cover:
                            ImageDraw.Draw(crop).polygon(cover, fill=(11,18,22))
                        frame = Image.new("RGB", (3840,2044))
                        frame.paste(crop, origin)
                        hit = call_prompt(frame)
                        if cover:
                            self.assertIsNone(hit)
                        else:
                            self.assertIsNotNone(hit)
                            self.assertAlmostEqual(hit[0], expected[0], delta=6)
                            self.assertAlmostEqual(hit[1], expected[1], delta=4)
                            if index == 0:
                                first_frame, first_hit = frame, hit
                            if index == 1:
                                with patch.object(route, "live", return_value=(7,frame)):
                                    self.assertEqual(route.refreshed(None,None,first_frame,first_hit),7)

    def test_interior_open_and_generic_hud_f_do_not_call(self):
        with Image.open(Path(__file__).with_name("open-ref.jpg")) as frame:
            self.assertIsNone(call_prompt(frame))

    def test_shallow_overhead_call_requires_f_and_down(self):
        cases=(
            ("raised-call-00.png",(950,280),(1118,395),
             [(149,100),(196,125),(198,134),(154,116)],
             [(68,57),(92,64),(122,103),(99,95)]),
            ("raised-call-08.png",(2310,75),(2512,195),
             [(177,111),(204,116),(230,129),(188,123)],
             [(100,90),(123,94),(168,121),(143,115)]),
        )
        for name,origin,expected,letter,word in cases:
            with Image.open(Path(__file__).with_name("test-fixtures")/name) as control:
                for cover in (None,letter,word):
                    with self.subTest(name=name,cover=cover):
                        patch=control.copy()
                        if cover:ImageDraw.Draw(patch).polygon(cover,fill=(11,18,22))
                        view=Image.new("RGB",(3840,2044))
                        view.paste(patch,origin)
                        hit=call_prompt(view)
                        if cover:self.assertIsNone(hit)
                        else:
                            self.assertIsNotNone(hit)
                            self.assertAlmostEqual(hit[0],expected[0],delta=8)
                            self.assertAlmostEqual(hit[1],expected[1],delta=5)

    # Native crops from two views held out when measuring the bezel geometry.
    cases = (
        ("left", 850, [(109,71),(159,91),(183,112),(133,91)],
         [(50,44),(85,58),(127,92),(92,78)]),
        ("right", 2700, [(106,113),(157,90),(188,68),(135,91)],
         [(161,91),(205,71),(260,32),(214,53)]),
    )

    def view(self, side, x, masked=()):
        with Image.open(Path(__file__).with_name(f"call-grazing-{side}.png")) as source:
            crop = source.copy()
        if masked:
            ImageDraw.Draw(crop).polygon(masked, fill=(12,16,18))
        frame = Image.new("RGB", (3840,2044))
        frame.paste(crop, (x,780))
        return frame

    def test_word_and_boxed_f_on_either_side(self):
        for side, x, _, _ in self.cases:
            with self.subTest(side=side):
                hit = call_prompt(self.view(side, x))
                self.assertIsNotNone(hit)
                self.assertAlmostEqual(hit[0], x+145, delta=11)
                self.assertAlmostEqual(hit[1], 870, delta=7)

    def test_bezel_or_one_glyph_does_not_call(self):
        for side, x, letter, word in self.cases:
            for hidden in (letter, word):
                with self.subTest(side=side, hidden=hidden):
                    self.assertIsNone(call_prompt(self.view(side, x, hidden)))

    def test_call_stays_fresh_across_recorded_camera_sway(self):
        # Consecutive local crops in their original pixels, starting at the
        # first observation of the right-hand control in the second live run.
        def frame(sheet, index):
            crop = sheet.crop((0,240*index,300,240*(index+1)))
            result = Image.new("RGB",(3840,320))
            result.paste(crop,(2777,40))
            return result

        centers = [(2926,160),(2924,156),(2922,162),(2925,156),(2924,158),
                   (2926,160),(2927,154),(2927,160),(2918.25,159.5),(2922,158)]
        with Image.open(Path(__file__).with_name("call-panel-sway.png")) as sheet:
            for index, center in enumerate(centers):
                with self.subTest(pair=index), patch.object(route, "live", return_value=(7,frame(sheet,index+1))):
                    self.assertEqual(route.refreshed(None,None,frame(sheet,index),center),7)

            # Retain the real movement, border and surrounding ship while
            # removing only one of the two illuminated markings in frame 2.
            for points in ([(125,125),(164,104),(170,103),(151,120),(129,129)],
                           [(174,111),(208,85),(246,63),(228,81),(186,108)]):
                changed = frame(sheet,1)
                ImageDraw.Draw(changed).polygon([(2777+x,40+y) for x,y in points], fill=(10,16,15))
                with self.subTest(erased=points), patch.object(route,"live",return_value=(7,changed)):
                    with self.assertRaises(route.SceneChanged):
                        route.refreshed(None,None,frame(sheet,0),centers[0])
