"""Prepare an adapter manifest from an explicit local source and pre-extracted PNGs."""
import argparse
from contextlib import ExitStack
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import observe as adapter
from local_io import canonical, parse, pinned_handle, require, sha


def plan_manifest(plan):
    fields = {"lane", "mode", "session", "frames"}
    require(type(plan) is dict and set(plan) in (fields, fields | {"source_sha256"}), "plan fields")
    require(type(plan["frames"]) is list, "frame list required")
    # Temporary placeholders allow the unchanged adapter schema to preflight
    # every filename and time before opening any frame. All hashes are replaced.
    placeholder = "0" * 64
    rows = []
    required = {"file", "index", "source_ms", "available_ms"}
    for frame in plan["frames"]:
        require(type(frame) is dict and set(frame) in (required, required | {"png_sha256"}), "frame fields")
        rows.append(dict({"png_sha256": placeholder}, **frame, rgb_sha256=placeholder))
    return adapter.validate_manifest(dict(schema="ocr-files-v1", lane=plan["lane"], mode=plan["mode"],
                                          session=plan["session"], frames=rows,
                                          source_sha256=plan.get("source_sha256", placeholder)))


def publish(path, data):
    # Windows same-directory rename refuses an existing destination.
    staging = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".prepare-", suffix=".tmp", delete=False)
    tmp = Path(staging.name)
    try:
        with staging:
            staging.write(data)
            staging.flush()
            os.fsync(staging.fileno())
        os.rename(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def prepare(plan, source, output, *, verify_existing=False):
    manifest = plan_manifest(plan)
    with ExitStack() as stack:
        path = stack.enter_context(adapter.local_parent(output))
        source_path = canonical(source)
        require(path.suffix.lower() == ".json" and path != source_path, "distinct JSON output required")
        if not verify_existing and os.path.lexists(path):
            raise FileExistsError("destination already exists")
        require(all(path.parent / row["file"] != source_path for row in manifest["frames"]),
                "source and frames must be distinct")
        source_stream = stack.enter_context(adapter.local_stream(source))
        require(os.fstat(source_stream.fileno()).st_size > 0, "empty source")
        source_hash = hashlib.sha256()
        for block in iter(lambda: source_stream.read(1 << 20), b""):
            source_hash.update(block)
        actual = source_hash.hexdigest()
        require("source_sha256" not in plan or manifest["source_sha256"] == actual, "source mismatch")
        manifest["source_sha256"] = actual
        for spec, frame in zip(plan["frames"], manifest["frames"]):
            stream = stack.enter_context(pinned_handle(path.parent / frame["file"], False))
            data = adapter.bounded(stream, 40 << 20)
            actual = sha(data)
            require("png_sha256" not in spec or spec["png_sha256"] == actual, "PNG mismatch")
            adapter.png_envelope(data)
            with Image.open(BytesIO(data), formats=("PNG",)) as image:
                require(image.mode == "RGB" and image.size in adapter.LAYOUTS and image.n_frames == 1,
                        "unsupported PNG")
                frame.update(png_sha256=actual, rgb_sha256=sha(image.tobytes()))
        encoded = json.dumps(manifest, separators=(",", ":"), allow_nan=False).encode()
        require(len(encoded) <= 1 << 20, "manifest too large")
        pin = sha(encoded)
        if verify_existing:
            with pinned_handle(path, False) as stream:
                require(adapter.bounded(stream, 1 << 20) == encoded, "existing manifest differs")
        else:
            publish(path, encoded)
        return pin


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--verify-existing", action="store_true",
                        help="compare an existing manifest byte for byte without writing")
    args = parser.parse_args()
    try:
        plan = parse(adapter.bounded(sys.stdin.buffer, 1 << 20))
        pin = prepare(plan, args.source, args.output, verify_existing=args.verify_existing)
    except (OSError, ValueError, SyntaxError, RecursionError, Image.DecompressionBombError):
        sys.exit("Manifest verification failed" if args.verify_existing else "Manifest preparation failed")
    receipt = (pin + "\n").encode("ascii")
    try:
        if os.write(sys.stdout.fileno(), receipt) != len(receipt):
            raise OSError("short receipt")
    except (OSError, ValueError, AttributeError):
        # Keep a broken diagnostic pipe from leaving buffered data for interpreter shutdown.
        try:
            os.write(sys.stderr.fileno(), b"Manifest operation completed; digest delivery failed\n")
        except (OSError, ValueError, AttributeError):
            pass
        sys.exit(3)
