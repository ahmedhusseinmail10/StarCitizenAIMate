import json
import sys
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import party_header_pair as pair


@pytest.mark.parametrize("hazard", ["none", "focus", "epoch", "reason", "visibility",
                                   "stale", "gap", "escape", "deadline", "save_focus"])
def test_pair(tmp_path, hazard):
    now, calls = [0.0], []
    listener = SimpleNamespace(error=None, escape=False)
    target = (1, 1)

    def foreground():
        if calls and hazard == "focus":
            return None
        return (1, 2) if calls and hazard == "epoch" else target

    def grab(current):
        assert current == foreground()
        calls.append(current)
        frame = Image.new("RGB", (980, 525), (len(calls), 0, 0))
        frame.info["capture_started"] = now[0]
        return frame

    def classify(frame):
        reader.last_reason = "matched" if calls == [target] and hazard == "reason" else "unexpected_header"
        if hazard == "stale":
            now[0] += .51
        if hazard == "escape":
            listener.escape = True
        return "uncertain"

    checks = []
    def check(current):
        checks.append(current)
        if hazard == "save_focus" and len(checks) == 7:
            raise pair.FocusChanged()

    def evidence(frame):
        if len(calls) == 2 and hazard == "deadline":
            now[0] = 3.
        return hazard != "visibility"

    def sleep(delay):
        now[0] += 1.3 if hazard == "gap" else delay
        if len(calls) >= 2 or hazard == "focus":
            now[0] = 3.

    reader = SimpleNamespace(classify=classify)
    port = SimpleNamespace(foreground=foreground, grab=grab, listener=listener,
                           held=lambda key: False, check_training_target=check)
    saved = pair.watch(port, tmp_path, 3., clock=lambda: now[0], sleep=sleep,
                       reader=reader, evidence=evidence)
    if hazard == "none":
        rows = json.loads((saved / "frames.json").read_text())
        assert [row["capture_start_qpc_seconds"] for row in rows] == [0., .1]
        for index, row in enumerate(rows, 1):
            assert row["reason"] == "unexpected_header"
            assert row["detector_result_utc"] == row["capture_start_utc"]
            with Image.open(saved / row["file"]) as image:
                assert image.format == "PNG" and image.size == (980, 525)
                assert image.getpixel((0, 0)) == (index, 0, 0)
    else:
        assert saved is None and not list(tmp_path.iterdir())


def test_saved_frame_visibility_filter():
    paths = list(pair.data_dir().glob("party-captures/*/*/*.png"))
    if not paths:
        pytest.skip("Local capture corpus unavailable")
    for path in paths:
        with Image.open(path) as source, source.crop((1430, 20, 2410, 545)) as frame:
            assert pair.party_evidence(frame) == (path.parent.name == "party_invitation")
