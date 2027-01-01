"""Replay the saved Perseus walkthroughs without opening the game."""
import os
import unittest
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw

import turret_checkpoints as checkpoints


HERE = Path(__file__).resolve().parent
FRAMES = Path(os.environ.get(
    "PERSEUS_FRAME_DIR", "G:/AIMate-Workspace/Datasets/Perseus-Dataset-001/frames"
))


@lru_cache(maxsize=128)
def replay(side, number, cropped=True):
    path = FRAMES / side / f"{number:08}.jpg"
    with Image.open(path) as frame:
        if cropped:
            frame = frame.crop((0, 116, 3840, 2160))
        return {hit.name: hit for hit in checkpoints.observe(frame)}


class ReferencePackage(unittest.TestCase):
    def test_inventory_covers_recognizer_and_prompt_assets(self):
        root = HERE / "checkpoint-references"
        names = (root / "required.txt").read_text(encoding="ascii").splitlines()
        expected = set(checkpoints.CHECKPOINTS) | {"enter-word", "enter-key",
                                                  "light-enter-word", "light-enter-key",
                                                  "bright-enter-word", "bright-enter-key",
                                                  "exit-seat-word", "turret-gyro-mode"}
        self.assertCountEqual(names, (f"{name}.png" for name in expected))
        for filename in names:
            with self.subTest(filename=filename), Image.open(root / filename) as image:
                image.verify()

    def test_blank_capture_is_unknown(self):
        self.assertFalse(checkpoints.observe(Image.new("RGB", (960, 540))))

    def test_nearby_prompt_tracks_boxed_f_even_at_bottom_of_view(self):
        # Real second approach on a light backrest, independent of the action template.
        with Image.open(HERE / "test-fixtures" / "seat-prompt-low.png") as source:
            patch = source.convert("RGB")
        for left,top in ((860,895), (461,320), (1220,65)):
            view = Image.new("RGB",(1920,1022),(146,131,136))
            view.paste(patch,(left,top))
            hit = checkpoints.nearby_seat_prompt(view)
            self.assertIsNotNone(hit)
            self.assertEqual(hit.name,"enter-turret")
            self.assertAlmostEqual(hit.x,(left+92)/1920,delta=.002)
            self.assertAlmostEqual(hit.y,(top+65)/1022,delta=.003)
        for box in ((25,14,163,42), (60,40,128,99), (82,50,106,80)):
            with self.subTest(box=box):
                masked = patch.copy()
                ImageDraw.Draw(masked).rectangle(box, fill=(146,131,136))
                view.paste(masked,(left,top))
                self.assertIsNone(checkpoints.nearby_seat_prompt(view))

    def test_bright_entry_prompt_over_seat_chevrons_requires_both_word_and_key(self):
        with Image.open(HERE / "test-fixtures" / "seat-prompt-chevron.png") as source:
            crop = source.convert("RGB")
        for size in (.9, 1., 1.1):
            view = Image.new("RGB", (1920,1022), (140,125,128))
            view.paste(crop.resize(tuple(round(v*size) for v in crop.size)), (810,462))
            hit = checkpoints.nearby_seat_prompt(view)
            self.assertIsNotNone(hit)
            self.assertAlmostEqual(hit.x, (810+78*size)/1920, delta=.004)
            self.assertAlmostEqual(hit.y, (462+62*size)/1022, delta=.004)
        for box in ((20,17,136,36), (54,39,103,85), (69,52,92,72)):
            partial = crop.copy()
            ImageDraw.Draw(partial).rectangle(box, fill=(140,125,128))
            view = Image.new("RGB", (1920,1022), (140,125,128))
            view.paste(partial, (810,462))
            self.assertIsNone(checkpoints.nearby_seat_prompt(view))

    def test_partial_chair_guides_pitch_even_with_arms_out_of_view(self):
        with Image.open(HERE / "checkpoint-references" / "chair-high-back.png") as ref:
            back = ref.convert("RGB")
        for offset in (260, 530):
            with self.subTest(offset=offset):
                view = Image.new("RGB", (1920,1022))
                view.paste(back, (780, offset))
                hits = {hit.name:hit for hit in checkpoints.observe(view)}
                self.assertEqual(hits["turret-seat"].reference, "chair-high-back")
                self.assertAlmostEqual(hits["turret-seat"].y, (offset+358)/1022, delta=.015)
                self.assertNotIn("enter-turret", hits)
                self.assertNotIn("lower-turret", hits)

    def test_close_frontal_chair_needs_its_shape_and_never_identifies_station(self):
        with Image.open(HERE / "checkpoint-references" / "chair-near-frontal.png") as ref:
            chair = ref.convert("RGB")
        for size in (1., 1.35):
            with self.subTest(size=size):
                view = Image.new("RGB", (1920, 1022))
                scaled = chair.resize(tuple(round(v * size) for v in chair.size))
                view.paste(scaled, (740, 330))
                hits = {hit.name: hit for hit in checkpoints.observe(view)}
                self.assertEqual(hits["turret-seat"].reference, "chair-near-frontal")
                self.assertNotIn("lower-turret", hits)
                self.assertNotIn("enter-turret", hits)
                ImageDraw.Draw(view).rectangle((740, 330, 740+scaled.width,
                                                330+round(69*size)), fill="black")
                self.assertNotIn("chair-near-frontal", [h.reference for h in checkpoints.observe(view)])

    def test_observed_midrange_chair_survives_changes_in_wall_behind_right_rail(self):
        with Image.open(HERE / "test-fixtures" / "chair-mid-frontal.jpg") as captured:
            for size in (.8, 1., 1.45):
                with self.subTest(size=size):
                    view = Image.new("RGB", (1920, 1022))
                    crop = captured.resize(tuple(round(n*size) for n in captured.size))
                    view.paste(crop, (960-crop.width//2, 990-crop.height))
                    hits = {hit.name:hit for hit in checkpoints.observe(view)}
                    self.assertEqual(hits["turret-seat"].reference, "chair-near-frontal")
                    self.assertAlmostEqual(hits["turret-seat"].x, .5, delta=.015)
                    self.assertNotIn("enter-turret", hits)
                    self.assertNotIn("lower-turret", hits)

    def test_distant_chair_stays_visible_at_approach_scales(self):
        with Image.open(HERE/"checkpoint-references"/"chair-at-threshold.png") as ref:
            chair = ref.convert("RGB")
        for scale in (1.,1.4,2.2,3.):
            with self.subTest(scale=scale):
                field = Image.new("RGB",(1600,860))
                size = tuple(round(v*scale) for v in chair.size)
                field.paste(chair.resize(size),(800-size[0]//2,430-size[1]//2))
                hits = {h.name:h for h in checkpoints.observe(field)}
                self.assertIn("turret-seat",hits)
                self.assertNotIn("enter-turret",hits)
                self.assertNotIn("lower-turret",hits)
        ImageDraw.Draw(chair).rectangle((60,63,152,136), fill="black")
        field = Image.new("RGB",(1600,860))
        field.paste(chair,(700,320))
        self.assertNotIn("turret-seat",{h.name for h in checkpoints.observe(field)})

    def test_open_lower_station_requires_its_sign_jamb_and_exposed_chair(self):
        with Image.open(HERE / "checkpoint-references" / "lower-open-door.png") as door:
            view = Image.new("RGB", (1920, 1022))
            view.paste(door, (560, 4))
        def station(frame):
            return next((hit for hit in checkpoints.observe(frame)
                         if hit.reference == "lower-open-door"), None)
        visible = station(view)
        self.assertIsNotNone(visible)
        self.assertEqual(visible.name, "lower-turret")
        self.assertAlmostEqual(visible.x, .50, delta=.02)
        for box in ((604,110,677,197), (690,40,760,211), (881,378,1023,512)):
            with self.subTest(box=box):
                partial = view.copy()
                ImageDraw.Draw(partial).rectangle(box, fill="black")
                self.assertIsNone(station(partial))

    def test_new_boarding_end_capture(self):
        with Image.open(HERE / "boarding-end-lower-deck-door.png") as frame:
            names = {hit.name for hit in checkpoints.observe(frame)}
        self.assertIn("lower-deck", names)
        self.assertNotIn("open-passage", names)

    def test_stopped_cameras_keep_a_stair_bearing_without_any_door_or_text(self):
        for filename, door_bottom, expected_x in (
                ("stair-climb-from-corridor.jpg", 230, .509),
                ("partial-station-and-stairs.jpg", 477, .528)):
            with Image.open(HERE / "test-fixtures" / filename) as frame:
                stairs = frame.convert("RGB")
            # Remove the entire landing and the signage above the first tread.
            ImageDraw.Draw(stairs).rectangle((0, 0, stairs.width, door_bottom), fill="black")
            for width in (1920, 1280):
                with self.subTest(filename=filename, width=width):
                    view = stairs.resize((width, round(stairs.height * width / stairs.width)))
                    hits = {hit.name: hit for hit in checkpoints.observe(view)}
                    self.assertTrue(hits["open-passage"].reference.startswith("corridor-stair-treads"))
                    self.assertAlmostEqual(hits["open-passage"].x, expected_x, delta=.013)
                    self.assertNotIn("lower-turret", hits)
                    self.assertNotIn("enter-turret", hits)
            # Leave both rails and surrounding walls, but remove the three steps.
            clear = (821, 234, 1120, 508) if door_bottom == 230 else (783, 485, 1308, 930)
            ImageDraw.Draw(stairs).rectangle(clear, fill="black")
            self.assertNotIn("open-passage", {hit.name for hit in checkpoints.observe(stairs)})

    def test_clipped_lower_station_needs_both_placard_and_door_lettering(self):
        with Image.open(HERE / "test-fixtures" / "partial-station-and-stairs.jpg") as captured:
            frame = captured.convert("RGB")
        hits = {hit.name: hit for hit in checkpoints.observe(frame)}
        self.assertEqual(hits["lower-turret"].reference, "lower-door-cropped-header")
        for mask in ((690,0,773,58), (849,0,973,21)):
            partial = frame.copy()
            ImageDraw.Draw(partial).rectangle(mask, fill="black")
            hits = {hit.name: hit for hit in checkpoints.observe(partial)}
            self.assertNotIn("lower-turret", hits)
            self.assertIn("open-passage", hits)


@unittest.skipUnless((FRAMES / "lower").is_dir() and (FRAMES / "upper").is_dir(),
                     "set PERSEUS_FRAME_DIR to the recorded lower/upper frame directory")
class Walkthrough(unittest.TestCase):
    def test_walk_from_closed_door_through_stair_approach(self):
        for cropped in (False, True):
            for number, name in (
                (5610, "lower-deck"), (5640, "lower-deck"), (5670, "lower-deck"),
                (5700, "lower-deck"), (5730, "lower-deck"), (5790, "open-passage"),
                (5820, "open-passage"), (5850, "open-passage"), (5880, "lower-turret"),
                (5910, "lower-turret"), (5940, "lower-turret"),
                (5970, "station-threshold"), (6000, "station-threshold"),
                (6030, "lower-turret"),
            ):
                with self.subTest(number=number, cropped=cropped):
                    hit = replay("lower", number, cropped)[name]
                    if number == 5610:
                        self.assertTrue(.59 < hit.x < .64)
                    else:
                        self.assertTrue(.40 < hit.x < .60)
                    self.assertTrue(0 < hit.y < 1)
            self.assertNotIn("open-passage", replay("lower", 5760, cropped))
            self.assertNotIn("turret-seat", replay("lower", 6060, cropped))

    def test_generic_seat_before_prompt_and_after_it_clears(self):
        for cropped in (False, True):
            for number in (6090, 6120, 6150, 6180, 6210, 6240, 6270):
                with self.subTest(number=number, cropped=cropped):
                    hits = replay("lower", number, cropped)
                    self.assertIn("turret-seat", hits)
                    if number in (6210, 6240):
                        self.assertIn("enter-turret", hits)
                    if number in (6090, 6120, 6150, 6270):
                        self.assertNotIn("enter-turret", hits)
                    self.assertNotIn("lower-seated", hits)

    def test_stairs_survive_viewpoint_change_and_need_actual_treads(self):
        # When approaching off-center the two distant walls shift relative to
        # each other. Neither wall should have to match for the stairs to steer.
        with Image.open(FRAMES / "lower" / "00005820.jpg") as source:
            frame = source.crop((0, 116, 3840, 2160))
        draw = ImageDraw.Draw(frame)
        draw.rectangle((0,0,int(.41*frame.width),frame.height), fill="black")
        draw.rectangle((int(.65*frame.width),0,frame.width,frame.height), fill="black")
        cues = {item.name:item for item in checkpoints.observe(frame)}
        self.assertIn(cues["open-passage"].reference, ("corridor-stairs", "corridor-stairs-near"))
        self.assertTrue(.48 < cues["open-passage"].x < .55)
        self.assertNotIn("lower-turret", cues)
        self.assertNotIn("enter-turret", cues)
        # Leave the red light and station door but cover the threshold/treads.
        draw.rectangle((int(.45*frame.width),int(.38*frame.height),
                        int(.58*frame.width),int(.69*frame.height)), fill="black")
        self.assertNotIn("open-passage", {h.name for h in checkpoints.observe(frame)})

    def test_boxed_f_is_required_even_with_chair_and_words_visible(self):
        with Image.open(FRAMES / "lower" / "00006240.jpg") as source:
            frame = source.crop((0, 116, 3840, 2160))
        prompt = replay("lower", 6240)["enter-turret"]
        x = round(prompt.x * frame.width)
        y = round(prompt.y * frame.height)
        draw = ImageDraw.Draw(frame)
        draw.rectangle((x - 28, y - 22, x + 28, y + 22), fill="black")
        names = {hit.name for hit in checkpoints.observe(frame)}
        self.assertIn("turret-seat", names)
        self.assertNotIn("enter-turret", names)

    def test_confirmation_after_seating(self):
        for cropped in (False, True):
            for number in (6749, 6779, 7019, 7049):
                self.assertIn("lower-seated", replay("lower", number, cropped))
            for number in (5970, 6210, 6270, 6300):
                self.assertNotIn("lower-seated", replay("lower", number, cropped))

    def test_upper_station_and_seat_never_confirm_lower(self):
        for cropped in (False, True):
            for number in (8442, 8531, 8621, 8651, 8891, 10058):
                with self.subTest(number=number, cropped=cropped):
                    hits = replay("upper", number, cropped)
                    if number in (8442, 8531, 8621, 8651):
                        self.assertIn("upper-turret", hits)
                    self.assertNotIn("lower-turret", hits)
                    self.assertNotIn("lower-seated", hits)

    def test_door_geometry_without_station_placard_cannot_confirm_lower(self):
        with Image.open(FRAMES / "lower" / "00005910.jpg") as source:
            frame = source.copy()
        # Hide the independently labelled 02 LOWER placard. Keep the door,
        # LOWER TURRET lettering, stairs and illuminated keypad visible.
        bounds = (288, 63, 313, 89)
        ImageDraw.Draw(frame).rectangle([round(v * frame.width / 720) for v in bounds],
                                        fill="black")
        names = {hit.name for hit in checkpoints.observe(frame)}
        self.assertNotIn("lower-turret", names)


if __name__ == "__main__":
    unittest.main()
