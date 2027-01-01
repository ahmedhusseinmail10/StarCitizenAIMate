import unittest

from PIL import Image

from leg import ROOT, locate_leg, references


class ExposedFrontToe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Full-resolution grayscale crops of run 4 observations 21, 23 and 26.
        with Image.open(ROOT/"front-gear-handoff-views.png") as sheet:
            cls.tiles = [sheet.crop((0,y,sheet.width,y+372)) for y in range(0,sheet.height,372)]

    def locate(self,tile):
        frame = Image.new("L",(3840,2044))
        frame.paste(tile,(1696,760))
        return locate_leg(frame,references())

    def test_approaching_shaft_and_partial_foot_across_pitch(self):
        hits = [self.locate(tile) for tile in self.tiles]
        for hit in hits:
            self.assertEqual(hit[0],"mid-leg")
            self.assertAlmostEqual(hit[1],.511,delta=.003)
        self.assertGreater(hits[1][2],hits[0][2])
        self.assertAlmostEqual(hits[2][2],hits[1][2],delta=.051)

    def test_independent_physical_parts_and_labels(self):
        regions = {"shaft":(202,183,334,290),"toe":(113,293,238,361),
                   "elevator":(207,153,340,182),"cargo":(220,118,373,150)}
        for name,box in regions.items():
            with self.subTest(name=name):
                tile = self.tiles[-1].copy()
                tile.paste(0,box)
                self.assertIsNone(self.locate(tile))
