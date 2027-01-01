"""Generated title and panel OCR rows, with no capture or input backend."""
from pathlib import Path
import sys

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prompt_ocr import LivePromptOCR


# Wide-title OCR uses crop-local positions. At 4K these are client (1500,267)
# and (1540,315), which belong to the old panel header and mission marker slots.
DAMAGED = (220, 77, "contraci shared:")
MARKER = (260, 125, "mission(...)")
HEADER = (50, 32, "contract shared: a contract")
ACCEPT = (280, 171, "accept [")
DECLINE = (504, 173, "decline ]")


class RetryReader:
    def __init__(self, first_rows, retry_rows):
        self.first_rows = first_rows
        self.retry_rows = retry_rows
        self.crops = []

    def read(self, image):
        self.crops.append((image.size, image.mode))
        if image.size == (1280, 170):
            return self.first_rows
        assert image.size == (940, 310)
        assert image.mode == "L"
        return self.retry_rows


@pytest.mark.parametrize(("rows", "expected"), [
    ([HEADER, ACCEPT, DECLINE], True),
    ([HEADER, ACCEPT], False),
    ([HEADER, DECLINE], False),
    ([HEADER, ACCEPT, (504, 185, "decline ]")], False),
    ([(50, 32, "contraci shared:"), ACCEPT, DECLINE], False),
    ([(50, 32, "mission sharing"), ACCEPT, DECLINE], False),
    ([HEADER, HEADER, ACCEPT, DECLINE], False),
    ([HEADER, (60, 70, "party invite received: accept invitation?"), ACCEPT, DECLINE], False),
])
def test_masked_retry_requires_corroborated_contract(rows, expected):
    reader = RetryReader([DAMAGED, MARKER], rows)
    detector = LivePromptOCR(reader)
    with Image.new("RGB", (1344, 525)) as frame:
        frame.info["mission_client_size"] = (3840, 2160)
        result = detector.classify_enabled(frame, {"shared_mission"}, waiting_for_clear=False)
    assert (result == "shared_mission") == expected
    assert reader.crops == [((1280, 170), "RGB"), ((940, 310), "L")]
    if expected:
        assert detector.last_reason == "mission_title_retry"


@pytest.mark.parametrize("first", [
    [DAMAGED],
    [MARKER],
    [DAMAGED, MARKER, (215, 146, "party invitation")],
    [(2, 77, "contraci shared:"), MARKER],
    [DAMAGED, (260, 50, "mission(...)")],
])
def test_missing_or_conflicting_retry_hints_abstain(first):
    reader = RetryReader(first, [HEADER, ACCEPT, DECLINE])
    detector = LivePromptOCR(reader)
    with Image.new("RGB", (1344, 525)) as frame:
        frame.info["mission_client_size"] = (3840, 2160)
        assert detector.classify_enabled(frame, {"shared_mission"}, waiting_for_clear=False) != "shared_mission"
    assert reader.crops == [((1280, 170), "RGB")]
