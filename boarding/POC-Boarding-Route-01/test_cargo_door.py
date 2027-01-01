import sys
import unittest
from pathlib import Path

from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parent
TRAINING=ROOT.parent/"Perseus-Lower-Turret-Training"
sys.path.insert(0,str(TRAINING))
from cargo_door import cargo_door, gray_view, inactivity_disconnect, network_error_code, LADDER, LETTERING, JAMBS


class CargoDoorTests(unittest.TestCase):
    def test_both_open_boarding_endpoint_and_closed_followups(self):
        for path,x,y in ((ROOT/"test-fixtures/cargo-door-open-endpoint.jpg",.521,.409),
                         (TRAINING/"closed-door-followup-01.jpg",.497,.308),
                         (TRAINING/"closed-door-followup-02.jpg",.497,.307)):
            with self.subTest(path=path.name),Image.open(path) as im:
                hit=cargo_door(im)
                self.assertEqual(hit.name,"cargo-room-door")
                self.assertAlmostEqual(hit.x,x,delta=.012)
                self.assertAlmostEqual(hit.y,y,delta=.018)

    def test_each_cargo_room_landmark_is_required(self):
        with Image.open(ROOT/"room-inside.jpg") as native:
            base=Image.fromarray(gray_view(native))
        for region in (LADDER,LETTERING,JAMBS):
            with self.subTest(zone=region):
                view=base.copy()
                ImageDraw.Draw(view).rectangle(region,fill=0)
                self.assertIsNone(cargo_door(view))

    def test_does_not_acquire_the_lift_either_turret_or_an_unrelated_doorway(self):
        for path in (ROOT/"near.jpg",ROOT/"upper-front.jpg",ROOT/"up.png",
                     TRAINING/"checkpoint-references/lower-turret.png",
                     TRAINING/"checkpoint-references/upper-turret.png",
                     TRAINING/"checkpoint-references/open-corridor.png"):
            with self.subTest(path=path.name),Image.open(path) as im:
                self.assertIsNone(cargo_door(im))


class DisconnectTests(unittest.TestCase):
    def test_open_and_collapsing_modal(self):
        with Image.open(ROOT/"room-inside.jpg") as source:
            background = source.convert("RGB").resize((960, 512))
        for filename, location in (("network-error-30028.png", (368, 195)),
                                   ("test-fixtures/network-error-collapsing.png", (310, 157))):
            with self.subTest(filename=filename), Image.open(ROOT/filename) as dialog:
                scene = background.copy()
                scene.paste(dialog, location)
                self.assertTrue(inactivity_disconnect(scene))
                self.assertTrue(inactivity_disconnect(scene.resize((1920, 1080))))

    def test_title_code_and_inactivity_reason_are_required(self):
        with Image.open(ROOT/"network-error-30028.png") as dialog:
            for blank in ((20, 1, 145, 19), (145, 2, 191, 17), (28, 26, 175, 37), (28, 46, 196, 57)):
                with self.subTest(blank=blank):
                    scene = Image.new("RGB", (960, 512))
                    partial = dialog.copy()
                    ImageDraw.Draw(partial).rectangle(blank, fill="black")
                    scene.paste(partial, (368, 195))
                    self.assertFalse(inactivity_disconnect(scene))

    def test_ordinary_cargo_red_stairs_and_turret_are_clear(self):
        for path in (ROOT/"room-inside.jpg", *sorted((TRAINING/"checkpoint-references").glob("*.png"))):
            with self.subTest(filename=path.name), Image.open(path) as scene:
                self.assertIsNone(network_error_code(scene))
