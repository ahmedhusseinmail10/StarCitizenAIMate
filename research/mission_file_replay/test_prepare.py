import argparse
import copy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import prepare as p


class Preparation(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(self.root.rmdir)
        self.output = self.file("manifest.json")
        self.source = self.file("source.bin")
        self.source.write_bytes(b"generated source bytes")
        self.png = self.file("frame.png")
        with Image.new("RGB", (980, 525), "white") as image:
            image.save(self.png)
        self.frame = dict(file=self.png.name, index=19, source_ms=41, available_ms=78)
        self.plan = dict(session="test", mode="still", lane="generated", frames=[self.frame])

    def file(self, name):
        path = self.root / name
        self.addCleanup(path.unlink, missing_ok=True)
        return path

    def prepare(self):
        return p.prepare(self.plan, str(self.source), str(self.output))

    def test_prepared_manifest_through_pinned_adapter_cli(self):
        args = [sys.executable, "-I", "-B", str(ROOT / "prepare.py"), "--source", str(self.source),
                "--output", str(self.output)]
        result = subprocess.run(args, input=json.dumps(self.plan), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        pin = result.stdout.strip()
        data = self.output.read_bytes()
        self.assertEqual(pin, sha256(data).hexdigest())
        m = json.loads(data)
        self.assertEqual(m["source_sha256"], sha256(b"generated source bytes").hexdigest())
        self.assertEqual(m["frames"], [dict(**self.frame, png_sha256=sha256(self.png.read_bytes()).hexdigest(),
                                             rgb_sha256=sha256(b"\xff" * (980*525*3)).hexdigest())])
        args = [sys.executable, "-I", "-B", str(ROOT / "observe.py"), "--reader", READER,
                "--manifest", str(self.output), "--manifest-sha256", pin]
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        self.assertEqual((row["state"], row["reason"], row["pixels_verified"], row["classifier_attempted"]),
                         ("unknown", "bearing_missing", True, True))
        self.assertEqual((row["index"], row["source_ms"], row["available_ms"]), (19, 41, 78))
        self.png.write_bytes(b"later substitution")
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual((result.returncode, json.loads(result.stdout)["reason"]), (1, "file"))

    def test_order_cardinality_names_and_missing_clocks(self):
        original = copy.deepcopy(self.plan)
        second = dict(self.frame, file="next.png", index=20, source_ms=42, available_ms=78)
        for mode, changes in [("still", {}), ("sequence", {"file":"FRAME.png"}),
                              ("sequence", {"source_ms":41}), ("sequence", {"index":19}),
                              ("sequence", {"available_ms":77}), ("sequence", {"source_ms":True}),
                              ("sequence", {"file":"../other.png"})]:
            with self.subTest(mode=mode, changes=changes):
                self.plan = dict(original, mode=mode, frames=[self.frame, dict(second, **changes)])
                with self.assertRaises(ValueError):
                    self.prepare()
                self.assertFalse(self.output.exists())
        del self.frame["available_ms"]
        self.plan = dict(original, frames=[self.frame])
        with self.assertRaises(ValueError):
            self.prepare()

    def test_changed_inputs_and_late_malformed_frame(self):
        self.plan["source_sha256"] = sha256(self.source.read_bytes()).hexdigest()
        self.source.write_bytes(b"changed source")
        with self.assertRaisesRegex(ValueError, "source mismatch"):
            self.prepare()
        del self.plan["source_sha256"]
        self.frame["png_sha256"] = "1"*64
        with self.assertRaisesRegex(ValueError, "PNG mismatch"):
            self.prepare()
        del self.frame["png_sha256"]
        self.plan["mode"] = "sequence"
        bad = self.file("broken.png")
        bad.write_bytes(self.png.read_bytes()[:-12])
        self.plan["frames"].append(dict(self.frame, file=bad.name, index=25, source_ms=50))
        before = {path.name:path.read_bytes() for path in (self.source, self.png, bad)}
        with self.assertRaisesRegex(ValueError, "terminal chunk"):
            self.prepare()
        self.assertEqual({path.name:path.read_bytes() for path in self.root.iterdir()}, before)

    def test_no_clobber_source_frame_and_late_destination(self):
        source_json = self.file("source.json")
        source_json.write_bytes(b"original")
        for source, output in [(source_json, source_json), (self.source, self.png), (self.png, self.output)]:
            with self.assertRaises(ValueError):
                p.prepare(self.plan, str(source), str(output))
        self.assertEqual(source_json.read_bytes(), b"original")
        original_rename = os.rename
        def race(tmp, final):
            final.write_bytes(b"concurrent winner")
            original_rename(tmp, final)
        with patch.object(p.os, "rename", race), self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(self.output.read_bytes(), b"concurrent winner")
        self.assertFalse(list(self.root.glob(".prepare-*.tmp")))

    def test_interrupted_publication(self):
        with patch.object(p.os, "fsync", side_effect=OSError("simulated write failure")), self.assertRaises(OSError):
            self.prepare()
        self.assertFalse(self.output.exists())
        self.assertEqual(set(self.root.iterdir()), {self.png, self.source})
        self.assertEqual(self.prepare(), sha256(self.output.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader", required=True)
    READER = parser.parse_args().reader
    unittest.main(argv=[sys.argv[0]], verbosity=2)
