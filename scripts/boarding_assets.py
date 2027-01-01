"""Restore or check the local reference material used by the Perseus routes."""

import argparse
import filecmp
import json
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile


BOARDING = Path(__file__).resolve().parents[1] / "boarding"
MEDIA_TYPES = {".png", ".jpg", ".jpeg", ".wav"}


def asset_path(root, name):
    relative = Path(name)
    if relative.anchor or ".." in relative.parts or relative.suffix.lower() not in MEDIA_TYPES:
        raise ValueError(f"Invalid asset name: {name}")
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Asset path leaves its folder: {name}")
    return path


def restore(boarding, source=None, include_tests=False):
    boarding = boarding.resolve()
    manifest = json.loads((boarding / "local-assets.json").read_text(encoding="utf-8-sig"))
    if manifest["version"] != 1:
        raise ValueError("Unsupported local asset manifest version")
    names = manifest["runtime"] + (manifest["test"] if include_tests else [])
    source = source.resolve() if source is not None else boarding
    pairs = [(asset_path(source, n), asset_path(boarding, n)) for n in names]
    missing = [path for path, _ in pairs if not path.is_file()]
    if missing:
        for path in missing:
            print(f"Missing: {path}", file=sys.stderr)
        print(f"{len(missing)} of {len(pairs)} local assets missing.", file=sys.stderr)
        return 1
    if source != boarding:
        for original, destination in pairs:
            if destination.is_file() and filecmp.cmp(original, destination, shallow=False):
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
                temp_path = Path(handle.name)
            try:
                shutil.copyfile(original, temp_path)
                temp_path.replace(destination)
            finally:
                temp_path.unlink(missing_ok=True)
    print(f"Verified {len(pairs)} local assets in {boarding}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Original Development folder. Omit to check this checkout.")
    parser.add_argument("--include-tests", action="store_true", help="Include local replay fixtures.")
    args = parser.parse_args()
    try:
        return restore(BOARDING, args.source, args.include_tests)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    sys.exit(main())
