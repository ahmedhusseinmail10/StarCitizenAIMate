import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from transcript_replay import replay_transcripts

NEXT = "Accept the next shared mission"
AUTO = "Accept all mission shares from my party"
INVITE = "Accept party invitation"
CANCEL = "Cancel mission acceptance"


def say(text, request_id="first", **binding):
    return dict(kind="transcript", text=text, request_id=request_id, **binding)


def offer(kind="party_mission", party="P", offer_id="A", issued_seq=1, expires_seq=20):
    return dict(kind=kind, party=party, offer_id=offer_id, issued_seq=issued_seq, expires_seq=expires_seq)


def run(*events):
    return replay_transcripts({"party": "P", "events": [dict(e, seq=i) for i, e in enumerate(events, 1)]})


def test_runtime_cli_session():
    result = subprocess.check_output([sys.executable, "-B", str(ROOT / "scripts/aimate_boarding_runtime.py"),
        "--replay-transcripts", str(ROOT / "tests/fixtures/transcript_party_session.json")], text=True)
    report = json.loads(result)
    rows = report["outcomes"]
    assert report["mode"] == "synthetic_transcript_replay"
    assert report["active_mode"] == "off" and report["active_request"] is None
    assert [(row["seq"], row["mission"]["outcome"]) for row in rows if "mission" in row] == [
        (1,"auto_enabled"), (2,"would_accept"), (3,"ineligible"), (5,"armed"), (6,"ineligible"),
        (7,"would_accept"), (9,"auto_enabled"), (10,"cancelled"), (12,"no_request")]
    assert [(rows[i]["mission"]["offer_id"], rows[i]["mission"]["request_id"]) for i in [1,6]] == [
        ("share-A","u1"), ("share-D","u3")]
    assert rows[3]["party"] == dict(kind="request_invitation", seq=4, outcome="would_accept_invitation",
        observed_seq=3, issued_seq=3, expires_seq=8, party="another-group", offer_id="invite-B", request_id="u2")
    assert rows[7]["outcome"] == "unsupported_phrase" and rows[10]["outcome"] == "duplicate_request"


@pytest.mark.parametrize("text", ["accept it", "do not accept party invitation", NEXT+" and "+AUTO,
                                  "Accept the next shared mission?", "cancel", "operate turret"])
def test_unrecognized_text_cannot_arm_or_select(text):
    report = run(say(text), offer(issued_seq=2))
    assert report["outcomes"][0]["outcome"] == "unsupported_phrase"
    assert report["outcomes"][1]["mission"]["outcome"] == "no_request"


@pytest.mark.parametrize("party,oid", [("Q","A"), ("P","B")])
def test_invite_binding_wrong_even_with_exact_phrase(party, oid):
    rows = run(offer("party_invitation"), say(INVITE, party=party, offer_id=oid, observed_seq=1))["outcomes"]
    assert rows[-1]["party"]["outcome"] == "no_current_match"


def test_missing_context_and_replaced_or_expired_invitation():
    invitation = offer("party_invitation")
    bind = dict(party="P", offer_id="A", observed_seq=1)
    assert run(invitation, say(INVITE))["outcomes"][-1]["outcome"] == "invalid_command_context"
    for turn in (offer("party_invitation", offer_id="B"), say("accept it"), {"kind":"absent"}, say(CANCEL)):
        assert run(invitation, turn, say(INVITE,"new",**bind))["outcomes"][-1]["party"]["outcome"] == "no_current_match"
    assert run(dict(invitation, expires_seq=2), say(INVITE, **bind))["outcomes"][-1]["party"]["outcome"] == "no_current_match"


def test_switch_to_auto_and_duplicate_cancel_cannot_cancel_new_mode():
    rows = run(say(AUTO), say(CANCEL,"stop"), say(NEXT,"next"), say(AUTO,"auto"),
               say(CANCEL,"stop"), offer(issued_seq=6), offer(issued_seq=6))["outcomes"]
    assert rows[4]["outcome"] == "duplicate_request"
    assert rows[5]["mission"]["request_id"] == "auto" and rows[6]["mission"]["outcome"] == "previously_seen"


