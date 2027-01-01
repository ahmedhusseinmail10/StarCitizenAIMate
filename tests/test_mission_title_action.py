"""The live mission rule with generated frames, OCR lines and an input sink."""
import ctypes
import sys
from pathlib import Path

from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prompt_ocr import LivePromptOCR, MISSION_TITLE_BOX
from runtime_game_actions import GameActions, Input
from test_runtime_game_actions import GAME, native_double


class Reader:
    def __init__(self):
        self.lines = ["contract shared"]
        self.bearing = ["330"]
        self.calls = []
        self.after_read = lambda: None

    def read(self, image):
        self.calls.append(image.size)
        self.after_read()
        lines = self.bearing if image.size == (980, 92) else self.lines
        return [(0, i, text) for i, text in enumerate(lines)]

    def close(self):
        pass


@pytest.mark.skipif(sys.platform != "win32", reason="Requires packaged Windows bitmap helper")
def test_scaled_capture_transport(monkeypatch):
    import subprocess
    import time
    port = native_double()
    run = subprocess.run

    def synthetic(args, **kwargs):
        assert args[1:] == [str(GAME[0]), str(GAME[1]), "--mission-prompt"]
        return run([args[0], "--self-test-mission-prompt", "3441", "1441"], **kwargs)

    monkeypatch.setattr(subprocess, "run", synthetic)
    start = time.perf_counter()
    with port.grab_mission(GAME) as frame:
        assert frame.size == (897, 351)
        assert frame.info["mission_client_size"] == (3441, 1441)
        assert start <= frame.info["capture_started"] <= time.perf_counter()
        assert LivePromptOCR(Reader()).classify_enabled(frame, {"shared_mission"}, False) == "shared_mission"


@pytest.fixture
def session():
    reader = Reader()
    port = native_double()
    port.detector = LivePromptOCR(reader)
    port.listen = lambda: None
    port.action_log = lambda *args, **kwargs: None
    port.layout = lambda tid: 1
    port.key_for_char = lambda key, layout: 219 if key == "[" else -1
    port.scan_code = lambda vk, mode, layout: 26
    inserted = []

    def send(count, data, size):
        inserted.append([(packet.payload.keyboard.scan, packet.payload.keyboard.flags)
                         for packet in ctypes.cast(data, ctypes.POINTER(Input))[:count]])
        return count

    port.send = send
    def frame(target):
        image = Image.new("L", (1344, 525))
        image.info["mission_client_size"] = (3840, 2160)
        return image
    port.grab_mission = frame
    now = [0.]
    actions = GameActions(port, lambda: now[0])

    def tick():
        now[0] += .25
        actions.tick()

    return reader, port, actions, inserted, tick, now


@pytest.mark.parametrize("title", ["contract shared", "contract shared:", "contract shared: cargo delivery"])
def test_exact_title_uses_previous_sender_once_until_clear(session, title):
    reader, _, actions, inserted, tick, _ = session
    reader.lines = [title]
    tick()
    assert not reader.calls and not inserted
    actions.toggle_auto("shared_mission")
    tick()
    pair = [(26, 8), (26, 10)]
    assert inserted == [pair]
    for _ in range(4):
        tick()
    actions.toggle_auto("shared_mission")
    actions.toggle_auto("shared_mission")
    tick()
    assert inserted == [pair]
    reader.lines = []
    reader.bearing = []
    for _ in range(6):
        tick()
    reader.lines = [title]
    tick()
    assert inserted == [pair]
    reader.lines = []
    reader.bearing = ["330"]
    for _ in range(5):
        tick()
    reader.lines = [title]
    tick()
    assert inserted == [pair, pair]


def test_resize_during_clear_restarts_clear_interval(session):
    reader, port, actions, inserted, tick, _ = session
    actions.toggle_auto("shared_mission")
    tick()
    assert len(inserted) == 1
    reader.lines = []
    for _ in range(4):
        tick()

    def resized(target):
        frame = Image.new("L", (672, 263))
        frame.info["mission_client_size"] = (1920, 1080)
        return frame
    port.grab_mission = resized
    # A title on the very first frame after resizing cannot use the old
    # geometry's clear observations. One verified clear in the new size can.
    reader.lines = ["contract shared"]
    tick()
    assert len(inserted) == 1
    reader.lines = []
    tick()
    reader.lines = ["contract shared"]
    tick()
    assert len(inserted) == 2


@pytest.mark.parametrize("lines", [
    ["mission sharing"], ["party invitation"], ["chat: contract shared: cargo delivery"],
    ["contract shared soon"], ["contract sharedness"], ["contract share0"],
    ["contract shared", "another heading"], ["contract shared", "contract shared: cargo delivery"],
    [], ["contract", "shared"],
])
def test_unrelated_or_ambiguous_title_never_sends(session, lines):
    reader, _, actions, inserted, tick, _ = session
    reader.lines = lines
    actions.toggle_auto("shared_mission")
    tick()
    tick()
    assert not inserted
    assert reader.calls == [(1280, 170)] * 2


@pytest.mark.parametrize("interruption", ["focus", "stale", "disable", "escape"])
def test_observation_is_rechecked_before_input(session, interruption):
    reader, port, actions, inserted, tick, now = session
    actions.toggle_auto("shared_mission")
    def interrupt():
        if interruption == "focus":
            port.foreground = lambda: None
        elif interruption == "stale":
            now[0] += .51
        elif interruption == "disable":
            actions.toggle_auto("shared_mission")
        else:
            port.held = lambda vk: vk == 27
    reader.after_read = interrupt
    tick()
    assert not inserted


def test_title_crop_in_client_coordinates():
    class CropReader(Reader):
        def read(self, image):
            assert image.size == (1280, 170)
            assert image.getextrema() == (187, 187)
            return super().read(image)
    detector = LivePromptOCR(CropReader())
    with Image.new("L", (3840, 2160)) as frame:
        frame.paste(187, MISSION_TITLE_BOX)
        assert detector.classify_enabled(frame, {"shared_mission"}, False) == "shared_mission"


def test_corrected_title_dispatches_once_in_combined_mode(session):
    reader, _, actions, inserted, tick, _ = session
    reader.lines = ["contract shared: a job"]
    actions.request_party_invitation()
    actions.toggle_auto("shared_mission")
    tick()
    tick()
    assert inserted == [[(26, 8), (26, 10)]]


@pytest.mark.skipif(sys.platform != "win32", reason="Requires the packaged Windows English OCR helper")
def test_generated_title_through_packaged_ocr_and_previous_sender(session):
    from PIL import ImageDraw, ImageFont

    _, port, actions, inserted, tick, _ = session
    actions.detector = port.detector = LivePromptOCR()
    with Image.new("RGB", (3840, 2160)) as frame:
        x, y, right, bottom = MISSION_TITLE_BOX
        ImageDraw.Draw(frame).text(((x + right) // 2, (y + bottom) // 2), "CONTRACT SHARED",
                                   anchor="mm", font=ImageFont.truetype("arial.ttf", 32), fill="white")
        port.grab_mission = lambda target: frame.copy()
        try:
            actions.toggle_auto("shared_mission")
            for _ in range(4):
                tick()
            assert inserted == [[(26, 8), (26, 10)]]
        finally:
            actions.stop()
