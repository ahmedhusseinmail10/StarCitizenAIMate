"""Exercise the OCR decision path without a window, listener, or Windows input."""
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import prompt_ocr
from runtime_game_actions import GameActions
from test_runtime_game_actions import GAME, Port

BUTTONS = [(275, 171, "accept"), (504, 171, "decline ]")]
PARTY = [(54, 70, "party invite received: accept invitation?")]
MISSION = [(126, 32, "contract shared: opportunity for cargo")]
LOOKALIKE = [(54, 70, "chat: party invite received: accept invitation?")]


@pytest.mark.parametrize("rows", [
    PARTY, BUTTONS, PARTY + MISSION + BUTTONS, LOOKALIKE + BUTTONS,
    [(54, 70, "party invite received")] + BUTTONS,
    MISSION + [(275, 171, "accepf"), BUTTONS[-1]],
    PARTY + [BUTTONS[0], (504, 210, "decline")],
])
def test_ambiguous_text_abstains(rows):
    assert prompt_ocr.match_panel(rows) == "uncertain"


@pytest.mark.parametrize("enabled,expected,disabled", [
    ("party_invitation", PARTY, MISSION), ("shared_mission", MISSION, PARTY),
])
@pytest.mark.parametrize("failure", [None, "focus", "capture", "ocr"])
def test_ocr_actions(monkeypatch, enabled, expected, disabled, failure):
    port, now, sends = Port(), [0.], []
    frame = Image.new("L", (3840, 2160))
    rows = []
    fault = None

    def grab(target):
        if fault == "capture":
            raise OSError("capture failed")
        return frame.copy()

    def read(crop, compass=None):
        if fault == "ocr":
            raise OSError("OCR failed")
        if fault == "focus":
            port.target = None
        return rows, [] if rows else [(200, 40, "330")]

    def show(observation, count):
        nonlocal rows
        rows = observation
        for _ in range(count):
            now[0] += .25
            actions.tick()

    monkeypatch.setattr(prompt_ocr, "read_regions", read)
    port.detector = prompt_ocr.WindowsPromptOCR()
    port.grab = grab
    port.accept = lambda target, keys, check_fresh: sends.append((target, "["))
    actions = GameActions(port, lambda: now[0])
    assert not actions.running
    if enabled == "shared_mission":
        actions.toggle_auto(enabled)
    else:
        actions.request_party_invitation()
    show([], 2)
    show(LOOKALIKE + BUTTONS, 3)
    show(disabled + BUTTONS, 3)
    assert not sends
    show([], 2)
    show(expected + BUTTONS, 1)
    fault = failure
    show(expected + BUTTONS, 4)
    if failure:
        assert not sends
        assert actions.running == (failure == "focus" and enabled == "shared_mission")
    else:
        show(PARTY + MISSION + BUTTONS, 4)
        show([], 2)
        show(expected + BUTTONS, 4)
        assert sends == [(GAME, "[")]
        show([], 6)
        show(expected + BUTTONS, 4)
        assert sends == [(GAME, "[")] * (2 if enabled == "shared_mission" else 1)
    frame.close()


def test_blank_without_readable_compass_is_uncertain(monkeypatch):
    monkeypatch.setattr(prompt_ocr, "read_regions", lambda *regions: ([], []))
    with Image.new("L", (3840, 2160)) as blank:
        assert prompt_ocr.WindowsPromptOCR().classify(blank) == "uncertain"

def test_local_verified_frames_and_dispatch(monkeypatch):
    """Optional read-only corpus replay; all keyboard calls go to the test sink."""
    import os
    if sys.platform != "win32":
        pytest.skip("Local Windows OCR corpus")
    folder = Path(os.environ["LOCALAPPDATA"]) / "StarCitizenAIMate/party-captures"
    cases = [
        ("1798565344276796700", "no_prompt"),
        ("1798565380235784500", "no_prompt"),
        ("1798565953992761000", "party_invitation"),
        ("1798566532734966100", "party_invitation"),
        ("1798566080166291900", "shared_mission"),
        ("1798566424357884100", "shared_mission"),
    ]
    images = []
    for stamp, expected in cases:
        found = list(folder.glob(f"*/*/{stamp}-*.png"))
        if not found:
            pytest.skip("Verified local captures unavailable")
        with Image.open(found[0]) as im:
            viewport = im.crop(prompt_ocr.VIEWPORT)
        assert prompt_ocr.WindowsPromptOCR().classify(viewport) == expected
        images.append(viewport)

    port, now, sent = Port(), [0.], []
    port.grab = lambda target: images[index].copy()
    port.detector = prompt_ocr.WindowsPromptOCR()
    port.accept = lambda target, keys, check_fresh: sent.append((index, target))
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")
    # Lose focus mid-clear, then return to the same saved mission. Only a
    # complete post-return clear sequence can enable the second insertion.
    for index in [1]*5 + [2, 3, 3] + [0]*5 + [4]*5 + [1, 1, None, 1, 4, 4] + [1]*5 + [5]*4:
        port.target = None if index is None else GAME
        now[0] += .32
        actions.tick()
    assert sent == [(4, GAME), (5, GAME)]


