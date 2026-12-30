import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from memory import Memory, unique


def row(i=0, state="shared_mission", reason="matched", **updates):
    r = dict(session="example", lane="generated", mode="sequence", epoch=1, index=i,
             source_ms=i*100, available_ms=i*100, gap=False, segment=0,
             state=state, reason=reason, classifier_attempted=True, pixels_verified=True,
             size=[980, 525])
    for n, k in enumerate(("source_sha256", "manifest_sha256", "declared_png_sha256",
                           "declared_rgb_sha256", "reader_sha256", "helper_sha256")):
        r[k] = str(n) * 64
    return dict(r, **updates)


class Tests(unittest.TestCase):
    def setUp(self):
        self.m = Memory()

    def test_repeats_overlap_disappearance_and_annotations(self):
        self.m.set_watch("shared_mission")
        a = self.m.record(row())
        self.m.record(row(1))
        self.m.record(row(2, "conflict", "both_banner_headings"))
        self.m.record(row(3, "no_prompt", "clear_hud"))
        for field in ("title", "nearby_party_name", "keypress", "accepted_outcome"):
            self.m.annotate(a, "r1", field, "reported")
        s = self.m.snapshot()
        self.assertEqual([e["record"]["state"] for e in s["events"] if e["kind"] == "observation"],
                         ["shared_mission", "shared_mission", "conflict", "no_prompt"])
        for field in ("sender", "party_membership", "unique_offer", "accepted_outcome"):
            self.assertEqual(s[field], "unknown")

    def test_conflicting_claims_and_correction_chain(self):
        a = self.m.record(row())
        v = self.m.annotate(a, "r1", "sender", "first")
        self.m.annotate(a, "r2", "sender", "second")
        before = self.m.snapshot()
        self.assertEqual(before["reviewer_claims"][0]["reported"], "unknown")
        self.assertTrue(before["reviewer_claims"][0]["disputed"])
        with self.assertRaises(ValueError):
            self.m.annotate(a, "r1", "sender", "second", supersedes=v+1)
        self.m.annotate(a, "r1", "sender", "second", supersedes=v)
        after = self.m.snapshot()
        self.assertEqual(before["events"], after["events"][:-1])
        self.assertEqual(after["reviewer_claims"][0]["reported"], "second")
        self.assertEqual(after["sender"], "unknown")

    def test_gap_order_failure_and_expiry(self):
        self.m.record(row())
        for invalid in (row(), row(3), row(1, source_ms=0), row(1, session="other")):
            with self.assertRaises(ValueError):
                self.m.record(invalid)
        self.m.record(row(3, "failure", "ocr", gap=True, segment=1))
        self.m.record(row(4, "unknown", "arrived_expired", available_ms=900,
                          classifier_attempted=False, segment=1))
        records = [e["record"] for e in self.m.snapshot()["events"]]
        self.assertEqual([r["state"] for r in records], ["shared_mission", "failure", "unknown"])
        self.assertEqual(records[1]["index"], 3)

    def test_fabricated_or_inconsistent_records_are_atomic_rejections(self):
        for bad in (row(state="accepted", reason={"sender":"invented"}), row(reason={"action":"accept"}),
                    row(offer="x"), row(reason="ocr"), row(lane="development"), row(index=True),
                    row(available_ms=500), row(classifier_attempted=False), row(helper_sha256="bad")):
            with self.assertRaises(ValueError):
                self.m.record(bad)
        with self.assertRaises(ValueError):
            json.loads('{"state":1,"state":2}', object_pairs_hook=unique)
        self.assertEqual(self.m.snapshot()["events"], [])

    def test_snapshot_stop_reset_preserve_old_history(self):
        supplied = row()
        a = self.m.record(supplied)
        supplied["size"].clear()
        self.m.snapshot()["events"][0]["record"]["size"].clear()
        self.m.set_watch("party_invitation")
        self.m.stop()
        for call in (lambda: self.m.record(row(1)), lambda: self.m.set_watch("shared_mission"),
                     lambda: self.m.annotate(a, "r", "sender", "x")):
            with self.assertRaises(ValueError):
                call()
        before = self.m.snapshot()
        self.assertEqual(before["events"][0]["record"], row())
        self.m.reset()
        with self.assertRaises(ValueError):
            self.m.record(row())
        self.m.record(row(epoch=2))
        self.assertEqual(self.m.snapshot()["events"][:3], before["events"])
        self.assertEqual(self.m.snapshot()["simulated_watch"], "off")

    def test_generated_manifest_adapter_failure_without_pixels(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mission_file_replay"))
        import observe
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            f = dict(file="absent.png", index=0, source_ms=0, available_ms=0,
                     png_sha256="0"*64, rgb_sha256="1"*64)
            path.write_text(json.dumps(dict(schema="ocr-files-v1", session="example", lane="generated",
                                            mode="still", source_sha256="2"*64, frames=[f])))
            replay = observe.Replay(str(path), observe.sha(path.read_bytes()), self.fail)
            supplied = dict(**replay.step(), reader_sha256=observe.READER, helper_sha256=observe.HELPER)
            self.m.record(supplied)
            record = self.m.snapshot()["events"][0]["record"]
            self.assertEqual((record["state"], record["reason"], record["classifier_attempted"]),
                             ("failure", "file", False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
