"""Generated panels only. Supply the same trusted OCR module as the experiment."""
import argparse
import hashlib
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay import Replay, demo, load_reader, render


# Coordinates and normalized rows specified independently of the renderer.
HEADER = (40, 25, "contract shared: amber")
SENDER = (48, 110, "sender: nova")
BUTTONS = [(270, 180, "accept"), (500, 184, "decline")]
ROWS = [HEADER, SENDER, *BUTTONS]


class MissionReplayTests(unittest.TestCase):
    def setUp(self):
        self.panel = render()
        self.read = Mock(return_value=(ROWS, []))
        self.world = Replay(SimpleNamespace(read_regions=self.read, panel_result=reader.panel_result))
        self.world.arm_next_preview()

    def frame(self, index, ms, rows=ROWS, ready=None):
        self.read.return_value = (rows, [])
        return self.world.observe(self.panel, index, ms, ms if ready is None else ready,
                                  epoch=self.world.epoch)

    def test_generated_pixels_through_windows_ocr(self):
        trace = demo(reader)
        self.assertEqual([s["state"] for s in trace],
                         ["mission", "mission", "party", "conflict", "unknown", "unknown"])
        self.assertEqual([s["proposal"] is not None for s in trace],
                         [False, True, False, False, False, False])
        hit = trace[1]
        digest = hashlib.sha256(self.panel.tobytes()).hexdigest()
        self.assertEqual(hit["proposal"]["frames"], [(0, digest), (1, digest)])
        self.assertEqual((hit["proposal"]["intent"], hit["proposal"]["mode"]),
                         ("mission.accept", "preview_only"))
        self.assertEqual([e["acquired_ms"] for e in hit["evidence"]], [0, 200])
        for e in hit["evidence"]:
            self.assertEqual(e["reader_origin"], "explicit-local-module")
            self.assertEqual([row[2] for row in e["ocr_rows"]],
                             ["contract shared: amber", "sender: nova", "accept", "decline"])
        self.assertEqual(trace[-1]["reason"], "expired")
        self.assertEqual(trace[-1]["evidence"], [])
        self.assertEqual(trace[-1]["preview_history"], [hit["proposal"]])

    def test_generated_missing_and_competing_sender_pixels(self):
        for competing in (False, True):
            with self.subTest(competing=competing):
                panel = render()
                draw = ImageDraw.Draw(panel)
                if competing:
                    draw.text((45, 141), "Sender: June", fill="black",
                              font=ImageFont.truetype("arial.ttf", 24))
                else:
                    draw.rectangle((0, 98, 400, 139), fill="white")
                world = Replay(reader)
                world.arm_next_preview()
                world.observe(self.panel, 0, 0, 0, epoch=world.epoch)
                result = world.observe(panel, 1, 200, 200, epoch=world.epoch)
                self.assertEqual(result["state"], "conflict" if competing else "unknown")
                self.assertIsNone(result["proposal"])
                self.assertEqual(result["preview_history"], [])

    def test_sender_and_layout_negatives_retire_pending_evidence(self):
        for rows, expected in [
            ([HEADER, *BUTTONS], "unknown"),
            ([*ROWS, (50, 115, "sender: june")], "conflict"),
            ([HEADER, (300, 110, "sender: nova"), *BUTTONS], "unknown"),
            ([HEADER, SENDER, BUTTONS[0], (500, 189, "decline")], "unknown"),
            ([*ROWS, (55, 70, "party invite received: accept invitation?")], "conflict"),
            ([], "unknown"),
        ]:
            with self.subTest(rows=rows):
                self.world.reset()
                self.world.arm_next_preview()
                self.frame(0, 0)
                self.assertEqual(self.frame(1, 180, rows)["state"], expected)
                self.assertIsNone(self.frame(2, 200)["proposal"])
                self.assertEqual(self.world.snapshot()["preview_history"], [])

    def test_spaced_sender_separator_through_windows_ocr(self):
        panel = render()
        ImageDraw.Draw(panel).text((45, 141), "Sender : June", fill="black",
                                   font=ImageFont.truetype("arial.ttf", 24))
        world = Replay(reader)
        world.arm_next_preview()
        world.observe(self.panel, 0, 0, 0, epoch=world.epoch)
        result = world.observe(panel, 1, 200, 200, epoch=world.epoch)
        rows = result["evidence"][-1]["ocr_rows"]
        self.assertIn("sender : june", [text for _, _, text in rows])
        self.assertIsNone(result["proposal"])
        self.assertEqual((result["state"], result["preview_history"]), ("conflict", []))

    def test_reader_reuses_outer_buffer_and_mutable_rows(self):
        buf = [list(row) for row in ROWS]
        self.frame(0, 0, buf)
        buf[0][2] = "overwritten"
        buf.pop()
        expected = [list(row) for row in ROWS]
        self.assertEqual(self.world.snapshot()["evidence"][0]["ocr_rows"], expected)
        buf[:] = [list(row) for row in ROWS]
        self.assertIsNotNone(self.frame(1, 180, buf)["proposal"])
        buf.clear()
        for citation in self.world.snapshot()["evidence"]:
            self.assertEqual(citation["ocr_rows"], expected)
            self.assertEqual(citation["reader_origin"], "caller-supplied-reader")

    def test_fixture_limit_from_label_and_self_asserted_origin(self):
        # Characterize the bounded vocabulary; this preview is never identity evidence.
        panel = render()
        ImageDraw.Draw(panel).text((45, 141), "From: June", fill="black",
                                   font=ImageFont.truetype("arial.ttf", 24))
        world = Replay(reader)
        world.arm_next_preview()
        world.observe(self.panel, 0, 0, 0, epoch=world.epoch)
        result = world.observe(panel, 1, 200, 200, epoch=world.epoch)
        texts = [text for _, _, text in result["evidence"][-1]["ocr_rows"]]
        self.assertIn("from: june", texts)
        self.assertEqual(result["proposal"]["mode"], "preview_only")
        self.world.reader.reader_origin = "explicit-local-module"
        supplied = self.frame(0, 0)
        self.assertEqual(supplied["evidence"][0]["reader_origin"], "explicit-local-module")

    def test_late_same_epoch_duplicate_retires_current_preview(self):
        self.frame(0, 0)
        preview = self.frame(1, 180)["proposal"]
        self.assertIsNotNone(preview)
        self.assertLess(190, preview["expires_ms"])
        with self.assertRaisesRegex(ValueError, "invalid frame order"):
            self.frame(0, 0, ready=190)
        after = self.world.snapshot()
        self.assertEqual((after["state"], after["evidence"], after["proposal"]), ("unknown", [], None))
        self.assertEqual(after["preview_history"], [preview])
        self.assertFalse(after["next_preview_armed"])
        self.assertEqual((self.world.last_index, self.world.last_acquired), (1, 180))

    def test_different_fixture_sender_and_title_cannot_confirm_each_other(self):
        similar = [HEADER, (48, 110, "sender: novaa"), *BUTTONS]
        self.frame(0, 0, similar)
        self.assertEqual(self.frame(1, 180, similar)["preview_gate"], "different fixture sender")
        self.assertIsNone(self.frame(2, 200)["proposal"])
        other = [(40, 25, "contract shared: blue"), SENDER, *BUTTONS]
        self.assertIsNone(self.frame(3, 380, other)["proposal"])
        self.assertIsNone(self.frame(4, 400)["proposal"])

    def test_same_title_after_gap_is_indistinguishable_and_suppressed(self):
        self.frame(0, 0)
        preview = self.frame(1, 180)["proposal"]
        self.assertIsNotNone(preview)
        self.frame(2, 200, [])
        self.world.arm_next_preview()
        self.frame(3, 800)
        s = self.frame(4, 980)
        self.assertIsNone(s["proposal"])
        self.assertIn("already previewed", s["preview_gate"])
        s["preview_history"].clear()
        self.assertEqual(self.world.snapshot()["preview_history"], [preview])

    def test_threshold_and_expiry_include_oldest_citation(self):
        self.frame(0, 0)
        self.assertIsNone(self.frame(1, 179)["proposal"])
        hit = self.frame(2, 180, ready=499)
        self.assertEqual(hit["proposal"]["expires_ms"], 500)
        self.world.tick(500)
        s = self.world.snapshot()
        self.assertEqual((s["state"], s["proposal"], s["evidence"]), ("unknown", None, []))
        self.assertFalse(s["next_preview_armed"])

    def test_late_and_pre_arm_arrivals(self):
        self.frame(0, 0)
        self.assertEqual(self.frame(1, 180, ready=680)["reason"], "arrived expired")
        self.assertEqual(self.read.call_count, 1)
        self.world.arm_next_preview()
        self.assertEqual(self.frame(2, 650, ready=681)["state"], "unknown")
        self.assertEqual(self.read.call_count, 1)
        self.assertIsNone(self.frame(3, 700)["proposal"])
        self.assertIsNotNone(self.frame(4, 880)["proposal"])

    def test_stop_and_seek(self):
        self.frame(0, 0)
        self.world.cancel()
        self.assertEqual(self.world.snapshot()["evidence"], [])
        self.frame(1, 180)
        self.assertEqual(self.frame(2, 360)["preview_gate"], "preview setting off")
        old = self.world.epoch
        self.world.reset()
        with self.assertRaisesRegex(ValueError, "retired replay epoch"):
            self.world.observe(self.panel, 3, 600, 600, epoch=old)
        self.assertEqual(self.world.snapshot()["clock_ms"], -1)
        self.frame(0, 0)
        self.assertEqual(self.frame(1, 180)["preview_gate"], "preview setting off")

    def test_malformed_or_failed_reader_clears_pre_expiry_evidence(self):
        for failure in ("bad row", "OCR error"):
            with self.subTest(failure=failure):
                self.world.reset()
                self.world.arm_next_preview()
                self.frame(0, 0)
                if failure == "bad row":
                    with self.assertRaises(ValueError):
                        self.frame(1, 180, [(42, "malformed")])
                else:
                    error = OSError("synthetic reader failure")
                    self.read.side_effect = error
                    with self.assertRaises(OSError) as caught:
                        self.frame(1, 180)
                    self.assertIs(caught.exception, error)
                    self.read.side_effect = None
                self.assertEqual(self.world.snapshot()["evidence"], [])
                self.assertIsNone(self.frame(2, 190)["proposal"])
                self.assertIsNotNone(self.frame(3, 370)["proposal"])

    def test_repeated_index_invalid_clock_and_wrong_format(self):
        self.frame(0, 0)
        with self.assertRaises(ValueError):
            self.frame(0, 180)
        self.assertIsNone(self.frame(1, 181)["proposal"])
        with self.assertRaises(ValueError):
            self.world.tick(100)
        self.assertEqual(self.world.snapshot()["evidence"], [])
        with self.assertRaisesRegex(ValueError, "geometry or format"):
            self.world.observe(Image.new("L", self.panel.size), 2, 200, 200, epoch=self.world.epoch)
        self.assertIsNone(self.frame(3, 380)["proposal"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ocr-module", required=True, type=Path)
    reader = load_reader(parser.parse_args().ocr_module)
    unittest.main(argv=[sys.argv[0]], verbosity=2)
