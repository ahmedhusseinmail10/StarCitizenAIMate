"""Repeat a fixed extraction from one generated, single-stream AVI."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np


INDICES = (2, 9)  # Zero-based presentation order, selected before generating the clip.
FRAME_COUNT = 12
SIZE = (64, 48)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def generate_clip(root, variant=0):
    path = root / "generated.avi"
    if path.exists():
        raise FileExistsError(path.name)
    writer = cv2.VideoWriter(str(path), cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*"MJPG"), 10, SIZE)
    try:
        if not writer.isOpened():
            raise RuntimeError("FFmpeg MJPEG writer unavailable")
        for index in range(FRAME_COUNT):
            frame = np.full((SIZE[1], SIZE[0], 3), (20 + index * 12, 64, 32 + variant), np.uint8)
            frame[8:24, 2 * index:2 * index + 12] = (180, 210, 90)
            writer.write(frame)
    finally:
        writer.release()
    return digest(path.read_bytes())


def decode(root, source_pin):
    path = root / "generated.avi"
    if digest(path.read_bytes()) != source_pin:
        raise ValueError("source digest mismatch")
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    selected = []
    try:
        if not capture.isOpened():
            raise ValueError("generated source could not be opened")
        backend = capture.getBackendName()
        for index in range(FRAME_COUNT):
            ok, frame = capture.read()
            if not ok or frame is None:
                raise ValueError("incomplete decoded stream")
            if frame.dtype != np.uint8 or frame.shape != (SIZE[1], SIZE[0], 3):
                raise ValueError("unexpected decoded format or dimensions")
            if index in INDICES:
                ok, encoded = cv2.imencode(".png", frame, [cv2.IMWRITE_PNG_COMPRESSION, 3])
                if not ok:
                    raise ValueError("PNG export failed")
                data = encoded.tobytes()
                row = dict(index=index, width=frame.shape[1], height=frame.shape[0],
                           pixel_format="BGR8, interleaved, row-major",
                           decoded_sha256=digest(frame.tobytes(order="C")),
                           export=f"frame-{index:02d}.png", export_sha256=digest(data))
                selected.append((row, data))
        if capture.read()[0]:
            raise ValueError("unexpected additional decoded frame")
    finally:
        capture.release()
    if digest(path.read_bytes()) != source_pin:
        raise ValueError("source changed during decode")
    build = cv2.getBuildInformation()
    codec_build = next((line.split(":", 1)[1].strip() for line in build.splitlines()
                        if line.strip().startswith("avcodec:")), None)
    manifest = dict(scope="generated single-stream MJPEG AVI only", source_sha256=source_pin,
                    decoder="OpenCV VideoCapture", opencv_version=cv2.__version__, backend=backend,
                    avcodec_build_report=codec_build, opencv_build_sha256=digest(build.encode()),
                    stream_index=0, index_basis="zero-based sequential decode",
                    pts=None, timebase=None, frames=[row for row, _ in selected])
    return manifest, selected


def extract(root, source_pin):
    manifest, selected = decode(root, source_pin)
    exports = root / "exports"
    exports.mkdir()
    for row, data in selected:
        with (exports / row["export"]).open("xb") as stream:
            stream.write(data)
    return manifest


def verify(root, source_pin, manifest):
    # Fresh capture and fresh counter. Use only the fixed plan for file reads.
    expected, selected = decode(root, source_pin)
    if json.dumps(manifest, sort_keys=True, allow_nan=False) != json.dumps(expected, sort_keys=True):
        raise ValueError("manifest differs from repeated decode")
    exports = root / "exports"
    if {p.name for p in exports.iterdir()} != {row["export"] for row, _ in selected}:
        raise ValueError("export membership mismatch")
    for row, expected_png in selected:
        actual = (exports / row["export"]).read_bytes()
        if actual != expected_png:
            raise ValueError("export differs from repeated encoding")
        pixels = cv2.imdecode(np.frombuffer(actual, np.uint8), cv2.IMREAD_COLOR)
        if pixels is None or pixels.shape != (row["height"], row["width"], 3):
            raise ValueError("invalid exported pixels")
        if digest(pixels.tobytes(order="C")) != row["decoded_sha256"]:
            raise ValueError("exported pixels differ from source frame")
    return expected


def run():
    with TemporaryDirectory(prefix="synthetic-extraction-") as directory:
        root = Path(directory)
        pin = generate_clip(root)
        manifest = extract(root, pin)
        return verify(root, pin, manifest)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
