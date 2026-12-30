"""Evaluate every emitted state against the authored toy instance tags."""
import hashlib
import json
import math
from replay import ROOT, read


def valid_box(box, size):
    return (isinstance(box, (tuple,list)) and len(box) == 4
            and all(type(v) in (int,float) and math.isfinite(v) for v in box)
            and 0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1])


def iou(a,b):
    intersection = max(0,min(a[2],b[2])-max(a[0],b[0])) * max(0,min(a[3],b[3])-max(a[1],b[1]))
    area = lambda r: (r[2]-r[0])*(r[3]-r[1])
    return intersection / (area(a)+area(b)-intersection)


def measure(row, frame, case):
    state = row["state"]
    if state in ("unknown","conflict"):
        if row["target"] is not None or row["instance"] is not None:
            raise ValueError("abstention carries target")
        return state, None
    if state != "identified" or not valid_box(row["target"], frame["citation"]["size"]):
        raise ValueError("invalid identification")
    obj = frame["objects"].get(row["instance"])
    tagged = any(b["instance"] == row["instance"] for b in row["candidates"])
    if not tagged or obj is None or obj["role"] not in ("target","other"):
        return "identity_unmeasured", None
    if obj["role"] == "other":
        return "wrong_object", None
    if case["target_id"] is None:
        return "identity_unmeasured", None
    if case["target_id"] != row["instance"]:
        return "wrong_object", None
    return "correct_identity", iou(row["target"],obj["box"])


