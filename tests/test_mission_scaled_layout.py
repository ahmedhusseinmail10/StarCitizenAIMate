"""Generated client images only. Exercise the packaged OCR without capturing a window or sending input."""
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from mission_title_ocr import MissionTitleOCR
from prompt_ocr import LivePromptOCR


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Requires the Windows English OCR helper")


class CountingTitleReader(MissionTitleOCR):
    def __init__(self):
        super().__init__()
        self.sizes = []

    def read(self, image):
        self.sizes.append(image.size)
        return super().read(image)


@pytest.fixture
def live_reader():
    reader = CountingTitleReader()
    detector = LivePromptOCR(reader)
    try:
        yield detector, reader
    finally:
        detector.close()


def draw_line(image, heading, x, y):
    font = ImageFont.truetype("arial.ttf", round(image.height / 60))
    ImageDraw.Draw(image).text((x, y), heading, anchor="mm", font=font, fill="white")


@pytest.mark.parametrize(("width", "height", "shift_x", "height_fraction", "heading"), [
    (1280, 720, 40, .138, "CONTRACT SHARED"),
    (1920, 1080, -70, .108, "CONTRACT SHARED:"),
    (2560, 1440, 90, .146, "CONTRACT SHARED: Cargo Delivery"),
    (3440, 1440, -120, .137, "Contract Shared: Survey"),
])
def test_shifted_title_on_different_client_sizes(live_reader, width, height, shift_x, height_fraction, heading):
    detector, reader = live_reader
    with Image.new("RGB", (width, height)) as client:
        draw_line(client, heading, width // 2 + shift_x, round(height * height_fraction))
        assert detector.classify_enabled(client, {"shared_mission"}, waiting_for_clear=False) == "shared_mission"
    # One recognition of the normalized title band, regardless of client size.
    assert len(reader.sizes) == 1
    crop_width, crop_height = reader.sizes[0]
    assert crop_width <= width and crop_height < height // 4


@pytest.mark.parametrize("title", ["MISSION SHARING", "PARTY INVITATION", "CONTRACT SHARED SOON", ""])
def test_similar_or_out_of_region_text_does_not_match(live_reader, title):
    detector, _ = live_reader
    with Image.new("RGB", (3440, 1440)) as client:
        draw_line(client, "CONTRACT SHARED", 300, 180)
        draw_line(client, "CONTRACT SHARED", 1720, 720)
        if title:
            draw_line(client, title, 1740, 185)
        assert detector.classify_enabled(client, {"shared_mission"}, waiting_for_clear=False) != "shared_mission"


@pytest.mark.parametrize(("heading_y", "nearby", "second_y", "matches"), [
    (181, "CARGO OFFER", 220, True),
    (160, "CARGO OFFER", 220, True),
    (181, "CONTRACT SHARED: Survey", 220, False),
    (181, "SOON", 181, False),
])
def test_heading_accepts_detail_below_but_rejects_conflicting_text(live_reader, heading_y, nearby, second_y, matches):
    detector, _ = live_reader
    with Image.new("RGB", (2560, 1440)) as client:
        draw_line(client, "CONTRACT SHARED", 1240, heading_y)
        draw_line(client, nearby, 1430, second_y)
        observed = detector.classify_enabled(client, {"shared_mission"}, waiting_for_clear=False)
        assert (observed == "shared_mission") == matches
