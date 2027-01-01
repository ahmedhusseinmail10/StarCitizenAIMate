import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import party_capture_once as once
from runtime_game_actions import FocusChanged


@pytest.mark.parametrize("hazard", ["none", "unfocused", "capture", "ocr", "save", "stale",
                                     "wrong_reason", "escape", "deadline"])
def test_guarded_one_shot(tmp_path, hazard):
    now = [0.]
    checks = []
    grabs = []
    listener = SimpleNamespace(error=None, escape=False)
    def grab(target):
        grabs.append(target)
        frame = Image.new("RGB", (980, 525))
        frame.info["capture_started"] = now[0]
        return frame
    def check(target):
        checks.append(target)
        if {"capture": 1, "ocr": 2, "save": 3}.get(hazard) == len(checks):
            raise FocusChanged()
    def inspect(frame):
        if hazard == "stale":
            now[0] += .51
        if hazard == "deadline":
            now[0] = .15
        if hazard == "escape":
            listener.escape = True
        return "matched" if hazard == "wrong_reason" else "exact_party_heading"
    port = SimpleNamespace(listener=listener, held=lambda key: False, check_training_target=check,
                           grab=grab, foreground=lambda: None if hazard == "unfocused" else (1, 2))
    path = tmp_path / "case.png"
    result, _ = once.watch(port, path, .15, clock=lambda: now[0],
                           sleep=lambda delay: now.__setitem__(0, now[0] + delay), inspect=inspect)
    assert len(grabs) == int(hazard != "unfocused")
    assert path.exists() == (hazard == "none")
    if path.exists():
        with Image.open(path) as saved:
            assert saved.size == (980, 525)
        assert result == "saved"
    else:
        assert result == ("cancelled" if hazard == "escape" else "timed_out")


@pytest.mark.parametrize("text,buttons,expected", [
    ("party invite received: accept invitation?", [], True),
    ("party invite received: accept invitation?", [(275, 170, "accept")], True),
    ("party invite received: accept invitation?", [(275, 170, "accept"), (503, 170, "decline")], True),
    ("party invite received: accept invitation?", [(275, 170, "acfept decline")], True),
    ("party invite received: accept invitation?", [(275, 170, "accept"), (503, 205, "decline")], True),
    ("party invite received: accept invitation?", [(54, 70, "party invite received: accept invitation?")], False),
    ("chat: party invite received: accept invitation?", [], False),
    ("contract shared: test", [], False),
    ("party invite received", [], False),
    ("party invite received: accept invitation?", [(126, 32, "contract shared:")], False),
])
def test_exact_capture_trigger(monkeypatch, text, buttons, expected):
    header = (126, 32, text) if text.startswith("contract") else (54, 70, text)
    monkeypatch.setattr(once, "read_regions", lambda panel: ([header, *buttons], []))
    with Image.new("RGB", (980, 525)) as viewport:
        assert (once.inspect_panel(viewport) == "exact_party_heading") == expected


def test_capture_port_has_no_sender():
    port = once.WindowsCapturePort()
    assert all(not hasattr(port, name) for name in ("send", "accept", "move"))
