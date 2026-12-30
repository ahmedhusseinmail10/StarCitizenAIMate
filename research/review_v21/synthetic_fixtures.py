"""Create an isolated Windows practice desk from generated inputs."""
import argparse
from contextlib import contextmanager
import hashlib
import io
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).absolute().parent))
from PIL import Image, ImageDraw
import assignments
import desk


def publish_fixture(path, data):
    desk.publish(path, data, desk.EVENT_LIMIT)
    return hashlib.sha256(data).hexdigest()


def publish_image(path, image):
    with io.BytesIO() as stream:
        image.save(stream, format="PNG")
        return publish_fixture(path, stream.getvalue())


@contextmanager
def session():
    desk.need(desk.ROOT is None, "A generated session is already active")
    with tempfile.TemporaryDirectory(prefix="review-practice-") as directory:
        base = Path(directory).resolve()
        root = base / "desk"
        root.mkdir()
        for name in ("practice", "inbox", "custody", "assign-development", "assign-protected",
                     "answers-development", "answers-protected"):
            (root / name).mkdir()
        inputs = base / "inputs"
        for role in assignments.SPLITS:
            (inputs / role).mkdir(parents=True)
        rows = []
        for task in desk.CATEGORIES:
            frame_id = "practice-" + task.lower()
            path = root / "practice" / (frame_id + ".png")
            image = Image.new("RGB", (320, 180), "white")
            draw = ImageDraw.Draw(image)
            if task == "B01":
                draw.polygon([(32, 90), (64, 45), (96, 90)], fill="teal")
            else:
                draw.rectangle((110, 50, 200, 120), outline="navy", width=5)
            source = path.with_suffix(".bin")
            source_hash = publish_fixture(source, ("generated practice " + task).encode("ascii"))
            image_hash = publish_image(path, image)
            rows.append(dict(id=frame_id, task=task, session="practice", split="synthetic",
                             role="development", capture_date=assignments.CLOSED[0],
                             image=str(path), source=str(source), source_sha256=source_hash,
                             sha256=image_hash, width=image.width, height=image.height))
        data = desk.encode(rows)
        desk.publish(root / "catalog.json", data, desk.EVENT_LIMIT)
        # Trust the generator's bytes in memory, independently of subsequent disk reads.
        desk.CATALOG_PIN = hashlib.sha256(data).hexdigest()
        desk.ROOT = root
        assignments.INPUTS = inputs
        try:
            yield base
        finally:
            assignments.INPUTS = desk.ROOT = desk.CATALOG_PIN = None


def intake_example(role, date=None):
    desk.need(assignments.INPUTS is not None and role in assignments.SPLITS, "Invalid fixture lane")
    folder = assignments.INPUTS / role
    clip = folder / "original.bin"
    clip_hash = publish_fixture(clip, ("synthetic source " + role).encode())
    frames = []
    for i in (0, 1):
        path = folder / f"f{i}.png"
        image = Image.new("RGB", (32, 24), (i, 10, 22 if role == "development" else 23))
        frames.append(dict(path=str(path), sha256=publish_image(path, image), index=i, width=32, height=24,
                           seconds=i*.5, pts=i, timebase="1/2", time_basis="synthetic"))
    return dict(session="session-" + role, date=date or ("2031-01-01" if role == "development" else "2031-01-02"),
                build="fixture", source=str(clip), source_sha256=clip_hash,
                split=assignments.SPLITS[role], frames=frames)


def reviewer_demo(role):
    import custodian
    from screen import launch

    parser = argparse.ArgumentParser(description="Review a freshly generated synthetic assignment")
    parser.add_argument("task", choices=desk.CATEGORIES)
    if role == "protected":
        parser.add_argument("--reviewer-only", action="store_true", required=True)
    args = parser.parse_args()
    with session():
        log = desk.Ledger(desk.ROOT / "custody")
        receipt = custodian.intake(log, "practice-keeper", intake_example(role))
        request = custodian.prepare(log, receipt["sha256"])
        pin = custodian.release(log, "practice-keeper", "practice-reviewer", args.task, role,
                                "generated practice assignment", request)
        row = assignments.assigned(pin, "practice-reviewer", role, 1)
        launch(desk.answer_ledger("practice-reviewer", role), row, "practice-reviewer")


if __name__ == "__main__":
    reviewer_demo("development")
