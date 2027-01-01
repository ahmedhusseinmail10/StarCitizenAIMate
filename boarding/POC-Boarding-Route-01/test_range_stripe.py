import unittest
from pathlib import Path

from PIL import Image

import approach_demo
from boarding_marker import BoardingMarkerReader
from range_observation import StepRangeOCR


class RangeAcrossFloorStripe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with Image.open(Path(__file__).with_name("range-marker-floor-stripe.png")) as sheet:
            cls.tiles = [sheet.crop((0,y,sheet.width,y+120)) for y in range(0,sheet.height,120)]
        cls.ocr = approach_demo.Eyes().reader
        cls.addClassCleanup(cls.ocr.close)

    def read_tile(self, tile, tracker):
        # Preserve the original pixel dimensions and position in the game crop.
        frame = Image.new("RGB",(3840,2044))
        frame.paste(tile,(1980,1396))
        return tracker.read(frame,(.5,.5),StepRangeOCR(self.ocr,154.2,4000))

    def test_ship_and_range_across_stripe(self):
        tracker = BoardingMarkerReader()
        # Run 3, observations 7, 8 and 14 and the lossless final capture.
        for index,tile in enumerate(self.tiles):
            with self.subTest(index=index):
                x, y, meters = self.read_tile(tile,tracker)
                self.assertAlmostEqual(x,.547,delta=.002)
                self.assertAlmostEqual(y,.701,delta=.003)
                self.assertEqual(meters,138.4)
                self.assertIn("two colour reads",tracker.reason)

    def test_units_and_ship_name_required_even_after_lock(self):
        for area in [(144,55,170,90),(36,15,205,55)]:
            with self.subTest(area=area):
                tracker = BoardingMarkerReader()
                self.assertIsNotNone(self.read_tile(self.tiles[-1],tracker))
                hidden = self.tiles[-1].copy()
                hidden.paste(0,area)
                self.assertIsNone(self.read_tile(hidden,tracker))
