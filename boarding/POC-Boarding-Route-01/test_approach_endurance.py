"""Regressions for the approach that stopped on a growing front leg."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import approach_demo  # Load the same local dependencies as the Board Ship entry point.
import route


class ApproachEnduranceTests(unittest.TestCase):
    def test_rear_departure_hands_off_to_confirmed_elevator_and_stays_on_front_leg(self):
        # Fresh frame order from a walk: rear pair, one missed rear sighting,
        # a one-frame ELEVATOR, a stable ELEVATOR, then peripheral collars.
        frames=[Image.new("L",(32,32),i*12) for i in range(16)]
        for i,frame in enumerate(frames):
            frame.info["frame"]=i
        rear=("rear-pair",.505,.547)
        collars=("collars",.51,.38)
        label=("elevator-word",.513,1.,.89,.85,.43)
        rear_reads=[]
        label_reads=[]
        def rear_gear(frame):
            i=frame.info["frame"]
            rear_reads.append(i)
            if i in (0,1,3):return rear
            if i>=10:return collars
        def elevator(frame,bearing):
            i=frame.info["frame"]
            label_reads.append((i,bearing))
            if i in (5,8,9,10,11,13,14):return label

        run=Mock()
        actions=[]
        def pulse(key,stamp,*_):
            seconds=run.port.walk_seconds if key=="W" else 0
            actions.append((key,stamp,seconds))
            if key=="W":run.port.last_pulse=(round(1000*seconds),True)
        run.port.pulse.side_effect=pulse
        with ExitStack() as stack:
            stack.enter_context(patch.object(route,"live",side_effect=enumerate(frames)))
            stack.enter_context(patch.object(route,"refreshed",side_effect=lambda r,s,im:im.info["frame"]))
            stack.enter_context(patch.object(route,"rear_gear",side_effect=rear_gear))
            stack.enter_context(patch.object(route,"ready_to_call",side_effect=lambda im:im is frames[-1]))
            stack.enter_context(patch.object(route,"locate",side_effect=lambda im,_:collars if im.info["frame"]>=10 else None))
            stack.enter_context(patch.object(route,"reacquire",return_value=None))
            tracker=stack.enter_context(patch("leg_track.LegTrack")).return_value
            tracker.observe.return_value=None
            stack.enter_context(patch.object(route,"named_elevator",side_effect=elevator))
            stack.enter_context(patch.object(route,"word_match",return_value=(.92,.513,.43,1)))
            route.approach_leg(run,None,None,55.,4.)

        self.assertEqual(rear_reads,[0,1,2,3,4,5,7,8])
        self.assertEqual(label_reads,[(5,None),(6,None),(8,None),(9,None),
                                     (10,.513),(11,.513),(12,.513),(13,.513),(14,.513)])
        self.assertEqual(actions,[("W",1,2.4),("aim",5,0),("W",9,.90),
                                  ("W",11,.90),("aim",12,0),("W",14,.90)])

    def test_long_approach_reaches_call_and_continues_when_the_foot_is_growing(self):
        # The run retained cue measurements but no approach screenshots.
        # Replay its rear-gear steering, delayed displays, short holds and
        # final measured front-leg growth, then supply an actual call panel.
        rear_steering = {0, 3, 8, 12, 14}
        track_scales = (.781, .856, .943, 1.039, 1.170, 1.285)
        first_front = 16
        first_mid = first_front + 17
        first_track = first_mid + 4
        at_panel = first_track + len(track_scales)
        poses = [Image.new("L", (32, 32), i * 5) for i in range(at_panel)]
        for i, pose in enumerate(poses):
            pose.info["pose"] = i

        with ExitStack() as stack:
            call = stack.enter_context(Image.open(route.ROOT / "right-call-live.jpg"))
            lowered = stack.enter_context(Image.open(route.ROOT / "lowered-rails.jpg"))
            run = Mock()
            run.directory = Path(stack.enter_context(TemporaryDirectory()))
            run.port.cancel.wait.return_value = False
            index = 0
            delayed_reads = 0
            actions = []
            progress_checks = 0

            def live(*_):
                nonlocal delayed_reads
                if delayed_reads:
                    delayed_reads -= 1
                    return 1, poses[index - 1]
                if index < at_panel:
                    return 1, poses[index]
                return (2, call) if index == at_panel else (3, lowered)

            def rear(im):
                i = im.info.get("pose", at_panel)
                if i < first_front:
                    cue = "collars" if i < 14 else "rear-pair"
                    return cue, .57 if i in rear_steering else .50, .25 + i * .007

            def locate(im, _):
                i = im.info["pose"]
                return ("far-leg" if i < first_mid else "mid-leg", .5, 1., .9, .9, .9)

            def track(im):
                i = im.info["pose"]
                if i >= first_track:
                    return "tracked", .50, track_scales[i - first_track], 40, 42, .65

            def scene(im):
                nonlocal progress_checks
                progress_checks += 1
                return original_scene(im)

            def pulse(key, stamp, *delta):
                nonlocal index, delayed_reads
                actions.append(key)
                if index == at_panel:
                    self.assertEqual((key, stamp), ("F", 2))
                elif index in rear_steering:
                    self.assertEqual(key, "aim")
                else:
                    self.assertEqual(key, "W")
                    seconds = run.port.walk_seconds
                    if index < first_front:
                        self.assertGreater(seconds, 1)
                    else:
                        self.assertEqual(seconds, .90)
                    run.port.last_pulse = (round(seconds * 1000), True)
                    # Both fresh frames in one rear-to-front check still
                    # show the pre-walk pose while the rendered view catches up.
                    if first_front <= index < first_front + 16:
                        delayed_reads = 2
                index += 1

            original_scene = route.scene
            original_refreshed = route.refreshed
            original_ready = route.ready_to_call
            def refreshed(run, stream, im, **kwargs):
                # The retained panel must pass the real fresh-screen F check.
                return original_refreshed(run, stream, im, **kwargs) if im is call else 1

            run.port.pulse.side_effect = pulse
            stack.enter_context(patch.object(route, "live", side_effect=live))
            stack.enter_context(patch.object(route, "rear_gear", side_effect=rear))
            stack.enter_context(patch.object(route, "locate", side_effect=locate))
            stack.enter_context(patch.object(route, "scene", side_effect=scene))
            stack.enter_context(patch.object(route, "refreshed", side_effect=refreshed))
            stack.enter_context(patch.object(route, "ready_to_call",
                side_effect=lambda im: original_ready(im) if im is call else False))
            tracker = stack.enter_context(patch("leg_track.LegTrack")).return_value
            tracker.locked = False
            tracker.reacquired = False
            tracker.observe.side_effect = track
            stack.enter_context(patch.object(route, "word_match", return_value=(.92, .5, .35, 1)))
            for name in ("enter", "ascent", "interior"):
                stack.enter_context(patch.object(route, name, side_effect=lambda *_, step=name: actions.append(step)))
            route.complete_route(run, None, None, 56., 4.)
            self.assertGreater(progress_checks, 58)
            self.assertEqual(actions.count("W"), at_panel - len(rear_steering))
            self.assertEqual(actions.count("F"), 1)
            self.assertEqual(actions[-4:], ["F", "enter", "ascent", "interior"])

    def test_rear_cues_disagreeing_on_every_fresh_pair_are_bounded(self):
        frame = Image.new("L", (32, 32))
        cue_reads = 0

        def unreliable(_):
            nonlocal cue_reads
            cue_reads += 1
            self.assertLess(cue_reads, 256, "Unconfirmed views must not extend the approach")
            if cue_reads % 2:
                return "rear-pair", .41, .4
            return "collars", .60, .3

        run = Mock()
        with TemporaryDirectory() as directory, \
             patch.object(route, "live", return_value=(1, frame)), \
             patch.object(route, "rear_gear", side_effect=unreliable):
            run.directory = Path(directory)
            with self.assertRaises(route.Halt):
                route.complete_route(run, None, None, 56., 4.)
        run.port.pulse.assert_not_called()

    def test_repeated_unchanged_gear_after_w_cannot_extend_the_approach(self):
        frame = Image.new("L", (32, 32))
        run = Mock()
        run.port.cancel.wait.return_value=False
        run.port.last_pulse = (2400, True)
        with TemporaryDirectory() as directory, \
             patch.object(route, "live", return_value=(1, frame)), \
             patch.object(route, "refreshed", return_value=1), \
             patch.object(route,"ready_to_call",return_value=False), \
             patch.object(route,"lowered_side",return_value=False), \
             patch.object(route,"at_personnel_console",return_value=False), \
             patch.object(route, "rear_gear", return_value=("rear-pair", .5, .35)):
            run.directory = Path(directory)
            with self.assertRaisesRegex(route.Halt, "did not spread"):
                route.complete_route(run, None, None, 56., 4.)
        self.assertEqual([call.args[0] for call in run.port.pulse.call_args_list],
                         ["W","W"] + ["aim"]*5)
        self.assertEqual(run.port.walk_seconds,.18)

    def test_camera_activity_and_switching_between_fixed_size_cues_do_not_buy_more_walks(self):
        # Feet and collars project to different widths even at the same range.
        # Other scene motion can also pass the generic scene-change check.
        # Neither implies that the character advanced.
        feet = Image.new("L", (32, 32), 24)
        collars = Image.new("L", (32, 32), 36)
        run = Mock()
        run.port.last_pulse = (2400, True)
        def live(*_):
            self.assertLess(run.port.pulse.call_count, 128, "Static gear must eventually stop W")
            return 1, collars if run.port.pulse.call_count % 2 else feet
        def rear(im):
            return ("rear-pair", .50, .43) if im is feet else ("collars", .50, .31)
        with TemporaryDirectory() as directory, \
             patch.object(route, "live", side_effect=live), \
             patch.object(route, "refreshed", return_value=1), \
             patch.object(route, "rear_gear", side_effect=rear):
            run.directory = Path(directory)
            with self.assertRaises(route.Halt):
                route.complete_route(run, None, None, 56., 4.)
        self.assertTrue(all(call.args[0] == "W" for call in run.port.pulse.call_args_list))

    def test_only_forward_growth_on_the_same_tracked_reference_extends_approach(self):
        for centered in (True, False):
            with self.subTest(centered=centered), ExitStack() as stack:
                run = Mock()
                run.directory = Path(stack.enter_context(TemporaryDirectory()))
                run.port.last_pulse = (450, True)
                actions = []
                run.port.pulse.side_effect = lambda key, *_: actions.append(key)
                # Normalized sizes span the range from a relatively small gear
                # to a close-up across 70 small steps. On the camera-only
                # control they change when viewing from different angles.
                tracker = stack.enter_context(patch("leg_track.LegTrack")).return_value
                tracker.locked = True
                def live(*_):
                    self.assertLess(len(actions), 100, "Camera surveys must have an end")
                    return 1, Image.new("L", (32, 32), len(actions) * 3 % 256)
                def track(im):
                    i = len(actions)
                    tracker.scale_reference = "straight" if centered or i % 2 else "oblique"
                    tracker.reacquired = not centered
                    return "tracked", .50 if centered else .57, .48 * (1.015 ** i), 40, 42, .65
                tracker.observe.side_effect = track
                stack.enter_context(patch.object(route, "live", side_effect=live))
                stack.enter_context(patch.object(route, "refreshed", return_value=1))
                stack.enter_context(patch.object(route, "rear_gear", return_value=None))
                stack.enter_context(patch.object(route, "locate", return_value=None))
                stack.enter_context(patch.object(route, "raster", return_value=None))
                stack.enter_context(patch.object(route, "word_match", return_value=(.92, .5, .35, 1)))
                stack.enter_context(patch.object(route, "ready_to_call",
                    side_effect=lambda _: centered and len(actions) == 70))
                if centered:
                    route.approach_leg(run, None, None, 15., 4.)
                    self.assertEqual(actions, ["W"] * 70)
                else:
                    with self.assertRaises(route.Halt):
                        route.approach_leg(run, None, None, 15., 4.)
                    self.assertTrue(actions and all(key == "aim" for key in actions))