@pytest.mark.parametrize("hazard", ["none", "stale", "gap", "escape", "lost_focus", "bad_timestamp", "os_declined"])
def test_capture_age_and_diagnostics(hazard):
    from types import SimpleNamespace
    rows, sent, now = [], [], [0.]
    port = Port()
    current = "no_prompt"
    inject = False
    def grab(target):
        frame = Image.new("L", (1, 1))
        now[0] += .31  # Native startup before the capture session.
        frame.info["capture_started"] = now[0] + (2 if inject and hazard == "bad_timestamp" else 0)
        now[0] += .14
        return frame
    def classify(frame):
        now[0] += .40 if inject and hazard == "stale" else .12
        if inject and hazard == "lost_focus":
            port.target = None
        if inject and hazard == "escape":
            port.keys.add(27)
        return current
    def accept(target, keys, check_fresh):
        if inject and hazard == "os_declined":
            raise OSError("Incomplete [ input · OS declined")
        sent.append(target)
    port.detector = SimpleNamespace(classify=classify)
    port.grab, port.accept = grab, accept
    port.action_log = lambda event, **fields: rows.append((event, fields))
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")
    for _ in range(4):
        actions.tick()
        now[0] += .08
    assert actions.events.ready
    current = "shared_mission"
    actions.tick()
    now[0] += 1.1 if hazard == "gap" else .08
    inject = True
    actions.tick()
    assert sent == ([GAME] if hazard == "none" else [])
    if hazard == "stale":
        assert rows[-1][1]["state"] == "stale_frame"
    elif hazard == "gap":
        assert rows[-1][1]["gap_reset"]
    elif hazard == "lost_focus":
        assert actions.running and rows[-1][0] == "focus_pause"
    elif hazard == "none":
        assert rows[-1] == ("dispatch", dict(feature=current, result="os_inserted_down_up"))
    else:
        assert not actions.running and rows[-1][0] == "stop"
        if hazard == "os_declined":
            assert rows[-2][1]["result"] == "os_declined"


def test_action_log_rotation_and_privacy(tmp_path):
    import json
    from datetime import datetime
    from types import SimpleNamespace
    from prompt_action_log import ActionLog
    port = Port()
    port.action_log = ActionLog(tmp_path, "test")
    port.action_log.limit = 500
    port.grab = lambda target: Image.new("L", (2, 2))
    port.detector = SimpleNamespace(classify=lambda frame: "private mission or chat text")
    actions = GameActions(port)
    for _ in range(10):
        actions.toggle_auto("shared_mission")
        actions.tick()
        assert not actions.running
    logs = list(tmp_path.glob("*.jsonl"))
    assert len(logs) == 2
    for path in logs:
        assert path.stat().st_size <= port.action_log.limit
        content = path.read_text()
        assert "private mission or chat text" not in content
        for line in content.splitlines():
            assert datetime.fromisoformat(json.loads(line)["utc"]).utcoffset().total_seconds() == 0

def test_native_prompt_transport_headless(monkeypatch):
    """Run the real encoder against synthetic pixels, with a mock focus source."""
    import subprocess
    import time
    from test_runtime_game_actions import native_double
    if sys.platform != "win32":
        pytest.skip("Windows capture helper")
    native = native_double()
    run = subprocess.run
    def synthetic(args, **kwargs):
        assert args[1:] == [str(GAME[0]), str(GAME[1]), "--prompt"]
        return run([args[0], "--self-test-prompt"], **kwargs)
    monkeypatch.setattr(subprocess, "run", synthetic)
    before = time.perf_counter()
    with native.grab(GAME) as frame:
        assert frame.size == (980, 525)
        assert before <= frame.info["capture_started"] <= time.perf_counter()
        assert frame.mode == "RGB"


