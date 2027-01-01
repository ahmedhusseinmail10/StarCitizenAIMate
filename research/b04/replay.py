"""Offline fixture replay. Only inputs are bundled artificial PNGs and a toy profile."""
from dataclasses import dataclass
import io
import hashlib
import html
import json
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8-sig"))


@dataclass(frozen=True, eq=False, slots=True)
class Job:
    epoch: int
    citation_json: str
    profile_json: str
    pixels: bytes


@dataclass(frozen=True, eq=False, slots=True)
class Completion:
    job: Job
    boxes_json: str


def capture(frame):
    name = f"fixtures/frame-{frame['index']:02d}.png"
    if frame["path"] != name:
        raise ValueError("unexpected fixture path")
    data = (ROOT/name).read_bytes()
    if hashlib.sha256(data).hexdigest() != frame["sha256"]:
        raise ValueError("frame digest mismatch")
    return data


def evidence(data, frame, profile):
    boxes = []
    with Image.open(io.BytesIO(data)) as im:
        if list(im.size) != frame["size"] or im.mode != "L":
            raise ValueError("native format mismatch")
        pixels = im.load()
        w, h = profile["panel_width"], profile["panel_height"]
        for y in range(im.height - h + 1):
            for x in range(im.width - w + 1):
                border = profile["panel_border"]
                if pixels[x, y] != border:
                    continue
                if not all(pixels[x+i, y] == pixels[x+i, y+h-1] == border for i in range(w)):
                    continue
                if not all(pixels[x, y+i] == pixels[x+w-1, y+i] == border for i in range(h)):
                    continue
                ax, ay = profile["anchor_offset"]
                tx, ty = profile["token_offset"]
                anchor = pixels[x+ax, y+ay] == profile["anchor"]
                token = all(pixels[x+tx+i, y+ty+j] == profile["target_token"]
                            for i in range(3) for j in range(2))
                if token:
                    # Isolate the entire artificial glyph, not a matching subpatch.
                    token = all(pixels[x+tx+i, y+ty+j] != profile["target_token"]
                                for i in range(-1,4) for j in range(-1,3)
                                if i in (-1,3) or j in (-1,2))
                tag = pixels[x+2, y+10]
                boxes.append(dict(instance=str(tag) if tag in (41,42) else None, panel=[x, y, x+w, y+h],
                                  anchor=[x+ax, y+ay, x+ax+1, y+ay+1] if anchor else None,
                                  token=[x+tx, y+ty, x+tx+3, y+ty+2] if token else None))
    return boxes


def citation(frame):
    return {k: frame[k] for k in ("source", "index", "ms", "size", "sha256")}


def serialize_profile(profile):
    return json.dumps(profile, sort_keys=True, separators=(",", ":"), allow_nan=False)


