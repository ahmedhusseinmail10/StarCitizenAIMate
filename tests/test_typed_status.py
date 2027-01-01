import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from typed_status import exchange


def ask(text="What are you waiting for?"):
    return dict(kind="question", text=text)


def say(text, rid, **binding):
    return dict(kind="transcript", text=text, request_id=rid, **binding)


def run(*events):
    return exchange({"party":"P","events":[dict(e,seq=i) for i,e in enumerate(events,1)]})


def offer(kind, oid, issued):
    return dict(kind=kind, party="P", offer_id=oid, issued_seq=issued, expires_seq=30)


def test_snapshots_follow_real_modes_consumption_and_cancellation():
    rows = run(ask(), say("Accept the next shared mission","n"), ask(),
               offer("party_mission","first",4), ask(), say("Accept all mission shares from my party","a"),
               ask(), offer("party_mission","second",8), ask(), say("Cancel mission acceptance","c"), ask())["outcomes"]
    assert [(r["active_mode"],r["active_request"]) for r in rows if r["kind"]=="question"] == [
        ("off",None),("next","n"),("off",None),("auto","a"),("auto","a"),("off",None)]
    assert [r["mission"]["request_id"] for r in (rows[3],rows[7])] == ["n","a"]
    assert "one eligible" in rows[2]["answer"] and "Automatic" in rows[6]["answer"]
    assert rows[-1]["answer"] == "Mission acceptance is off."


@pytest.mark.parametrize("question", ["What are you waiting for?", "Accept party invitation",
                                      "Cancel mission acceptance", ""])
def test_question_retires_invitation_and_fresh_selection_works(question):
    invitation = offer("party_invitation","I",1)
    def accept(rid, seen):
        return say("Accept party invitation",rid,party="P",offer_id="I",observed_seq=seen)
    rows = run(invitation, ask(question), accept("old",1), invitation, accept("new",4))["outcomes"]
    assert "party" not in rows[1] and "mission" not in rows[1]
    assert rows[2]["party"]["outcome"] == "no_current_match"
    assert rows[4]["party"]["outcome"] == "would_accept_invitation"


def test_command_looking_question_does_not_disarm_or_retain_text():
    rows = run(say("Accept all mission shares from my party","a"), ask("Cancel mission acceptance"),
               offer("party_mission","M",3))["outcomes"]
    assert not rows[1]["supported"] and "mission acceptance status" in rows[1]["answer"]
    assert rows[1]["active_request"] == "a" and rows[2]["mission"]["outcome"] == "would_accept"
    assert "Cancel mission acceptance" not in json.dumps(rows) and all("text" not in r for r in rows)


def test_invalid_suffix_and_question_schema_rejected():
    with pytest.raises(ValueError):
        run(ask(), {"kind":"bad"})
    with pytest.raises(ValueError):
        run(dict(ask(),request_id="r"))


def test_stdin_cli_with_seeded_task(tmp_path):
    path = tmp_path / "authored.json"
    path.write_text(json.dumps({"party":"P","events":[dict(say("Accept the next shared mission","n"),seq=1)]}))
    result = subprocess.run([sys.executable,"-B",str(ROOT/"scripts/typed_status.py"),"--after",str(path)],
                            input="What are you waiting for?\n",text=True,capture_output=True,check=True)
    assert result.stdout.splitlines()[-1] == "Waiting for one eligible mission share from the current party."


@pytest.mark.parametrize("seed,state_message,decisions", [
    ("Accept all mission shares from my party", "Auto mode remains armed", ["would_accept","would_accept"]),
    ("Accept the next shared mission", "Next-only mode remains armed", ["would_accept","no_request"]),
    (None, "Mission acceptance remains off", ["no_request","no_request"]),
])
def test_cancel_at_question_prompt_reports_and_preserves_authority(tmp_path, seed, state_message, decisions):
    events = [say(seed,"original")] if seed else []
    path = tmp_path / "session.json"
    path.write_text(json.dumps({"party":"P","events":[dict(e,seq=i) for i,e in enumerate(events,1)]}))
    question = "Cancel mission acceptance"
    result = subprocess.run([sys.executable,"-B",str(ROOT/"scripts/typed_status.py"),"--after",str(path)],
                            input=question+"\n",text=True,capture_output=True,check=True)
    answer = result.stdout.splitlines()[-1]
    assert "I did not cancel anything." in answer and state_message in answer
    assert "only reports mission acceptance status" in answer
    first = len(events) + 2
    rows = run(*events, ask(question), offer("party_mission","A",first),
               offer("party_mission","B",first+1))["outcomes"]
    assert rows[-3]["answer"] == answer and "mission" not in rows[-3]
    assert [row["mission"]["outcome"] for row in rows[-2:]] == decisions
    assert all(row["mission"]["request_id"] == "original" for row in rows[-2:]
               if row["mission"]["outcome"] == "would_accept")