@pytest.mark.parametrize("extra", [PARTY, [(55, 30, "friend request")], [(60, 70, "invite")]])
def test_damaged_mission_rejects_conflicting_headers(extra):
    rows = [(293, 30, "cdntrac€ sharéd:"), (30, 67, "mission(placeholder)")]
    assert prompt_ocr.damaged_mission(rows)
    assert not prompt_ocr.damaged_mission(rows + extra)



@pytest.mark.parametrize("paired_clear_ocr", [False, True])
def test_mission_trial_cadence(paired_clear_ocr):
    """Replay acquisition times from the trial with original or headless clear-HUD OCR cost."""
    from types import SimpleNamespace

    # End time within the UTC minute, age at decision and OCR duration (ms).
    clear = [(40628, 473, 298), (41564, 437, 298), (42542, 492, 301),
             (43531, 480, 294), (44513, 492, 296), (45532, 507, 312), (46534, 471, 320)]
    mission = [(47342, 296, 154), (48170, 303, 162), (48974, 289, 145),
               (49840, 343, 152), (50733, 374, 149), (51765, 516, 316)]
    port, now, sent = Port(), [0.0], []
    observations = []

    def grab(target):
        frame = Image.new("L", (1, 1))
        frame.info["capture_started"] = now[0]
        now[0] += (age - ocr) / 1000
        return frame

    def classify(frame):
        now[0] += (202 if paired_clear_ocr and label == "no_prompt" else ocr) / 1000
        return label

    port.grab = grab
    port.detector = SimpleNamespace(classify=classify)
    port.accept = lambda target, keys, check_fresh: sent.append((target, end))
    port.action_log = lambda event, **fields: observations.append((event, fields))
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")
    for label, frames in [("no_prompt", clear), ("shared_mission", mission)]:
        for end, age, ocr in frames:
            now[0] = (end - age) / 1000
            actions.tick()

    assert sent == [(GAME, 48170)]
    assert observations[-1][1]["state"] == "stale_frame"


def test_slow_clear_sequence_still_needs_three_samples_and_bounded_gaps():
    from prompt_events import PromptEvents

    events = PromptEvents()
    events.mark_dispatched()
    for stamp in (0, 1.05):
        events.observe("no_prompt", stamp)
    assert not events.ready
    events.observe("no_prompt", 2.10)
    assert events.ready
    events.observe("shared_mission", 3.15)
    assert events.observe("shared_mission", 4.36) is None
    assert events.observe("shared_mission", 4.60) == "shared_mission"


def test_mission_trial_with_interrupted_initial_clear():
    from types import SimpleNamespace

    # Logged completion times within 19:05 UTC and frame ages, in milliseconds.
    labels = {"C": "no_prompt", "U": "uncertain", "M": "shared_mission"}
    sequence = [
        (30749, 338, "C"), (31493, 282, "U"), (32219, 263, "U"),
        (33014, 318, "C"), (33797, 308, "C"), (34546, 278, "U"),
        (35359, 331, "C"), (36082, 262, "U"), (36823, 275, "U"),
        (37709, 421, "M"), (38451, 274, "M"), (39331, 412, "M"),
        (40068, 286, "M"), (40809, 275, "M"), (41564, 283, "M"),
    ]
    port, sent, now = Port(), [], [0.]
    port.grab = lambda target: Image.new("L", (1, 1))

    def classify(frame):
        now[0] = end / 1000
        return labels[symbol]

    port.detector = SimpleNamespace(classify=classify)
    port.accept = lambda target, keys, check_fresh: sent.append((target, end))
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")
    for end, age, symbol in sequence:
        now[0] = (end - age) / 1000
        actions.tick()
        if end <= 35359:
            assert actions.events.ready
    assert sent == [(GAME, 38451)]


