"""Local fixed-layout prompt matching and reviewed-session evaluation."""
import argparse
import csv
import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from PIL import Image
from prompt_events import PromptEvents

LABELS = ("party_invitation", "shared_mission", "other_notification", "no_prompt", "uncertain")
FIELDS = ("image", "suggested", "reviewed_label", "event", "split")
SIZE = (96, 32)


def data_dir():
    return Path(os.environ["LOCALAPPDATA"]) / "StarCitizenAIMate"


def atomic_json(path, value):
    with NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False, encoding="utf8") as stream:
        temp = Path(stream.name)
        try:
            json.dump(value, stream, separators=(",", ":"), allow_nan=False)
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def feature(frame, roi):
    x, y, right, bottom = roi
    if not (0 <= x < right <= frame.width and 0 <= y < bottom <= frame.height):
        raise ValueError("Prompt rectangle outside the game window")
    crop = frame.crop(roi).convert("L").resize(SIZE, Image.Resampling.LANCZOS)
    return np.asarray(crop).flatten()


class Detector:
    def __init__(self, model):
        self.size = tuple(model["size"])
        self.roi = tuple(model["roi"])
        self.bank = {}
        for label in LABELS:
            values = np.array(model["templates"][label], dtype=np.float32)
            if (values.ndim != 2 or values.shape[1] != SIZE[0]*SIZE[1] or not values.size
                    or not np.isfinite(values).all() or values.min() < 0 or values.max() > 255):
                raise ValueError("Invalid prompt templates")
            self.bank[label] = values

    def classify(self, frame):
        if frame.size != self.size:
            raise ValueError("Game window dimensions differ from reviewed examples")
        sample = feature(frame, self.roi)
        if np.ptp(sample) < 12:
            return "uncertain"
        scores = sorted((float(np.abs(bank - sample).mean(axis=1).min()), label)
                        for label, bank in self.bank.items())
        (distance, label), (runner_up, _) = scores[:2]
        # Fixed before evaluation. Abstain on poor or ambiguous matches.
        return label if distance <= 8 and runner_up - distance >= 5 else "uncertain"


def load_approved(base):
    path = base / "prompt-detector.approved.json"
    if not path.is_file():
        return None
    record = json.loads(path.read_text(encoding="utf8"))
    if record["version"] != 1 or record["independent_review"] is not True or not record["report"]["passed"]:
        raise ValueError("Detector has no passing independent review")
    return Detector(record["model"])


def inventory(base):
    root = base / "party-captures"
    path = base / "prompt-review.csv"
    existing = set()
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if tuple(reader.fieldnames or ()) != FIELDS:
                raise ValueError("Unexpected review sheet columns")
            existing.update(row["image"] for row in reader)
    pending = [p for p in sorted(root.glob("*/*/*.png")) if p.relative_to(root).as_posix() not in existing]
    if not pending:
        print("No new captures to review.")
        return
    with path.open("a", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream)
        if stream.tell() == 0:
            writer.writerow(FIELDS)
        for p in pending:
            writer.writerow([p.relative_to(root).as_posix(), p.parent.name, "", "", ""])
    print(f"Added {len(pending)} provisional images to {path}")


def reviewed(base, split):
    root = (base / "party-captures").resolve()
    with (base / "prompt-review.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["split"] != split:
                continue
            path = (root / row["image"]).resolve()
            rel = path.relative_to(root)
            label, event = row["reviewed_label"], row["event"].strip()
            if len(rel.parts) != 3 or label not in LABELS or not event:
                raise ValueError(f"Incomplete review: {rel}")
            with Image.open(path) as frame:
                digest = hashlib.sha256(frame.convert("RGB").tobytes()).hexdigest()
                stamp = int(path.stem.split("-", 1)[0]) / 1_000_000_000
                yield frame, label, (rel.parts[0], event), digest, stamp


def check_coverage(events):
    counts = Counter(events.values())
    for label in LABELS:
        if counts[label] < 2:
            raise ValueError(f"Need at least two distinct reviewed events for {label} in each split")


def record_event(events, event, label):
    if events.setdefault(event, label) != label:
        raise ValueError(f"Conflicting labels for event {event}")


def fit(base, roi):
    model = dict(roi=roi, size=None, templates={label: [] for label in LABELS})
    hashes, events = set(), {}
    for frame, label, event, digest, _ in reviewed(base, "train"):
        if model["size"] is None:
            model["size"] = frame.size
        if frame.size != model["size"]:
            raise ValueError("Train one window size at a time")
        record_event(events, event, label)
        model["templates"][label].append(feature(frame, roi).tolist())
        hashes.add(digest)
    check_coverage(events)
    candidate = dict(model=model, sessions=sorted({s for s, _ in events}), hashes=sorted(hashes))
    atomic_json(base / "prompt-detector.candidate.json", candidate)
    print("Candidate saved. Live controls require independent evaluation.")


def evaluate(base, approve=False):
    candidate = json.loads((base / "prompt-detector.candidate.json").read_text(encoding="utf8"))
    detector = Detector(candidate["model"])
    events, matches, confusion = {}, defaultdict(int), Counter()
    false_accepts = unsafe_clears = 0
    sequences = defaultdict(list)
    for frame, label, event, digest, stamp in reviewed(base, "holdout"):
        if event[0] in candidate["sessions"] or digest in candidate["hashes"]:
            raise ValueError("Holdout overlaps a training run or training image")
        record_event(events, event, label)
        predicted = detector.classify(frame)
        confusion[f"{label} -> {predicted}"] += 1
        matches[event] += int(predicted == label)
        sequences[event[0]].append((stamp, event, predicted))
        false_accepts += int(predicted in LABELS[:2] and predicted != label)
        unsafe_clears += int(predicted == "no_prompt" and label != "no_prompt")
    check_coverage(events)
    misses = [event for event, label in events.items() if label in (*LABELS[:2], "no_prompt") and matches[event] < 2]
    decisions = Counter()
    wrong_actions = 0
    for observations in sequences.values():
        tracker = PromptEvents()
        for stamp, event, predicted in sorted(observations):
            action = tracker.observe(predicted, stamp)
            if action:
                tracker.mark_dispatched()
                decisions[event] += 1
                wrong_actions += int(action != events[event])
    wrong_counts = [event for event, label in events.items()
                    if decisions[event] != int(label in LABELS[:2])]
    passed = not (false_accepts or unsafe_clears or misses or wrong_actions or wrong_counts)
    report = dict(passed=passed, events=len(events), frame_confusion=dict(confusion),
                  false_accepts=false_accepts, unsafe_clears=unsafe_clears, insufficient_matches=misses,
                  wrong_actions=wrong_actions, wrong_event_counts=wrong_counts)
    print(json.dumps(report, indent=2))
    if approve and passed:
        atomic_json(base / "prompt-detector.approved.json",
                    dict(version=1, independent_review=True, model=candidate["model"], report=report))
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("inventory")
    commands.add_parser("fit").add_argument("--roi", nargs=4, type=int, required=True,
                                             metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    ev = commands.add_parser("evaluate")
    ev.add_argument("--approve-independent-review", action="store_true")
    args = parser.parse_args()
    base = data_dir()
    try:
        if args.command == "inventory":
            inventory(base)
        elif args.command == "fit":
            fit(base, args.roi)
        elif not evaluate(base, args.approve_independent_review):
            return 1
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
