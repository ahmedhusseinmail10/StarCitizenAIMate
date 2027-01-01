"""Replay generated OCR observations through the live latch with no Windows input."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prompt_ocr import LivePromptOCR
from runtime_game_actions import GameActions
from test_runtime_game_actions import GAME, Port


class SlotReader:
    def __init__(self, wide=(), slot=("contract shared: survey",)):
        self.wide = wide
        self.slot = slot
        self.calls = []

    def read(self, image):
        self.calls.append(image.size)
        lines = {(1280, 170): self.wide, (940, 56): self.slot, (980, 92): ("330",)}[image.size]
        return [(300, 22 + 18 * i, text) for i, text in enumerate(lines)]

    def close(self):
        pass


def viewport(has_offer=True):
    frame = Image.new("L", (1344, 525), 20)
    frame.info["mission_client_size"] = (3840, 2160)
    if has_offer:
        draw = ImageDraw.Draw(frame)
        for x in range(340, 620, 8):
            draw.rectangle((x, 244, x + 2, 264), fill=220)
    return frame


@pytest.mark.parametrize("wide", [(), ("contrac7",), ("cargo information", "contrac7")])
def test_armed_slot_independently_recovers_exact_title(wide):
    reader = SlotReader(wide)
    detector = LivePromptOCR(reader)
    with viewport() as frame:
        assert detector.classify_enabled(frame, {"shared_mission"}, False) == "shared_mission"
    assert detector.last_reason == "mission_title_slot"
    assert reader.calls == [(1280, 170), (940, 56)]


@pytest.mark.parametrize("wide", [
    ("party invitation",), ("chat: contract shared: survey",),
    ("contract shared", "contract shared: survey"),
])
def test_conflicting_wide_observation_blocks_slot_recovery(wide):
    reader = SlotReader(wide)
    detector = LivePromptOCR(reader)
    with viewport() as frame:
        assert detector.classify_enabled(frame, {"shared_mission"}, False) != "shared_mission"


@pytest.mark.parametrize("slot", [(), ("contract",), ("contract shared soon",),
                                  ("party invitation",), ("contract shared", "other heading")])
def test_slot_must_independently_read_one_complete_heading(slot):
    reader = SlotReader(slot=slot)
    with viewport() as frame:
        assert LivePromptOCR(reader).classify_enabled(frame, {"shared_mission"}, False) != "shared_mission"
    assert (940, 56) in reader.calls


def test_two_offers_send_once_each_after_verified_clear():
    reader = SlotReader(wide=("contract shared: first",))
    port = Port()
    port.detector = LivePromptOCR(reader)
    visible = True
    port.grab_mission = lambda target: viewport(visible)
    def accept(target, keys, fresh):
        fresh()
        port.events.append(target)
    port.accept = accept
    now = [0.]
    actions = GameActions(port, lambda: now[0])
    actions.toggle_auto("shared_mission")

    def sample():
        now[0] += .25
        actions.tick()

    sample()
    assert port.events == [GAME]
    # Wide OCR drops out while the first offer is still visible.
    reader.wide = ()
    for _ in range(6):
        sample()
    assert not actions.events.ready and port.events == [GAME]
    # A quiet HUD and compass clear the existing latch.
    visible = False
    reader.slot = ()
    for _ in range(5):
        sample()
    assert actions.events.ready
    # The next offer is missed by wide OCR, then confirmed in its own title slot.
    reader.slot = ("contract shared: second",)
    visible = True
    sample()
    assert port.events == [GAME, GAME]
    for _ in range(6):
        sample()
    assert port.events == [GAME, GAME]
