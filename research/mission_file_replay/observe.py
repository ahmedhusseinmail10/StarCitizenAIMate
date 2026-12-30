"""Sequential Windows file replay. Output consists solely of historical observations."""
import argparse
from contextlib import ExitStack, contextmanager
import ctypes
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import types

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "review_v21"))
from local_io import canonical, parse, pinned_handle, require, sha

READER = "1c4bd30e804d700671a0032ca6386e4c971530490c3500979301026ab08b44d7"
HELPER = "b8ae46fbdbf4590f0b19847c37e5a2b4d4dd212d0d1647c40b0fe9ce5f77e595"
FRAME_FIELDS = {"file", "index", "source_ms", "available_ms", "png_sha256", "rgb_sha256"}
LAYOUTS = {(980, 525), (3840, 2160)}


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def digest(value):
    return matches(r"[0-9a-f]{64}", value)


@contextmanager
def local_stream(raw):
    path = canonical(raw)
    require(ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) == 3, "fixed local drive required")
    with ExitStack() as stack:
        for directory in reversed(path.parents):
            stack.enter_context(pinned_handle(directory, True))
        yield stack.enter_context(pinned_handle(path, False))


def bounded(stream, limit):
    data = stream.read(limit + 1)
    require(len(data) <= limit, "size limit exceeded")
    return data


@contextmanager
def classifier(reader_path):
    with local_stream(reader_path) as stream:
        code = bounded(stream, 128 * 1024)
    require(sha(code) == READER, "reader pin mismatch")
    module = types.ModuleType("pinned_prompt_ocr")
    module.__file__ = reader_path
    exec(compile(code, reader_path, "exec"), module.__dict__)
    with local_stream(str(module.HELPER)) as stream:
        require(sha(bounded(stream, 4 << 20)) == HELPER, "helper pin mismatch")
        # Keep executable and ancestors pinned through every invocation. Inspect only
        # the primary panel rows already returned to the classifier, never raw text in output.
        original = module.read_regions
        competing = False

        def read_regions(image, compass=None):
            nonlocal competing
            rows, bearings = original(image, compass)
            if compass is not None:
                mission = any(25 <= x <= 440 and 15 <= y <= 50 and text.startswith("contract shared:")
                              for x, y, text in rows)
                party = any(35 <= x <= 95 and 55 <= y <= 90 and
                            text == "party invite received: accept invitation?" for x, y, text in rows)
                competing = mission and party
            return rows, bearings

        module.read_regions = read_regions
        detector = module.WindowsPromptOCR()

        def classify(image):
            nonlocal competing
            competing = False
            label = detector.classify(image)
            require(label in {"uncertain", "no_prompt", "shared_mission", "party_invitation"},
                    "unknown classifier output")
            if competing:
                return "conflict", "both_banner_headings"
            return ("unknown" if label == "uncertain" else label), detector.last_reason

        yield classify


def load_manifest(path, pin):
    require(digest(pin), "manifest pin required")
    with local_stream(path) as stream:
        data = bounded(stream, 1 << 20)
    require(sha(data) == pin, "manifest pin mismatch")
    m = parse(data)
    require(type(m) is dict and set(m) == {"schema", "lane", "mode", "session", "source_sha256",
                                           "frames"}, "manifest fields")
    require(m["schema"] == "ocr-files-v1" and m["lane"] in ("generated", "development")
            and m["mode"] in ("still", "sequence") and matches(r"[a-z0-9-]{1,48}", m["session"])
            and digest(m["source_sha256"]), "invalid manifest metadata")
    frames = m["frames"]
    require(type(frames) is list and 1 <= len(frames) <= 2048
            and (m["mode"] != "still" or len(frames) == 1), "invalid frame count")
    names = set()
    index = source = available = -1
    for f in frames:
        require(type(f) is dict and set(f) == FRAME_FIELDS, "frame fields")
        name = f["file"]
        require(matches(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,95}\.png", name)
                and not Path(name).is_reserved() and name.lower() not in names, "unsafe or repeated PNG name")
        names.add(name.lower())
        require(all(type(f[k]) is int and 0 <= f[k] < 2**63 for k in
                    ("index", "source_ms", "available_ms")), "invalid integer")
        require(index < f["index"] and source < f["source_ms"] <= f["available_ms"]
                and available <= f["available_ms"], "frame order or clock")
        require(digest(f["png_sha256"]) and digest(f["rgb_sha256"]), "invalid digest")
        index, source, available = f["index"], f["source_ms"], f["available_ms"]
    return m


class Replay:
    def __init__(self, path, pin, classify):
        self.root = Path(path).parent
        self._manifest = load_manifest(path, pin)
        self.pin = pin
        self.classify = classify
        self.epoch = 0
        self.reset()

    def reset(self):
        self.epoch += 1
        self.pos = 0
        self.segment = 0
        self.stopped = False

    def stop(self):
        self.stopped = True

    def step(self):
        """Consume one manifest row. No result is retained for reuse on another frame."""
        if self.stopped or self.pos == len(self._manifest["frames"]):
            return None
        m = self._manifest
        f = m["frames"][self.pos]
        epoch = self.epoch
        gap = False
        if self.pos:
            prev = m["frames"][self.pos - 1]
            gap = f["index"] != prev["index"] + 1 or f["source_ms"] - prev["source_ms"] > 1200
            self.segment += int(gap)
        self.pos += 1
        report = dict(manifest_sha256=self.pin, source_sha256=m["source_sha256"], session=m["session"],
                      lane=m["lane"], mode=m["mode"], epoch=epoch, segment=self.segment, gap=gap,
                      index=f["index"], source_ms=f["source_ms"], available_ms=f["available_ms"],
                      declared_png_sha256=f["png_sha256"], declared_rgb_sha256=f["rgb_sha256"],
                      pixels_verified=False, classifier_attempted=False)
        stage = "file"
        try:
            with local_stream(str(self.root / f["file"])) as stream:
                data = bounded(stream, 40 << 20)
            require(sha(data) == f["png_sha256"], "encoded mismatch")
            stage = "decode"
            with Image.open(BytesIO(data), formats=("PNG",)) as image:
                require(image.size in LAYOUTS and image.mode == "RGB" and image.n_frames == 1,
                        "unsupported PNG")
                require(sha(image.tobytes()) == f["rgb_sha256"], "pixel mismatch")
                report.update(pixels_verified=True, size=list(image.size))
                if f["available_ms"] - f["source_ms"] >= 500:
                    state, reason = "unknown", "arrived_expired"
                else:
                    stage = "ocr"
                    report["classifier_attempted"] = True
                    state, reason = self.classify(image)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            state, reason = "failure", stage
        if self.stopped or self.epoch != epoch:
            return None
        return dict(**report, state=state, reason=reason)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("manifest", "manifest-sha256", "reader"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    try:
        with classifier(args.reader) as classify:
            replay = Replay(args.manifest, args.manifest_sha256, classify)
            failed = False
            while (row := replay.step()) is not None:
                print(json.dumps(dict(**row, reader_sha256=READER, helper_sha256=HELPER)), flush=True)
                failed |= row["state"] == "failure"
            return int(failed)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RecursionError):
        print("Rejected replay setup or manifest", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
