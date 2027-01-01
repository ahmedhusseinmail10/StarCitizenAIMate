"""All sends and foreground observations in these tests are doubles."""
import csv
import ctypes as C
import json
import sys
import threading
from collections import deque
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import prompt_detector as model
from runtime_game_actions import GameActions, WindowsGamePort, Input
from runtime_key_edges import KeyEdges
from test_runtime_game_actions import GAME, Port, native_double


def listener():
    keys = KeyEdges.__new__(KeyEdges)
    keys.lock = threading.Lock()
    keys.presses = deque()
    keys.escape = keys.down = keys.training = keys.overflow = False
    keys.error = None
    keys.close = lambda: None
    return keys


def test_brief_press_and_release_between_ticks():
    port, keys = Port(), listener()
    port.listen = lambda: keys
    action = GameActions(port, lambda: 1)
    action.train_party("no_prompt")
    for pressed in (True, True, False):
        keys.observe(0x77, pressed, GAME[0], .98)
    action.tick()
    assert len(port.events) == 1 and "saved" in action.last_capture
    keys.observe(0x77, True, GAME[0]+1, .99)
    keys.observe(0x77, False, GAME[0]+1, .99)
    action.tick()
    port.target = None
    action.tick()
    assert not action.running and len(port.events) == 1
    assert "focus changed" in action.party_status and "F8 ignored" in action.last_capture


def test_held_fallback_and_late_hook_save_once_per_press():
    port, keys, now = Port(), listener(), [1.]
    log = []
    port.record_training = log.append
    port.listen = lambda: keys
    action = GameActions(port, lambda: now[0])
    action.train_party("party_invitation")
    action.tick()  # Game acquired with F8 up.
    now[0] = 1.1
    port.keys.add(0x77)
    action.tick()
    keys.observe(0x77, True, GAME[0], 1.09)
    action.tick()
    assert len(port.events) == 1
    port.keys.clear()
    now[0] = 1.2
    action.tick()
    keys.observe(0x77, False, GAME[0], 1.19)
    keys.observe(0x77, True, GAME[0], 1.25)
    port.keys.add(0x77)
    now[0] = 1.3
    action.tick()
    action.tick()
    assert len(port.events) == 2
    assert sum("held fallback" in row for row in log) == 1
    assert sum("F8 observed · hook" in row for row in log) == 1
    assert sum("Capture starting" in row for row in log) == 2


@pytest.mark.parametrize("outcome", ["saved", "switch", "escape", "manual stop", "failure"])
def test_one_shot_requires_acquired_game_and_disarms(outcome):
    port, keys, now = Port(), listener(), [0.]
    port.listen = lambda: keys
    log = []
    port.record_training = log.append
    port.target = None
    action = GameActions(port, lambda: now[0])
    action.train_party("party_invitation", one_shot=True)
    action.tick()
    now[0] = 10.
    port.target = GAME
    action.tick()
    keys.observe(0x77, True, GAME[0], 10.1)
    now[0] = 10.99
    action.tick()
    assert not port.events
    if outcome == "switch":
        port.target = None
        port.focus_reason = "foreground changed during check"
    elif outcome == "escape":
        keys.observe(27, True, GAME[0], 10.99)
    elif outcome == "manual stop":
        action.stop()
    elif outcome == "failure":
        def fail(*args):
            raise OSError("mock write error")
        port.capture_example = fail
    now[0] = 11.
    action.tick()
    now[0] = 13.
    action.tick()
    assert not action.running
    assert len(port.events) == int(outcome == "saved")
    if outcome == "switch":
        assert any("foreground changed during check" in row and "capture attempts 0" in row for row in log)
    if outcome == "failure":
        assert any("mock write error" in row and "capture attempts 1" in row for row in log)


def test_escape_between_ticks_stops_all_and_no_move():
    port, keys = Port(), listener()
    port.listen = lambda: keys
    action = GameActions(port)
    action.keep_active(True)
    action.train_party("no_prompt")
    keys.observe(27, True, GAME[0], 0)
    keys.observe(27, False, GAME[0], 0)
    action.tick()
    assert not action.running and not port.events


def test_mission_auto_mode_and_new_event_boundary():
    enabled = "shared_mission"
    class Detector:
        def classify(self, frame):
            return observed[0]
    port = Port()
    observed, now = [enabled], [0]
    port.detector = Detector()
    port.grab = lambda target: Image.new("L", (10, 10))
    port.accept = lambda target, keys, check_fresh: port.events.append((observed[0], target))
    action = GameActions(port, lambda: now[0])
    def show(label, count):
        observed[0] = label
        for _ in range(count):
            now[0] += .25
            action.tick()
    action.toggle_auto(enabled)
    show(enabled, 6)
    assert port.events == [(enabled, GAME)]
    show("no_prompt", 6)
    show("other_notification", 4)
    show(next(label for label in model.LABELS[:2] if label != enabled), 4)
    assert port.events == [(enabled, GAME)]
    show(enabled, 5)
    show("uncertain", 3)
    show("no_prompt", 2)
    show(enabled, 4)
    assert port.events == [(enabled, GAME)] * 2
    show("no_prompt", 6)
    show(enabled, 3)
    assert port.events == [(enabled, GAME)] * 3
    port.target = None
    show(enabled, 1)
    assert action.auto == {enabled} and "Paused" in action.auto_status


