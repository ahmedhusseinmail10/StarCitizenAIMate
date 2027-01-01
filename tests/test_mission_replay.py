import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from aimate_boarding_runtime import COMMANDS, Runtime
from mission_replay import replay

FIXTURE = ROOT / "tests/fixtures/next_party_mission.json"


def test_runtime_replay_entry():
    output = subprocess.check_output([sys.executable, "-B", str(ROOT / "scripts/aimate_boarding_runtime.py"),
                                      "--replay-next-mission", str(FIXTURE)], text=True)
    report = json.loads(output)
    assert report["mode"] == "synthetic_replay" and report["pending_request"] is None
    assert [r["outcome"] for r in report["outcomes"]] == [
        "no_request", "armed", "ineligible", "ineligible", "previously_seen", "would_accept", "no_request"]
    assert report["outcomes"][5] == dict(seq=6, kind="party_mission", outcome="would_accept",
                                         request_id="request-1", party="demo-party", offer_id="next")
    assert report["command"] in {c.key for c in COMMANDS if not c.implemented}
    with pytest.raises(ValueError):
        Runtime().start(report["command"])


def test_cancel_duplicate_requests_uncertain_offers_and_rearm():
    def request(key):
        return dict(kind="request_next", request_id=key)

    def offer(key, kind="party_mission"):
        return dict(kind=kind, party="P", offer_id=key)

    events = [request("a"), request("b"), dict(kind="cancel"), request("a"), request("b"),
              offer("old"), request("c"), offer("unknown", "uncertain"), offer("unknown"),
              offer("first"), request("c"), request("d"), offer("first"), offer("second")]
    report = replay(dict(party="P", events=[dict(seq=i, **e) for i, e in enumerate(events, 1)]))
    assert [(r["request_id"], r["offer_id"]) for r in report["outcomes"] if r["outcome"] == "would_accept"] == [
        ("c", "first"), ("d", "second")]


def test_incomplete_request_and_session_isolation():
    request = dict(seq=1, kind="request_next", request_id="open")
    assert replay(dict(party="P", events=[request]))["pending_request"] == "open"
    assert replay(dict(party="P", events=[]))["pending_request"] is None


@pytest.mark.parametrize("change", [
    {"seq": True}, {"seq": 4}, {"seq": 1}, {"kind": "unrecognized"},
    {"offer_id": ""}, {"party": None}, {"unexpected": True}
])
def test_invalid_stream_rejected(change):
    doc = json.loads(FIXTURE.read_text())
    doc["events"][2].update(change)
    with pytest.raises(ValueError):
        replay(doc)
