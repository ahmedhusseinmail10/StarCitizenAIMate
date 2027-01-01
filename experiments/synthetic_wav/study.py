"""Generate labeled synthetic clips and report unprompted desktop dictation for each."""
import argparse
import array
import hashlib
import json
from pathlib import Path
import random
import subprocess
import wave


HERE = Path(__file__).resolve().parent
PHRASES = [
    "Accept the next shared mission", "Accept all mission shares from my party",
    "Cancel mission acceptance", "Accept party invitation",
    "Do not accept the next shared mission", "Do not accept party invitation",
    "Do not cancel mission acceptance", "Accept the next shared mission tomorrow",
    "Stop", "Check the cargo hatch",
]


def speech(mode, path, *args):
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                           str(HERE / "speech.ps1"), mode, str(path), *args],
                          check=True, timeout=30, capture_output=True, text=True).stdout


def generate(output):
    output.mkdir(exist_ok=False, parents=True)
    clips = []
    for voice in ("David", "Zira"):
        for index, phrase in enumerate(PHRASES):
            path = output / f"{voice}-{index+1:02}.wav"
            speech("generate", path, phrase, f"Microsoft {voice} Desktop")
            clips.append((path, phrase, index < 4))
    rng = random.Random(314159)
    for name in ("silence", "noise"):
        path = output / f"{name}.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", ""))
            samples = array.array("h", (0 if name == "silence" else rng.randint(-4000, 4000)
                                        for _ in range(2 * 16000)))
            wav.writeframes(samples.tobytes())
        clips.append((path, name, False))
    rows = []
    for path, source, positive in clips:
        raw = json.loads(speech("recognize", path))
        rows.append(dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                         synthetic_source=source, positive=positive, **raw))
    (output / "results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return rows


def evaluate(output):
    from wav_replay import process, recognize

    rows = []
    for clip in json.loads((output / "results.json").read_text(encoding="utf-8")):
        result = recognize(output / clip["file"])
        if result["sha256"] != clip["sha256"]:
            raise ValueError("WAV changed since dictation trial")
        rows.append(dict(file=clip["file"], source=clip["synthetic_source"],
                         positive=clip["positive"], **result))
    controls = {name: process(output / name, armed_cancel=True) for name in
                ("David-03.wav", "David-04.wav", "David-05.wav", "Zira-07.wav", "silence.wav", "noise.wav")}
    demo = process(output / "David-04.wav", selected_invitation=True)
    report = dict(clips=rows, armed_cancellation_slots=controls, selected_synthetic_invitation=demo)
    (output / "adapter-results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    parser.add_argument("--evaluate-existing", action="store_true")
    args = parser.parse_args()
    output = args.new_directory.resolve()
    if not args.evaluate_existing:
        generate(output)
    evaluate(output)
