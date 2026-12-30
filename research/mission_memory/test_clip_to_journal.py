"""Windows generated lossless clip -> PNGs -> preparation -> pinned OCR -> journal."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ADAPTER = HERE.parent / "mission_file_replay"
SIZE = (3840, 2160)
# Fixture schedule supplied to the manifest, independent of container timestamps.
SCHEDULE = ((1, 120, 131), (3, 310, 330), (5, 550, 570))


def digest(data):
    return sha256(data).hexdigest()


def generate(path):
    """Record native RGB digests at generation, before encoding or selecting."""
    writer = cv2.VideoWriter(str(path), cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*"FFV1"), 10, SIZE)
    originals = []
    try:
        if not writer.isOpened():
            raise RuntimeError("FFV1 writer unavailable")
        font = ImageFont.truetype("arial.ttf", 24)
        for index in range(6):
            with Image.new("RGB", SIZE, "white") as frame:
                draw = ImageDraw.Draw(frame)
                draw.rectangle((0, 0, 31, 31), fill=(17 + index, 66, 143))
                if index in (1, 5):
                    x, y, title = ((1495, 255, "Contract Shared: Amber") if index == 1 else
                                   (1500, 297, "Party Invite Received: Accept Invitation?"))
                    for xy, text in [((x, y), title), ((1718, 413), "ACCEPT"), ((1950, 413), "DECLINE")]:
                        draw.text(xy, text, fill="black", font=font)
                originals.append(digest(frame.tobytes()))
                writer.write(cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR))
    finally:
        writer.release()
    return originals


class ClipIntegration(unittest.TestCase):
    def cli(self, script, *args, stdin=None, expected=0):
        run = subprocess.run([sys.executable, "-I", "-B", str(script), *map(str, args)],
                             input=stdin, capture_output=True)
        self.assertEqual(run.returncode, expected, run.stderr.decode(errors="replace"))
        return run.stdout

    def test_clip_pipeline_and_post_preparation_substitution(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(root.rmdir)
        def disposable(name):
            path = root / name
            self.addCleanup(path.unlink, missing_ok=True)
            return path

        source = disposable("fixture.avi")
        originals = generate(source)
        self.assertEqual(len(set(originals)), 6)
        source_hash = digest(source.read_bytes())
        paths = {i: disposable(f"frame-{i}.png") for i, _, _ in SCHEDULE}
        capture = cv2.VideoCapture(str(source), cv2.CAP_FFMPEG)
        try:
            self.assertTrue(capture.isOpened())
            for index in range(6):
                ok, bgr = capture.read()
                self.assertTrue(ok)
                if index in paths:
                    self.assertTrue(cv2.imwrite(str(paths[index]), bgr))
            self.assertFalse(capture.read()[0])
        finally:
            capture.release()

        frames = []
        for idx, src_ms, avail_ms in SCHEDULE:
            path = paths[idx]
            with Image.open(path) as image:
                self.assertEqual((image.size, image.mode), (SIZE, "RGB"))
                self.assertEqual(image.getpixel((10, 10)), (17 + idx, 66, 143))
                self.assertEqual(digest(image.tobytes()), originals[idx])
            frames.append(dict(index=idx, file=path.name, source_ms=src_ms, available_ms=avail_ms,
                               png_sha256=digest(path.read_bytes())))
        manifest = disposable("manifest.json")
        plan = dict(mode="sequence", lane="generated", session="lossless-fixture",
                    source_sha256=source_hash, frames=frames)
        pin = self.cli(ADAPTER / "prepare.py", "--source", source, "--output", manifest,
                       stdin=json.dumps(plan).encode()).decode().strip()
        data = manifest.read_bytes()
        self.assertEqual(pin, digest(data))
        prepared = json.loads(data)
        self.assertEqual(prepared["source_sha256"], source_hash)
        self.assertEqual(prepared["frames"], [dict(f, rgb_sha256=originals[f["index"]]) for f in frames])
        args = ("--reader", READER, "--manifest", manifest, "--manifest-sha256", pin)
        for substituted in (False, True):
            if substituted:
                paths[3].write_bytes(paths[1].read_bytes())
            raw = self.cli(ADAPTER / "observe.py", *args, expected=int(substituted))
            journal = json.loads(self.cli(HERE / "memory.py", stdin=raw))
            rows = [e["record"] for e in journal["events"]]
            self.assertEqual(rows, [json.loads(line) for line in raw.splitlines()])
            self.assertEqual([(r["state"], r["reason"]) for r in rows], [
                ("shared_mission", "matched"), ("failure", "file") if substituted else ("unknown", "bearing_missing"),
                ("party_invitation", "matched")])
            for r, f in zip(rows, frames):
                idx = f["index"]
                verified = not (substituted and idx == 3)
                self.assertEqual((r["lane"], r["session"], r["gap"], r["segment"]),
                                 ("generated", "lossless-fixture", idx != 1, (idx - 1) // 2))
                self.assertEqual((r["pixels_verified"], r["classifier_attempted"]), (verified, verified))
                self.assertEqual((r["manifest_sha256"], r["source_sha256"]), (pin, source_hash))
                self.assertEqual((r["index"], r["source_ms"], r["available_ms"]),
                                 (idx, f["source_ms"], f["available_ms"]))
                self.assertEqual((r["declared_png_sha256"], r["declared_rgb_sha256"]),
                                 (f["png_sha256"], originals[idx]))
            for field in ("sender", "party_membership", "unique_offer", "accepted_outcome"):
                self.assertEqual(journal[field], "unknown")
            self.assertNotIn("action", journal)
            self.assertEqual(journal["reviewer_claims"], [])
        self.assertEqual(digest(source.read_bytes()), source_hash)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader", required=True)
    READER = parser.parse_args().reader
    unittest.main(argv=[sys.argv[0]], verbosity=2)