@pytest.mark.parametrize("interruption", ["uncertain", "other_notification", "gap", "stale"])
def test_consumed_prompt_requires_continuous_clear(interruption):
    from prompt_events import PromptEvents

    events = PromptEvents()
    assert events.observe("shared_mission", 0) is None
    assert events.observe("shared_mission", .3) == "shared_mission"
    events.mark_dispatched()
    events.observe("no_prompt", 1)
    events.observe("no_prompt", 1.6)
    if interruption == "stale":
        events.reset_continuity()
    elif interruption != "gap":
        events.observe(interruption, 2)
    events.observe("no_prompt", 3)
    assert not events.ready
    for t in (3.4, 3.8, 4.2):
        assert events.observe("shared_mission", t) is None


@pytest.mark.parametrize("rows,expected", [
    (LOOKALIKE + BUTTONS, "unexpected_header"),
    (BUTTONS, "header_count"),
    (MISSION + [BUTTONS[1]], "accept_count"),
    (MISSION + [BUTTONS[0]], "decline_count"),
    (MISSION + [BUTTONS[0], (504, 210, "decline ]")], "button_alignment"),
    ([(293, 30, "cdntrac shared:"), (30, 67, "mission(placeholder)")], "retry_header_count"),
    ([], "bearing_missing"),
])
def test_uncertain_reason_logged_without_ocr_text(monkeypatch, rows, expected):
    private_row = (0, 0, "private trail message")
    monkeypatch.setattr(prompt_ocr, "read_regions",
                        lambda panel, compass=None: (rows + [private_row] if rows and compass else [], []))
    port = Port()
    port.detector = prompt_ocr.WindowsPromptOCR()
    port.grab = lambda target: Image.new("RGB", (980, 525))
    logged = []
    port.action_log = lambda event, **fields: logged.append((event, fields))
    actions = GameActions(port, lambda: 1.)
    actions.toggle_auto("shared_mission")
    actions.tick()
    event, fields = logged[-1]
    assert event == "observation" and fields["label"] == "uncertain"
    assert fields["ocr_reason"] == expected
    assert "private trail message" not in str(logged)


def test_armed_1908_trial_uncertain_sequence_withholds_dispatch():
    from types import SimpleNamespace

    # UTC completion time within 19:08 and frame age in ms.
    clear = [(19359, 327), (20204, 356), (21021, 320)]
    offer = [(33722, 325), (34669, 421), (35552, 365), (36420, 356),
             (37336, 378), (38206, 317), (39072, 342)]
    port, sent, now = Port(), [], [0.]
    port.grab = lambda target: Image.new("L", (1, 1))

    def classify(frame):
        now[0] = end / 1000
        return label

    port.detector = SimpleNamespace(classify=classify)
    port.accept = lambda target, keys, check_fresh: sent.append(target)
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")
    before_offer = [(21834, 328), (22739, 422), (23595, 377), (24493, 396),
                    (25261, 289), (26116, 367), (26935, 339), (27770, 344),
                    (28671, 332), (29490, 323), (30299, 319), (31119, 339),
                    (32000, 367), (32883, 373)]
    for end, age in clear + before_offer + offer + [(39983, 365)]:
        label = "uncertain" if end == 25261 or (end, age) in offer else "no_prompt"
        now[0] = (end - age) / 1000
        actions.tick()
        if end >= 21021:
            assert actions.events.ready
    assert not sent


@pytest.mark.parametrize("hide_decline,expected", [(False, "shared_mission"), (True, "uncertain")])
def test_local_elevator_sign_mission(hide_decline, expected):
    """Read the opt-in local diagnostic frame; alter only an in-memory crop."""
    import os
    if sys.platform != "win32":
        pytest.skip("Local Windows OCR corpus")
    folder = Path(os.environ["LOCALAPPDATA"]) / "StarCitizenAIMate/diagnostic-captures"
    path = folder / "shared-mission-20261229T191143294455Z.png"
    if not path.exists():
        pytest.skip("Local diagnostic capture unavailable")
    with Image.open(path) as frame:
        viewport = frame.crop(prompt_ocr.VIEWPORT)
    with viewport:
        if hide_decline:
            viewport.paste(0, (520, 415, 632, 454))
        detector = prompt_ocr.WindowsPromptOCR()
        assert detector.classify(viewport) == expected
        if not hide_decline:
            assert detector.last_reason == "retry_matched"

