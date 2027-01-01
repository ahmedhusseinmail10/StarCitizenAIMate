import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from mission_replay import replay


def cli(flag, path):
    return subprocess.run([sys.executable, "-B", str(ROOT / "scripts/aimate_boarding_runtime.py"),
                           "--replay-" + flag, str(path)], text=True, capture_output=True)


def rejected(result, reason):
    assert result.returncode == 2
    assert result.stdout == ""
    assert reason in result.stderr


def test_one_shot_rejects_auto_fixture():
    path = ROOT / "tests/fixtures/auto_party_missions.json"
    rejected(cli("next-mission", path), "request_auto")
    result = cli("missions", path)
    assert result.returncode == 0
    decisions = [r["offer_id"] for r in json.loads(result.stdout)["outcomes"] if r["outcome"] == "would_accept"]
    assert decisions == ["first", "second", "one-only"]


@pytest.mark.parametrize("flag,fixture", [
    ("missions","auto_party_missions"), ("next-mission","next_party_mission"),
    ("party-invitation","party_invitation"), ("transcripts","transcript_party_session"),
])
@pytest.mark.parametrize("key", ["party", "offer_id"])
def test_duplicate_nested_identity_is_rejected_before_dispatch(tmp_path, flag, fixture, key):
    doc = json.loads((ROOT / f"tests/fixtures/{fixture}.json").read_text())
    event = next(e for e in doc["events"] if key in e)
    event[key] = "UNIQUE_SENTINEL"
    raw = json.dumps(doc).replace('"UNIQUE_SENTINEL"', f'"conflicting", "{key}": "P"')
    path = tmp_path / "duplicate.json"
    path.write_text(raw)
    rejected(cli(flag, path), "Duplicate JSON key")


def test_duplicate_root_even_with_identical_values(tmp_path):
    path = tmp_path / "duplicate.json"
    path.write_text('{"events": [], "events": []}')
    rejected(cli("party-invitation", path), "Duplicate JSON key")


def mission_doc(first, repeat):
    observation = dict(kind="party_mission", party="P", offer_id="offer")
    return dict(party="P", events=[dict(seq=1, kind="request_auto", request_id="r"),
                dict(seq=2, **observation, **first), dict(seq=3, **observation, **repeat)])


@pytest.mark.parametrize("first,repeat", [
    ({"issued_seq":2,"expires_seq":9},{"issued_seq":2,"expires_seq":3}),
    ({"issued_seq":2,"expires_seq":9},{"issued_seq":1,"expires_seq":9}),
    ({},{"issued_seq":3}),
    ({},{"issued_seq":1}),
    ({"issued_seq":1},{"expires_seq":2}),
])
def test_inconsistent_lifetime_rejects_stream(first, repeat):
    with pytest.raises(ValueError, match="Conflicting lifetime"):
        replay(mission_doc(first, repeat))


@pytest.mark.parametrize("first,repeat", [
    ({"issued_seq":2,"expires_seq":9},{"issued_seq":2,"expires_seq":9}),
    ({"issued_seq":2,"expires_seq":9},{}), ({},{}), ({},{"issued_seq":2,"expires_seq":9}),
    ({"expires_seq":3},{"expires_seq":3}),
])
def test_compatible_repeats_never_reauthorize(first, repeat):
    rows = replay(mission_doc(first, repeat))["outcomes"]
    assert [r["outcome"] for r in rows] == ["auto_enabled","would_accept","previously_seen"]


def test_transcript_conflict_invalidates_whole_report(tmp_path):
    doc = mission_doc({"issued_seq":2,"expires_seq":9}, {"issued_seq":2,"expires_seq":3})
    doc["events"][0] = dict(seq=1, kind="transcript", request_id="r",
                            text="Accept all mission shares from my party.")
    path = tmp_path / "conflict.json"
    path.write_text(json.dumps(doc))
    rejected(cli("transcripts", path), "Conflicting lifetime")
