import copy
import dataclasses
import hashlib
import io
import os
import unittest
import tempfile
import run_record
from pathlib import Path
from unittest.mock import patch
from PIL import UnidentifiedImageError

import audit_sources
from evaluate import evaluate
from replay import Completion, World, read, replay


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.frames = read("fixtures/manifest.json")
        self.p = read("knowledge/fixture-v2.json")
        self.f = self.frames[0]
        self.w = World()
        self.start()

    def start(self):
        self.w.start(self.f["source"],self.p)

    def dispatch(self):
        return self.w.dispatch(self.f,self.p)

    def check_retirement(self, reset):
        stale_job = self.dispatch()
        stale = self.w.finish(stale_job)
        reset()
        self.assertIsNone(self.w.snapshot()["target"])
        fresh = self.dispatch()
        with self.assertRaises(ValueError):
            self.w.finish(dataclasses.replace(stale_job,epoch=fresh.epoch))
        with self.assertRaises(ValueError):
            self.w.finish(stale_job)
        self.assertFalse(self.w.receive(stale))
        genuine = self.w.finish(fresh)
        self.assertFalse(self.w.receive(Completion(fresh,stale.boxes_json)))
        self.assertFalse(self.w.receive(dataclasses.replace(genuine, boxes_json="[]")))
        self.assertTrue(self.w.receive(genuine))
        self.assertFalse(self.w.receive(genuine))
        self.assertEqual(self.w.snapshot()["state"],"identified")

    def test_seek_forgery_and_fresh_dispatch(self):
        self.check_retirement(lambda: self.w.seek(0))

    def test_restart_forgery_and_fresh_dispatch(self):
        def restart():
            self.w.stop()
            self.w.seek(0)
            with self.assertRaises(ValueError):
                self.dispatch()
            self.start()
        self.check_retirement(restart)

    def test_source_roundtrip_retires_work(self):
        def reset():
            self.w.change_source("foreign")
            with self.assertRaises(ValueError):
                self.dispatch()
            self.w.change_source(self.f["source"])
        self.check_retirement(reset)

    def test_profile_roundtrip_retires_work(self):
        def reset():
            self.w.change_profile(dict(self.p,id="different"))
            with self.assertRaises(ValueError):
                self.dispatch()
            self.w.change_profile(self.p)
        self.check_retirement(reset)

    def test_epoch_uses_immutable_profile_contents(self):
        original = copy.deepcopy(self.p)
        initial_digest = self.w.snapshot()["profile_digest"]
        self.w.receive(self.w.finish(self.dispatch()))
        next_frame = self.frames[1]
        self.w.tick(next_frame["ms"])
        pending = self.w.dispatch(next_frame, dict(reversed(list(original.items()))))
        self.p["anchor_offset"][0] += 1
        self.p["ttl_ms"] = 17
        with self.assertRaises(ValueError):
            self.w.dispatch(next_frame,self.p)
        with self.assertRaises(ValueError):
            self.w.start(next_frame["source"],self.p)
        self.assertEqual(self.w.snapshot()["profile_digest"], initial_digest)
        self.assertEqual(self.w.snapshot()["state"], "identified")
        self.w.change_profile(self.p)
        self.assertNotEqual(self.w.snapshot()["profile_digest"], initial_digest)
        self.assertIsNone(self.w.snapshot()["citation"])
        with self.assertRaises(ValueError):
            self.w.finish(pending)
        with self.assertRaises(ValueError):
            self.w.dispatch(next_frame,original)
        receipt = self.w.finish(self.w.dispatch(next_frame,self.p))
        self.assertTrue(self.w.receive(receipt))
        self.assertEqual(self.w.state, "unknown")
        self.assertEqual(self.w.expiry,next_frame["ms"]+17)
        self.w.change_profile(original)
        self.assertEqual(self.w.snapshot()["profile_digest"], initial_digest)
        self.assertFalse(self.w.receive(receipt))

    def test_pending_at_seek(self):
        job = self.dispatch()
        self.w.seek(0)
        with self.assertRaises(ValueError):
            self.w.finish(job)

    def test_capture_immutable_through_decode(self):
        data = (run_record.ROOT/self.f["path"]).read_bytes()
        original_size = list(self.f["size"])
        from PIL import Image
        real_open = Image.open
        def check_bytes(stream):
            self.assertIsInstance(stream,io.BytesIO)
            self.assertEqual(stream.getvalue(),data)
            return real_open(stream)
        with patch.object(Path,"read_bytes",side_effect=[data]) as capture, patch.object(Image,"open",side_effect=check_bytes):
            job = self.dispatch()
            self.f["size"][0] = 1
            self.p["anchor"] = 0
            self.assertTrue(self.w.receive(self.w.finish(job)))
            capture.assert_called_once()
        self.assertEqual(self.w.snapshot()["citation"]["size"], original_size)
        self.assertEqual(self.w.snapshot()["state"], "identified")

    def test_rejects_digest_format_and_path(self):
        for overrides in (dict(sha256="bad"),dict(size=[1,1]),dict(path="../frame-00.png")):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.w.finish(self.w.dispatch(dict(self.f,**overrides),self.p))

    def test_snapshot_cannot_mutate_retained_state(self):
        self.w.receive(self.w.finish(self.dispatch()))
        original = self.w.snapshot()
        view = self.w.snapshot()
        view["citation"]["size"].clear()
        view["candidates"][1]["token"].clear()
        view["target"][0] = -1
        self.assertEqual(self.w.snapshot(),original)

    def test_clock_and_stop(self):
        self.w.receive(self.w.finish(self.dispatch()))
        self.w.tick(399)
        self.assertEqual(self.w.state,"identified")
        self.w.tick(400)
        self.assertIsNone(self.w.cite)
        with self.assertRaises(ValueError):
            self.w.tick(0)
        self.w.stop()
        self.w.change_source(self.f["source"])
        with self.assertRaises(ValueError):
            self.dispatch()

    def prime_identified(self):
        self.assertTrue(self.w.receive(self.w.finish(self.dispatch())))
        self.assertEqual(self.w.state, "identified")
        frame = self.frames[1]
        self.w.tick(frame["ms"])
        self.assertLess(self.w.ms, self.w.expiry)
        return frame

    def assert_failed_frame(self, reason, ms, epoch):
        view = self.w.snapshot()
        self.assertEqual((view["ms"], view["epoch"], view["active"]), (ms, epoch, True))
        self.assertEqual((view["state"], view["reason"], view["candidates"]), ("unknown", reason, []))
        for field in ("target", "instance", "citation", "expires_ms"):
            self.assertIsNone(view[field], field)
        self.assertEqual(self.w.last_index, 0)

    def assert_same_clock_recovery(self, frame, epoch):
        fresh = self.w.dispatch(frame, self.p)
        self.assertTrue(self.w.receive(self.w.finish(fresh)))
        view = self.w.snapshot()
        self.assertEqual((view["ms"], view["epoch"], self.w.last_index), (frame["ms"], epoch, 1))
        self.assertEqual((view["state"], view["instance"], view["target"]), ("identified", "42", [35, 4, 53, 18]))
        self.assertEqual(view["citation"], {k: frame[k] for k in ("source", "index", "ms", "size", "sha256")})
        self.assertEqual(view["expires_ms"], frame["ms"] + self.p["ttl_ms"])

    def test_capture_failure_retires_completion_before_expiry(self):
        frame = self.prime_identified()
        epoch = self.w.epoch
        waiting = self.w.finish(self.w.dispatch(frame, self.p))
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.w.dispatch(dict(frame, sha256="0"*64), self.p)
        self.assert_failed_frame("capture failed", frame["ms"], epoch)
        self.assertFalse(self.w.receive(waiting))
        # A fresh retry at the same clock must produce evidence for frame 1.
        self.assertTrue(self.w.receive(self.w.finish(self.w.dispatch(frame, self.p))))
        self.assertEqual(self.w.snapshot()["citation"]["index"], 1)

    def test_failed_decode_retires_job_without_rewind(self):
        frame = self.prime_identified()
        epoch = self.w.epoch
        bad = self.w.dispatch(dict(frame, size=[1, 1]), self.p)
        with self.assertRaisesRegex(ValueError, "format mismatch"):
            self.w.finish(bad)
        self.assert_failed_frame("observation failed", frame["ms"], epoch)
        with self.assertRaisesRegex(ValueError, "retired"):
            self.w.finish(bad)
        self.w.seek(0)
        self.assertGreater(self.w.epoch, epoch)
        self.assertTrue(self.w.receive(self.w.finish(self.dispatch())))

    def test_truncated_png_retires_job_and_recovers_at_same_clock(self):
        frame = self.prime_identified()
        epoch = self.w.epoch
        prefix = (run_record.ROOT / frame["path"]).read_bytes()[:8]
        self.assertEqual(prefix, b"\x89PNG\r\n\x1a\n")
        truncated = dict(frame, sha256=hashlib.sha256(prefix).hexdigest())
        with patch.object(Path, "read_bytes", return_value=prefix):
            bad = self.w.dispatch(truncated, self.p)
        self.assertEqual(bad.pixels, prefix)
        with self.assertRaises(UnidentifiedImageError):
            self.w.finish(bad)
        self.assert_failed_frame("observation failed", frame["ms"], epoch)
        with self.assertRaisesRegex(ValueError, "retired"):
            self.w.finish(bad)
        self.assert_same_clock_recovery(frame, epoch)

    def test_interrupted_read_retires_pending_job_and_recovers_at_same_clock(self):
        frame = self.prime_identified()
        pending = self.w.dispatch(frame, self.p)
        error = InterruptedError("synthetic read interruption")
        with patch.object(Path, "read_bytes", side_effect=error), self.assertRaises(InterruptedError) as caught:
            self.w.dispatch(frame, self.p)
        self.assertIs(caught.exception, error)
        self.assert_failed_frame("capture failed", frame["ms"], pending.epoch)
        with self.assertRaisesRegex(ValueError, "retired"):
            self.w.finish(pending)
        self.assert_same_clock_recovery(frame, pending.epoch)

    def test_unauthorized_work_cannot_discard_live_evidence(self):
        frame = self.prime_identified()
        pending = self.w.dispatch(frame, self.p)
        before = self.w.snapshot()
        with self.assertRaisesRegex(ValueError, "invalid dispatch"):
            self.w.dispatch(dict(frame, source="other"), self.p)
        with self.assertRaisesRegex(ValueError, "unissued"):
            self.w.finish(dataclasses.replace(pending))
        self.assertEqual(self.w.snapshot(), before)
        self.assertTrue(self.w.receive(self.w.finish(pending)))

    def test_old_late_future_and_new_negative(self):
        old = self.w.finish(self.dispatch())
        negative = self.frames[2]
        with self.assertRaises(ValueError):
            self.w.dispatch(negative,self.p)
        self.w.tick(negative["ms"])
        self.assertTrue(self.w.receive(self.w.finish(self.w.dispatch(negative,self.p))))
        self.assertFalse(self.w.receive(old))
        self.assertEqual(self.w.state,"unknown")
        with self.assertRaises(ValueError):
            self.w.dispatch(negative,self.p)


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.rows = replay()
        self.truth = read("evidence/fixture-oracle.json")
        self.first,self.decision = self.rows[1:3]

    def counts(self):
        return evaluate(self.rows,self.truth)["counts"]

    def test_determinism(self):
        self.assertEqual(self.rows,replay())

    def test_exact_case_states(self):
        states = {case["case"]:self.rows[case["events"][-1]["citation"]["index"]+1]["state"]
                  for case in self.truth}
        self.assertEqual(states,dict(clear="identified", other="unknown",remote="unknown",
                         covered="unknown",two="conflict",empty="unknown",mixed="identified",
                         oversized="unknown",partial="unknown",split="unknown",**{"no-anchor":"unknown"}))
        counts = self.counts()
        self.assertEqual((counts["correct_decision_ids"],counts["wrong_object_events"],
                          counts["abstentions"],counts["positive_misses"]),(2,0,9,0))

    def test_poor_localization_correct_instance(self):
        self.decision["target"] = [1,1,4,4]
        counts = self.counts()
        self.assertEqual((counts["poor_localizations"],counts["positive_misses"],
                          counts["correct_decision_ids"],counts["wrong_object_events"]),(1,1,2,0))

    def test_different_instance_even_at_perfect_iou(self):
        self.decision["instance"] = "41"
        counts = self.counts()
        self.assertEqual((counts["wrong_object_events"],counts["poor_localizations"]),(1,0))

    def test_positive_abstention(self):
        self.decision.update(instance=None,state="unknown",target=None)
        counts = self.counts()
        self.assertEqual((counts["positive_misses"],counts["abstentions"]),(1,10))

    def test_transient_wrong_id_before_correct_decision(self):
        self.first["instance"] = "41"
        counts = self.counts()
        self.assertEqual((counts["correct_decision_ids"],counts["wrong_object_events"],
                          counts["encounters_with_wrong_object"]),(2,1,1))

    def test_nondecision_callback_transient(self):
        extra = dict(self.first,event="clock",ms=19,instance="41")
        self.rows.insert(2,extra)
        self.assertEqual(self.counts()["wrong_object_events"],1)

    def test_missing_identity_unmeasured(self):
        for instance in (None,"missing"):
            self.decision["instance"] = instance
            counts = self.counts()
            self.assertEqual((counts["identity_unmeasured_events"],counts["wrong_object_events"],
                              counts["localized_decisions"]),(1,0,1))

    def test_split_cues_are_on_distinct_candidates(self):
        split = self.rows[len(self.truth)+1]
        first, second = split["candidates"]
        self.assertIsNotNone(first["anchor"])
        self.assertIsNone(first["token"])
        self.assertIsNone(second["anchor"])
        self.assertIsNotNone(second["token"])
        self.assertEqual(split["state"],"unknown")

    def test_unobserved_candidate_tag_is_unmeasured(self):
        self.decision["candidates"] = []
        counts = self.counts()
        self.assertEqual((counts["unmeasured_positive_decisions"],counts["wrong_object_events"],
                          counts["positive_misses"]),(1,0,0))

    def test_cross_encounter_stale_evidence_rejected(self):
        self.rows.insert(3,dict(self.first,event="clock",ms=201))
        with self.assertRaises(ValueError):
            self.counts()

    def test_all_abstain(self):
        for row in self.rows:
            row.update(state="unknown",target=None,instance=None)
        counts = self.counts()
        self.assertEqual((counts["positive_misses"],counts["abstentions"]),(2,11))

    def test_every_truncated_prefix_rejected(self):
        for end in range(len(self.rows)):
            with self.subTest(end=end), self.assertRaises(ValueError):
                evaluate(self.rows[:end],self.truth)

    def test_deleted_duplicated_and_swapped_lifecycle_events(self):
        for i in range(len(self.rows)):
            with self.subTest(i=i):
                for rows in (self.rows[:i]+self.rows[i+1:], self.rows[:i]+[self.rows[i]]+self.rows[i:]):
                    with self.assertRaises(ValueError):
                        evaluate(rows,self.truth)
                if i:
                    rows = self.rows.copy()
                    rows[i-1],rows[i] = rows[i],rows[i-1]
                    with self.assertRaises(ValueError):
                        evaluate(rows,self.truth)

    def test_forged_boundary_and_profile(self):
        for index, changes in [(-5,dict(reason="unknown")),(-4,dict(epoch=2)),(-3,dict(profile_digest="bad")),
                               (-2,dict(ms=399)),(-1,dict(active=True)),(-1,dict(candidates=[{}]))]:
            rows = copy.deepcopy(self.rows)
            rows[index].update(changes)
            with self.subTest(index=index), self.assertRaises(ValueError):
                evaluate(rows,self.truth)

    def test_revisit_only_abstention_flags_mismatch(self):
        baseline = evaluate(self.rows, self.truth)
        self.assertEqual(baseline["revisit_comparison"]["status"], "match")
        revisit = next(row for row in self.rows if row["event"] == "revisit")
        revisit.update(state="unknown", target=None, instance=None)
        result = evaluate(self.rows, self.truth)
        comparison = result["revisit_comparison"]
        self.assertEqual(comparison["status"], "mismatch")
        self.assertEqual(comparison["differing_fields"], ["state", "target", "instance"])
        self.assertEqual(comparison["original"]["state"], "identified")
        self.assertEqual(comparison["revisit"]["state"], "unknown")
        self.assertEqual(result["decisions"], baseline["decisions"])
        self.assertEqual(result["counts"], dict(baseline["counts"], revisit_mismatches=1))

    def test_revisit_compares_nested_candidates(self):
        revisit = next(row for row in self.rows if row["event"] == "revisit")
        revisit["candidates"][0]["anchor"][0] += 1
        comparison = evaluate(self.rows, self.truth)["revisit_comparison"]
        self.assertEqual(comparison["differing_fields"], ["candidates"])

    def test_revisit_wrong_object_and_complete_audit(self):
        self.rows[-3]["instance"] = "41"
        score = evaluate(self.rows,self.truth)
        self.assertEqual([e["row"] for e in score["events"]],list(range(len(self.rows))))
        self.assertEqual(score["counts"]["wrong_object_events"],1)
        self.assertEqual(score["counts"]["localized_decisions"],2)

    def test_distinct_positive_pixels_layout_and_tag(self):
        decisions = {case["case"]:self.rows[case["events"][-1]["citation"]["index"]+1]
                     for case in self.truth}
        single, mixed = decisions["clear"], decisions["mixed"]
        self.assertNotEqual(single["citation"]["sha256"],mixed["citation"]["sha256"])
        self.assertEqual((single["instance"],single["target"],len(single["candidates"])),
                         ("41",[4,4,22,18],1))
        self.assertEqual((mixed["instance"],mixed["target"],len(mixed["candidates"])),
                         ("42",[35,4,53,18],2))
        outcomes = {e["case"]:e["outcome"] for e in evaluate(self.rows,self.truth)["decisions"]}
        self.assertEqual([outcomes["clear"],outcomes["mixed"]],["correct_identity"]*2)

    def test_missing_extra_or_tampered_frame_rejected(self):
        tampered = copy.deepcopy(self.rows)
        tampered[1]["citation"]["sha256"] = "bad"
        for rows in (self.rows[:1]+self.rows[2:],self.rows+[self.first],tampered):
            with self.assertRaises(ValueError):
                evaluate(rows,self.truth)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.groups = {"dev":{"archive/dev/p.png":"abc"}}
        self.entries = [("dev","archive/dev/p.png","abc")]

    def test_reserved_fails_without_open(self):
        with patch.object(Path,"open",side_effect=AssertionError("media open")), self.assertRaises(ValueError):
            audit_sources.verify(self.groups,["dev"],self.entries)

    def test_unexpected_missing_repeated_or_moved_fails_without_open(self):
        for entries in ([], self.entries*2,[("dev","archive/dev2/p.png","abc")],
                        [("holdout","archive/dev/p.png","abc")],self.entries+[("new","extra","123")]):
            with patch.object(Path,"open",side_effect=AssertionError("media open")), self.assertRaises(ValueError):
                audit_sources.verify(self.groups,[],entries)

    def test_unreserved_exact_allowlist(self):
        self.assertEqual(audit_sources.verify(self.groups,["future"],self.entries),1)