def test_1913_trial_dispatches_once_on_second_fresh_retry():
    from types import SimpleNamespace

    # Actual observation end times relative to 19:13:00 UTC, and frame ages (ms).
    frames = [
        (54983, 328, "uncertain"), (55842, 388, "no_prompt"),
        (56829, 496, "shared_mission"), (57736, 434, "shared_mission"),
        (58628, 426, "shared_mission"), (59528, 423, "shared_mission"),
        (60460, 445, "shared_mission"), (61379, 431, "shared_mission"),
        (62202, 355, "uncertain"), (66498, 540, "uncertain"),
    ]
    port, now, sent = Port(), [0.], []
    port.grab = lambda target: Image.new("L", (1, 1))

    def classify(frame):
        now[0] = end / 1000
        return label

    port.detector = SimpleNamespace(classify=classify)
    port.accept = lambda target, keys, check_fresh: sent.append((target, end))
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")
    for end, age, label in frames:
        now[0] = (end - age) / 1000
        actions.tick()
    assert sent == [(GAME, 57736)]
    assert not actions.events.ready


@pytest.mark.parametrize("row,bearing,edges,expected", [
    ((720, 125, "hangar"), "330", False, "no_prompt"),
    ((720, 125, "hangar"), "", False, "uncertain"),
    ((720, 125, "hangar"), "330", True, "uncertain"),
    ((275, 171, "accep"), "330", False, "uncertain"),
    ((504, 171, "decii"), "330", False, "uncertain"),
    ((120, 32, "cargo"), "330", False, "uncertain"),
    ((720, 125, "contract shared:"), "330", False, "uncertain"),
])
def test_panel_text_requires_independent_disappearance_evidence(monkeypatch, row, bearing, edges, expected):
    def read(image, compass=None):
        if compass is not None:
            return [row], []
        assert image.size == (980, 92)
        return [(100, 30, bearing)] if bearing else [], []

    monkeypatch.setattr(prompt_ocr, "read_regions", read)
    with Image.new("RGB", (980, 525)) as viewport:
        if edges:
            for x in range(520, 564, 2):
                viewport.putpixel((x, 385), (255, 255, 255))
        assert prompt_ocr.WindowsPromptOCR().classify(viewport) == expected


def test_stale_startup_and_feature_toggle_do_not_duplicate():
    from types import SimpleNamespace

    port, sent, now = Port(), [], [0.]
    port.target = None
    port.grab = lambda target: Image.new("L", (1, 1))

    def classify(frame):
        now[0] += age
        return "shared_mission"

    port.detector = SimpleNamespace(classify=classify)
    port.accept = lambda target, keys, check_fresh: sent.append(target)
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")
    for age in (.1, .1):
        now[0] += .3
        actions.tick()
    assert not sent
    port.target = GAME
    for age in (.1, .51, .1):
        now[0] += .3
        actions.tick()
    assert not sent
    now[0] += .3
    actions.tick()
    assert sent == [GAME]
    for command in (actions.request_party_invitation, actions.cancel_party_invitation):
        command()
        for _ in range(4):
            now[0] += .3
            actions.tick()
    assert sent == [GAME]

def test_saved_clear_with_peripheral_hud_text():
    """Real Windows OCR on a saved HUD with an in-memory background label."""
    import os
    from PIL import ImageDraw, ImageFont

    base = Path(os.environ.get("LOCALAPPDATA", ".")) / "StarCitizenAIMate/party-captures"
    path = next(base.glob("*/no_prompt/1798565344276796700-*.png"), None)
    if sys.platform != "win32" or path is None:
        pytest.skip("Local Windows OCR corpus")
    with Image.open(path) as image, image.crop(prompt_ocr.VIEWPORT) as viewport:
        draw = ImageDraw.Draw(viewport)
        draw.rectangle((712, 332, 931, 372), fill="black")
        draw.text((716, 335), "HANGAR 04", font=ImageFont.truetype("arial.ttf", 25), fill="white")
        with viewport.crop((20, 215, 960, 525)) as panel:
            rows, _ = prompt_ocr.read_regions(panel)
            assert prompt_ocr.panel_result(rows) == ("uncertain", "header_count")
            assert any(text == "hangar 04" for _, _, text in rows)
        detector = prompt_ocr.WindowsPromptOCR()
        assert detector.classify(viewport) == "no_prompt"
        viewport.paste(0, (0, 0, 980, 92))
        assert detector.classify(viewport) == "uncertain"
        assert detector.last_reason == "bearing_missing"


@pytest.mark.parametrize("first,second", [("party_invitation", "shared_mission"),
                                          ("shared_mission", "party_invitation")])
