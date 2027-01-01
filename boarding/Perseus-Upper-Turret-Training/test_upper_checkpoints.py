"""Replay upper-turret landmarks from saved game pictures, without game input."""
import os
import unittest
from pathlib import Path

from PIL import Image

import upper_checkpoints as checkpoints


GUIDED = checkpoints.HERE / "guided-20270101-150633"
ORIGINAL = Path(os.environ.get(
    "PERSEUS_FRAME_DIR", "G:/AIMate-Workspace/Datasets/Perseus-Dataset-001/frames"
)) / "upper"
LOWER = checkpoints.HERE.parent / "Perseus-Lower-Turret-Training" / "test-fixtures"


def visible(path, trim=True):
    with Image.open(path) as image:
        if trim:
            image = image.crop((0,116,image.width,image.height))
        return {hit.name: hit for hit in checkpoints.observe(image)}


class UpperCheckpoints(unittest.TestCase):
    def test_deployment_inventory(self):
        refs = checkpoints.HERE / "checkpoint-references"
        manifest = (refs / "required.txt").read_text(encoding="ascii").splitlines()
        names = (checkpoints.START_LADDER, *checkpoints.VIEWS, *checkpoints.UPPER_ENTRY, "upper-entry-flash", "ladder-climb-controls")
        self.assertCountEqual(manifest, (f"{name}.png" for name in names))
        for name,view in checkpoints.VIEWS.items():
            with self.subTest(name=name), Image.open(refs / (name + ".png")) as image:
                x1,y1,x2,y2 = view.crop
                self.assertEqual(image.size, ((x2-x1)*4,(y2-y1)*4))
                for left,top,right,bottom in view.details:
                    self.assertTrue(x1 <= left < right <= x2 and y1 <= top < bottom <= y2)

    def test_featureless_frame(self):
        for color in ("black", (58,39,24)):
            self.assertEqual(checkpoints.observe(Image.new("RGB", (1280,720), color)), ())

    def test_word_and_both_phases_of_animated_seat_key(self):
        for name, y in (("upper-chair-before-prompt.jpg",None), ("upper-prompt-key.jpg",.75),
                        ("upper-prompt-lit.jpg",.61)):
            with self.subTest(name=name), Image.open(checkpoints.HERE / "test-fixtures" / name) as image:
                hit = checkpoints.upper_seat_prompt(image)
                if y is None:
                    self.assertIsNone(hit)
                else:
                    self.assertEqual(hit.name,"enter-turret")
                    self.assertAlmostEqual(hit.x,.485,delta=.012)
                    self.assertAlmostEqual(hit.y,y,delta=.014)

    def test_separate_key_or_text_does_not_authorize_entry(self):
        with Image.open(checkpoints.HERE / "test-fixtures" / "upper-prompt-key.jpg") as source:
            for hidden in ((857,712,990,740), (888,741,957,798)):
                with self.subTest(hidden=hidden):
                    image = source.copy()
                    image.paste((73,55,50),hidden)
                    self.assertIsNone(checkpoints.upper_seat_prompt(image))

    def test_ladder_is_still_ahead_after_six_forward_steps(self):
        # The live worker already removed the Stop HUD from this frame.
        path = checkpoints.HERE / "test-fixtures" / "near-cargo-ladder.jpg"
        hits = visible(path, trim=False)
        self.assertIn("ladder-base", hits)
        self.assertAlmostEqual(hits["ladder-base"].x, .452, delta=.02)
        self.assertNotIn("ladder-top", hits)

    def test_last_steps_to_ladder_from_an_angle(self):
        # The player remains on foot while the front rail moves through the
        # frame. The bearing is between the two rails at each camera angle.
        for name,x in (("near-oblique-cargo-ladder.jpg",.450),
                       ("near-oblique-off-axis.jpg",.402), ("near-oblique-centered.jpg",.498)):
            with self.subTest(name=name):
                hits = visible(checkpoints.HERE / "test-fixtures" / name, trim=False)
                self.assertEqual(set(hits), {"ladder-base"})
                self.assertIn(hits["ladder-base"].reference,
                              ("ladder-oblique-in-reach","projected-bronze-rungs"))
                self.assertAlmostEqual(hits["ladder-base"].x, x, delta=.015)

    def test_projected_ladder_bearing_at_two_distances_and_angles(self):
        for name,x in (("seven-rung-oblique.jpg",.514), ("near-oblique-centered.jpg",.50),
                       ("near-oblique-off-axis.jpg",.402)):
            with Image.open(checkpoints.HERE / "test-fixtures" / name) as image:
                for width in (960,1280,1920):
                    with self.subTest(name=name,width=width):
                        resized = image.resize((width,round(image.height*width/image.width)),
                                               Image.Resampling.BILINEAR)
                        hit = checkpoints.ladder_geometry(resized)
                        self.assertEqual(hit.reference, "projected-bronze-rungs")
                        self.assertAlmostEqual(hit.x,x,delta=.02)

    def test_projected_ladder_rejects_vents_and_straight_slats(self):
        rails = [(300,20,450,.08), (530,20,460,-.06)]
        for slopes in ((.0,.0,.0,.0),(-.3,.3,-.3,.3)):
            bars = [(415,80*i+55,170,slope) for i,slope in enumerate(slopes)]
            with self.subTest(slopes=slopes):
                self.assertIsNone(checkpoints.projected_ladder(rails,bars,960,510))
        for name in ("at-power-plant-corner.jpg","beside-open-torpedo-bay.jpg",
                     "upper-chair-before-prompt.jpg","first-catwalk-midway.jpg"):
            with self.subTest(name=name), Image.open(checkpoints.HERE / "test-fixtures" / name) as image:
                hit = checkpoints.ladder_geometry(image)
                self.assertNotEqual(hit.reference if hit else None, "projected-bronze-rungs")

    def test_close_oblique_bearing_needs_both_rails(self):
        with Image.open(checkpoints.HERE / "test-fixtures" / "near-oblique-centered.jpg") as frame:
            for left,right in ((.25,.38), (.60,.80)):
                with self.subTest(masked_side=(left,right)):
                    image = frame.copy()
                    image.paste((33,33,33),(round(frame.width*left),0,
                                             round(frame.width*right),frame.height))
                    self.assertNotIn("ladder-oblique-in-reach",
                                     [hit.reference for hit in checkpoints.observe(image)])

    def test_white_chair_tracked_between_posts_before_prompt(self):
        fixtures = checkpoints.HERE / "test-fixtures"
        for name,expected_size,expected_y in (("white-chair-through-red-door.jpg",.48,.56),
                                              ("white-chair-between-posts.jpg",.98,.66),
                                              ("upper-prompt-key.jpg",1.80,.78)):
            with self.subTest(name=name), Image.open(fixtures / name) as frame:
                chair = checkpoints.upper_chair_backrest(frame)
                self.assertEqual(chair.name,"turret-seat")
                self.assertAlmostEqual(chair.x,.51,delta=.03)
                self.assertAlmostEqual(chair.y,expected_y,delta=.03)
                self.assertAlmostEqual(chair.apparent_scale,expected_size,delta=.06)
                prompt = checkpoints.upper_seat_prompt(frame)
                self.assertEqual(prompt is not None,name == "upper-prompt-key.jpg")
        with Image.open(fixtures / "white-chair-between-posts.jpg") as frame:
            self.assertEqual({h.name for h in checkpoints.observe(frame)},{"turret-seat"})
            # The light backrest alone cannot establish an upright turret chair.
            frame = frame.copy()
            frame.paste((32,32,32),(int(.45*frame.width),int(.42*frame.height),
                                    int(.60*frame.width),int(.513*frame.height)))
            self.assertIsNone(checkpoints.upper_chair_backrest(frame))
        for name in ("upper-seated-confirmed.jpg","beside-open-torpedo-bay.jpg",
                     "first-catwalk-midway.jpg","mounted-cargo-ladder.jpg"):
            with self.subTest(name=name), Image.open(fixtures / name) as frame:
                self.assertIsNone(checkpoints.upper_chair_backrest(frame))

    def test_attached_to_ladder_looking_up_its_rungs(self):
        path = checkpoints.HERE / "test-fixtures" / "mounted-cargo-ladder.jpg"
        hits = visible(path, trim=False)
        self.assertIn("ladder-climb", hits)
        self.assertNotIn("ladder-top", hits)
        self.assertNotIn("ladder-base", hits)

    def test_ladder_controls_across_capture_sizes(self):
        for name in ("attached-ladder-controls.jpg", "lost-ladder-controls.jpg"):
            with Image.open(checkpoints.HERE / "test-fixtures" / name) as image:
                for width in (640, 960, 1440, 1920):
                    with self.subTest(name=name,width=width):
                        resized = image.resize((width, round(image.height*width/image.width)),
                                               Image.Resampling.BILINEAR)
                        hits = checkpoints.observe(resized)
                        self.assertEqual([(h.name,h.reference) for h in hits],
                                         [("ladder-climb","ladder-climb-controls")])

    def test_ladder_controls_require_the_three_mounted_actions(self):
        refs = checkpoints.HERE / "checkpoint-references"
        with Image.open(refs / "ladder-climb-controls.png") as sample:
            for rect in ((60,4,92,36), (36,36,95,70), (0,68,54,100)):
                with self.subTest(rect=rect):
                    cropped = sample.copy()
                    cropped.paste((30,25,25),rect)
                    frame = Image.new("RGB",(1920,1080))
                    frame.paste(cropped,(1728,919))
                    self.assertIsNone(checkpoints.ladder_climb_controls(frame))
        for name in ("near-cargo-ladder.jpg","first-catwalk-midway.jpg","upper-seated-confirmed.jpg"):
            with self.subTest(name=name), Image.open(checkpoints.HERE / "test-fixtures" / name) as image:
                self.assertIsNone(checkpoints.ladder_climb_controls(image))

    def test_forward_bearing_on_first_catwalk(self):
        for view in ("first-catwalk-midway.jpg","one-step-before-corner.jpg"):
            with self.subTest(view=view):
                hits = visible(checkpoints.HERE / "test-fixtures" / view, trim=False)
                self.assertIn("upper-landing", hits)
                self.assertAlmostEqual(hits["upper-landing"].x, .5, delta=.04)
                self.assertNotIn("catwalk-end", hits)

    def test_catwalk_partly_hidden_by_landing_wall(self):
        with Image.open(checkpoints.HERE / "test-fixtures" / "catwalk-beside-bronze-wall.jpg") as image:
            hits = checkpoints.observe(image)
            self.assertEqual([(h.name,h.reference) for h in hits],
                             [("upper-landing","catwalk-rails-to-panel")])
            self.assertTrue(.30 < hits[0].x < .46)
            # Leave only the distant panel visible. Its lower confidence alone
            # must not supply a walking direction.
            image = image.copy()
            image.paste((55,40,30),(0,round(.54*image.height),image.width,image.height))
            hit = checkpoints.power_plant_panel(image)
            self.assertIsNone(hit)

    def test_landing_wall_seams_after_dismount_and_brown_ladder_negatives(self):
        landed = visible(checkpoints.HERE / "test-fixtures" / "crest-seams-on-foot.jpg", trim=False)
        self.assertEqual(landed["ladder-top"].reference,"crest-panel-seams")
        for name in ("mounted-cargo-ladder.jpg","near-oblique-cargo-ladder.jpg","near-cargo-ladder.jpg"):
            with self.subTest(name=name), Image.open(checkpoints.HERE / "test-fixtures" / name) as image:
                self.assertIsNone(checkpoints.bronze_crest(image))

    def test_power_plant_turn_requires_near_wall_when_other_landmarks_leave_frame(self):
        for name,tag in (("power-plant-ahead-oblique.jpg","upper-landing"),
                         ("one-step-before-corner.jpg","upper-landing"),
                         ("at-power-plant-corner.jpg","catwalk-end"),
                         ("power-plant-cropped-at-corner.jpg","catwalk-end")):
            with self.subTest(name=name), Image.open(checkpoints.HERE / "test-fixtures" / name) as image:
                groove = checkpoints.power_plant_grooves(image)
                self.assertEqual(groove.name,tag)
                self.assertEqual(set(h.name for h in checkpoints.observe(image)),{tag})
                self.assertEqual(groove.apparent_scale >= checkpoints.corner_scale(groove.reference),
                                 tag == "catwalk-end")
        for name in ("beside-open-torpedo-bay.jpg","upper-chair-before-prompt.jpg",
                     "crest-seams-on-foot.jpg","near-oblique-cargo-ladder.jpg"):
            with self.subTest(name=name), Image.open(checkpoints.HERE / "test-fixtures" / name) as image:
                self.assertIsNone(checkpoints.power_plant_grooves(image))

    @unittest.skipUnless(GUIDED.is_dir(),"guided recording unavailable")
    def test_far_blue_panel_moves_from_approach_to_turn(self):
        for number,expected in ((40,"upper-landing"),(41,"upper-landing"),(47,None),(79,None)):
            with self.subTest(frame=number), Image.open(GUIDED / f"view-{number:04}.jpg") as frame:
                panel = checkpoints.power_plant_panel(frame)
                self.assertEqual(panel.name if panel else None,expected)

    def test_confirmed_second_turn_at_power_plant_wall(self):
        hits = visible(checkpoints.HERE / "test-fixtures" / "at-power-plant-corner.jpg", trim=False)
        self.assertIn("catwalk-end", hits)
        self.assertNotIn("side-walkway", hits)

    @unittest.skipUnless(GUIDED.is_dir(),"guided game recording unavailable")
    def test_guided_route(self):
        # Each tuple lists a bearing and the portion of the frame it should guide toward.
        sequence = (
            (3,"ladder-base",.24,.36), (10,"ladder-base",.2,.34),
            (22,"ladder-base",.46,.58), (24,"ladder-climb",.4,.6),
            (26,"ladder-climb",.3,.65), (27,"ladder-climb",.3,.65), (28,"ladder-top",.2,.65),
            (37,"upper-landing",.39,.52), (39,"upper-landing",.39,.52),
            (42,"catwalk-end",.32,.55),
            (43,"side-walkway",.2,.4), (46,"side-walkway",.2,.4),
            (47,"torpedo-turn",.56,.72), (49,"torpedo-bay",.35,.5),
            (51,"turret-corridor",.4,.58), (54,"turret-corridor",.4,.58),
            (55,"upper-turret",.35,.57), (56,"turret-seat",.4,.58),
            (60,"enter-turret",.4,.56), (81,"upper-seated",.4,.6),
        )
        for frame,tag,left,right in sequence:
            with self.subTest(frame=frame,tag=tag):
                hits = visible(GUIDED / f"view-{frame:04}.jpg")
                self.assertIn(tag,hits)
                self.assertTrue(left < hits[tag].x < right, hits[tag])
                self.assertNotIn("lower-turret",hits)
                self.assertNotIn("wrong-door",hits)

    @unittest.skipUnless(GUIDED.is_dir(),"guided game recording unavailable")
    def test_walkway_end_and_seat_animation_are_not_completion(self):
        for frame,unwanted in ((14,"ladder-base"), (16,"ladder-base"),
                               (35,"catwalk-end"), (41,"catwalk-end"), (42,"torpedo-bay"),
                               (60,"upper-seated"), (66,"upper-seated"), (72,"upper-seated")):
            with self.subTest(frame=frame,tag=unwanted):
                self.assertNotIn(unwanted,visible(GUIDED / f"view-{frame:04}.jpg"))

    @unittest.skipUnless(ORIGINAL.is_dir(),"original gameplay dataset unavailable")
    def test_independent_recording(self):
        for frame,expected in ((5299,"ladder-base"),(8053,"upper-landing"),(8082,"catwalk-end"),
                               (8172,"torpedo-bay"),(8352,"turret-corridor"),
                               (8651,"upper-turret"),(8831,"turret-seat"),
                               (8891,"enter-turret"),(6885,"wrong-door"),
                               (6915,"wrong-door"),(6167,"wrong-door")):
            with self.subTest(frame=frame):
                hits = visible(ORIGINAL / f"{frame:08}.jpg")
                self.assertIn(expected,hits)
                if expected == "wrong-door":
                    self.assertFalse(set(hits) & {"torpedo-bay","upper-turret","side-walkway"})

    @unittest.skipUnless(LOWER.is_dir(),"lower gameplay test pictures unavailable")
    def test_lower_station_is_distinguishable(self):
        lower_seated = visible(LOWER / "lower-seated-cockpit.jpg",trim=False)
        self.assertIn("turret-controls",lower_seated)
        self.assertNotIn("upper-seated",lower_seated)
        lower_door = visible(LOWER / "partial-station-and-stairs.jpg",trim=False)
        self.assertIn("lower-turret",lower_door)
        self.assertNotIn("upper-turret",lower_door)


if __name__ == "__main__":
    unittest.main()