def test_keep_active_reacquires_full_interval_checks_idle_and_stops():
    port, now = Port(), [0.]
    action = GameActions(port, lambda: now[0])
    action.keep_active(True)
    def tick(t, target, idle):
        now[0], port.target, port.idle = t, target, idle
        action.tick()
    tick(0, GAME, 90_000)
    tick(59.99, GAME, 90_000)
    tick(60, None, 90_000)
    tick(101, GAME, 90_000)
    tick(160.99, GAME, 90_000)
    tick(161, GAME, 59_999)
    assert not port.events
    tick(162, GAME, 60_000)
    tick(221.99, GAME, 90_000)
    tick(222, GAME, 90_000)
    action.keep_active(False)
    tick(500, GAME, 90_000)
    assert port.events == [("move", GAME, 1), ("move", GAME, -1)]


@pytest.mark.parametrize("key", [1, 2, 16, 17, 18, 27, 91])
def test_mouse_guard_withholds_when_user_has_controls(key):
    native = native_double()
    native.held = lambda vk: vk == key
    native.send = lambda *args: pytest.fail("input sent with active controls")
    with pytest.raises(OSError, match="withheld"):
        native.move(GAME, 1)


def test_native_bracket_guard_and_partial_cleanup():
    native = native_double()
    native.layout = lambda tid: 1
    native.key_for_char = lambda char, layout: 219 if char == "[" else -1
    native.scan_code = lambda vk, mode, layout: 26
    packets = []
    def send(count, ptr, size):
        assert size == C.sizeof(Input)
        for packet in C.cast(ptr, C.POINTER(Input))[:count]:
            key = packet.payload.keyboard
            packets.append((packet.kind, key.scan, key.flags))
        return 1
    native.send = send
    with pytest.raises(OSError, match="Incomplete"):
        native.accept(GAME, None)
    assert packets == [(1, 26, 8), (1, 26, 10), (1, 26, 10)]
    native.foreground = lambda: None
    with pytest.raises(OSError, match="withheld"):
        native.accept(GAME, None)
    assert len(packets) == 3


