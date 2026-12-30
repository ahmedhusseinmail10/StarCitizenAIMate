"""Author synthetic pixels and independent scoring fields. No archive inputs."""
import hashlib
import json
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
# Each tuple describes one encounter. The last frame is the decision frame.
SCENES = [
    ("mixed", "identified", ["mixed", "mixed"]),
    ("other", "unknown", ["cargo"]),
    ("remote", "unknown", ["remote"]),
    ("covered", "unknown", ["covered"]),
    ("two", "conflict", ["two"]),
    ("empty", "unknown", ["empty"]),
    ("clear", "identified", ["target"]),
    ("no-anchor", "unknown", ["no-anchor"]),
    ("oversized", "unknown", ["oversized"]),
    ("partial", "unknown", ["partial"]),
    ("split", "unknown", ["split"]),
]


def render(scene):
    im = Image.new("L", (64, 24), 0)
    draw = ImageDraw.Draw(im)
    panels = {"mixed": ["cargo", "target"], "split": ["covered", "no-anchor"],
              "two": ["target", "target"], "empty": []}.get(scene, [scene])
    objects = {}
    for slot, kind in enumerate(panels):
        x = 4 + slot * 31
        draw.rectangle((x, 4, x+17, 17), outline=160)
        # Independent toy instance tag, distinct from the panel/qualification cues.
        tag = 41 + slot
        draw.point((x+2, 14), fill=tag)
        objects[str(tag)] = {"role": "target" if kind == "target" else "other",
                             "box": [x,4,x+18,18]}
        if kind != "no-anchor":
            draw.point((x+2,6), fill=80)
        if kind != "covered":
            tx = x + (23 if kind == "remote" else 7)
            draw.rectangle((tx,10,tx+2,11), fill=120 if kind == "cargo" else 240)
        if kind == "oversized":
            draw.rectangle((x+6,9,x+11,12), fill=240)
        if kind == "partial":
            draw.point((x+8,10), fill=0)
    return im, objects


def main():
    frames, encounters = [], []
    for name, state, scenes in SCENES:
        events = []
        for scene in scenes:
            i = len(frames)
            im, objects = render(scene)
            path = ROOT / "fixtures" / f"frame-{i:02d}.png"
            im.save(path)
            cite = dict(source="fixture-strip-01", index=i, ms=i*100, size=list(im.size),
                        sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            frames.append(dict(**cite, path="fixtures/" + path.name))
            events.append(dict(citation=cite, objects=objects))
        encounters.append(dict(case=name, expected=state, events=events,
                               start_ms=events[0]["citation"]["ms"],
                               end_ms_exclusive=events[-1]["citation"]["ms"]+100,
                               target_id={"mixed":"42","clear":"41"}.get(name)))
    for path, data in [("fixtures/manifest.json",frames), ("evidence/fixture-oracle.json",encounters)]:
        (ROOT/path).write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
