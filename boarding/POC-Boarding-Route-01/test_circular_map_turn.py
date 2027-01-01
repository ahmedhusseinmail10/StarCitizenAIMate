"""Perseus lift minimap views from the player's failed turn."""
import unittest
from pathlib import Path

from PIL import Image

import approach_demo
import boarding_navigation as navigation


class CircularMapTurnTests(unittest.TestCase):
    def test_offset_arrow_disambiguates_both_sides_of_the_bay_pair(self):
        with Image.open(Path(__file__).with_name("circular-map-turn.png")) as saved:
            for top,angle in ((0,163), (310,106)):
                with self.subTest(angle=angle):
                    view = Image.new("RGB", (1920,1022))
                    view.paste(saved.crop((0,top,370,top+310)))
                    self.assertAlmostEqual(navigation.map_bearing(view),angle,delta=2)
                    # Both bay icons remain when the HUD chevron is hidden.
                    view.paste(0,(125,46,156,77))
                    self.assertIsNone(navigation.map_bearing(view))

    def test_duplicate_player_arrows_do_not_authorize_a_direction(self):
        with Image.open(Path(__file__).with_name("circular-map-turn.png")) as saved:
            view = Image.new("RGB", (1920,1022))
            view.paste(saved.crop((0,0,370,310)))
            view.paste(view.crop((125,46,156,77)), (224,120))
            self.assertIsNone(navigation.map_bearing(view))

    def test_blue_hud_keeps_tracking_as_the_bays_rotate_to_vertical(self):
        with Image.open(Path(__file__).with_name("circular-map-turn.png")) as saved:
            view = Image.new("RGB", (1920,1022))
            view.paste(saved.crop((0,620,370,930)))
            self.assertAlmostEqual(navigation.map_bearing(view),93,delta=4)

    def test_partially_clipped_bay_needs_its_peer_and_player(self):
        with Image.open(Path(__file__).with_name("circular-map-turn.png")) as saved:
            view = Image.new("RGB", (1920,1022))
            view.paste(saved.crop((0,930,370,1240)))
            self.assertAlmostEqual(navigation.map_bearing(view),106,delta=2)
            upper,lower,player=(192,0,244,40),(138,108,209,182),(124,46,157,78)
            for box in (upper,lower,player):
                missing=view.copy()
                missing.paste(0,box)
                self.assertIsNone(navigation.map_bearing(missing))
            misplaced=view.copy()
            misplaced.paste(0,upper)
            misplaced.paste(view.crop(upper),(25,0))
            self.assertIsNone(navigation.map_bearing(misplaced))

    def test_almost_hidden_bay_needs_the_visible_tip_and_printed_cargo_label(self):
        with Image.open(Path(__file__).with_name("circular-map-turn.png")) as saved:
            view = Image.new("RGB", (1920,1022))
            view.paste(saved.crop((0,1240,370,1550)))
            self.assertAlmostEqual(navigation.map_bearing(view),33,delta=2)
            for box in ((106,0,133,10),(145,13,209,61)):
                missing=view.copy()
                missing.paste(0,box)
                self.assertIsNone(navigation.map_bearing(missing))
