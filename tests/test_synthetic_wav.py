import json
import math
import subprocess
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments/synthetic_wav"))
import wav_replay as adapter


def result(text="cancel mission acceptance", confidence=.95, grammar="v1-command"):
    return dict(text=text, confidence=confidence, grammar=grammar, start_ms=0, duration_ms=50)


def envelope(segments):
    return {"engine": "MS-1033-80-DESK", "segments": segments}


@pytest.mark.parametrize("segments,reason", [
    ([], "no_single_result"), ([result(),result()], "no_single_result"),
    ([result("Do not accept the next shared mission", .99, "")], "unsupported"),
    ([result(confidence=.899)], "low_confidence"),
    ([result("accept all mission shares from my party")], "expected_cancellation"),
    ([result("accept the next shared mission")], "expected_cancellation"),
])
def test_armed_cancellation_slot_aborts_before_publishing_any_offer(monkeypatch, segments, reason):
    raw = envelope(segments)
    monkeypatch.setattr(adapter, "recognize", lambda path: dict(recognition=raw, sha256="fixture",
                        outcome=adapter.decide(raw,[0]*800)))
    monkeypatch.setattr(adapter, "replay_transcripts", lambda doc: pytest.fail("Rejected clip entered replay"))
    report = adapter.process(None, armed_cancel=True)
    assert (report["outcome"],report["status"],report["active_mode"],report["replay"]) == (
        reason,"replay_rejected","off",None)


def test_valid_cancel_from_armed_seed_disables_following_offer(monkeypatch):
    monkeypatch.setattr(adapter, "recognize", lambda path: dict(recognition=envelope([result()]),
                        sha256="fixture", outcome="routed"))
    report = adapter.process(None, armed_cancel=True)
    assert report["active_mode"] == "off"
    assert [r["mission"]["outcome"] for r in report["replay"]["outcomes"]] == [
        "auto_enabled","cancelled","no_request"]


def test_compound_audio_outside_interval_rejected():
    assert adapter.decide(envelope([result()]), [0]*1600+[1000]) == "uncovered_audio"


@pytest.fixture
def pcm(tmp_path):
    path = tmp_path / "fixture.wav"
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes(bytes(1600))
    return path


@pytest.mark.parametrize("raw", [
    None, [], {}, {"engine":"MS-1033-80-DESK"}, {"segments":[]}, dict(envelope([]), extra=0),
    dict(envelope([]), engine="other"), envelope({}), envelope([None]),
    envelope([result(), dict(result(), confidence=True)]), envelope([dict(result(),extra=0)]),
    *[envelope([{k:v for k,v in result().items() if k != field}]) for field in result()],
    *[envelope([dict(result(), **{field:value})]) for field in ("confidence","start_ms","duration_ms")
      for value in (True, False, "1", None, math.inf, -math.inf, math.nan, 10**400)],
    *[envelope([dict(result(), **changes)]) for changes in (
        {"text":42}, {"text":" "}, {"grammar":None}, {"confidence":1.00001}, {"confidence":-.00001},
        {"start_ms":-.00001}, {"start_ms":50}, {"duration_ms":0}, {"duration_ms":-1},
        {"duration_ms":50.00001}, {"start_ms":.00001,"duration_ms":50})],
])
def test_malformed_recognizer_json_rejects_armed_transaction(pcm, monkeypatch, raw):
    monkeypatch.setattr(adapter, "speech", lambda *args: json.dumps(raw))
    monkeypatch.setattr(adapter, "replay_transcripts", lambda _: pytest.fail("Dispatched malformed recognition"))
    report = adapter.process(pcm, armed_cancel=True)
    assert (report["status"], report["active_mode"], report["outcome"], report["replay"]) == (
        "replay_rejected", "off", "recognition_error", None)
    assert report["error"]
    json.dumps(report, allow_nan=False)


def test_conflicting_duplicate_recognition_field(pcm, monkeypatch):
    raw = json.dumps(envelope([result()])).replace('"confidence":', '"confidence":false, "confidence":')
    monkeypatch.setattr(adapter, "speech", lambda *args: raw)
    report = adapter.process(pcm)
    assert report["replay"] is None and "Duplicate JSON key" in report["error"]


@pytest.mark.parametrize("confidence,expected", [(0,"low_confidence"),(math.nextafter(.9,0),"low_confidence"),
                                                  (.9,"routed"),(1,"routed")])
def test_threshold_and_full_clip_span(confidence, expected):
    # Injected hypotheses over silence deliberately demonstrate lack of content verification.
    assert adapter.decide(envelope([result(confidence=confidence)]), [0]*800) == expected


def test_positive_subsample_interval_cannot_route():
    assert adapter.decide(envelope([dict(result(),duration_ms=.001)]), [0]*800) == "invalid_interval"


def test_cli_rejection_exit_and_diagnostic(tmp_path):
    proc = subprocess.run([sys.executable,"-B",adapter.__file__,str(tmp_path/"missing.wav"),"--armed-cancel"],
                          capture_output=True,text=True)
    report = json.loads(proc.stdout)
    assert proc.returncode == 1 and report["status"] == "replay_rejected"
    assert report["replay"] is None and report["active_mode"] == "off" and report["error"]


def test_cli_success_exit_and_decision_with_injected_recognition(pcm):
    # Run the actual __main__ block with only the external ASR result substituted.
    script = """
import runpy
import sys
sys.path.insert(0, sys.argv[1])
import study
raw = sys.argv[2]
study.speech = lambda *args: raw
sys.argv = sys.argv[3:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
    proc = subprocess.run([sys.executable,"-B","-c",script,str(Path(adapter.__file__).parent),
                           json.dumps(envelope([result()])),adapter.__file__,str(pcm),"--armed-cancel"],
                          capture_output=True,text=True)
    report = json.loads(proc.stdout)
    assert proc.returncode == 0 and report["status"] == "synthetic_replay"
    assert [row["mission"]["outcome"] for row in report["replay"]["outcomes"]] == [
        "auto_enabled","cancelled","no_request"]


def test_recognizer_failure_with_armed_seed(monkeypatch):
    def fail(path):
        raise subprocess.TimeoutExpired("offline recognition",30)
    monkeypatch.setattr(adapter,"recognize",fail)
    report = adapter.process(None,armed_cancel=True)
    assert report["active_mode"] == "off" and report["outcome"] == "recognition_error" and report["replay"] is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop speech fixture")
def test_native_file_recognition_of_negation_and_silence(tmp_path):
    import wave
    from study import speech
    path = tmp_path / "negative.wav"
    speech("generate", path, "Do not accept the next shared mission", "Microsoft David Desktop")
    for phase in ("negated","silence"):
        if phase == "silence":
            with wave.open(str(path), "wb") as wav:
                wav.setparams((1,2,16000,0,"NONE",""))
                wav.writeframes(bytes(64000))
        report = adapter.process(path,armed_cancel=True)
        assert report["status"] == "replay_rejected" and report["active_mode"] == "off"
        assert report["replay"] is None and report["outcome"] != "recognition_error"
