from pathlib import Path
import threading
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw

import approach_demo  # Set up the same module paths as the feature.
from boarding_navigation import map_bearing
from pairs import agrees
from route import doorway
from turn_capture import for_turn
from vision import Capture


ROOT = Path(__file__).resolve().parent


class TurnCaptureTests(unittest.TestCase):
    def test_oblique_doorway_requires_the_jambs_in_the_stopped_view(self):
        # Place the retained upper-deck wall crop back at its on-screen position.
        view=Image.new("RGB",(1440,768))
        with Image.open(ROOT/"upper-doorway-oblique.jpg") as wall:
            view.paste(wall,(700,100))
        np.testing.assert_allclose(doorway(view),[829,194],atol=3)
        ImageDraw.Draw(view).rectangle((1137,207,1358,378),fill="black")
        self.assertIsNone(doorway(view))

    def test_normalized_views_preserve_match_and_turn_evidence(self):
        def sample(im):
            return np.asarray(im.resize((320,192),Image.Resampling.BILINEAR))

        for name in ("upper-front.jpg","upper-turn-wall.jpg","room.jpg","room-step.jpg","room-inside.jpg"):
            with self.subTest(name=name), Image.open(ROOT/name) as full:
                compact=full.resize((1920,1022),Image.Resampling.BILINEAR)
                self.assertTrue(agrees(sample(full),sample(compact)))
                self.assertAlmostEqual(map_bearing(full),map_bearing(compact),delta=1)
                original,small=doorway(full),doorway(compact)
                if original is None:
                    self.assertIsNone(small)
                else:
                    np.testing.assert_allclose(original,small,atol=1)
                covered=full.copy()
                ImageDraw.Draw(covered).rectangle((300,250,750,620),fill="white")
                self.assertFalse(agrees(sample(covered),sample(compact)))

    def test_releases_native_reference_and_restores_normal_reader_after_stop(self):
        native=Capture(Mock(),123)
        old=native.ref=Mock()
        with self.assertRaisesRegex(RuntimeError,"stopped"):
            with for_turn(native) as turn:
                self.assertIsNone(native.ref)
                self.assertIs(turn.source,native.source)
                self.assertEqual(turn.hud,native.hud)
                small=turn.ref=Mock()
                raise RuntimeError("stopped")
        old.close.assert_called_once()
        small.close.assert_called_once()

    def test_matching_capture_still_requires_native_geometry_and_cancel(self):
        native=Capture(Mock(),123)
        stop=threading.Event()
        with for_turn(native) as turn, \
             patch("turn_capture.bounds",return_value=((0,116,3840,2044),False)), \
             patch("turn_capture.client_rect",return_value=(0,0,3840,2160)), \
             patch("turn_capture.WindowReference") as reference, \
             patch("vision.bounds",side_effect=RuntimeError("focus lost")), \
             patch("vision.screen_pixels") as display:
            with self.assertRaisesRegex(RuntimeError,"focus lost"):
                turn.read(stop)
            display.assert_not_called()
            reference.assert_called_once_with(native.source.hwnd,(0,0,3840,2160),
                                               (0,116,3840,2044),output_size=(1920,1022))

        stop.set()
        with for_turn(native) as turn, patch("turn_capture.WindowReference") as ref:
            with self.assertRaisesRegex(approach_demo.Halt,"Stopped"):
                turn.read(stop)
            ref.assert_not_called()


if __name__=="__main__":
    unittest.main()
