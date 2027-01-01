"""Generated Windows OCR adapter -> journal integration. No precomputed classifier rows."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ADAPTER = HERE.parent / "mission_file_replay"
sys.path[:0] = [str(HERE), str(ADAPTER)]
import memory
import observe


def digest(data):
    return sha256(data).hexdigest()


class Integration(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(self.root.rmdir)
        self.frames = []
        self.path = self.root / "manifest.json"
        self.addCleanup(self.path.unlink, missing_ok=True)

    def frame(self, index, ms, scene, delay=0):
        path = self.root / f"panel-{index}.png"
        self.addCleanup(path.unlink, missing_ok=True)
        with Image.new("RGB", (980, 525), "white") as image:
            draw = ImageDraw.Draw(image)
            font = ImageFont.truetype("arial.ttf", 24)
            lines = []
            if scene in ("mission", "both"):
                lines.append((65, 235, "Contract Shared: Amber"))
            if scene in ("party", "both"):
                lines.append((70, 277, "Party Invite Received: Accept Invitation?"))
            if lines:
                lines.extend([(288, 393, "ACCEPT"), (520, 393, "DECLINE")])
            if scene == "clear":
                lines.append((430, 15, "120"))
            for x, y, text in lines:
                draw.text((x, y), text, fill="black", font=font)
            rgb = digest(image.tobytes())
            image.save(path)
        if scene == "broken":
            path.write_bytes(path.read_bytes()[:-12])
        self.frames.append(dict(file=path.name, index=index, source_ms=ms, available_ms=ms+delay,
                                png_sha256=digest(path.read_bytes()), rgb_sha256=rgb))

    def run_adapter(self, expected_exit):
        self.source = digest(b"generated viewport recipe, supplied source declaration")
        data = json.dumps(dict(schema="ocr-files-v1", session="generated-trial", mode="sequence",
                               lane="generated", source_sha256=self.source, frames=self.frames)).encode()
        self.path.write_bytes(data)
        self.pin = digest(data)
        result = subprocess.run([sys.executable, "-I", "-B", str(ADAPTER / "observe.py"),
                                 "--reader", READER, "--manifest", str(self.path),
                                 "--manifest-sha256", self.pin], capture_output=True, check=False)
        self.assertEqual(result.returncode, expected_exit, result.stderr)
        return result.stdout

    def test_cli_records_including_gap_stale_decode_failure_and_recovery(self):
        for args in [(0, 0, "mission"), (1, 100, "party"), (2, 200, "both"), (3, 300, "clear"),
                     (4, 400, "blank"), (6, 600, "mission", 500), (7, 1200, "broken"),
                     (8, 1300, "mission")]:
            self.frame(*args)
        raw = self.run_adapter(1)
        result = subprocess.run([sys.executable, "-I", "-B", str(HERE / "memory.py")],
                                input=raw, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        journal = json.loads(result.stdout)
        rows = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual([e["record"] for e in journal["events"]], rows)
        self.assertEqual([(r["state"], r["reason"]) for r in rows], [
            ("shared_mission", "matched"), ("party_invitation", "matched"),
            ("conflict", "both_banner_headings"), ("no_prompt", "clear_hud"),
            ("unknown", "bearing_missing"), ("unknown", "arrived_expired"),
            ("failure", "decode"), ("shared_mission", "matched")])
        for i, (r, f) in enumerate(zip(rows, self.frames)):
            self.assertEqual((r["index"], r["source_ms"], r["available_ms"]),
                             (f["index"], f["source_ms"], f["available_ms"]))
            self.assertEqual((r["declared_png_sha256"], r["declared_rgb_sha256"]),
                             (f["png_sha256"], f["rgb_sha256"]))
            self.assertEqual((r["manifest_sha256"], r["source_sha256"], r["epoch"], r["session"]),
                             (self.pin, self.source, 1, "generated-trial"))
            self.assertEqual((r["lane"], r["mode"], r["gap"], r["segment"]),
                             ("generated", "sequence", i == 5, int(i >= 5)))
            self.assertEqual((r["reader_sha256"], r["helper_sha256"]), (observe.READER, observe.HELPER))
            self.assertEqual((r["pixels_verified"], r["classifier_attempted"]), (i != 6, i not in (5, 6)))
            for field in ("sender", "party", "offer", "accepted_outcome", "action", "command", "proposal"):
                self.assertNotIn(field, r)
        for field in ("sender", "party_membership", "unique_offer", "accepted_outcome"):
            self.assertEqual(journal[field], "unknown")
        self.assertNotIn("action", journal)
        self.assertEqual(journal["reviewer_claims"], [])
        self.assertEqual(journal["simulated_watch"], "off")
        self.assertTrue(all(e["kind"] == "observation" for e in journal["events"]))

    def test_stop_reset_and_unenveloped_api_boundary(self):
        self.frame(0, 0, "mission")
        row = json.loads(self.run_adapter(0))
        journal = memory.Memory()
        journal.record(row)
        with observe.classifier(READER) as classify:
            replay = observe.Replay(str(self.path), self.pin, classify)
            replay.stop()
            journal.stop()
            self.assertIsNone(replay.step())
            with self.assertRaisesRegex(ValueError, "stopped"):
                journal.record(row)
            replay.reset()
            journal.reset()
            with self.assertRaisesRegex(ValueError, "epoch"):
                journal.record(row)
            next_epoch = replay.step()
            self.assertEqual((next_epoch["epoch"], next_epoch["state"]), (2, "shared_mission"))
            self.assertNotIn("reader_sha256", next_epoch)
            with self.assertRaisesRegex(ValueError, "fields"):
                journal.record(next_epoch)
        self.assertEqual([e["kind"] for e in journal.snapshot()["events"]], ["observation", "stop", "reset"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader", required=True)
    READER = parser.parse_args().reader
    unittest.main(argv=[sys.argv[0]], verbosity=2)
