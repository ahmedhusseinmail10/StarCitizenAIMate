import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from invitation_replay import replay_invitation


def outcomes(*events):
    document = {"events": [dict(seq=i, **event) for i, event in enumerate(events, 1)]}
    return [row["outcome"] for row in replay_invitation(document)["outcomes"]]


def invite(**changes):
    return dict({"kind": "party_invitation", "party": "P", "offer_id": "A",
                 "issued_seq": 1, "expires_seq": 10}, **changes)


def request(observed, **changes):
    return dict({"kind": "request_invitation", "party": "P", "offer_id": "A",
                 "request_id": "r", "observed_seq": observed}, **changes)


def test_cli_fixture_and_binding():
    result = subprocess.check_output([
        sys.executable, "-B", str(ROOT / "scripts/aimate_boarding_runtime.py"),
        "--replay-party-invitation", str(ROOT / "tests/fixtures/party_invitation.json")
    ], text=True)
    report = json.loads(result)
    assert report["mode"] == "synthetic_replay" and report["command"] == "party"
    assert [row["outcome"] for row in report["outcomes"]] == [
        "ineligible", "no_current_match", "visible", "visible", "no_current_match",
        "visible", "would_accept_invitation", "ineligible", "duplicate"]
    assert report["outcomes"][6] == dict(seq=7, kind="request_invitation",
        outcome="would_accept_invitation", request_id="r3", party="group-B", offer_id="invite",
        observed_seq=6, issued_seq=4, expires_seq=12)


@pytest.mark.parametrize("kind", ["cancel", "absent", "uncertain"])
def test_intervening_event_retires_binding_and_request_cannot_retry_itself(kind):
    assert outcomes(invite(), {"kind": kind}, request(1), invite(), request(4),
                    invite(), request(6, request_id="fresh")) == [
        "visible", "cleared", "no_current_match", "visible", "duplicate", "visible",
        "would_accept_invitation"]


@pytest.mark.parametrize("changes", [{"party": "Q"}, {"offer_id": "B"}])
def test_wrong_identity_even_at_current_sequence(changes):
    assert outcomes(invite(), request(1, **changes))[-1] == "no_current_match"


def test_new_observation_of_same_invitation_retires_old_binding():
    assert outcomes(invite(), invite(), request(1))[-1] == "no_current_match"


def test_expiry_excludes_deadline_for_decision_and_observation():
    assert outcomes(invite(expires_seq=2), request(1), invite(expires_seq=2)) == [
        "visible", "no_current_match", "ineligible"]


@pytest.mark.parametrize("changes", [{"kind": "party_mission"}, {"expires_seq": 11}, {"issued_seq": 2}])
def test_conflicting_source_identity_invalidates_replay(changes):
    with pytest.raises(ValueError):
        outcomes(invite(), invite(**changes))


@pytest.mark.parametrize("observed", [True, 0, 2, "1"])
def test_invalid_reference(observed):
    with pytest.raises(ValueError):
        outcomes(invite(), request(observed))


@pytest.mark.parametrize("field", ["expires_seq", "issued_seq", "party", "offer_id"])
def test_missing_provenance_rejects_replay(field):
    event = invite()
    del event[field]
    with pytest.raises(ValueError):
        outcomes(event)


def test_unrequested_observations_cannot_accept_and_sessions_are_independent():
    assert outcomes(invite(), invite()) == ["visible", "visible"]
    for _ in range(2):
        assert outcomes(invite(), request(1)) == ["visible", "would_accept_invitation"]

def test_auto_replay_confirms_two_distinct_invites_with_one_enable():
    output = subprocess.check_output([
        sys.executable, "-B", str(ROOT / "scripts/aimate_boarding_runtime.py"),
        "--replay-auto-party-invitation", str(ROOT / "tests/fixtures/auto_party_invitation.json")
    ], text=True)
    report = json.loads(output)
    decisions = [r["seq"] for r in report["outcomes"] if r["outcome"] == "would_accept_invitation"]
    assert decisions == [7, 11] and not report["enabled"]


@pytest.mark.parametrize("boundary", ["stop", "focus_lost", "other_notification", "absent", "uncertain"])
def test_auto_confirmation_cannot_cross_boundary(boundary):
    from invitation_replay import replay_auto_invitation
    invite = dict(kind="party_invitation", party="p", offer_id="i", issued_seq=3, expires_seq=6)
    events = [dict(kind="enable"), dict(kind="focus_game"), invite, dict(kind=boundary), invite, invite]
    rows = replay_auto_invitation({"events":[dict(e,seq=i) for i,e in enumerate(events,1)]})["outcomes"]
    assert all(r["outcome"] != "would_accept_invitation" for r in rows)
