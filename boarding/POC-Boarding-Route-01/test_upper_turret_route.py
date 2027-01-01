from contextlib import ExitStack
from functools import lru_cache
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

import approach_demo
import lower_turret_route as shared
import upper_turret_route as route
from upper_checkpoints import Landmark


class UpperTurretRouteTests(TestCase):
    def test_downward_lower_deck_start_first_looks_up_and_left_at_the_ladder(self):
        run = Mock()
        run.upper_station_resume = None
        run.port.pulse.side_effect = route.Halt("captured first input")
        guide = route.TRAINING / "guided-20270101-150633"
        with Image.open(route.TRAINING/"test-fixtures"/"pitched-down-lower-deck-start.jpg") as start, \
             Image.open(guide/"view-0035.jpg") as catwalk, Image.open(guide/"view-0055.jpg") as turret:
            for different in (catwalk, turret):
                self.assertIsNone(route.upper_checkpoints.start_ladder(different))

            def refresh(_run, _stream, _before, check_frame):
                self.assertTrue(check_frame(start))
                self.assertFalse(check_frame(catwalk))
                return 2.

            with patch.object(route, "live", return_value=(1., start)), \
                 patch.object(route, "refreshed", side_effect=refresh), self.assertRaisesRegex(route.Halt, "first input"):
                route.navigate(run, None)
            run.port.pulse.assert_called_once_with("aim", 2., -200, -105)

    def test_signed_room_steps_into_reach_before_first_f_and_stops_input_on_entry(self):
        fixtures = route.TRAINING / "test-fixtures"
        with ExitStack() as stack:
            def picture(path):
                return stack.enter_context(Image.open(path))

            sign = picture(route.TRAINING / "guided-20270101-150633" / "view-0055.jpg")
            sign.thumbnail((1920,1080))
            start = sign.crop((0,58,*sign.size))
            near = picture(fixtures / "upper-chair-before-prompt.jpg")
            prompt = picture(fixtures / "upper-prompt-lit.jpg")
            occupied = picture(fixtures / "upper-seated-confirmed.jpg")
            self.assertIsNone(route.upper_seat_prompt(near))
            self.assertIsNone(route.landmark("start", near))
            chair = route.landmark("upper station", near)
            self.assertTrue(route.close_chair(chair))
            self.assertFalse(route.waiting_at_upper_chair(near, near, chair))
            self.assertTrue(route.waiting_at_upper_chair(near, near, chair, .95))
            self.assertFalse(route.waiting_at_upper_chair(near, occupied, chair))
            self.assertFalse(route.waiting_at_upper_chair(near, start, chair))
            # Exercise the same chair at the recorded entry distance without adding an F prompt.
            w, h = near.size
            larger = near.resize((round(w*1.35), round(h*1.35)), Image.Resampling.BICUBIC)
            x, y = (larger.width-w)//2, (larger.height-h)//2
            within_reach = near.copy()
            within_reach.paste(larger.crop((x+w//4, y, x+3*w//4, y+h)), (w//4, 0))
            self.assertIsNone(route.upper_seat_prompt(within_reach))
            for destination, accepted in ((prompt, 1), (prompt, 2), (within_reach, 1)):
                with self.subTest(prompt=destination is prompt, accepted=accepted), ExitStack() as replay:
                    current = start
                    actions = []
                    run = Mock()
                    run.port.last_pulse = (220, True)
                    run.port.cancel.wait.return_value = False
                    run.upper_station_resume = None

                    def pulse(command, _, *args):
                        nonlocal current
                        if current is start:
                            self.assertNotEqual(command, "F")
                            current = near
                            return
                        actions.append(command)
                        if command == "F":
                            if actions.count("F") == accepted:
                                current = occupied
                        elif command == "W" and current is near:
                            self.assertEqual(run.port.walk_seconds, .22)
                            current = destination
                        else:
                            self.fail(f"unexpected input {command}")

                    def refresh(_run, _stream, before, check_frame):
                        self.assertTrue(check_frame(current))
                        return 1.

                    run.port.pulse.side_effect = pulse
                    for module in (route, shared):
                        replay.enter_context(patch.object(module, "live", side_effect=lambda *_: (1.,current)))
                        replay.enter_context(patch.object(module, "refreshed", side_effect=refresh))
                    route.navigate(run, None)
                    self.assertEqual(actions, ["W"] + ["F"] * accepted)
                    run.log.assert_called_with("COMPLETE", "I have boarded the upper turret, Captain.")

    def test_missing_passage_surveys_on_foot_and_stops_before_walking_again(self):
        run = Mock()
        run.port.cancel.wait.return_value = False
        frame = Image.new('RGB', (960, 512))
        bridge = Landmark('upper-landing', .5, .5, 1., 'walkway-center')
        for on_foot in (True, False):
            with self.subTest(on_foot=on_foot), ExitStack() as stack:
                run.reset_mock()
                stack.enter_context(patch.object(route, 'landmark', side_effect=[bridge, bridge] + [None]*12))
                stack.enter_context(patch.object(route, 'live', return_value=(1., frame)))
                stack.enter_context(patch.object(route, 'refreshed', return_value=2.))
                stack.enter_context(patch.object(route, 'on_foot', return_value=on_foot))
                stack.enter_context(patch.object(route, 'save_view'))
                walk = stack.enter_context(patch.object(route, 'walk'))
                with self.assertRaisesRegex(route.Halt, 'Lost the visual landmark during catwalk'):
                    route.navigate(run, None)
                walk.assert_called_once()
                self.assertEqual([c.args for c in run.port.pulse.call_args_list],
                                 [('aim', 2., yaw, 0) for yaw in (-115, 230, -115)] if on_foot else [])

    def test_live_chair_key_pulses_during_entry_and_retries_until_seated(self):
        fixtures = route.TRAINING / "test-fixtures"
        with ExitStack() as stack:
            def open_picture(path):
                return stack.enter_context(Image.open(path))

            sign = open_picture(route.TRAINING / "guided-20270101-150633" / "view-0055.jpg")
            sign.thumbnail((1920,1080))
            current = sign.crop((0,58,*sign.size))
            outline = open_picture(fixtures / "upper-prompt-key.jpg")
            flash = open_picture(fixtures / "upper-chair-flashing-key.jpg")
            occupied = open_picture(fixtures / "upper-seated-confirmed.jpg")
            taps = []
            dispatch_views = []
            run = Mock()
            run.port.cancel.wait.return_value = False
            run.upper_station_resume = None

            def pulse(command, _, *args):
                nonlocal current
                if command == "F":
                    taps.append(command)
                    # The first F is ignored. The next accepted F changes the scene.
                    current = flash if len(taps) == 1 else occupied
                else:
                    self.assertFalse(taps)
                    current = outline

            def refresh(_run, _stream, before, check_frame):
                if before is outline or before is flash:
                    fresh = flash if before is outline else outline
                    dispatch_views.append(fresh)
                    self.assertFalse(check_frame(occupied))
                else:
                    fresh = before
                self.assertTrue(check_frame(fresh))
                return 2.

            run.port.pulse.side_effect = pulse
            for module in (route, shared):
                stack.enter_context(patch.object(module, "live", side_effect=lambda *_: (1.,current)))
                stack.enter_context(patch.object(module, "refreshed", side_effect=refresh))
            route.navigate(run, None)
            self.assertEqual(taps,["F","F"])
            self.assertEqual(dispatch_views,[flash,outline])
            run.log.assert_called_with("COMPLETE","I have boarded the upper turret, Captain.")

    def test_upper_station_resume_verifies_numbered_sign_window_age_and_cabin(self):
        recording = route.TRAINING / "guided-20270101-150633"
        with TemporaryDirectory() as directory:
            previous = Path(directory)
            with Image.open(recording / "view-0055.jpg") as sign:
                sign.thumbnail((1920,1080))
                sign.save(previous / "turret-01-sign.jpg")
            with Image.open(recording / "view-0061.jpg") as chair:
                chair.thumbnail((1920,1080))
                frame = chair.crop((0,58,*chair.size))
            frame.save(previous / "upper-turret-landmark-lost.jpg")
            records = [("START", "game=321, passive HUD=456"),
                       ("STAGE", "TURRET 01 UPPER confirmed. Approach its automatic door and chair"),
                       ("HALTED", "Halt: Lost the visual landmark during upper station"), ("END", "Released")]

            def write(age):
                (previous / "attempts.jsonl").write_text("\n".join(json.dumps(
                    {"event": event, "detail": detail, "at": time.time()-age}) for event,detail in records))

            def resume(hwnd, current):
                return route.same_station_after_stop(previous, hwnd, current,
                    upper_sign=lambda saved: any(h.name == "upper-turret" for h in route.observe(saved)))

            write(5)
            self.assertTrue(resume(321, frame))
            self.assertFalse(resume(123, frame))
            changed = frame.copy()
            changed.paste("black", (round(.74*frame.width), 0, frame.width, frame.height))
            self.assertFalse(resume(321, changed))
            write(605)
            self.assertFalse(resume(321, frame))
            write(5)
            frame.save(previous / "turret-01-sign.jpg")
            self.assertFalse(resume(321, frame))

    def test_open_torpedo_bay_beside_walkway_starts_right_turn(self):
        with Image.open(route.TRAINING / "test-fixtures" / "beside-open-torpedo-bay.jpg") as frame:
            visible = route.observe(frame)
        for stage in ("start", "side walkway"):
            with self.subTest(stage=stage):
                hit = route.select(stage, visible)
                self.assertIsNotNone(hit)
                self.assertEqual(route.STAGE_FOR[hit.name][0], "turn right")
                self.assertGreater(hit.x, .8)

    def test_walkway_center_tracks_forward_but_rejects_a_different_room(self):
        recording = route.TRAINING / "guided-20270101-150633"
        with Image.open(recording / "view-0035.jpg") as start:
            confirmed = route.landmark("catwalk", start)
            anchor = (route.walkway_image(start), confirmed)
        with Image.open(recording / "view-0039.jpg") as advanced:
            tracked = route.track_walkway(anchor, advanced)
            self.assertIsNotNone(tracked)
            self.assertAlmostEqual(tracked.x, confirmed.x, delta=.02)
        with Image.open(recording / "view-0057.jpg") as station:
            self.assertIsNone(route.track_walkway(anchor, station))

    def test_registered_end_wall_growth_turns_only_after_the_near_forward_step(self):
        fixtures = route.TRAINING / "test-fixtures"
        run = Mock()
        run.upper_station_resume = None
        run.port.last_pulse = (180, True)
        run.port.cancel.wait.return_value = False
        run.navigation_heading.return_value = 90.
        with Image.open(fixtures / "power-plant-ahead-oblique.jpg") as approaching, \
             Image.open(fixtures / "power-plant-cropped-at-corner.jpg") as corner, \
             Image.open(fixtures / "crest-seams-on-foot.jpg") as other:
            active = approaching
            hit = route.landmark("catwalk", approaching)
            anchor = (route.walkway_image(approaching), hit)
            self.assertIsNone(route.expanded_end_wall(anchor, approaching))
            self.assertIsNone(route.expanded_end_wall(anchor, other))
            wall = route.expanded_end_wall(anchor, corner)
            self.assertEqual(wall.name, "catwalk-end")
            self.assertIsNone(route.select("side walkway", (wall,)))
            inputs = []
            def pulse(command, stamp, dx=0, dy=0):
                nonlocal active
                inputs.append(command)
                if command == "W":
                    self.assertEqual(run.port.walk_seconds, .18)
                    active = corner
                else:
                    self.assertLess(dx, 0)
                    raise route.Halt("recorded corner turn")

            detect = route.observe
            run.port.pulse.side_effect = pulse
            with patch.object(route, "observe", side_effect=lambda f: () if f is corner else detect(f)), \
                 patch.object(route, "live", side_effect=lambda *_: (1.,active)), \
                 patch.object(route, "refreshed", return_value=2.):
                with self.assertRaisesRegex(route.Halt, "recorded corner turn"):
                    route.navigate(run, None)
            self.assertEqual(inputs, ["W", "aim"])

    def test_wall_contact_after_catwalk_progress_counts_as_corner(self):
        recording = route.TRAINING / "guided-20270101-150633"
        fixtures = route.TRAINING / "test-fixtures"
        run = Mock()
        run.upper_station_resume = None
        run.port.cancel.wait.return_value = False
        run.port.last_pulse = (180, True)
        run.navigation_heading.return_value = 90.
        with Image.open(recording / "view-0035.jpg") as bridge, \
             Image.open(fixtures / "power-plant-ahead-oblique.jpg") as wall:
            current = bridge
            inputs = []
            def pulse(command, stamp, dx=0, dy=0):
                nonlocal current
                inputs.append(command)
                if command == "W":
                    if current is wall:
                        self.assertEqual(run.port.walk_seconds, .18)
                    current = wall
                else:
                    self.assertLess(dx, 0)
                    raise route.Halt("turned at confirmed contact")
            run.port.pulse.side_effect = pulse
            with patch.object(route,"live",side_effect=lambda *_: (1.,current)), \
                 patch.object(route,"refreshed",return_value=2.):
                with self.assertRaisesRegex(route.Halt, "turned at confirmed contact"):
                    route.navigate(run, None)
            self.assertEqual(inputs, ["W","W","W","aim"])

    def test_quarter_turns_measure_compass_across_north(self):
        run = Mock()
        run.port.cancel.wait.return_value = False
        run.navigation_heading.side_effect = lambda: angle

        def turn(command, stamp, dx, dy):
            nonlocal angle
            self.assertEqual((command, dy), ("aim", 0))
            self.assertGreater(dx*direction, 0)
            angle = (angle + dx / 20.) % 360

        run.port.pulse.side_effect = turn
        frame = Image.new("RGB", (960, 512))
        with patch.object(route, "live", return_value=(1., frame)), \
             patch.object(route, "refreshed", return_value=2.):
            for direction, origin, goal, stage in ((-1, 5., 275., "turn at end"),
                                                     (1, 275., 5., "turn right")):
                with self.subTest(stage=stage):
                    angle = origin
                    route.quarter_turn(run, None, stage, direction)
                    self.assertAlmostEqual((angle - goal + 180) % 360 - 180, 0., delta=4.)

    def test_oblique_passage_does_not_end_uncalibrated_landing_turn_early(self):
        run = Mock()
        run.navigation_heading.return_value = None
        run.port.cancel.wait.return_value = False
        off_axis = Landmark("upper-landing", .32, .5, 1., "walkway-far-posts")
        frame = Image.new("RGB", (320,180))
        with patch.object(route,"live",return_value=(1.,frame)), \
             patch.object(route,"observe",return_value=(off_axis,)), \
             patch.object(route,"refreshed",return_value=2.):
            self.assertTrue(route.quarter_turn(run, None, "turn left", -1))
        self.assertEqual([entry.args[2] for entry in run.port.pulse.call_args_list], [-400]*4)

    def test_obscured_walkway_after_quarter_turn_looks_left_before_walking(self):
        recording = route.TRAINING / "guided-20270101-150633"
        run = Mock()
        run.upper_station_resume = None
        run.port.cancel.wait.return_value = False
        with Image.open(recording / "view-0028.jpg") as dismounted, \
             Image.open(route.TRAINING / "test-fixtures" / "catwalk-beside-bronze-wall.jpg") as obscured, \
             Image.open(recording / "view-0035.jpg") as walkway:
            current = dismounted
            inputs = []
            def quarter(*args, **kwargs):
                nonlocal current
                current = obscured
                return True

            def pulse(command, stamp, dx=0, dy=0):
                nonlocal current
                inputs.append((command, dx))
                if command == "aim":
                    self.assertEqual(dy, 0)
                    current = walkway
                else:
                    raise route.Halt("walkway recovered")

            def refresh(_run, _stream, frame, check_frame):
                self.assertTrue(check_frame(frame))
                return 2.

            detect = route.observe
            run.port.pulse.side_effect = pulse
            with patch.object(route,"quarter_turn",side_effect=quarter), \
                 patch.object(route,"observe",side_effect=lambda f: () if f is obscured else detect(f)), \
                 patch.object(route,"live",side_effect=lambda *_: (1., current)), \
                 patch.object(route,"refreshed",side_effect=refresh):
                with self.assertRaisesRegex(route.Halt, "walkway recovered"):
                    route.navigate(run, None)
            self.assertEqual(inputs, [("aim",-150), ("W",0)])

    def test_sidestep_after_first_turn_is_checked_once_before_walking(self):
        from dataclasses import replace
        from PIL import ImageOps

        guided = route.TRAINING / "guided-20270101-150633"
        with Image.open(guided / "view-0028.jpg") as landing, \
             Image.open(route.TRAINING / "test-fixtures" / "catwalk-beside-bronze-wall.jpg") as obstructed, \
             Image.open(guided / "view-0035.jpg") as clear:
            rail = route.landmark("turn left", obstructed)
            self.assertEqual(route.passage_sidestep(obstructed, rail), "A")
            self.assertEqual(route.passage_sidestep(ImageOps.mirror(obstructed),
                                                   replace(rail, x=1-rail.x)), "D")
            self.assertIsNone(route.passage_sidestep(landing, rail))
            self.assertIsNone(route.passage_sidestep(clear, rail))
            self.assertIsNone(route.passage_sidestep(obstructed, replace(rail, x=.51)))

            current = landing
            run = Mock()
            run.upper_station_resume = None
            run.port.cancel.wait.return_value = False
            commands = []

            def turn(*args, **kwargs):
                nonlocal current
                current = obstructed
                commands.append("turn")
                return True

            def pulse(command, stamp, *args):
                nonlocal current
                commands.append(command)
                if command == "aim":
                    current = clear
                elif command == "W":
                    raise route.Halt("walked on the catwalk")

            def refresh(_run, _stream, frame, check_frame):
                self.assertTrue(check_frame(frame))
                if commands == ["turn"]:
                    self.assertFalse(check_frame(landing))
                    self.assertFalse(check_frame(clear))
                return 2.

            run.port.pulse.side_effect = pulse
            with patch.object(route, "quarter_turn", side_effect=turn), \
                 patch.object(route, "live", side_effect=lambda *_: (1., current)), \
                 patch.object(route, "refreshed", side_effect=refresh):
                with self.assertRaisesRegex(route.Halt, "walked on the catwalk"):
                    route.navigate(run, None)
            self.assertEqual(commands, ["turn", "A", "aim", "W"])

    def test_corner_scan_checks_on_foot_then_faces_the_second_walkway(self):
        recording = route.TRAINING / "guided-20270101-150633"
        run = Mock()
        run.port.cancel.wait.return_value = False
        run.upper_station_resume = None
        with Image.open(recording / "view-0042.jpg") as wall, \
             Image.open(approach_demo.ROOT / "test-fixtures" / "second-walkway-start.jpg") as obscured, \
             Image.open(recording / "view-0047.jpg") as centered:
            current = wall
            inputs = []
            def quarter(_run, _stream, stage, direction, **_):
                nonlocal current
                self.assertEqual((stage,direction), ("turn at end",-1))
                current = obscured
                return True
            def pulse(command, stamp, dx=0, dy=0):
                nonlocal current
                inputs.append((command,dx,dy))
                if command == "aim":
                    current = centered
                else:
                    raise route.Halt("second walkway recovered")
            def refresh(_run,_stream,frame,check_frame):
                self.assertTrue(check_frame(frame))
                return 2.
            see = route.landmark
            run.port.pulse.side_effect = pulse
            with patch.object(route, "quarter_turn", side_effect=quarter), \
                 patch.object(route, "landmark", side_effect=lambda stage,f,*args:
                              None if f is obscured else see(stage,f,*args)), \
                 patch.object(route, "live", side_effect=lambda *_: (1.,current)), \
                 patch.object(route, "refreshed", side_effect=refresh):
                with self.assertRaisesRegex(route.Halt, "second walkway recovered"):
                    route.navigate(run,None)
            self.assertEqual(inputs, [("aim",150,0),("W",0,0)])

    def test_right_turn_rechecks_both_sides_and_returns_to_the_door_heading(self):
        run = Mock()
        run.upper_station_resume = None
        run.port.cancel.wait.return_value = False
        beside = Landmark("torpedo-turn", .5, .5, 1., "beside-hatch")
        frame = Image.new("RGB", (640, 360))
        def find(stage, *_):
            return beside if stage == "start" else None

        with patch.object(route, "landmark", side_effect=find), \
             patch.object(route, "live", return_value=(1., frame)), \
             patch.object(route, "quarter_turn", return_value=True), \
             patch.object(route, "on_foot", return_value=True), \
             patch.object(route, "ladder_climb_controls", return_value=None), \
             patch.object(route, "save_view"), patch.object(route, "refreshed", return_value=2.):
            with self.assertRaisesRegex(route.Halt, "Lost the visual landmark during turn right"):
                route.navigate(run, None)
        headings = [c.args[2] for c in run.port.pulse.call_args_list]
        self.assertEqual(headings, [-150, -135, 430, 130, -275])
        self.assertEqual(sum(headings), 0)

    def test_right_turn_stops_on_the_centered_closed_door(self):
        run = Mock()
        run.port.cancel.wait.return_value = False
        run.navigation_heading.return_value = 0.
        frame = Image.new("RGB", (640, 360))
        right = Landmark("torpedo-bay", .714, .55, 1.17, "closed-torpedo-bay")
        center = Landmark("torpedo-bay", .493, .54, 1., "closed-torpedo-bay")
        with patch.object(route, "live", return_value=(1., frame)), \
             patch.object(route, "second_passage_landmark", side_effect=[right, center]), \
             patch.object(route, "refreshed", return_value=2.):
            self.assertTrue(route.quarter_turn(run, None, "turn right", 1))
        self.assertEqual([c.args for c in run.port.pulse.call_args_list], [("aim", 2., 400, 0)]*2)

    def test_strafe_to_front_of_closed_door_then_walk_without_turning(self):
        beside = Landmark("torpedo-turn", .5, .5, 1., "beside-hatch")
        frame = Image.new("RGB", (640, 360))
        other = Image.new("RGB", (640, 360))
        for direction, key in ((-1, "A"), (1, "D")):
            with self.subTest(key=key), ExitStack() as stack:
                run = Mock()
                run.upper_station_resume = None
                run.port.cancel.wait.return_value = False
                keys = []
                def locate(stage, *_):
                    if stage == "start":
                        return beside
                    offset = (.16, .09, .02)[len(keys)]
                    return Landmark("torpedo-bay", .5 + direction*offset, .50, 1., "closed-torpedo-bay")

                def recheck(_run, _stream, captured, check_frame):
                    self.assertTrue(check_frame(captured))
                    self.assertFalse(check_frame(other))
                    return 2.

                def pulse(action, stamp):
                    self.assertEqual(action, key)
                    keys.append(action)

                run.port.pulse.side_effect = pulse
                stack.enter_context(patch.object(route, "landmark", side_effect=locate))
                stack.enter_context(patch.object(route, "quarter_turn", return_value=True))
                stack.enter_context(patch.object(route, "live", return_value=(1., frame)))
                stack.enter_context(patch.object(route, "refreshed", side_effect=recheck))
                stack.enter_context(patch.object(route, "on_foot", return_value=True))
                stack.enter_context(patch.object(route.second_passage, "torpedo_door_sidestep",
                                                 side_effect=lambda f,_: key if f is frame else None))
                stack.enter_context(patch.object(route, "same_closed_door", side_effect=lambda f,_: f is frame))
                walk = stack.enter_context(patch.object(route, "walk", side_effect=route.Halt("door approach")))
                with self.assertRaisesRegex(route.Halt, "door approach"):
                    route.navigate(run, None)
                self.assertEqual(keys, [key, key])
                walk.assert_called_once()

    def test_keep_approaching_closed_torpedo_bay_until_open_corridor_appears(self):
        run = Mock()
        run.upper_station_resume = None
        run.port.cancel.wait.return_value = False
        frame = Image.new("RGB", (640, 360))
        beside = Landmark("torpedo-turn", .5, .5, 1., "beside-hatch")
        shut = Landmark("torpedo-bay", .5, .5, 1., "closed-torpedo-bay")
        near = Landmark("torpedo-bay", .51, .54, 2.2, "closed-torpedo-bay")
        corridor = Landmark("turret-corridor", .5, .5, 1., "red-passage")
        observations = iter((near, near, None, None, corridor, corridor))
        def find(stage, *_):
            if stage == "start":
                return beside
            if stage == "turn right":
                return shut
            return next(observations)

        with patch.object(route, "landmark", side_effect=find), \
             patch.object(route, "live", return_value=(1., frame)), \
             patch.object(route, "quarter_turn", return_value=True), \
             patch.object(route, "refreshed", return_value=2.), \
             patch.object(route, "save_view") as saved, \
             patch.object(route, "walk", side_effect=[None, None, route.Halt("walking through")]) as walk:
            with self.assertRaisesRegex(route.Halt, "walking through"):
                route.navigate(run, None)
        self.assertEqual([c.args[-1] for c in walk.call_args_list], [.78, .28, route.WALK_SECONDS["turret-corridor"]])
        self.assertEqual([c.args[-1] for c in saved.call_args_list], ["torpedo-bay-closed.jpg", "torpedo-bay-open.jpg"])
        self.assertEqual([c.args[0] for c in run.log.call_args_list if c.args[0].startswith("DOOR")],
                         ["DOOR STEP", "DOOR STEP", "DOOR OPEN"])
        self.assertEqual(sum(c.args == (.15,) for c in run.port.cancel.wait.call_args_list), 2)
        run.port.pulse.assert_not_called()

    def test_closed_door_motion_requires_fresh_matching_on_foot_door(self):
        fixtures = approach_demo.ROOT / "test-fixtures"
        with Image.open(fixtures / "closed-torpedo-left.jpg") as left, \
             Image.open(fixtures / "closed-torpedo-right.jpg") as right, \
             Image.open(fixtures / "second-corridor-oblique.jpg") as open_door:
            hit = route.second_passage_landmark("torpedo bay", left)
            self.assertIsNotNone(hit)
            self.assertTrue(route.same_closed_door(left, hit))
            self.assertFalse(route.same_closed_door(right, hit))
            self.assertFalse(route.same_closed_door(open_door, hit))
            with patch.object(route, "on_foot", return_value=False):
                self.assertFalse(route.same_closed_door(left, hit))

    def test_face_hatch_from_the_grating_one_stride_before_the_pressure_plate(self):
        run = Mock()
        run.port.cancel.wait.return_value = False
        run.upper_station_resume = None
        frame = Image.new("RGB", (640, 360))
        grating = Landmark("side-walkway", .50, .52, 1.44, "side-grating")
        too_far = Landmark("side-walkway", .46, .52, .637, "beside-hatch")
        alongside = Landmark("side-walkway", .46, .52, .704, "beside-hatch")
        with patch.object(route, "live", return_value=(1., frame)), \
             patch.object(route, "landmark", side_effect=[grating]*2 + [too_far]*2 + [alongside]*2), \
             patch.object(route, "refreshed", return_value=2.), \
             patch.object(route, "walk") as walk, \
             patch.object(route, "quarter_turn", side_effect=route.Halt("facing door")) as turn:
            with self.assertRaisesRegex(route.Halt, "facing door"):
                route.navigate(run, None)
        self.assertEqual(walk.call_count, 2)
        self.assertEqual(turn.call_args.args[2:4], ("turn right", 1))

    def test_restart_from_identified_landmark_on_either_side_of_climb_and_turn(self):
        recording = route.TRAINING / "guided-20270101-150633"
        for number, stage in ((25, "climb"), (28, "turn left"), (35, "catwalk"),
                              (41, "catwalk"), (42, "turn at end"), (46, "side walkway"),
                              (47, "side walkway"), (48, "turn right"),
                              (49, "torpedo bay"), (52, "corridor"), (55, "upper station")):
            with self.subTest(frame=number), Image.open(recording / f"view-{number:04}.jpg") as frame:
                start = route.landmark("start", frame)
                self.assertIsNotNone(start)
                self.assertEqual(route.STAGE_FOR[start.name][0], stage)
        for number in (61, 80):
            with self.subTest(frame=number), Image.open(recording / f"view-{number:04}.jpg") as frame:
                self.assertIsNone(route.landmark("start", frame))

    def test_30013_modal_releases_route_before_any_input(self):
        frame = Image.new("RGB", (960, 512))
        with Image.open(approach_demo.ROOT / "network-error-30013.png") as modal:
            frame.paste(modal, (369,195))
        run = Mock()
        with patch.object(route, "live", return_value=(1., frame)):
            with self.assertRaisesRegex(route.Halt, "Star Citizen network error 30013"):
                route.navigate(run, None)
        run.port.pulse.assert_not_called()

    def test_unsigned_chair_and_wrong_door_cannot_trigger_entry(self):
        def hit(name):
            return Landmark(name, .5, .5, 1., name)
        for stage in route.TARGETS:
            if stage != "upper station":
                self.assertIsNone(route.select(stage, (hit("enter-turret"), hit("turret-seat"))))
            self.assertIsNone(route.select(stage, (hit("wrong-door"), hit("enter-turret"))))
            with self.assertRaisesRegex(route.Halt, "02 LOWER"):
                route.select(stage, (hit("lower-turret"), hit("upper-turret")))

    def test_frozen_ladder_stops_after_bounded_forward_steps(self):
        run = Mock()
        run.port.cancel.wait.return_value = False
        run.port.last_pulse = (380, True)
        frame = Image.new("L", (320, 180), 140)
        with patch.object(route, "live", return_value=(1., frame)), \
             patch.object(route, "observe", return_value=(Landmark("ladder-base", .5, .5, 1., "test"),)), \
             patch.object(route, "refreshed", return_value=2.):
            with self.assertRaisesRegex(route.Halt, "no visible movement"):
                route.navigate(run, None)
        self.assertEqual([entry.args[0] for entry in run.port.pulse.call_args_list], ["W"] * 4)

    def test_mounted_ladder_keeps_climbing_when_visible_rungs_shift(self):
        frame = Image.new("L", (320, 180), 140)
        run = Mock()
        # Stop the simulated run at the first dispatched input.
        run.port.pulse.side_effect = route.Halt("captured pulse")
        seen = [Landmark("ladder-climb", .48, .28, 1., "mounted"),
                Landmark("ladder-climb", .62, .49, 1., "mounted")]
        with patch.object(route, "live", return_value=(1., frame)), \
             patch.object(route, "landmark", side_effect=seen), \
             patch.object(route, "refreshed", return_value=2.):
            with self.assertRaisesRegex(route.Halt, "captured pulse"):
                route.navigate(run, None)
        run.port.pulse.assert_called_once_with("W", 2.)
        self.assertEqual(run.port.walk_seconds, 1.)

    def test_retry_from_stopped_ladder_climbs_until_controls_clear_before_turn(self):
        recording = route.TRAINING / "guided-20270101-150633"
        run = Mock()
        run.upper_station_resume = None
        run.port.cancel.wait.return_value = False
        run.port.last_pulse = (1000, True)
        run.navigation_heading.return_value = 180.
        with ExitStack() as stack:
            paths = [route.TRAINING / "test-fixtures" / "lost-ladder-controls.jpg",
                     *(recording / f"view-{n:04}.jpg" for n in (26, 27, 28))]
            frames = [stack.enter_context(Image.open(path)) for path in paths]
            index = 0
            inputs = []

            def settle(delay):
                nonlocal index
                if index == 2 and delay == .24:
                    index = 3  # The game finishes the step-off with W released.
                return False

            run.port.cancel.wait.side_effect = settle
            def refresh(_run, _stream, frame, check_frame):
                self.assertTrue(check_frame(frame))
                opposite = frames[-1] if index < 3 else frames[0]
                self.assertFalse(check_frame(opposite))
                return 2.

            def pulse(command, stamp, dx=0, dy=0):
                nonlocal index
                inputs.append((index, command))
                if command == "W":
                    self.assertEqual(run.port.walk_seconds, 1.)
                    index += 1
                else:
                    self.assertLess(dx, 0)
                    self.assertEqual(dy, 0)
                    raise route.Halt("recorded first turn")

            run.port.pulse.side_effect = pulse
            stack.enter_context(patch.object(route, "live", side_effect=lambda *_: (1., frames[index])))
            stack.enter_context(patch.object(route, "refreshed", side_effect=refresh))
            with self.assertRaisesRegex(route.Halt, "recorded first turn"):
                route.navigate(run, None)
            self.assertEqual(inputs, [(0, "W"), (1, "W"), (3, "aim")])

    def test_stuck_at_crest_needs_fresh_mounted_controls_for_short_assists(self):
        guide = route.TRAINING / "guided-20270101-150633"
        run = Mock()
        run.port.cancel.wait.return_value = False
        with Image.open(guide/"view-0027.jpg") as crest, Image.open(guide/"view-0028.jpg") as standing, \
             patch.object(route, "walk") as walk, patch.object(route, "live", return_value=(1., crest)):
            def refresh(_run, _stream, _before, check_frame):
                self.assertTrue(check_frame(crest))
                self.assertFalse(check_frame(standing))
                return 2.

            with patch.object(route, "refreshed", side_effect=refresh), self.assertRaisesRegex(route.Halt, "stepping off"):
                route.wait_at_ladder_crest(run, None, crest)
            self.assertEqual([call.args for call in walk.call_args_list], [(run, 2., .12)] * 2)

    def test_close_oblique_rungs_center_then_walk_until_ladder_grabs(self):
        fixtures = route.TRAINING / "test-fixtures"
        names = ("near-cargo-ladder.jpg", "near-oblique-off-axis.jpg",
                 "near-oblique-centered.jpg", "near-oblique-cargo-ladder.jpg",
                 "attached-ladder-controls.jpg")
        run = Mock()
        run.upper_station_resume = None
        run.port.last_pulse = (380, True)
        run.port.cancel.wait.return_value = False
        index = 0
        inputs = []
        with ExitStack() as stack:
            frames = [stack.enter_context(Image.open(fixtures / name)) for name in names]

            def refresh(_run, _stream, frame, check_frame):
                self.assertTrue(check_frame(frame))
                self.assertFalse(check_frame(frames[-1] if index < 4 else frames[-2]))
                return 2.

            def pulse(command, stamp, dx=0, dy=0):
                nonlocal index
                inputs.append((command, dx, dy))
                if index == 4:
                    self.assertEqual(run.port.walk_seconds, 1.)
                    raise route.Halt("first climb step")
                index += 1

            run.port.pulse.side_effect = pulse
            stack.enter_context(patch.object(route, "live", side_effect=lambda *_: (1., frames[index])))
            stack.enter_context(patch.object(route, "refreshed", side_effect=refresh))
            with self.assertRaisesRegex(route.Halt, "first climb step"):
                route.navigate(run, None)
        self.assertEqual([command for command, _, _ in inputs], ["W", "aim", "W", "W", "W"])
        self.assertLess(inputs[1][1], 0)
        self.assertEqual(inputs[1][2], 0)

    def test_tracking_keeps_ladder_bearing_only_after_registered_advance(self):
        fixtures = route.TRAINING / "test-fixtures"
        with Image.open(approach_demo.ROOT / "test-fixtures" / "ladder-before-seven-rungs.jpg") as previous, \
             Image.open(fixtures / "seven-rung-oblique.jpg") as close, \
             Image.open(fixtures / "attached-ladder-controls.jpg") as attached, \
             Image.open(fixtures / "upper-seated-confirmed.jpg") as unrelated:
            base = route.landmark("approach ladder", previous)
            anchor = route.LadderAnchor(previous, base)
            with patch.object(route, "observe", return_value=()):
                tracked = route.landmark("approach ladder", close, ladder_anchor=anchor)
            self.assertEqual(tracked.reference, "tracked-ladder")
            self.assertEqual(route.aligned_turn(tracked), (0,0))
            self.assertIsNone(anchor.track(previous))
            self.assertIsNone(anchor.track(unrelated))
            mounted = route.landmark("approach ladder", attached, ladder_anchor=anchor)
            self.assertEqual(mounted.name, "ladder-climb")

    def test_climb_controls_to_on_foot_at_unsignposted_landing(self):
        fixtures = route.TRAINING / "test-fixtures"
        recording = route.TRAINING / "guided-20270101-150633"
        run = Mock()
        run.upper_station_resume = None
        run.port.last_pulse = (1000, True)
        run.navigation_heading.return_value = 180.
        run.port.cancel.wait.return_value = False
        paths = (fixtures / "lost-ladder-controls.jpg", recording / "view-0025.jpg",
                 fixtures / "crest-seams-on-foot.jpg")
        with ExitStack() as stack:
            frames = [stack.enter_context(Image.open(path)) for path in paths]
            current = 0
            inputs = []
            observe = route.observe
            # On foot at the crest, stale rung geometry cannot authorize W.
            stale_rung = Landmark("ladder-climb", .51, .45, .9, "climbing-near-top")
            stack.enter_context(patch.object(route, "observe", side_effect=lambda f:
                                (stale_rung,) if f is frames[-1] else observe(f)))
            self.assertIsNone(route.landmark("climb", frames[-1]))
            self.assertIsNone(route.landmark("start", frames[-1]))
            self.assertTrue(route.on_foot(frames[-1]))

            def pulse(command, stamp, dx=0, dy=0):
                nonlocal current
                inputs.append(command)
                if current == 2:
                    self.assertLess(dx, 0)
                    raise route.Halt("landing turn")
                current += 1

            def refresh(_run, _stream, frame, check_frame):
                self.assertTrue(check_frame(frame))
                self.assertFalse(check_frame(frames[-1] if current < 2 else frames[0]))
                return 2.

            run.port.pulse.side_effect = pulse
            stack.enter_context(patch.object(route, "live", side_effect=lambda *_: (1., frames[current])))
            stack.enter_context(patch.object(route, "refreshed", side_effect=refresh))
            with self.assertRaisesRegex(route.Halt, "landing turn"):
                route.navigate(run, None)
            self.assertEqual(inputs, ["W","W","aim"])

    def test_guided_frames_follow_three_turns_and_enter_the_upper_chair(self):
        # Replay the user's actual walk and both sides of the seat animation.
        # An input advances the recording, it never dispatches to the game.
        recording = route.TRAINING / "guided-20270101-150633"
        numbers = iter((1, 5, 10, 15, 17, 20, 22, 23, 24, 25, 26, 27, 28, 29, 35, 39, 41, 42, 43, 46,
                        47, 48, 49, 50, 52, 54, 55, 57, 59))
        index = next(numbers)
        inputs = []
        run = Mock()
        run.port.cancel.wait.return_value = False
        run.port.last_pulse = (380, True)

        @lru_cache(maxsize=2)
        def load(number):
            with Image.open(recording / f"view-{number:04}.jpg") as source:
                return source.convert("RGB")

        # Each stationary replay position holds the same camera frame until
        # a W/turn. Cache recognition only within that position; the actual
        # detector and prompt check run against native-resolution images.
        detect = route.observe

        @lru_cache(maxsize=2)
        def observations(number):
            return detect(load(number))

        quarter_counts = {28:0, 42:0}
        def settle(delay):
            nonlocal index
            if index == 27 and delay == .24:
                index = next(numbers)
            return False

        run.port.cancel.wait.side_effect = settle
        def pulse(command, stamp, dx=0, dy=0):
            nonlocal index
            inputs.append((index, command, dx, dy))
            if index in quarter_counts:
                # The guide jumps from the wall to the passage in one image.
                # Four bounded mouse inputs are needed for that physical turn.
                self.assertEqual(command, "aim")
                self.assertLess(dx, 0)
                quarter_counts[index] += abs(dx)
                if quarter_counts[index] < 1550:
                    return
            # Frame 59 already shows ENTER TURRET. Once F is accepted the
            # next observation is the occupied station, regardless of the
            # extra move the demonstrator made before interacting.
            index = 80 if command == "F" else next(numbers)

        run.port.pulse.side_effect = pulse
        with ExitStack() as stack:
            for module in (route, shared):
                stack.enter_context(patch.object(module, "live", side_effect=lambda *_: (1., load(index))))
            stack.enter_context(patch.object(route, "observe", side_effect=lambda _: observations(index)))

            def refresh(_run, _stream, previous, check_frame):
                self.assertTrue(check_frame(load(index)))
                return 2.

            stack.enter_context(patch.object(route, "refreshed", side_effect=refresh))
            route.navigate(run, None)

        self.assertEqual([(n, key) for n, key, _, _ in inputs if key == "F"], [(59, "F")])
        for number, direction in ((28,-1), (42,-1), (48,1)):
            self.assertTrue(any(n == number and key == "aim" and dx*direction > 0
                                for n,key,dx,_ in inputs), f"turn from frame {number}")
        self.assertFalse(any(n == 27 and key == "W" for n,key,_,_ in inputs))
        for number in (22, 24, 25, 26, 35, 39, 47, 50, 52, 54):
            self.assertIn((number, "W"), [(n, key) for n,key,_,_ in inputs])
        self.assertEqual(run.log.call_args.args, ("COMPLETE", "I have boarded the upper turret, Captain."))
