import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from mission_replay import replay


def test_cli_decisions_and_mode_transitions():
    output = subprocess.check_output([
        sys.executable, "-B", str(ROOT / "scripts/aimate_boarding_runtime.py"), "--replay-missions",
        str(ROOT / "tests/fixtures/auto_party_missions.json")
    ], text=True)
    report = json.loads(output)
    assert report["mode"] == "synthetic_replay"
    assert [(r["request_id"], r["offer_id"]) for r in report["outcomes"] if r["outcome"] == "would_accept"] == [
        ("auto-1", "first"), ("auto-1", "second"), ("next-1", "one-only")]
    assert [r["outcome"] for r in report["outcomes"]] == [
        "no_request", "auto_enabled", "would_accept", "ineligible", "ineligible", "previously_seen",
        "stale_offer", "would_accept", "armed", "stale_offer", "would_accept", "no_request",
        "auto_enabled", "cancelled", "no_request"]
    assert report["active_mode"] == "off" and report["active_request"] is None


def run(*events):
    return replay({"party": "P", "events": [dict(seq=i, **event) for i, event in enumerate(events, 1)]})


def offer(key, **extra):
    return {"kind": "party_mission", "party": "P", "offer_id": key, **extra}


def test_next_to_auto_replayed_commands_and_scoped_offer_ids():
    next_only = dict(kind="request_next", request_id="n")
    auto = dict(kind="request_auto", request_id="a")
    report = run(next_only, auto, next_only, offer("x", party="Q"), offer("x"),
                 dict(kind="request_auto", request_id="redundant"), offer("y", issued_seq=5),
                 offer("z", kind="uncertain"), offer("z"))
    assert [e["outcome"] for e in report["outcomes"]] == [
        "armed", "auto_enabled", "no_new_request", "ineligible", "would_accept", "no_new_request",
        "would_accept", "ineligible", "previously_seen"]
    assert [e["request_id"] for e in report["outcomes"] if e["outcome"] == "would_accept"] == ["a", "a"]
    assert report["active_mode"] == "auto" and report["active_request"] == "a"
    assert report["pending_request"] is None


def test_cancel_cannot_be_undone_by_duplicate_enable_or_stale_redelivery():
    auto = dict(kind="request_auto", request_id="a")
    report = run(auto, dict(kind="cancel"), auto, offer("off"),
                 dict(kind="request_auto", request_id="b"), offer("off"), offer("before", issued_seq=5),
                 offer("valid", issued_seq=6, expires_seq=9), offer("valid"))
    assert [e["outcome"] for e in report["outcomes"]] == [
        "auto_enabled", "cancelled", "no_new_request", "no_request", "auto_enabled",
        "previously_seen", "stale_offer", "would_accept", "previously_seen"]


@pytest.mark.parametrize("extra", [
    {"issued_seq": True}, {"issued_seq": 0}, {"issued_seq": 3}, {"expires_seq": None},
    {"expires_seq": "3"}, {"issued_seq": 2, "expires_seq": 2},
])
def test_invalid_offer_lifetime_rejects_replay(extra):
    with pytest.raises(ValueError):
        run(dict(kind="request_auto", request_id="a"), offer("x", **extra))
