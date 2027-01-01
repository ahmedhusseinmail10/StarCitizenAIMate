"""Generated OCR rows exercising live actions without screen capture or keyboard input."""
from pathlib import Path
import sys

from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prompt_ocr import LivePromptOCR
from runtime_game_actions import GameActions
from test_runtime_game_actions import GAME, Port


class TitleReader:
    def __init__(self, rows):
        self.rows = rows
        self.reads = []

    def read(self, image):
        self.reads.append((image.size, image.mode))
        if self.reads[-1] == ((1280, 170), "RGB"):
            return self.rows
        return []

    def close(self):
        pass


def sample(rows):
    reader = TitleReader(rows)
    port = Port()
    port.detector = LivePromptOCR(reader)
    def viewport(target):
        frame = Image.new("RGB", (1344, 525))
        frame.info["mission_client_size"] = (3840, 2160)
        return frame
    def accept(target, keys, fresh):
        fresh()
        port.events.append(target)
    port.grab_mission = viewport
    port.accept = accept
    actions = GameActions(port, lambda: 1.0)
    actions.toggle_auto("shared_mission")
    actions.tick()
    return port.events, reader.reads


@pytest.mark.parametrize("rows", [
    [(206, 77, "contract shared")],
    [(206, 77, "contract shared:")],
    [(206, 77, "contract shared: generated survey"), (982, 77, "[200")],
    [(206, 77, "contract shared: protect vital asset"), (982, 77, "[200"),
     (550, 119, "rep] [bp]")],
    [(982, 78, "bonus offer"), (206, 77, "contract shared: haul 12 containers")],
    [(25, 120, "delivery details"), (206, 65, "contract shared: unknown future contract")],
])
def test_recognized_contract_title_sends_on_first_wide_read(rows):
    sends, reads = sample(rows)
    assert sends == [GAME]
    assert reads == [((1280, 170), "RGB")]


@pytest.mark.parametrize("rows", [
    [(206, 77, "contract shared: one"), (207, 120, "contract shared: two")],
    [(140, 77, "chat:"), (206, 77, "contract shared: synthetic job")],
    [(206, 77, "chat: contract shared: synthetic job"), (982, 77, "[200")],
    [(206, 77, "protect vital asset"), (982, 77, "[200")],
    [(206, 77, "mission sharing")],
    [(206, 77, "contract shared soon")],
])
def test_unrelated_or_ambiguous_rows_withhold(rows):
    sends, _ = sample(rows)
    assert sends == []
