import argparse
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import observe as o


class FileReplayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "manifest.json"
        self.m = dict(schema="ocr-files-v1", lane="generated", mode="sequence", session="trial",
                      source_sha256=o.sha(b"generated recipe test v1"), frames=[])

    def frame(self, scene="empty", size=(980, 525)):
        index = len(self.m["frames"])
        viewport = Image.new("RGB", (980, 525), "white")
        d = ImageDraw.Draw(viewport)
        font = ImageFont.truetype("arial.ttf", 24)
        if scene in ("mission", "both"):
            d.text((65, 235), "Contract Shared: Amber", fill="black", font=font)
        if scene == "malformed-both":
            d.text((65, 235), "Contract Shared:Amber", fill="black", font=font)
        if scene in ("party", "both", "malformed-both"):
            d.text((70, 277), "Party Invite Received: Accept Invitation?", fill="black", font=font)
        if scene in ("mission", "party", "both"):
            for x, text in [(288, "ACCEPT"), (520, "DECLINE")]:
                d.text((x, 393), text, fill="black", font=font)
        if scene == "clear":
            d.text((430, 15), "120", fill="black", font=font)
        image = viewport
        if size != viewport.size:
            image = Image.new("RGB", size, "white")
            image.paste(viewport, (1430, 20))
        name = f"frame-{index}.png"
        path = self.root / name
        image.save(path)
        self.m["frames"].append(dict(file=name, index=index, source_ms=index * 100,
                                     available_ms=index * 100, png_sha256=o.sha(path.read_bytes()),
                                     rgb_sha256=o.sha(image.tobytes())))
        return path

    def manifest(self):
        data = json.dumps(self.m).encode()
        self.path.write_bytes(data)
        return o.sha(data)

    def replay(self, classify):
        return o.Replay(str(self.path), self.manifest(), classify)

    def test_actual_classifier_on_full_frame_and_viewports(self):
        self.frame("mission", (3840, 2160))
        for scene in ("party", "both", "empty", "clear"):
            self.frame(scene)
        with o.classifier(reader) as classify:
            replay = self.replay(classify)
            rows = list(iter(replay.step, None))
        self.assertEqual([r["state"] for r in rows],
                         ["shared_mission", "party_invitation", "conflict", "unknown", "no_prompt"])
        for i, row in enumerate(rows):
            self.assertTrue(row["pixels_verified"])
            self.assertEqual(row["declared_png_sha256"], self.m["frames"][i]["png_sha256"])
            self.assertEqual(row["index"], i)
            self.assertFalse(row["gap"])
            self.assertNotIn("amber", json.dumps(row).lower())

    def test_schema_membership_clock_and_pin(self):
        self.frame()
        self.frame()
        original = json.dumps(self.m)
        for changes in ({"file": "../other.png"}, {"file": "frame-0.png"}, {"index": 0},
                        {"source_ms": 0}, {"source_ms": True}, {"available_ms": 90},
                        {"rgb_sha256": "short"}, {"unexpected": 1}):
            with self.subTest(changes=changes):
                self.m = json.loads(original)
                self.m["frames"][1].update(changes)
                with self.assertRaises(ValueError):
                    self.replay(None)
        self.m = json.loads(original)
        self.m["mode"] = "still"
        with self.assertRaises(ValueError):
            self.replay(None)
        with self.assertRaisesRegex(ValueError, "manifest pin"):
            o.load_manifest(str(self.path), "0" * 64)
        raw = b'{"session":"x","session":"y"}'
        self.path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            o.load_manifest(str(self.path), o.sha(raw))

    def test_missing_substituted_truncated_and_failed_ocr(self):
        self.frame().unlink()
        self.frame().write_bytes(b"wrong")
        self.frame()
        self.m["frames"][-1]["rgb_sha256"] = "0" * 64
        self.frame().write_bytes(b"broken")
        self.m["frames"][-1]["png_sha256"] = o.sha(b"broken")
        self.frame()
        self.frame()
        calls = []
        def failing(image):
            calls.append(image.size)
            if len(calls) == 1:
                raise OSError("sensitive test error")
            return "unknown", "bearing_missing"
        rows = list(iter(self.replay(failing).step, None))
        self.assertEqual([r["reason"] for r in rows],
                         ["file", "file", "decode", "decode", "ocr", "bearing_missing"])
        self.assertEqual([r["state"] for r in rows], ["failure"] * 5 + ["unknown"])
        self.assertEqual([r["pixels_verified"] for r in rows], [False] * 4 + [True] * 2)

    def test_gap_expiry_stop_reset_and_mutated_report(self):
        for _ in range(3):
            self.frame()
        self.m["frames"][1].update(index=4, source_ms=1400, available_ms=1900)
        self.m["frames"][2].update(index=5, source_ms=1901, available_ms=1901)
        calls = []
        def observe(image):
            calls.append(image.size)
            return "shared_mission", "matched"
        replay = self.replay(observe)
        first = replay.step()
        first["size"].clear()
        second = replay.step()
        self.assertEqual((second["state"], second["gap"], second["segment"]), ("unknown", True, 1))
        self.assertEqual(len(calls), 1)
        replay.stop()
        self.assertIsNone(replay.step())
        replay.reset()
        row = replay.step()
        self.assertEqual((row["epoch"], row["index"], row["size"]), (2, 0, [980, 525]))
        replay.classify = lambda image: (replay.reset(), "retired")
        self.assertFalse(replay.step()["classifier_attempted"])
        self.assertIsNone(replay.step())
        self.assertEqual((replay.epoch, replay.pos), (3, 0))

    def test_cli_still_and_failure_exit_codes(self):
        path = self.frame("mission")
        self.m["mode"] = "still"
        args = [sys.executable, "-I", "-B", str(Path(o.__file__)), "--reader", reader,
                "--manifest", str(self.path), "--manifest-sha256", self.manifest()]
        def run():
            return subprocess.run(args, capture_output=True, text=True, check=False)
        result = run()
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        self.assertEqual((row["reader_sha256"], row["helper_sha256"], row["state"]),
                         (o.READER, o.HELPER, "shared_mission"))
        path.unlink()
        result = run()
        self.assertEqual((result.returncode, json.loads(result.stdout)["state"]), (1, "failure"))
        args[-1] = "0" * 64
        result = run()
        self.assertEqual((result.returncode, result.stdout), (2, ""))

    def test_reader_and_helper_replacements_refused(self):
        scripts = self.root / "scripts"
        installer = self.root / "installer"
        scripts.mkdir()
        installer.mkdir()
        fake = scripts / "prompt_ocr.py"
        fake.write_bytes(b'raise AssertionError("must never execute")')
        with self.assertRaisesRegex(ValueError, "reader pin"):
            with o.classifier(str(fake)):
                self.fail()
        fake.write_bytes(Path(reader).read_bytes())
        (installer / "PromptOcr.exe").write_bytes(b"replacement")
        with self.assertRaisesRegex(ValueError, "helper pin"):
            with o.classifier(str(fake)):
                self.fail()

    def test_untrusted_callback_vocabulary_and_cursor(self):
        self.frame()
        self.frame()
        for bad in (("accepted", {"sender":"made-up", "action":"accept"}),
                    ("shared_mission", {"party":"made-up"}), ("shared_mission", "clear_hud"),
                    ("shared_mission", "matched", "extra")):
            with self.subTest(bad=bad):
                replay = self.replay(lambda _: bad)
                first = replay.step()
                self.assertEqual((first["state"], first["reason"]), ("failure", "ocr"))
                self.assertNotIn("made-up", json.dumps(first))
                replay.classify = lambda _: ("unknown", "bearing_missing")
                self.assertEqual(replay.step()["index"], 1)

    def test_runtime_error_consumes_one_row_and_continues(self):
        def broken(_):
            raise RuntimeError("private diagnostic")
        self.frame()
        self.frame()
        replay = self.replay(broken)
        failure = replay.step()
        self.assertEqual((failure["state"], failure["reason"], failure["index"]), ("failure", "ocr", 0))
        self.assertNotIn("private diagnostic", json.dumps(failure))
        replay.classify = lambda _: ("unknown", "bearing_missing")
        self.assertEqual(replay.step()["index"], 1)
        self.assertIsNone(replay.step())

    def test_classifier_retired_after_helper_unpinned(self):
        with o.classifier(reader) as classify:
            pass
        with self.assertRaisesRegex(ValueError, "retired"):
            classify(Image.new("RGB", (980, 525), "white"))

    def test_unrecognized_joined_title_is_not_competing_heading(self):
        self.frame("malformed-both")
        with o.classifier(reader) as classify:
            row = self.replay(classify).step()
        self.assertEqual((row["state"], row["reason"]), ("unknown", "unexpected_header"))

    def test_png_terminal_chunk_and_crc(self):
        for change in (lambda b: b[:-12], lambda b: b + b"extra", lambda b: b[:-1]+bytes([b[-1]^1])):
            path = self.frame()
            data = change(path.read_bytes())
            path.write_bytes(data)
            self.m["frames"][-1]["png_sha256"] = o.sha(data)
        calls = []
        rows = list(iter(self.replay(lambda _: (calls.append(True), "wrong")).step, None))
        self.assertEqual(calls, [])
        self.assertEqual([(r["state"], r["reason"], r["pixels_verified"]) for r in rows],
                         [("failure", "decode", False)] * 3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader", required=True)
    reader = parser.parse_args().reader
    unittest.main(argv=[sys.argv[0]], verbosity=2)
