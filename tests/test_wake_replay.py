import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from wake_replay import replay_wake

MARK = "fixture marker 017"
NEXT = "Accept the next shared mission"
AUTO = "Accept all mission shares from my party"
CANCEL = "Cancel mission acceptance"


def wake(origin, token="w", text=MARK):
    return dict(kind="wake", origin_seq=origin, wake_id=token, text=text)


def cmd(origin, text=NEXT, token="w", rid="r", **selection):
    return dict(kind="command", origin_seq=origin, wake_id=token, request_id=rid, text=text, **selection)


def offer(seq, kind="party_mission", name="A"):
    return dict(kind=kind, party="P", offer_id=name, issued_seq=seq, expires_seq=30)


def fixture(*events, timeout=3):
    return dict(party="P", wake_phrase=MARK, timeout_turns=timeout,
                events=[dict(event, seq=i) for i,event in enumerate(events,1)])


def run(*events, timeout=3):
    return replay_wake(fixture(*events, timeout=timeout))


def test_closed_without_wake_and_after_mismatch():
    assert run()["gate"] == "closed"
    report = run(cmd(1),wake(2,text="different fixture"),cmd(3,rid="fresh"),offer(4))
    assert report["dispatch_count"] == 0
    assert [row["reason"] for row in report["turns"]] == ["closed","phrase_mismatch","closed","observation"]
    assert report["task"]["outcomes"][-1]["mission"]["outcome"] == "no_request"


def test_one_use_and_rearm_for_real_synthetic_cancel():
    r = run(wake(1),cmd(2,AUTO),cmd(3,CANCEL,rid="closed"),offer(4),
            wake(5,"w2"),cmd(6,CANCEL,"w2","fresh"),offer(7,name="B"))
    assert [t["seq"] for t in r["turns"] if t["dispatched"]] == [2,6]
    assert r["task"]["outcomes"][3]["mission"]["outcome"] == "would_accept"
    assert r["task"]["outcomes"][-1]["mission"]["outcome"] == "no_request"
    assert r["task"]["active_mode"] == "off"


def test_timeout_last_turn_and_first_expired_turn():
    absent = {"kind":"absent"}
    assert run(wake(1),absent,cmd(3),timeout=2)["dispatch_count"] == 1
    r = run(wake(1),absent,absent,cmd(4),timeout=2)
    assert r["turns"][0]["last_valid_seq"] == 3 and r["turns"][-1]["expired"]
    assert r["turns"][-1]["reason"] == "expired" and r["dispatch_count"] == 0


@pytest.mark.parametrize("barrier", ["reset","cancel_wake"])
def test_gate_controls_preserve_task_authority_and_seen_ids(barrier):
    r = run(wake(1),cmd(2),wake(3,"b"),dict(kind=barrier),wake(3,"b"),cmd(6,token="b",rid="no"),
            offer(7),offer(8,name="B"))
    assert r["turns"][3]["gate"] == "closed" and r["turns"][4]["reason"] == "duplicate_wake"
    assert r["dispatch_count"] == 1
    assert [v["mission"]["outcome"] for v in r["task"]["outcomes"][-2:]] == ["would_accept","no_request"]


@pytest.mark.parametrize("events,reason", [
    ([{"kind":"absent"},wake(1)], "stale_wake"),
    ([wake(1),cmd(1)], "stale_command"),
    ([wake(1),wake(1)], "duplicate_wake"),
    ([wake(1),wake(2,"new"),cmd(3)], "wrong_wake"),
    ([wake(1),cmd(2,"stop")], "unsupported_phrase"),
    ([wake(1),cmd(2,"Accept party invitation")], "invalid_command_context"),
])
def test_denials_close_without_dispatch(events,reason):
    r = run(*events)
    assert r["gate"] == "closed" and r["dispatch_count"] == 0 and r["turns"][-1]["reason"] == reason


def test_duplicate_command_after_rearm_consumes_window_without_second_dispatch():
    r = run(wake(1),cmd(2),wake(3,"new"),cmd(2),cmd(5,token="new",rid="later"))
    assert r["dispatch_count"] == 1 and [t["reason"] for t in r["turns"][-2:]] == ["duplicate_request","closed"]


def test_invitation_binding_uses_original_turns():
    invite = offer(1,"party_invitation")
    selection = dict(party="P",offer_id="A",observed_seq=1)
    retired = run(invite,wake(2),cmd(3,"Accept party invitation",**selection))
    assert retired["task"]["outcomes"][-1]["party"]["outcome"] == "no_current_match"
    fresh = run(wake(1),invite,cmd(3,"Accept party invitation",**dict(selection,observed_seq=2)))
    assert fresh["task"]["outcomes"][-1]["party"]["outcome"] == "would_accept_invitation"


@pytest.mark.parametrize("bad", [
    dict(seq=1, **cmd(2)), dict(seq=2, **cmd(3)), dict(seq=4, **wake(2)),
    dict(seq=2, **wake(2)), dict(seq=2, **cmd(True)), dict(seq=2, **cmd(2,party="P")),
    dict(seq=2, **cmd(2,party="P",offer_id="A",observed_seq=True)),
    dict(seq=2, kind="transcript",request_id="raw",text=AUTO),
])
def test_invalid_stream_rejected(bad):
    doc = fixture(wake(1))
    doc["events"].append(bad)
    with pytest.raises(ValueError):
        replay_wake(doc)


