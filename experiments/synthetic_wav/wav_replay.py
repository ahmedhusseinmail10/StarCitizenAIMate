"""One synthetic PCM WAV in a standalone, transactional V1 replay fixture."""
import argparse
from array import array
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import subprocess
import tempfile
import wave

from study import speech

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from transcript_replay import PHRASES, replay_transcripts
from mission_replay import unique_object


def finite_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def validate_recognition(raw, sample_count):
    if (not isinstance(raw, dict) or set(raw) != {"engine", "segments"}
            or raw["engine"] != "MS-1033-80-DESK" or not isinstance(raw["segments"], list)):
        raise ValueError("Expected MS-1033-80-DESK engine and a segments list")
    clip_ms = sample_count / 16
    for i, segment in enumerate(raw["segments"]):
        if not isinstance(segment, dict) or set(segment) != {"grammar", "text", "confidence", "start_ms", "duration_ms"}:
            raise ValueError(f"Invalid fields for recognition segment {i}")
        if (not isinstance(segment["text"], str) or not segment["text"].strip()
                or not isinstance(segment["grammar"], str)):
            raise ValueError(f"Invalid text or grammar for recognition segment {i}")
        for field in ("confidence", "start_ms", "duration_ms"):
            if not finite_number(segment[field]):
                raise ValueError(f"Expected finite JSON number for segment {i} {field}")
        if not 0 <= segment["confidence"] <= 1:
            raise ValueError(f"Confidence outside [0, 1] for segment {i}")
        start, duration = segment["start_ms"], segment["duration_ms"]
        if not (0 <= start < clip_ms and 0 < duration <= clip_ms and start + duration <= clip_ms):
            raise ValueError(f"Interval outside WAV for segment {i}")


def decide(raw, samples):
    validate_recognition(raw, len(samples))
    segments = raw["segments"]
    if len(segments) != 1:
        return "no_single_result"
    result = segments[0]
    if result["grammar"] != "v1-command" or result["text"].casefold() not in PHRASES:
        return "unsupported"
    if not 0.90 <= result["confidence"] <= 1:
        return "low_confidence"
    start = round(result["start_ms"] * 16)
    end = start + round(result["duration_ms"] * 16)
    if not 0 <= start < end <= len(samples):
        return "invalid_interval"
    # Reject any non-silent PCM beyond a 20 ms boundary allowance in these
    # clean synthesized files. This is deliberately unsuitable for room audio.
    if any(samples[:max(0, start-320)]) or any(samples[end+320:]):
        return "uncovered_audio"
    return "routed"


def recognize(path):
    # Check before opening so UNC and mapped network paths cannot trigger reads.
    import ctypes
    if not path.is_absolute() or path.drive.startswith("\\") or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3:
        raise ValueError("Expected an absolute local fixed-drive WAV")
    with path.open("rb") as stream:
        data = stream.read(260001)
    if len(data) > 260000:
        raise ValueError("Expected a WAV of up to eight seconds")
    with wave.open(io.BytesIO(data), "rb") as source:
        frames = source.getnframes()
        if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype()) != (1,2,16000,"NONE") or not 0 < frames <= 128000:
            raise ValueError("Expected 16 kHz mono PCM16, at most eight seconds")
        samples = array("h", source.readframes(frames))
        if len(samples) != frames:
            raise ValueError("Truncated PCM")
    digest = hashlib.sha256(data).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "input.wav"
        snapshot.write_bytes(data)
        raw = json.loads(speech("commands", snapshot, json.dumps(list(PHRASES))), object_pairs_hook=unique_object)
    return dict(sha256=digest, recognition=raw, outcome=decide(raw, samples))


def process(path, *, armed_cancel=False, selected_invitation=False):
    # The seed and subsequent offer are synthetic, private to this call. Never
    # publish a prefix of a rejected replay, including a successful seed.
    result = dict(status="replay_rejected", active_mode="off", replay=None)
    try:
        result.update(recognize(path))
    except (OSError, ValueError, EOFError, RecursionError, wave.Error, subprocess.SubprocessError) as error:
        result.update(outcome="recognition_error", error=str(error))
        return result
    if result["outcome"] != "routed":
        return result
    text = result["recognition"]["segments"][0]["text"]
    command, action = PHRASES[text.casefold()]
    if armed_cancel and action != "cancel":
        result["outcome"] = "expected_cancellation"
        return result
    if (command.key == "party") != selected_invitation:
        result["outcome"] = "selection_mismatch"
        return result
    events = []
    if armed_cancel:
        events.append(dict(seq=1, kind="transcript", request_id="synthetic-enable",
                           text="Accept all mission shares from my party"))
    binding = {}
    if selected_invitation:
        events.append(dict(seq=1, kind="party_invitation", party="synthetic-host",
                           offer_id="synthetic-invite", issued_seq=1, expires_seq=3))
        binding = dict(party="synthetic-host", offer_id="synthetic-invite", observed_seq=1)
    events.append(dict(kind="transcript", seq=len(events)+1, request_id=result["sha256"], text=text, **binding))
    if armed_cancel:
        events.append(dict(seq=3, kind="party_mission", party="synthetic-party", offer_id="synthetic-share",
                           issued_seq=3, expires_seq=5))
    replay = replay_transcripts({"party":"synthetic-party", "events":events})
    result.update(status="synthetic_replay", active_mode=replay["active_mode"], replay=replay)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--armed-cancel", action="store_true", help="Synthetic auto seed, cancellation slot, then offer")
    group.add_argument("--selected-invitation", action="store_true", help="Supply an explicitly selected synthetic offer")
    args = parser.parse_args()
    report = process(args.wav, armed_cancel=args.armed_cancel, selected_invitation=args.selected_invitation)
    print(json.dumps(report, indent=2, allow_nan=False))
    sys.exit(0 if report["status"] == "synthetic_replay" else 1)