def test_party_request_and_continuous_missions(monkeypatch, first, second):
    port, now, dispatches = Port(), [0.], []
    classes = {"party_invitation": PARTY, "shared_mission": MISSION}
    rows = []
    monkeypatch.setattr(prompt_ocr, "read_regions",
                        lambda *regions: (rows, [] if rows else [(200, 40, "330")]))
    port.detector = prompt_ocr.WindowsPromptOCR()
    port.grab = lambda target: Image.new("RGB", (980, 525))
    port.accept = lambda *args: dispatches.append(actions.dispatch_feature)
    actions = GameActions(port, lambda: now[0])

    def show(header, count):
        nonlocal rows
        rows = header + BUTTONS if header else []
        for _ in range(count):
            now[0] += .5
            actions.tick()

    actions.toggle_auto("shared_mission")
    actions.request_party_invitation()
    show(classes[first], 2)
    show(PARTY + MISSION, 1)
    show(LOOKALIKE, 1)
    assert dispatches == [first]
    show([], 3)
    show(classes[second], 2)
    assert dispatches == [first, second]
    assert actions.auto == {"shared_mission"} and not actions.party_pending
    show([], 3)
    show(PARTY, 3)
    assert dispatches == [first, second]

# Transcribed first-pass structure of the riveted-background invitation.
DAMAGED_PARTY = [(313, 29, "sender"), (54, 69, "pprty irwite receiyed: accept invitation?"),
                 (275, 170, "acfept decline (j)")]


@pytest.mark.parametrize("first, retry, expected", [
    (DAMAGED_PARTY, DAMAGED_PARTY[:1] + PARTY + BUTTONS, "party_invitation"),
    (DAMAGED_PARTY, PARTY + BUTTONS, "uncertain"),
    (DAMAGED_PARTY, DAMAGED_PARTY[:1] + PARTY + BUTTONS[:1], "uncertain"),
    (DAMAGED_PARTY, DAMAGED_PARTY[:1] + PARTY + [BUTTONS[0], (504, 205, "decline")], "uncertain"),
    (DAMAGED_PARTY, DAMAGED_PARTY[:1] + LOOKALIKE + BUTTONS, "uncertain"),
    (DAMAGED_PARTY, DAMAGED_PARTY[:1] + MISSION + BUTTONS, "uncertain"),
    (DAMAGED_PARTY, DAMAGED_PARTY[:1] + PARTY + MISSION + BUTTONS, "uncertain"),
    (DAMAGED_PARTY + MISSION, None, "uncertain"),
    (DAMAGED_PARTY[:1] + LOOKALIKE + DAMAGED_PARTY[2:], None, "uncertain"),
    (DAMAGED_PARTY[:2], None, "uncertain"),
])
def test_party_retry_requires_independent_exact_read(monkeypatch, first, retry, expected):
    reads = iter([first] if retry is None else [first, retry])
    monkeypatch.setattr(prompt_ocr, "read_regions", lambda *regions: (next(reads), []))
    with Image.new("RGB", (980, 525)) as viewport:
        assert prompt_ocr.WindowsPromptOCR().classify(viewport) == expected
    assert next(reads, None) is None

@pytest.mark.parametrize("obscured", [None, (501, 165, 611, 198), (42, 64, 292, 109)])
def test_local_background_party_retry(obscured):
    import os
    base = Path(os.environ.get("LOCALAPPDATA", ".")) / "StarCitizenAIMate/party-captures"
    path = next(base.glob("*/party_invitation/1798565953992761000-*.png"), None)
    if sys.platform != "win32" or path is None:
        pytest.skip("Local 17:39 Windows OCR capture unavailable")
    with Image.open(path) as frame, frame.crop(prompt_ocr.VIEWPORT) as viewport:
        if obscured:
            x, y, right, bottom = obscured
            viewport.paste(0, (x + 20, y + 215, right + 20, bottom + 215))
        detector = prompt_ocr.WindowsPromptOCR()
        if obscured:
            assert detector.classify(viewport) == "uncertain"
        else:
            assert detector.classify(viewport) == "party_invitation"
            assert detector.last_reason == "party_retry_matched"


KEYCAP_PARTY = [(314, 31, "sender"), *PARTY, (277, 171, "accept c"), (505, 172, "decline ]")]