def test_stale_and_uncertain_offers_and_wrong_task():
    bind = dict(party="P", offer_id="A", observed_seq=2)
    rows = run(say(NEXT),offer(),say(INVITE,"invite",**bind),offer("uncertain",offer_id="B",issued_seq=4),
               offer(offer_id="B",issued_seq=4),offer(offer_id="C",issued_seq=6))["outcomes"]
    assert rows[1]["mission"]["outcome"] == "stale_offer" and rows[2]["party"]["outcome"] == "no_current_match"
    assert [row["mission"]["outcome"] for row in rows[3:]] == ["ineligible","previously_seen","would_accept"]


@pytest.mark.parametrize("binding", [{"observed_seq":1}, {"party":"P","offer_id":"A","observed_seq":True},
                                     {"party":"P","offer_id":"A","observed_seq":2}])
def test_malformed_binding_fails_whole_replay(binding):
    with pytest.raises(ValueError):
        run(offer("party_invitation"), say(INVITE, **binding))


def test_out_of_order_rejected():
    with pytest.raises(ValueError):
        replay_transcripts({"party":"P","events":[dict(say(AUTO), seq=2)]})


def test_armed_id_reused_for_cancel_invalidates_cli_report(tmp_path):
    events = [say(AUTO,"r"), say(CANCEL,"r"), offer(issued_seq=3)]
    path = tmp_path / "reuse.json"
    path.write_text(json.dumps({"party":"P", "events":[dict(e, seq=i) for i,e in enumerate(events,1)]}))
    result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/aimate_boarding_runtime.py"),
                             "--replay-transcripts", str(path)], capture_output=True, text=True)
    assert result.returncode == 2 and result.stdout == ""
    assert "Conflicting reuse" in result.stderr


@pytest.mark.parametrize("initial", [AUTO, NEXT])
def test_fresh_cancel_with_selection_disarms_and_old_enable_cannot_rearm(initial):
    rows = run(say(initial,"a"), say(CANCEL,"stop",party="P",offer_id="a",observed_seq=1),
               offer(issued_seq=3), say(initial,"a"), offer(offer_id="B",issued_seq=5))["outcomes"]
    assert rows[1]["mission"]["outcome"] == "cancelled" and "party" not in rows[1]
    assert rows[1]["active_mode"] == "off" and rows[1]["active_request"] is None
    assert rows[3]["outcome"] == "duplicate_request" and rows[3]["active_mode"] == "off"
    assert [rows[i]["mission"]["outcome"] for i in [2,4]] == ["no_request","no_request"]


@pytest.mark.parametrize("changes", [{"party":"Q"}, {"offer_id":"B"}, {"observed_seq":2}])
def test_same_command_id_cannot_be_rebound(changes):
    context = dict(party="P", offer_id="A", observed_seq=1)
    with pytest.raises(ValueError, match="Conflicting reuse"):
        run(offer("party_invitation"), say(INVITE, **context), say(INVITE, **(context | changes)))


def test_unsupported_stop_exposes_continued_auto_even_if_cancelled_later():
    rows = run(say(AUTO,"a"), say("stop","unsupported"), offer(issued_seq=3), say(CANCEL,"fresh"))["outcomes"]
    assert (rows[1]["outcome"], rows[1]["active_mode"], rows[1]["active_request"]) == (
        "unsupported_phrase", "auto", "a")
    assert rows[2]["mission"]["outcome"] == "would_accept" and rows[3]["active_mode"] == "off"


def test_contextual_cancel_duplicate_cannot_cancel_a_new_enable():
    cancel = say(CANCEL,"stop",party="P",offer_id="A",observed_seq=1)
    rows = run(say(AUTO,"first"), cancel, say(NEXT,"next"), cancel, offer(issued_seq=5))["outcomes"]
    assert rows[3]["outcome"] == "duplicate_request" and rows[3]["active_mode"] == "next"
    assert rows[4]["mission"]["request_id"] == "next"
