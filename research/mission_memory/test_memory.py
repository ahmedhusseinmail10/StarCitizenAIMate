import json
from collections import UserString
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

    def test_mutable_watch_and_snapshot(self):
        self.m.set_watch("shared_mission")
        expected = self.m.snapshot()
        watch = UserString("party_invitation")
        try:
            self.m.set_watch(watch)
        except ValueError:
            pass
        else:
            watch.data = "edited-by-caller"
            self.assertEqual(self.m.snapshot()["events"][-1]["watch"], "party_invitation")
            self.fail("mutable watch accepted")
        snapshot = self.m.snapshot()
        snapshot["simulated_watch"] = "off"
        snapshot["events"][0]["watch"] = "off"
        self.assertEqual(self.m.snapshot(), expected)

    def test_json_boundary_rejects_non_plain_strings(self):
        for key, value in (("lane", "generated"), ("mode", "sequence")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                Memory().record(row(**{key: UserString(value)}))
        supplied = row()
        supplied[UserString("index")] = supplied.pop("index")
        with self.assertRaises(ValueError):
            self.m.record(supplied)
        self.assertEqual(json.loads(json.dumps(self.m.snapshot())), self.m.snapshot())

    def test_cross_epoch_citation_consistency_and_recovery(self):
        for change in (dict(declared_png_sha256="a"*64), dict(declared_rgb_sha256="b"*64),
                       dict(source_ms=1, available_ms=2), dict(available_ms=2), dict(size=[3840, 2160])):
            with self.subTest(change=change):
                journal = Memory()
                journal.record(row())
                journal.reset()
                before = journal.snapshot()
                with self.assertRaises(ValueError):
                    journal.record(row(epoch=2, **change))
                self.assertEqual(journal.snapshot(), before)
                journal.record(row(epoch=2, state="failure", reason="ocr"))
                self.assertEqual(journal.snapshot()["events"][:-1], before["events"])
        journal = Memory()
        unavailable = row(state="failure", reason="file", pixels_verified=False, classifier_attempted=False)
        del unavailable["size"]
        journal.record(unavailable)
        journal.reset()
        journal.record(row(epoch=2))
        journal.reset()
        with self.assertRaises(ValueError):
            journal.record(row(epoch=3, size=[3840, 2160]))

    def test_reset_before_first_row(self):
        self.m.reset()
        with self.assertRaises(ValueError):
            self.m.record(row())
        self.m.record(row(epoch=2))
        snapshot = self.m.snapshot()
        self.assertEqual([(e["kind"], e["epoch"]) for e in snapshot["events"]],
                         [("reset", 2), ("observation", 2)])
        for name in ("sender", "party_membership", "unique_offer", "accepted_outcome"):
            self.assertEqual(snapshot[name], "unknown")
        self.assertNotIn("action", snapshot)

    def test_manifest_distinct_index_limit_across_epochs(self):
        # Learn the higher half first, then a sparse lower half after rewind.
        for half, start in enumerate((2048, 0)):
            if half:
                self.m.reset()
            for n in range(1024):
                self.m.record(row(start + 2*n, epoch=half+1, gap=n > 0, segment=n))
        self.m.reset()
        before = self.m.snapshot()
        self.assertEqual(sum(e["kind"] == "observation" for e in before["events"]), 2048)
        # Index 1 fits the known clock neighbors. Only the cardinality rule rejects it.
        with self.assertRaisesRegex(ValueError, "frame limit"):
            self.m.record(row(1, epoch=3))
        for changed in ({"manifest_sha256": "a"*64}, {"source_sha256": "b"*64}):
            with self.assertRaisesRegex(ValueError, "stream"):
                self.m.record(row(0, epoch=3, **changed))
            other = Memory()
            other.record(row(1, **changed))
            self.assertEqual(other.snapshot()["events"][0]["record"]["index"], 1)
        self.assertEqual(self.m.snapshot(), before)
        self.m.record(row(0, epoch=3, state="failure", reason="ocr"))
        self.m.reset()
        self.m.record(row(0, epoch=4))
        after = self.m.snapshot()
        self.assertEqual(after["events"][:-3], before["events"])
        self.assertEqual(after["accepted_outcome"], "unknown")

    def test_reset_rejects_earlier_time_at_higher_index(self):
        self.m.record(row(1, source_ms=100, available_ms=100))
        self.m.reset()
        before = self.m.snapshot()
        with self.assertRaises(ValueError):
            self.m.record(row(2, epoch=2, source_ms=0, available_ms=100))
        self.assertEqual(self.m.snapshot(), before)
        self.m.record(row(2, epoch=2, source_ms=101, available_ms=101))

    def test_still_has_one_distinct_index_in_all_epochs(self):
        failure = row(8, mode="still", state="failure", reason="file",
                      pixels_verified=False, classifier_attempted=False)
        del failure["size"]
        self.m.record(failure)
        self.m.reset()
        before = self.m.snapshot()
        with self.assertRaises(ValueError):
            self.m.record(row(9, mode="still", epoch=2))
        self.assertEqual(self.m.snapshot(), before)
        self.m.record(row(8, mode="still", epoch=2))

    def test_insert_between_sparse_indices_with_both_clock_bounds(self):
        # First see the right neighbor. Separate epochs may arrive in any order.
        self.m.record(row(10, source_ms=200, available_ms=400))
        self.m.reset()
        self.m.record(row(2, epoch=2, source_ms=100, available_ms=300))
        self.m.reset()
        before = self.m.snapshot()
        for source, available in [(100, 350), (200, 350), (99, 350), (201, 350),
                                  (150, 299), (150, 401)]:
            with self.subTest(source=source, available=available):
                with self.assertRaises(ValueError):
                    self.m.record(row(6, epoch=3, source_ms=source, available_ms=available))
                self.assertEqual(self.m.snapshot(), before)
        self.m.record(row(6, epoch=3, source_ms=101, available_ms=300))
        self.m.record(row(8, epoch=3, source_ms=199, available_ms=400, gap=True, segment=1))
        self.assertEqual(self.m.snapshot()["events"][:len(before["events"])], before["events"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