@pytest.mark.parametrize("change", [{"timeout_turns":0},{"timeout_turns":True},{"wake_phrase":""}])
def test_configuration_required(change):
    with pytest.raises(ValueError):
        replay_wake(dict(fixture(), **change))


def test_cli_rejects_conflicting_redelivery_without_partial_decisions(tmp_path):
    path = tmp_path/"session.json"
    path.write_text(json.dumps(fixture(wake(1),cmd(2),offer(3),cmd(2,AUTO))))
    result = subprocess.run([sys.executable,"-B",str(ROOT/"scripts/wake_replay.py"),str(path)],
                            capture_output=True,text=True)
    assert result.returncode == 2 and result.stdout == "" and "Conflicting reuse" in result.stderr


@pytest.mark.parametrize("mode,phrase", [("auto",AUTO),("next",NEXT)])
@pytest.mark.parametrize("barrier", ["closure","reset","cancel_wake","expiry"])
def test_denied_cancel_and_each_observation_show_post_turn_authority(mode, phrase, barrier):
    events = [wake(1), cmd(2,phrase,rid="enabled")]
    if barrier != "closure":
        events.append(wake(3,"b"))
        events.append({"kind":"absent" if barrier=="expiry" else barrier})
    seq = len(events)+1
    events.extend([cmd(seq,CANCEL,"b","denied"),offer(seq+1),offer(seq+2,name="B")])
    r = run(*events,timeout=1)
    denied = r["turns"][seq-1]
    assert (denied["mission_cancellation"],denied["dispatched"],denied["reason"]) == (
        "not_forwarded", False, "expired" if barrier=="expiry" else "closed")
    assert (denied["active_mode"],denied["active_request"]) == (mode,"enabled")
    if barrier in ("reset","cancel_wake"):
        reset = r["turns"][3]
        assert (reset["mission_cancellation"],reset["active_mode"],reset["active_request"]) == (
            "not_forwarded",mode,"enabled")
    expected = ["would_accept","would_accept" if mode=="auto" else "no_request"]
    assert [o["mission"]["outcome"] for o in r["task"]["outcomes"][-2:]] == expected
    for index,row in enumerate(r["turns"],1):
        # Compare every displayed snapshot with the task's final state on that prefix.
        task = run(*events[:index],timeout=1)["task"]
        assert (row["active_mode"],row["active_request"]) == (task["active_mode"],task["active_request"])


@pytest.mark.parametrize("phrase",[AUTO,NEXT])
def test_fresh_authorized_cancellation_visible_at_its_own_turn(phrase):
    r = run(wake(1),cmd(2,phrase),cmd(3,CANCEL,rid="denied"),wake(4,"new"),
            cmd(5,CANCEL,"new","fresh"),offer(6))
    assert r["turns"][2]["mission_cancellation"] == "not_forwarded"
    assert r["turns"][4]["mission_cancellation"] == "forwarded"
    assert (r["turns"][4]["active_mode"],r["turns"][4]["active_request"]) == ("off",None)
    assert r["task"]["outcomes"][-1]["mission"]["outcome"] == "no_request"


def test_one_turn_window_reports_readiness_for_the_next_position():
    assert run()["next_turn_eligible"] is False
    opened = run(wake(1),timeout=1)
    assert opened["gate"] == "open" and opened["next_turn_eligible"]
    assert run(wake(1),cmd(2),timeout=1)["dispatch_count"] == 1
    last = run(wake(1),{"kind":"absent"},timeout=1)
    row = last["turns"][-1]
    assert row["last_valid_seq"] == row["seq"] == 2
    assert row["gate"] == last["gate"] == "closed"
    assert row["next_turn_eligible"] is last["next_turn_eligible"] is False
    assert run(wake(1),{"kind":"absent"},cmd(3),timeout=1)["turns"][-1]["reason"] == "expired"


@pytest.mark.parametrize("suffix", [
    {"kind":"party_mission"}, dict(offer(3),expires_seq=25), dict(offer(3),kind="party_invitation"),
    dict(offer(3),issued_seq=True), dict(kind="absent",extra=1), dict(offer(3),kind="uncertain",issued_seq=2),
    cmd(2,AUTO), dict(kind="command",origin_seq=4),
])
def test_invalid_suffix_never_enters_synthetic_dispatch(monkeypatch,tmp_path,suffix):
    import wake_replay
    from mission_replay import PartyMissionTask
    entered, applied = [], []
    replay_fn, apply_fn = wake_replay.replay_transcripts, PartyMissionTask.apply
    def observe_replay(doc):
        entered.append(True)
        return replay_fn(doc)
    def observe_apply(task,event):
        applied.append(event["kind"])
        return apply_fn(task,event)
    monkeypatch.setattr(wake_replay,"replay_transcripts",observe_replay)
    monkeypatch.setattr(PartyMissionTask,"apply",observe_apply)
    prefix = (wake(1),cmd(2),offer(3))
    assert run(*prefix)["task"]["outcomes"][-1]["mission"]["outcome"] == "would_accept"
    assert entered == [True] and applied == ["request_next","party_mission"]
    entered.clear()
    applied.clear()
    doc = fixture(*prefix,suffix)
    with pytest.raises(ValueError):
        replay_wake(doc)
    assert entered == [] and applied == []
    path = tmp_path/"invalid.json"
    path.write_text(json.dumps(doc))
    cli = subprocess.run([sys.executable,"-B",str(ROOT/"scripts/wake_replay.py"),str(path)],
                         capture_output=True,text=True)
    assert cli.returncode == 2 and cli.stdout == ""