def validate_lifecycle(rows, truth):
    """Independent schedule for this fixture, including both mandatory expirations."""
    citations = [f["citation"] for case in truth for f in case["events"]]
    if not citations:
        raise ValueError("empty fixture oracle")
    profile = read("knowledge/fixture-v2.json")
    canonical = json.dumps(profile, sort_keys=True, separators=(",", ":"), allow_nan=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    ttl = profile["ttl_ms"]
    first, last = citations[0], citations[-1]
    # (event, epoch, time, citation, required cleared-state reason)
    expected = [("start", 2, first["ms"], None, "start")]
    expected.extend(("frame", 2, c["ms"], c, None) for c in citations)
    expected.extend([
        ("clock", 2, last["ms"] + ttl, None, "expired"),
        ("seek", 3, first["ms"], None, "seek"),
        ("revisit", 3, first["ms"], first, None),
        ("clock", 3, first["ms"] + ttl, None, "expired"),
        ("stop", 4, first["ms"] + ttl, None, "stop"),
    ])
    step = 0
    previous = None
    for row in rows:
        if step >= len(expected):
            raise ValueError("event after Stop")
        event, epoch, ms, cite, reason = expected[step]
        if (row["source"] != first["source"] or row["profile"] != profile["id"]
                or row["profile_digest"] != digest):
            raise ValueError("unexpected source or profile revision")
        if row["event"] == "clock" and row["citation"] is not None:
            # Optional retained-state callbacks cannot replace a mandatory event.
            if (previous is None or previous["citation"] is None or not row["active"]
                    or row["epoch"] != previous["epoch"] or row["epoch"] != epoch
                    or row["citation"] != previous["citation"]
                    or row["expires_ms"] != row["citation"]["ms"] + ttl
                    or not previous["ms"] <= row["ms"] < min(ms,row["expires_ms"])):
                raise ValueError("out-of-sequence retained clock")
        else:
            if ((row["event"],row["epoch"],row["ms"],row["citation"]) != (event,epoch,ms,cite)
                    or row["active"] is not (event != "stop")):
                raise ValueError(f"expected {event} at epoch {epoch}, time {ms}")
            if cite is None:
                if (row["state"] != "unknown" or row["reason"] != reason
                        or row["target"] is not None or row["instance"] is not None
                        or row["candidates"] != [] or row["expires_ms"] is not None):
                    raise ValueError("lifecycle boundary retained evidence")
            elif row["expires_ms"] != ms + ttl or row.get("path") != f"fixtures/frame-{cite['index']:02d}.png":
                raise ValueError("incorrect source path or evidence expiry")
            step += 1
        previous = row
    if step != len(expected):
        raise ValueError("incomplete fixture lifecycle")


def compare_revisit(rows):
    """Compare the observations after lifecycle validation has matched their input and profile."""
    revisit_index, revisit = next((i, row) for i, row in enumerate(rows) if row["event"] == "revisit")
    original_index, original = next((i, row) for i, row in enumerate(rows)
                                    if row["event"] == "frame" and row["citation"] == revisit["citation"])
    fields = ("state", "target", "instance", "candidates")
    differences = [field for field in fields if original[field] != revisit[field]]
    return dict(status="mismatch" if differences else "match", differing_fields=differences,
                original_row=original_index, revisit_row=revisit_index,
                original={field: original[field] for field in fields},
                revisit={field: revisit[field] for field in fields})


def evaluate(rows, truth):
    # Source time windows include all emitted states until the next encounter.
    # Revisit events remain eligible for the wrong-ID audit on subsequent epochs.
    validate_lifecycle(rows, truth)
    lookup = {}
    order = []
    for case in truth:
        for frame in case["events"]:
            c = frame["citation"]
            key = (c["source"],c["index"])
            if key in lookup:
                raise ValueError("duplicate oracle frame")
            lookup[key] = (frame,case)
            order.append(key)
    counts = dict(correct_decision_ids=0, localized_decisions=0, poor_localizations=0,
                  wrong_object_events=0, encounters_with_wrong_object=0,
                  identity_unmeasured_events=0, unmeasured_positive_decisions=0, positive_misses=0, abstentions=0,
                  unknown=0, conflict=0, decision_state_mismatches=0)
    seen_frames, events, decisions, wrong = [], [], [], set()
    if not rows or rows[0]["event"] != "start":
        raise ValueError("missing start")
    first_epoch = rows[0]["epoch"]
    for n,row in enumerate(rows):
        c = row["citation"]
        if c is None:
            if (row["event"] == "frame" or row["state"] != "unknown" or
                    row["target"] is not None or row["instance"] is not None):
                raise ValueError("uncited state")
            events.append(dict(row=n,event=row["event"],epoch=row["epoch"],outcome=row["reason"]))
            continue
        key = (c["source"],c["index"])
        if key not in lookup:
            raise ValueError("unexpected frame")
        frame, case = lookup[key]
        if (c != frame["citation"] or row["source"] != c["source"] or not row["active"]
                or not c["ms"] <= row["ms"] < row["expires_ms"]):
            raise ValueError("stale or mismatched citation")
        # An old citation carried into a new encounter is insufficient to score it.
        windows = [item for item in truth if item["events"][0]["citation"]["source"] == row["source"]
                   and item["start_ms"] <= row["ms"] < item["end_ms_exclusive"]]
        if len(windows) != 1 or windows[0] is not case:
            raise ValueError("evidence crossed encounter boundary")
        outcome, overlap = measure(row,frame,case)
        events.append(dict(row=n,case=case["case"],index=key[1],event=row["event"],
                           epoch=row["epoch"],outcome=outcome,iou=overlap))
        if outcome == "wrong_object":
            counts["wrong_object_events"] += 1
            wrong.add(case["case"])
        counts["identity_unmeasured_events"] += int(outcome == "identity_unmeasured")
        if row["event"] != "frame" or row["epoch"] != first_epoch:
            continue
        if row["ms"] != c["ms"]:
            raise ValueError("off-time source frame")
        seen_frames.append(key)
        if frame is not case["events"][-1]:
            continue
        counts["decision_state_mismatches"] += int(row["state"] != case["expected"])
        if outcome in ("unknown","conflict"):
            counts[outcome] += 1
            counts["abstentions"] += 1
        if outcome == "correct_identity":
            counts["correct_decision_ids"] += 1
            counts["localized_decisions"] += int(overlap >= 0.5)
            counts["poor_localizations"] += int(overlap < 0.5)
        counts["unmeasured_positive_decisions"] += int(case["target_id"] is not None and outcome == "identity_unmeasured")
        counts["positive_misses"] += int(outcome != "identity_unmeasured" and case["target_id"] is not None and
                                         (overlap is None or overlap < 0.5))
        decisions.append(events[-1])
    if seen_frames != order:
        raise ValueError("incomplete, repeated or reordered primary frames")
    counts["encounters_with_wrong_object"] = len(wrong)
    comparison = compare_revisit(rows)
    counts["revisit_mismatches"] = int(comparison["status"] == "mismatch")
    return dict(scope="authored toy instance tags only",counts=counts,decisions=decisions,events=events,
                revisit_comparison=comparison)


if __name__ == "__main__":
    rows = [json.loads(line) for line in (ROOT/"results/timeline.jsonl").read_text().splitlines()]
    result = evaluate(rows,read("evidence/fixture-oracle.json"))
    (ROOT/"results/scores.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result["counts"]))