@pytest.mark.parametrize("first,retry,expected", [
    (KEYCAP_PARTY, KEYCAP_PARTY[:1] + PARTY + BUTTONS, "party_invitation"),
    (KEYCAP_PARTY, KEYCAP_PARTY, "uncertain"),
    (KEYCAP_PARTY, KEYCAP_PARTY[:1] + PARTY + BUTTONS[:1], "uncertain"),
    (KEYCAP_PARTY, KEYCAP_PARTY[:1] + PARTY + [BUTTONS[0], (504, 194, "decline")], "uncertain"),
    (KEYCAP_PARTY, [(314, 31, "other")] + PARTY + BUTTONS, "uncertain"),
    (KEYCAP_PARTY, KEYCAP_PARTY[:1] + MISSION + BUTTONS, "uncertain"),
    (KEYCAP_PARTY, KEYCAP_PARTY[:1] + LOOKALIKE + BUTTONS, "uncertain"),
    (KEYCAP_PARTY + PARTY, None, "uncertain"),
    (KEYCAP_PARTY + MISSION, None, "uncertain"),
    (KEYCAP_PARTY[:2] + [(277, 171, "accept chat"), BUTTONS[-1]], None, "uncertain"),
    (KEYCAP_PARTY[:3] + [(505, 210, "decline")], None, "uncertain"),
])
def test_party_keycap_retry(monkeypatch, first, retry, expected):
    reads = iter([first] if retry is None else [first, retry])
    monkeypatch.setattr(prompt_ocr, "read_regions", lambda *regions: (next(reads), []))
    with Image.new("RGB", (980, 525)) as viewport:
        assert prompt_ocr.WindowsPromptOCR().classify(viewport) == expected
    assert next(reads, None) is None


@pytest.mark.parametrize("mask", [None, (265, 164, 376, 199), (498, 164, 613, 199), (48, 62, 292, 112)])
def test_saved_party_accept_keycap(mask):
    import os
    base = Path(os.environ.get("LOCALAPPDATA", ".")) / "StarCitizenAIMate/diagnostic-captures"
    path = base / "party-heading-20261229T194809625323Z.png"
    if sys.platform != "win32" or not path.is_file():
        pytest.skip("Local 19:48 Windows OCR capture unavailable")
    with Image.open(path) as viewport:
        if mask:
            x, y, right, bottom = mask
            viewport.paste(0, (20+x, 215+y, 20+right, 215+bottom))
        reader = prompt_ocr.WindowsPromptOCR()
        if mask:
            assert reader.classify(viewport) == "uncertain"
        else:
            assert reader.classify(viewport) == "party_invitation"
            assert reader.last_reason == "party_keycap_retry_matched"


def captured_party_pair():
    from prompt_detector import data_dir
    folder = data_dir() / "diagnostic-captures" / "party-header-pair-90fd9c73de3249da8a7b1e12bda3b44b"
    paths = [folder / "frame-1.png", folder / "frame-2.png"]
    if sys.platform != "win32" or not all(path.is_file() for path in paths):
        pytest.skip("Local 19:57 Windows OCR capture pair unavailable")
    return paths


@pytest.mark.parametrize("mask", [None, (25, 55, 925, 115), (640, 55, 925, 115),
                                  (265, 164, 376, 199), (498, 164, 613, 199)])
def test_captured_party_title_retry(mask):
    reader = prompt_ocr.WindowsPromptOCR()
    for path in captured_party_pair():
        with Image.open(path) as frame:
            if mask:
                x, y, right, bottom = mask
                frame.paste(0, (20+x, 215+y, 20+right, 215+bottom))
                assert reader.classify(frame) == "uncertain"
            else:
                assert reader.classify(frame) == "party_invitation"
                assert reader.last_reason == "party_title_retry_matched"


def test_captured_party_confirms_once():
    paths = captured_party_pair()
    port, now, sent = Port(), [0.], []
    port.detector = prompt_ocr.WindowsPromptOCR()
    port.grab = lambda target: Image.open(path)
    port.accept = lambda target, keys, check_fresh: sent.append(target)
    actions = GameActions(port, lambda: now[0])
    actions.request_party_invitation()
    for index, path in enumerate([*paths, *paths]):
        now[0] += .989
        actions.tick()
        assert sent == ([] if index == 0 else [GAME])
