import json
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from aimate_boarding_runtime import build_ui
from test_runtime_game_actions import Port


def test_clean_close_restore_and_stop_through_feature_switches(tmp_path):
    # A fresh interpreter per open rules out process memory carrying the selection.
    def open_session(expected, operation):
        result = subprocess.run(
            [sys.executable, "-B", __file__, str(tmp_path / "runtime-ui.json"),
             expected, operation],
            env=dict(os.environ, LOCALAPPDATA=str(tmp_path)),
            capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert not result.stderr, result.stderr

    open_session("", "enable-all")
    open_session("", "offline")
    saved = tmp_path / "runtime-ui.mission-sharing.json"
    assert json.loads(saved.read_text()) == ["activity", "mission"]
    # An older executable also persisted the party switch. Opening it must
    # restore the independent switches without scheduling an invitation.
    saved.write_text('["party","activity","mission"]', encoding="utf-8")
    open_session("activity,mission", "disable-mission")
    open_session("activity", "stop")
    open_session("", "close")


def exercise_session(prefs, expected, operation):
    # No native listener, screen capture, OCR, or input provider exists on this port.
    port = None if operation == "offline" else Port()
    if port:
        port.target = None
        port.detector = object()
    root = tk.Tk()
    root.withdraw()
    _, _, _, canvas, _, _ = build_ui(root, prefs=prefs, game_port=port)
    panel = canvas.winfo_children()[0]
    switches = {
        "activity": panel.nametowidget("general.!frame2.activity.switch"),
        "mission": panel.nametowidget("party_missions.!frame2.mission.switch"),
    }
    play = panel.nametowidget("party_missions.!frame2.party.trigger")
    assert play.cget("text") == "Run Accept Party Invitation"

    def assert_selected(names):
        assert {name for name, button in switches.items() if button.instate(["selected"])} == names

    if operation == "offline":
        assert all(button.instate(["disabled"]) for button in switches.values())
    else:
        assert all(button.instate(["!disabled"]) for button in switches.values())
        assert_selected(set(filter(None, expected.split(","))))
        if operation == "enable-all":
            for button in switches.values():
                button.invoke()
            assert_selected(set(switches))
            play.invoke()
            assert play.cget("text") == "Cancel Accept Party Invitation"
        elif operation == "disable-mission":
            switches["mission"].invoke()
            assert_selected({"activity"})
        elif operation == "stop":
            root._aimate_emergency.invoke()
            assert_selected(set())

    root.tk.call(root.protocol("WM_DELETE_WINDOW"))
    assert not root.children


if __name__ == "__main__":
    exercise_session(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
