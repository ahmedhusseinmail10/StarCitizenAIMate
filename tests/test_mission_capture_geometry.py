"""Verify the packaged helper's native crop with generated windows and no live capture."""
from io import BytesIO
from pathlib import Path
import subprocess
import sys

from PIL import Image
import pytest


HELPER = Path(__file__).resolve().parents[1] / "installer" / "WindowSample.exe"
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows bitmap encoder")


@pytest.mark.parametrize("client,crop,marker", [
    ((1280, 720), (448, 176), (224, 84)),
    ((1920, 1080), (672, 263), (336, 125)),
    ((2560, 1440), (896, 351), (448, 167)),
    ((3840, 2160), (1344, 525), (672, 250)),
    ((5120, 1440), (896, 351), (448, 167)),
    ((3441, 1441), (897, 351), (448, 167)),
])
def test_mission_native_crop_keeps_centered_marker(client, crop, marker):
    result = subprocess.run([str(HELPER), "--self-test-mission-prompt", *map(str, client)],
                            capture_output=True, check=True, timeout=10)
    tag, ticks, frequency, width, height = result.stderr.split()
    assert tag == b"capture_qpc" and int(ticks) > 0 and int(frequency) > 0
    assert (int(width), int(height)) == client
    with Image.open(BytesIO(result.stdout), formats=["BMP"]) as bitmap:
        assert bitmap.size == crop
        assert bitmap.getpixel(marker)[:3] == (255, 0, 0)


def test_mission_native_crop_rejects_band_wider_than_client():
    result = subprocess.run([str(HELPER), "--self-test-mission-prompt", "320", "1080"],
                            capture_output=True, timeout=10)
    assert result.returncode != 0 and not result.stdout
    assert b"Unsupported mission OCR client dimensions" in result.stderr
