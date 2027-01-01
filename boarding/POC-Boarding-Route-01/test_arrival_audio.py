import unittest
import wave
from array import array
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch
from xml.etree import ElementTree

import approach_demo as app


ROUTES = {
    "board_ship": ("inside-perseus-captain.wav", "I am inside the Perseus, Captain."),
    "board_lower_turret": ("boarded-lower-turret-captain.wav", "I have boarded the lower turret, Captain."),
    "board_upper_turret": ("boarded-upper-turret-captain.wav", "I have boarded the upper turret, Captain."),
    "exit_turret": ("exited-turret-captain.wav", "I am out of the turret, Captain."),
}


class ArrivalAudioTests(unittest.TestCase):
    def test_each_verified_run_plays_its_own_line(self):
        self.assertEqual(app.ARRIVAL_LINES, ROUTES)
        with patch.object(app.winsound, "PlaySound") as play, patch.object(app.subprocess, "run") as fallback:
            for route in ROUTES:
                for status in ("PANEL", "UPPER", "TURN", "SEAT", "STOP", "HALTED"):
                    app.announce_arrival(status, route)
            app.announce_arrival("COMPLETE", "unknown")
            play.assert_not_called()
            sequence = ["board_ship", "board_lower_turret", "exit_turret", "board_upper_turret", "board_ship"]
            for route in sequence:
                app.announce_arrival("COMPLETE", route)
            flags = app.winsound.SND_FILENAME | app.winsound.SND_NODEFAULT
            self.assertEqual(play.call_args_list,
                             [call(str(app.ROOT / ROUTES[r][0]), flags) for r in sequence])
            fallback.assert_not_called()

    def test_offline_fallback_reports_the_same_arrival_if_playback_fails(self):
        for route, (_, line) in ROUTES.items():
            with self.subTest(route=route), patch.object(app.winsound, "PlaySound", side_effect=RuntimeError), \
                    patch.object(app.subprocess, "run") as speech:
                app.announce_arrival("COMPLETE", route)
                speech.assert_called_once()
                script = speech.call_args.args[0][-1]
                self.assertIn("Microsoft David Desktop", script)
                self.assertIn("SpeakSsml", script)
                markup = ElementTree.fromstring(speech.call_args.kwargs["input"])
                self.assertEqual("".join(markup.itertext()), line)
                self.assertTrue(speech.call_args.kwargs["check"])
                self.assertEqual(speech.call_args.kwargs["creationflags"], app.subprocess.CREATE_NO_WINDOW)

    def test_both_offline_audio_failures_are_reported_to_the_hud(self):
        with patch.object(app.winsound, "PlaySound", side_effect=RuntimeError), \
                patch.object(app.subprocess, "run", side_effect=OSError("No audio device")):
            with self.assertRaisesRegex(OSError, "No audio device"):
                app.announce_arrival("COMPLETE", "board_lower_turret")

    def test_both_clips_contain_audible_pcm(self):
        for filename, _ in ROUTES.values():
            with self.subTest(filename=filename), wave.open(str(app.ROOT / filename)) as wav:
                self.assertEqual((wav.getnchannels(), wav.getsampwidth()), (1, 2))
                self.assertTrue(1.0 < wav.getnframes() / wav.getframerate() < 5.0)
                samples = array("h", wav.readframes(wav.getnframes()))
                self.assertGreater(max(samples) - min(samples), 1000)

    def test_hud_reports_after_release_and_preserves_route_if_audio_unavailable(self):
        import passive_hud

        for route, (_, line) in ROUTES.items():
            with self.subTest(route=route), TemporaryDirectory() as attempt, ExitStack() as stack:
                callbacks, history, release = [], [], []
                hud = Mock(status="START")
                def set_status(status, detail):
                    hud.status = status
                    history.append((status, detail))
                hud.set.side_effect = set_status

                def build_run(source, hwnd, log, name):
                    worker = Mock()
                    def finish_route():
                        log("COMPLETE", "Verified arrival")
                        release.append(True)
                        log("END", "Released")
                    worker.execute = finish_route
                    return worker

                def make_thread(*, target, **kwargs):
                    thread = Mock()
                    thread.is_alive.return_value = False
                    if target.__name__ != "parent_stop":
                        thread.start.side_effect = target
                    return thread

                ui = Mock()
                ui.after.side_effect = lambda ms, func: callbacks.append(func)
                def mainloop(command, variable):
                    self.assertEqual((command, variable), ("vwait", "aimate_hud_closed"))
                    while callbacks and not ui.setvar.called:
                        callbacks.pop(0)()
                ui.tk.call.side_effect = mainloop
                args = ["approach_demo.py", attempt]
                if route == "board_lower_turret":
                    args.append("--lower-turret")
                if route == "board_upper_turret":
                    args.append("--upper-turret")
                if route == "exit_turret":
                    args.append("--exit-turret")
                def unavailable(status, name):
                    self.assertEqual((status, name, release), ("COMPLETE", route, [True]))
                    raise OSError("No audio device")

                for obj, name, kwargs in (
                        (app.sys, "argv", {"new": args}), (app, "dpi", {}), (app, "game", {}),
                        (app, "client_rect", {"return_value": (0,0,100,100)}),
                        (app.tk, "Tcl", {"return_value": ui}), (app, "down", {"return_value": False}),
                        (passive_hud, "Hud", {"return_value": hud}), (passive_hud, "destroy", {}),
                        (app, "Run", {"side_effect": build_run}), (app.threading, "Thread", {"side_effect": make_thread}),
                        (app, "announce_arrival", {"side_effect": unavailable}), (app.sys, "stderr", {"new": Mock()})):
                    stack.enter_context(patch.object(obj, name, **kwargs))
                app.main()
                self.assertEqual(history[-1], ("COMPLETE", line+" Arrival audio unavailable."))
                self.assertEqual(app.announce_arrival.call_count, 1)
                ui.setvar.assert_called_once_with("aimate_hud_closed",1)
