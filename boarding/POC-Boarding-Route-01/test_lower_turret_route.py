import os
import itertools
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import approach_demo
import lower_turret_route as turret
from turret_checkpoints import Landmark


class LowerTurretRouteTests(unittest.TestCase):
    def drive(self, scenes, before_press=None):
        run = Mock()
        self.run = run
        run.port.cancel.wait.return_value = False
        run.port.last_pulse = (420, True)
        frames = iter(scenes)
        active = [None]
        def read(*_):
            if active[0] is None:
                active[0] = next(frames)
                return 1,active[0]
            frame,active[0] = active[0],None
            return 2,frame
        def fresh(_run,_stream,frame,check_frame=None):
            if before_press and frame and frame[0].name=="enter-turret":before_press(frame)
            return 3
        with patch.object(turret,"live",side_effect=read), \
             patch.object(turret,"landmark",side_effect=turret.choose), \
             patch.object(turret,"refreshed",side_effect=fresh):
            turret.navigate(run,None)

    @staticmethod
    def hit(name,scale=1,x=.5,y=.48):
        return Landmark(name,x,y,scale,name)

    def test_two_automatic_doors_and_one_seat_press(self):
        sequence = ["lower-deck","open-passage","lower-turret","turret-seat",
                    "enter-turret","lower-seated"]
        self.drive([(self.hit(name),) for name in sequence])
        self.assertEqual([call.args[0] for call in self.run.port.pulse.call_args_list],
                         ["W","W","W","W","F"])
        self.assertEqual(self.run.log.call_args.args[0],"COMPLETE")

    def test_restart_from_identified_corridor_or_lower_station(self):
        for start in (0, 1):
            path = ("open-passage", "lower-turret", "enter-turret", "lower-seated")
            self.drive([(self.hit(tag),) for tag in path[start:]])
            self.assertEqual(self.run.log.call_args.args[0], "COMPLETE")
            keys = [call.args[0] for call in self.run.port.pulse.call_args_list]
            self.assertEqual(keys.count("F"), 1)
        with self.assertRaisesRegex(turret.Halt, "Lost the visual landmark"):
            self.drive(itertools.chain([(self.hit("open-passage"),)], itertools.repeat((self.hit("enter-turret"),))))
        self.assertNotIn("F", [call.args[0] for call in self.run.port.pulse.call_args_list])

    def test_stairs_continue_from_start_and_after_partial_lower_door(self):
        def stair(scale):
            return (Landmark("open-passage", .51, .84, scale, "corridor-stair-treads"),)
        station = (self.hit("lower-turret", x=.28, y=.07), *stair(.8))
        entry = (self.hit("enter-turret"),)
        seated = (self.hit("lower-seated"),)
        # A steep downward view puts the tread below the reticle. Continue up
        # the stairs even if the numbered sign disappears on the next step.
        for first in ([stair(.6), stair(.68)], [(self.hit("lower-deck"),)]):
            self.drive([*first, station, stair(.89), stair(1.0), stair(1.15), entry, seated])
            actions = [a.args[0] for a in self.run.port.pulse.call_args_list]
            self.assertEqual(actions, ["W"] * (len(first)+4) + ["F"])
            self.assertEqual(self.run.port.walk_seconds, .23)
            self.assertEqual(self.run.log.call_args.args[0], "COMPLETE")
        with self.assertRaisesRegex(turret.Halt, "Lost the visual landmark"):
            self.drive(itertools.chain([stair(.7), stair(.8)], itertools.repeat(entry)))
        self.assertNotIn("F", [a.args[0] for a in self.run.port.pulse.call_args_list])
        with self.assertRaisesRegex(turret.Halt, "Forward progress"):
            self.drive(itertools.repeat(station))
        self.assertEqual([a.args[0] for a in self.run.port.pulse.call_args_list], ["W"]*3)

    def test_upper_sign_on_turret_stairs_still_stops_the_walk(self):
        stairs = Landmark("open-passage", .49, .75, 1.2, "corridor-stair-treads")
        with self.assertRaisesRegex(turret.Halt, "Upper turret"):
            self.drive([(self.hit("lower-turret"),), (stairs, self.hit("upper-turret"))])
        self.assertEqual([a.args[0] for a in self.run.port.pulse.call_args_list], ["W"])

    def test_reacquire_partial_station_using_stair_bearing_and_surroundings(self):
        fixture = turret.TRAINING / "test-fixtures" / "partial-station-and-stairs.jpg"
        with Image.open(fixture) as frame, tempfile.TemporaryDirectory() as directory:
            hits = turret.observe(frame)
            stairs = next(hit for hit in hits if hit.name == "open-passage")
            target = turret.choose("start", hits)
            self.assertEqual(target.name, "lower-turret")
            self.assertEqual((target.reference, target.x, target.y), (stairs.reference, stairs.x, stairs.y))
            previous = Path(directory)
            frame.save(previous / "turret-landmark-lost.jpg")
            events = [("START", "game=123, passive HUD=456"),
                      ("STAGE", "TURRET 02 LOWER confirmed. Approach its automatic door"),
                      ("HALTED", "Halt: Lost the visual landmark during lower station"), ("END", "Released")]
            (previous / "attempts.jsonl").write_text("\n".join(json.dumps({
                "event": kind, "detail": detail, "at": time.time()-900}) for kind, detail in events))
            self.assertTrue(turret.same_station_after_stop(previous, 123, frame))
            changed_wall = frame.copy()
            changed_wall.paste("black", (0, 0, frame.width // 5, frame.height))
            self.assertFalse(turret.same_station_after_stop(previous, 123, changed_wall))

    def test_shared_seat_alone_and_unknown_room_do_not_authorize_input(self):
        for stage in ("start","approach door","corridor"):
            self.assertIsNone(turret.choose(stage,[self.hit("enter-turret")]))
        with self.assertRaisesRegex(turret.Halt,"Lost the visual landmark"):
            self.drive(itertools.repeat((self.hit("turret-seat"),)))
        self.run.port.pulse.assert_not_called()

    def test_recent_lower_station_resume_requires_matching_window_and_view(self):
        source = Path(turret.TRAINING) / "boarding-end-lower-deck-door.png"
        with tempfile.TemporaryDirectory() as directory, Image.open(source) as source_view:
            previous = Path(directory)
            frame = source_view.convert("RGB")
            frame.save(previous / "turret-landmark-lost.jpg")
            records = [
                ("WAITING FOR GAME", "Return to Star Citizen when your actions are queued."),
                ("START", "game=123, passive HUD=456"),
                ("STAGE", "TURRET 02 LOWER confirmed. Approach its automatic door"),
                ("HALTED", "Halt: Lost the visual landmark during lower station"),
                ("END", "Released inputs."),
            ]
            def save(at):
                (previous / "attempts.jsonl").write_text("\n".join(json.dumps(
                    {"event": event, "detail": detail, "at": at}
                ) for event, detail in records))
            save(time.time())
            self.assertTrue(turret.same_station_after_stop(previous, 123, frame))
            self.assertFalse(turret.same_station_after_stop(previous, 12, frame))
            self.assertFalse(turret.same_station_after_stop(previous, 123, Image.new("RGB", (800,600))))
            save(time.time() - 605)
            self.assertFalse(turret.same_station_after_stop(previous, 123, frame))
            # Later recovery needs both the map from the verified station and the chair.
            chair = self.hit("turret-seat")
            with patch.object(turret, "observe", return_value=(chair,)), \
                 patch.object(turret, "matching_minimap", return_value=True):
                self.assertTrue(turret.same_station_after_stop(previous, 123, frame))
            with patch.object(turret, "observe", return_value=(chair, self.hit("upper-turret"))), \
                 patch.object(turret, "matching_minimap", return_value=True):
                self.assertFalse(turret.same_station_after_stop(previous, 123, frame))

    def test_close_chair_below_reticle_pitches_before_walking_again(self):
        chair = Landmark("turret-seat", .504, .68, 1.39, "chair-near-frontal")
        self.drive([(self.hit("lower-turret"),), (chair,), (self.hit("enter-turret"),),
                    (self.hit("lower-seated"),)])
        pulses = self.run.port.pulse.call_args_list
        self.assertEqual([call.args[0] for call in pulses], ["W", "aim", "F"])
        self.assertGreater(pulses[1].args[3], 0)

    def test_real_shifted_lower_station_retry_requires_map_and_same_window(self):
        import shutil
        fixtures = turret.TRAINING / "test-fixtures"
        with tempfile.TemporaryDirectory() as directory, Image.open(fixtures / "lower-station-retry.jpg") as view:
            previous = Path(directory)
            shutil.copyfile(fixtures / "lower-station-stopped.jpg", previous / "turret-landmark-lost.jpg")
            events = [("WAITING FOR GAME", "Return when ready"), ("START", "game=123, passive HUD=456"),
                      ("STAGE", "TURRET 02 LOWER confirmed. Approach its automatic door"),
                      ("HALTED", "Halt: Lost the visual landmark during lower station"), ("END", "Released inputs.")]
            (previous / "attempts.jsonl").write_text("\n".join(json.dumps({
                "event": kind, "detail": message, "at": time.time() - 900}) for kind, message in events))
            self.assertTrue(turret.same_station_after_stop(previous, 123, view))
            self.assertFalse(turret.same_station_after_stop(previous, 321, view))
            without_map = view.copy()
            without_map.paste("black", (0, 0, 115, 93))
            self.assertFalse(turret.same_station_after_stop(previous, 123, without_map))

    def test_low_seat_prompt_is_actionable_after_station_confirmation(self):
        scenes = [(self.hit("lower-turret"),), (self.hit("enter-turret", y=.86),),
                  (self.hit("lower-seated"),)]
        self.drive(scenes)
        self.assertEqual([call.args[0] for call in self.run.port.pulse.call_args_list], ["W","F"])

    def test_entry_retries_stop_when_prompt_disappears_and_never_exceed_three(self):
        station = (self.hit("lower-turret"),)
        prompt = (self.hit("enter-turret"),)
        seated = (self.hit("lower-seated"),)
        for waiting, taps in (([prompt]*6, 3), ([()]+[prompt]*5, 1)):
            with self.subTest(taps=taps), \
                 patch.object(turret.time, "monotonic", side_effect=itertools.count(100, .65)), \
                 patch.object(turret, "same_waiting_prompt", side_effect=lambda old, new, hit: bool(new)):
                self.drive([station, prompt, *waiting, seated])
                keys = [a.args[0] for a in self.run.port.pulse.call_args_list]
                self.assertEqual(keys, ["W"] + ["F"] * taps)
                self.assertEqual(self.run.log.call_args.args[0], "COMPLETE")

    def test_interrupted_seat_entry_replays_as_read_only_arrival(self):
        fixtures = turret.TRAINING / "test-fixtures"
        with tempfile.TemporaryDirectory() as directory, Image.open(fixtures / "lower-seated-cockpit.jpg") as seated:
            previous = Path(directory)
            chair = Image.new("RGB", (1920,1022))
            with Image.open(fixtures / "seat-prompt-chevron.png") as prompt:
                chair.paste(prompt, (810,462))
            chair.save(previous / "turret-enter-prompt.jpg")
            records = [("START", "game=123, passive HUD=456"),
                       ("STAGE", "TURRET 02 LOWER confirmed. Approach its automatic door"),
                       ("STAGE", "Sent F once. Checking the view from the lower turret seat"),
                       ("HALTED", "Halt: Game focus or source lost"), ("END", "Released inputs")]
            def write(events, age=0):
                (previous / "attempts.jsonl").write_text("\n".join(json.dumps({
                    "event": event, "detail": detail, "at": time.time()-age}) for event, detail in events))
            write(records)
            self.assertTrue(turret.interrupted_entry(previous, 123))
            self.assertFalse(turret.interrupted_entry(previous, 321))
            run = Mock()
            run.source.hwnd = 123
            run.lower_station_resume = previous
            run.port.cancel.wait.return_value = False
            with patch.object(turret, "live", side_effect=[(1, seated), (2, seated)]) as read:
                turret.navigate(run, None)
            self.assertEqual(read.call_count, 2)
            run.port.pulse.assert_not_called()
            self.assertEqual(run.log.call_args.args[0], "COMPLETE")
            for incomplete in (records[:1]+records[2:], records[:2]+records[3:]):
                write(incomplete)
                self.assertFalse(turret.interrupted_entry(previous, 123))
            write(records, 3605)
            self.assertFalse(turret.interrupted_entry(previous, 123))

    def test_losing_focus_after_f_resumes_observation_without_input(self):
        run = Mock()
        run.source.hwnd = 123
        run.retired.value = 0
        run.port.cancel.is_set.return_value = False
        run.port.cancel.wait.return_value = False
        seated = (self.hit("lower-seated"),)
        with patch.object(turret, "down", return_value=False), \
             patch.object(turret, "foreground", side_effect=[321, 321, 123]), \
             patch.object(turret, "live", side_effect=[turret.Halt("Game focus or source lost"),
                          (1, (self.hit("enter-turret"),)), (2, seated), (3, seated)]), \
             patch.object(turret, "landmark", side_effect=turret.choose):
            turret.verify_arrival(run, None, (Mock(), self.hit("enter-turret")))
        run.port.pulse.assert_not_called()
        self.assertEqual(run.log.call_args.args[0], "COMPLETE")

    def test_live_seated_hud_requires_two_labels(self):
        fixtures = turret.TRAINING / "test-fixtures"
        with Image.open(fixtures / "lower-seated-cockpit.jpg") as seated:
            for size in ((1920, 1080), (1280, 720), (960, 540)):
                self.assertIsNotNone(turret.seated_hud(seated.resize(size)))
            for box in ((1720,980,1830,1023), (1695,910,1825,955)):
                missing = seated.copy()
                missing.paste("black", box)
                self.assertIsNone(turret.seated_hud(missing))
        with Image.open(fixtures / "lower-station-retry.jpg") as on_foot:
            self.assertIsNone(turret.seated_hud(on_foot))

    def test_upper_sign_stops_an_already_started_lower_run(self):
        scenes=[(self.hit("lower-deck"),),(self.hit("open-passage"),),
                (self.hit("lower-turret"),),(self.hit("upper-turret"),self.hit("enter-turret"))]
        with self.assertRaisesRegex(turret.Halt,"Upper turret"):
            self.drive(scenes)
        self.assertNotIn("F",[a.args[0] for a in self.run.port.pulse.call_args_list])

    def test_stalled_approach_and_lost_prompt(self):
        with self.assertRaisesRegex(turret.Halt,"Forward progress"):
            self.drive(itertools.repeat((self.hit("lower-deck"),)))
        self.assertEqual(len(self.run.port.pulse.call_args_list),3)
        def changed(frame):raise turret.SceneChanged(frame)
        scenes=[(self.hit(n),) for n in ("lower-deck","open-passage","lower-turret","enter-turret")]
        with self.assertRaisesRegex(turret.Halt,"Lost the visual landmark"):
            self.drive(itertools.chain(scenes,itertools.repeat(())),changed)
        self.assertNotIn("F",[a.args[0] for a in self.run.port.pulse.call_args_list])

    def test_real_seat_prompt_on_dispatch_frame(self):
        archive=Path(os.getenv("PERSEUS_FRAME_DIR", "G:/AIMate-Workspace/Datasets/Perseus-Dataset-001/frames")) / "lower"
        with Image.open(archive/"00006210.jpg") as first, Image.open(archive/"00006240.jpg") as second:
            hit=next(item for item in turret.observe(first) if item.name=="enter-turret")
            self.assertTrue(turret.prompt_unchanged(first,second,hit))
            hidden=second.copy()
            w,h=hidden.size
            x,y=int(hit.x*w),int(hit.y*h)
            hidden.paste((0,0,0),(x-30,y-32,x+31,y+33))
            self.assertFalse(turret.prompt_unchanged(first,hidden,hit))

    def test_recorded_walk_from_cargo_room_to_seated_view(self):
        archive=Path(os.getenv("PERSEUS_FRAME_DIR", "G:/AIMate-Workspace/Datasets/Perseus-Dataset-001/frames")) / "lower"
        paths=[p for p in sorted(archive.glob("*.jpg")) if 5640<=int(p.stem)<=6790]
        self.assertGreater(len(paths),30)
        # Replay the recording at its sampled rate. Re-read the last capture
        # at dispatch; the independent frame-pair test above covers prompt sway.
        def captures():
            for path in paths:
                with Image.open(path) as native:
                    view=native.crop((0,116,native.width,native.height))
                for _ in range(2):
                    yield 1,view
        captures_iter=captures()
        run=Mock()
        run.port.cancel.wait.return_value=False
        run.port.last_pulse=(420,True)
        def refresh(run,stream,im,check_frame=None):
            if check_frame and not check_frame(im):raise turret.SceneChanged(im)
            return 2
        with patch.object(turret,"live",side_effect=lambda *_:next(captures_iter)), \
             patch.object(turret,"refreshed",side_effect=refresh):
            turret.navigate(run,None)
        actions=[a.args[0] for a in run.port.pulse.call_args_list]
        self.assertIn("W",actions)
        self.assertEqual(actions.count("F"),1)
        self.assertEqual(actions[-1],"F")
        self.assertEqual(run.log.call_args.args[0],"COMPLETE")


if __name__=="__main__":
    unittest.main()