class World:
    def __init__(self):
        self.profile_json = self.profile_digest = None
        self.active = False
        self.source = self.profile = None
        self.epoch = 0
        self.reset("initial", 0)

    def reset(self, reason, ms):
        self.epoch += 1
        self.ms = ms
        self.pending = self.completed = None
        self.last_index = -1
        self.clear(reason)

    def clear(self, reason):
        self.state, self.reason = "unknown", reason
        self.instance = self.target = self.cite = self.expiry = None
        self.boxes = []

    def fail_observation(self, reason):
        self.pending = self.completed = None
        self.clear(reason)

    def start(self, source, profile, ms=0):
        if self.active and serialize_profile(profile) != self.profile_json:
            raise ValueError("active profile change requires transition")
        self._bind_profile(profile)
        self.source, self.active = source, True
        self.reset("start", ms)

    def stop(self):
        self.active = False
        self.reset("stop", self.ms)

    def seek(self, ms):
        self.reset("seek", ms)

    def change_source(self, source):
        self.source = source
        self.reset("source change", 0)

    def _bind_profile(self, profile):
        serialized = serialize_profile(profile)
        identifier, ttl = profile["id"], profile["ttl_ms"]
        if not isinstance(identifier, str) or type(ttl) is not int or ttl <= 0:
            raise ValueError("invalid fixture profile")
        self.profile_json = serialized
        self.profile_digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        self.profile, self.ttl = identifier, ttl

    def change_profile(self, profile):
        self._bind_profile(profile)
        self.reset("profile change", self.ms)

    def dispatch(self, frame, profile):
        if (not self.active or frame["source"] != self.source or serialize_profile(profile) != self.profile_json
                or frame["ms"] != self.ms or frame["index"] <= self.last_index):
            raise ValueError("invalid dispatch")
        try:
            job = Job(self.epoch, json.dumps(citation(frame)), self.profile_json, capture(frame))
        except Exception:
            self.fail_observation("capture failed")
            raise
        self.pending, self.completed = job, None
        return job

    def finish(self, job):
        if job is None or job is not self.pending:
            raise ValueError("retired or unissued dispatch")
        try:
            boxes = evidence(job.pixels, json.loads(job.citation_json), json.loads(job.profile_json))
            self.completed = Completion(job, json.dumps(boxes))
        except Exception:
            self.fail_observation("observation failed")
            raise
        self.pending = None
        return self.completed

    def tick(self, ms):
        if ms < self.ms:
            raise ValueError("use seek to rewind")
        if ms != self.ms:
            self.pending = self.completed = None
        self.ms = ms
        if self.expiry is not None and ms >= self.expiry:
            self.clear("expired")

    def receive(self, completion):
        if completion is None or completion is not self.completed or not self.active:
            return False
        self.completed = None
        frame = json.loads(completion.job.citation_json)
        boxes = json.loads(completion.boxes_json)
        self.last_index = frame["index"]
        valid = [b for b in boxes if b["anchor"] and b["token"]]
        self.clear("insufficient associated cues")
        if len(valid) == 1:
            self.instance = valid[0]["instance"]
            self.target, self.state, self.reason = valid[0]["panel"], "identified", "unique associated cues"
        elif len(valid) > 1:
            self.state, self.reason = "conflict", "multiple qualifying panels"
        self.boxes = boxes
        self.cite = citation(frame)
        self.expiry = self.ms + self.ttl
        return True

    def snapshot(self):
        return json.loads(json.dumps(dict(ms=self.ms, epoch=self.epoch, source=self.source, profile=self.profile, profile_digest=self.profile_digest,
                    active=self.active, state=self.state, reason=self.reason, target=self.target,
                    instance=self.instance, citation=self.cite, candidates=self.boxes, expires_ms=self.expiry)))


def replay():
    profile = read("knowledge/fixture-v2.json")
    frames = read("fixtures/manifest.json")
    world = World()
    world.start(frames[0]["source"], profile)
    timeline = [dict(event="start", **world.snapshot())]
    for frame in frames:
        world.tick(frame["ms"])
        if not world.receive(world.finish(world.dispatch(frame, profile))):
            raise ValueError("rejected fixture frame")
        timeline.append(dict(event="frame", path=frame["path"], **world.snapshot()))
    world.tick(world.ms + profile["ttl_ms"])
    timeline.append(dict(event="clock", **world.snapshot()))
    world.seek(frames[0]["ms"])
    timeline.append(dict(event="seek", **world.snapshot()))
    world.receive(world.finish(world.dispatch(frames[0], profile)))
    timeline.append(dict(event="revisit", path=frames[0]["path"], **world.snapshot()))
    world.tick(world.ms + profile["ttl_ms"])
    timeline.append(dict(event="clock", **world.snapshot()))
    world.stop()
    timeline.append(dict(event="stop", **world.snapshot()))
    return timeline


def main():
    timeline = replay()
    (ROOT / "results/timeline.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in timeline), encoding="utf-8")
    blocks = []
    for row in timeline:
        details = html.escape(json.dumps(row, indent=2))
        pic = ""
        if "path" in row:
            src = html.escape("../" + row["path"], quote=True)
            pic = f'<a href="{src}"><img alt="Native synthetic evidence" width="320" src="{src}"></a>'
        blocks.append(f'<section><h2>{row["ms"]} ms Â· {row["state"]} Â· {row["reason"]}</h2>{pic}<pre>{details}</pre></section>')
    (ROOT / "results/timeline.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>B04 fixture replay</title>'
        '<style>body{font:16px system-ui;max-width:58em;margin:auto}img{image-rendering:pixelated}'
        'pre{white-space:pre-wrap;overflow-wrap:anywhere}section{border-top:1px solid #999}</style>'
        '<h1>B04 synthetic fixture timeline</h1><p>Each image links to its 64 Ã— 24 native frame. '
        'Coordinates are half-open native pixel boxes. All symbols are artificial.</p>' + "".join(blocks),
        encoding="utf-8")


if __name__ == "__main__":
    main()