class ProvenanceTests(unittest.TestCase):
    def populate(self, root):
        for sub in ("fixtures", "results", "evidence", "knowledge"):
            (root / sub).mkdir()
        for name in (*run_record.SOURCE_FILES, *run_record.FIXTURE_FILES,
                     "results/run-record.json", "results/timeline.jsonl",
                     "results/timeline.html", "results/scores.json"):
            (root / name).write_text("initial")

    def test_redirected_results_directory_preserves_external_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "package"
            root.mkdir()
            external = Path(directory) / "external"
            external.mkdir()
            record = external / "run-record.json"
            record.write_text("previous success")
            redirect = root / "results"
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(external), str(redirect))
            else:
                redirect.symlink_to(external, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "^unsafe output directory$"):
                run_record.main(root, lambda *args: self.fail("unexpected child"))
            self.assertEqual(record.read_text(), "previous success")
            self.assertEqual({p.name for p in root.iterdir()}, {"results"})

    def test_linked_output_files_preserve_sentinels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "package"
            root.mkdir()
            self.populate(root)
            sentinel = Path(directory) / "sentinel.txt"
            sentinel.write_text("external sentinel")
            record = root / "results/run-record.json"
            for name in (*run_record.FIXTURE_FILES, *run_record.RESULT_FILES):
                with self.subTest(name=name):
                    output = root / name
                    output.unlink(missing_ok=True)
                    output.hardlink_to(sentinel)
                    with self.assertRaisesRegex(ValueError, "^unsafe output file$"):
                        run_record.main(root, lambda *args: self.fail("unexpected child"))
                    self.assertTrue(output.samefile(sentinel))
                    self.assertEqual(sentinel.read_text(), "external sentinel")
                    self.assertEqual(record.read_text(), "external sentinel" if output == record else "initial")
                    output.unlink()
                    output.write_text("initial")

    def test_nonordinary_output_preserves_success_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.populate(root)
            (root / "results/run-record.tmp").mkdir()
            with self.assertRaisesRegex(ValueError, "^unsafe output file$"):
                run_record.main(root, lambda *args: self.fail("unexpected child"))
            self.assertEqual((root / "results/run-record.json").read_text(), "initial")

    def test_preexisting_extras_rejected_before_hash_or_run(self):
        for name in ("unlisted.py", "unlisted.md", "knowledge/unlisted.json",
                     "fixtures/frame-12.png", "evidence/unlisted.txt"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.populate(root)
                (root / name).write_text("synthetic sentinel")
                with patch.object(run_record, "digests") as hashes, patch("builtins.print") as output:
                    with self.assertRaisesRegex(ValueError, "^research inventory membership mismatch$"):
                        run_record.main(root, lambda *args: self.fail("unexpected child"))
                hashes.assert_not_called()
                output.assert_not_called()
                self.assertFalse((root / "results/run-record.json").exists())

    def test_generator_extra_or_missing_frame_stops_before_fixture_hashes(self):
        for extra in (True, False):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.populate(root)
                def generate(name):
                    self.assertEqual(name, "make_fixtures.py")
                    if extra:
                        (root / "fixtures/frame-12.png").write_text("synthetic sentinel")
                    else:
                        (root / "fixtures/frame-11.png").unlink()
                with patch.object(run_record, "digests", wraps=run_record.digests) as hashes:
                    with self.assertRaisesRegex(ValueError, "^research inventory membership mismatch$"):
                        run_record.main(root, generate)
                hashes.assert_called_once_with(root, [root / p for p in run_record.SOURCE_FILES])
                self.assertFalse((root / "results/run-record.json").exists())

    def exercise_mutation(self, change, error="changed during run"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.populate(root)
            def runner(*args):
                if args[0] == "-m":
                    change(root)
                return "synthetic stage double"
            with self.assertRaisesRegex(ValueError,error):
                run_record.main(root,runner)
            self.assertFalse((root/"results/run-record.json").exists())

    def test_source_edit_aborts_publication(self):
        self.exercise_mutation(lambda root:(root/"replay.py").write_text("different"))

    def test_new_source_aborts_publication(self):
        self.exercise_mutation(lambda root:(root/"added.py").write_text("new"),
                               "^research inventory membership mismatch$")

    def test_removed_profile_aborts_publication(self):
        self.exercise_mutation(lambda root:(root/"knowledge/fixture-v2.json").unlink(),
                               "^research inventory membership mismatch$")

    def test_fixture_edit_aborts_publication(self):
        self.exercise_mutation(lambda root:(root/"fixtures/frame-00.png").write_text("changed"))