def make_sheet(base):
    fields, rows = model.FIELDS, []
    for split in ("train", "holdout"):
        tick = 10**18
        seq = 0
        for event in range(2):
            for label in ("other_notification", "uncertain", "no_prompt", "party_invitation",
                          "no_prompt", "shared_mission"):
                for _ in range(6):
                    tick += 250_000_000
                    seq += 1
                    path = Path(split, label, f"{tick}-mock.png")
                    dest = base / "party-captures" / path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    image = Image.new("L", (100, 40), 30 + model.LABELS.index(label)*40)
                    image.paste(255, (10, 10, 25, 19))
                    image.putpixel((98, 38), seq + (128 if split == "holdout" else 0))
                    image.save(dest)
                    rows.append((path.as_posix(), label, label, f"{label}-{event}", split))
    with (base / "prompt-review.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)


def test_local_training_holdout_and_gate(tmp_path):
    make_sheet(tmp_path)
    assert model.load_approved(tmp_path) is None
    model.fit(tmp_path, (0, 0, 96, 32))
    assert model.evaluate(tmp_path)
    assert model.load_approved(tmp_path) is None
    assert model.evaluate(tmp_path, approve=True)
    detector = model.load_approved(tmp_path)
    with pytest.raises(ValueError, match="dimensions"):
        detector.classify(Image.new("L", (1, 1)))
    # Drive the actual classifier through foreground ticks to the packed keyboard
    # pair. Both the game frame source and Windows input sink are local doubles.
    native = native_double()
    native.detector = detector
    native.listen = listener
    native.layout = lambda tid: 1
    native.key_for_char = lambda char, layout: 219
    native.scan_code = lambda vk, mode, layout: 26
    sent = []
    def sink(count, ptr, size):
        sent.extend((p.kind, p.payload.keyboard.flags) for p in C.cast(ptr, C.POINTER(Input))[:count])
        return count
    native.send = sink
    now = [0.]
    current = ["no_prompt"]
    samples = tmp_path / "party-captures/holdout"
    native.grab = lambda target: Image.open(next((samples/current[0]).glob("*.png")))
    actions = GameActions(native, lambda: now[0])
    actions.toggle_auto("shared_mission")
    for prompt in ["no_prompt"]*6 + ["other_notification"]*3 + ["shared_mission"]*5:
        current[0] = prompt
        now[0] += .25
        actions.tick()
    assert sent == [(1, 8), (1, 10)]
    actions.stop()

    candidate_file = tmp_path / "prompt-detector.candidate.json"
    candidate = json.loads(candidate_file.read_text())
    candidate["sessions"].append("holdout")
    candidate_file.write_text(json.dumps(candidate))
    with pytest.raises(ValueError, match="overlaps"):
        model.evaluate(tmp_path)


def test_review_roundtrip_preserves_original_and_rejects_stale_edit(tmp_path):
    from prompt_review import save_review
    image = tmp_path / "party-captures/run/uncertain/123-original.png"
    image.parent.mkdir(parents=True)
    Image.new("L", (20, 20), 70).save(image)
    original_image = image.read_bytes()
    model.inventory(tmp_path)
    sheet = tmp_path / "prompt-review.csv"
    original_sheet = sheet.read_bytes()
    with sheet.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows[0].update(reviewed_label="no_prompt", event="clear-a", split="train")
    saved = save_review(sheet, original_sheet, rows)
    model.inventory(tmp_path)
    assert sheet.read_bytes() == saved and original_image == image.read_bytes()
    with pytest.raises(ValueError, match="changed elsewhere"):
        save_review(sheet, original_sheet, rows)


def test_gui_independent_ocr_controls(tmp_path):
    import subprocess
    # The other Tk regression cases also create each GUI in a fresh interpreter.
    subprocess.run([sys.executable, "-B", __file__, str(tmp_path)], check=True, timeout=30)


def check_approved_gui(tmp_path):
    import tkinter as tk
    from aimate_boarding_runtime import build_ui
    port = Port()
    port.detector = object()
    port.target = None
    root = tk.Tk()
    try:
        prefs = tmp_path / "runtime-ui.json"
        prefs.write_text('{"scale":225}', encoding="utf8")
        _, _, scale, canvas, _, _ = build_ui(root, prefs, port)
        root.geometry("1000x700+0+0")
        root.update()
        panel = canvas.winfo_children()[0]
        card = panel.nametowidget("party_missions.!frame2")
        party = card.nametowidget("party.trigger")
        microphone = card.nametowidget("party.add")
        mission = card.nametowidget("mission.switch")

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        controls = [w for w in descendants(party.master)
                    if w.winfo_class() in {"TButton", "TCheckbutton", "TCombobox", "Menubutton"}]
        assert set(controls) == {party, microphone}
        assert mission.cget("style") == "Switch.TCheckbutton"
        assert all(w.cget("image") and str(w.cget("compound")) == "image" for w in controls)

        def click(widget):
            # Scroll the mapped native window to the control. Both the graphic
            # and the text must fit, be unobscured, and receive pointer events.
            top = widget.winfo_rooty() - panel.winfo_rooty()
            canvas.yview_moveto(max(0, top - 80) / panel.winfo_height())
            root.update()
            assert widget.winfo_ismapped()
            w, h = widget.winfo_width(), widget.winfo_height()
            assert w >= widget.winfo_reqwidth() and h >= widget.winfo_reqheight()
            for dx, dy in ((2, 2), (w - 3, h - 3)):
                assert root.winfo_containing(widget.winfo_rootx() + dx, widget.winfo_rooty() + dy) == widget
            widget.event_generate("<ButtonPress-1>", x=w//2, y=h//2)
            widget.event_generate("<ButtonRelease-1>", x=w//2, y=h//2)
            root.update()

        assert scale.get() == 225
        for size in (225, 200, 175):
            scale.set(size)
            root.update()
            assert scale.get() == size
            assert mission.instate(["!selected", "!disabled"]) and party.instate(["!disabled"])
            assert party.cget("text") == "Run Accept Party Invitation"
            click(party)
            assert party.cget("text") == "Cancel Accept Party Invitation"
            assert mission.instate(["!selected"])
            click(mission)
            click(party)
            assert party.cget("text") == "Run Accept Party Invitation"
            assert mission.instate(["selected"]) and str(mission.cget("text")).strip() == "On"
            root._aimate_emergency.invoke()
        assert not port.events
    finally:
        root.destroy()


def test_failed_evaluation_never_unlocks(tmp_path):
    make_sheet(tmp_path)
    model.fit(tmp_path, (0, 0, 96, 32))
    path = next((tmp_path / "party-captures/holdout/other_notification").glob("*.png"))
    frame = Image.new("L", (100, 40), 30)
    frame.paste(255, (10, 10, 25, 19))
    frame.putpixel((99, 39), 200)
    frame.save(path)
    assert not model.evaluate(tmp_path, approve=True)
    assert model.load_approved(tmp_path) is None


if __name__ == "__main__":
    check_approved_gui(Path(sys.argv[1]))


@pytest.mark.parametrize("stage", ["capture", "ocr", "dispatch", "dispatch_stale"])
@pytest.mark.parametrize("feature", model.LABELS[:2])
def test_auto_discards_interrupted_work_and_reconfirms(stage, feature):
    from types import SimpleNamespace
    from test_runtime_game_actions import native_double

    port = native_double()
    now, sent, captures, reads = [0.], [], [], []
    target = GAME
    interrupt = False

    def change_focus():
        nonlocal target
        # Same game after an away-and-back foreground event.
        target = (*GAME, 2)

    def grab(current):
        assert current == target
        captures.append(current)
        if interrupt and stage == "capture":
            change_focus()
        return Image.new("L", (1, 1))

    def classify(frame):
        reads.append(1)
        if interrupt and stage == "ocr":
            change_focus()
        return feature

    def scan(*args):
        if interrupt and stage == "dispatch":
            change_focus()
        if interrupt and stage == "dispatch_stale":
            now[0] += .51
        return 26

    port.foreground = lambda: target
    port.grab = grab
    port.listen = listener
    port.detector = SimpleNamespace(classify=classify)
    port.layout = lambda tid: 1
    port.key_for_char = lambda char, layout: 219
    port.scan_code = scan
    def insert(count, packets, size):
        sent.append(target)
        return count
    port.send = insert
    action = GameActions(port, lambda: now[0])
    if feature == "party_invitation":
        action.request_party_invitation()
    else:
        action.toggle_auto(feature)
    action.tick()
    interrupt = True
    now[0] += .3
    action.tick()
    cancelled = feature == "party_invitation" and stage != "dispatch_stale"
    assert not sent and action.selected_prompts == (set() if cancelled else {feature})
    assert len(reads) == (1 if stage == "capture" else 2)
    interrupt = False
    if cancelled:
        action.request_party_invitation()
    for count in (0, 1, 1):
        now[0] += .3
        action.tick()
        assert len(sent) == count


@pytest.mark.parametrize("end", ["switch", "stop", "escape"])
def test_pause_keeps_consumed_mission_until_verified_clear_and_honors_stop(end):
    feature = "shared_mission"
    from types import SimpleNamespace

    port, now, captures = Port(), [0.], []
    label = feature
    def grab(target):
        assert target == GAME == port.target
        captures.append(target)
        return Image.new("L", (1, 1))
    port.grab = grab
    port.detector = SimpleNamespace(classify=lambda frame: label)
    port.accept = lambda target, keys, check_fresh: port.events.append(target)
    action = GameActions(port, lambda: now[0])

    def show(value, count):
        nonlocal label
        label = value
        for _ in range(count):
            now[0] += .5
            action.tick()

    show(feature, 3)
    assert not captures and not action.auto
    action.toggle_auto(feature)
    show(feature, 4)
    show("no_prompt", 2)
    port.target = None
    show("no_prompt", 4)
    assert len(captures) == 6 and action.auto == {feature}
    port.target = GAME
    show("no_prompt", 1)
    show(feature, 5)
    assert port.events == [GAME]
    for episode in (2, 3):
        show("no_prompt", 3)
        show("uncertain", 2)
        show(feature, 4)
        assert port.events == [GAME] * episode
    port.target = None
    action.tick()
    if end == "stop":
        action.stop()
    elif end == "escape":
        port.keys.add(27)
        action.tick()
        port.keys.clear()
    else:
        action.toggle_auto(feature)
    count = len(captures)
    port.target = GAME
    show(feature, 4)
    assert not action.running and len(captures) == count
    action.toggle_auto(feature)
    show(feature, 3)
    assert len(port.events) == 3

def test_foreground_epoch_invalidates_return_to_same_window():
    from types import SimpleNamespace
    from runtime_game_actions import GuiInfo

    port = WindowsGamePort.__new__(WindowsGamePort)
    port.listener = SimpleNamespace(focus_epoch=7)
    port.front = lambda: GAME[0]
    port.identity = lambda hwnd: GAME
    port.visible = lambda hwnd: True
    port.minimized = lambda hwnd: False
    def gui(tid, ptr):
        info = C.cast(ptr, C.POINTER(GuiInfo)).contents
        info.active = info.focus = GAME[0]
        return True
    port.gui = gui
    target = port.foreground()
    assert target == (*GAME, 7)
    port.listener.focus_epoch += 2
    assert port.foreground() != target
    def interrupted(tid, ptr):
        port.listener.focus_epoch += 2
        return gui(tid, ptr)
    port.gui = interrupted
    assert port.foreground() is None
