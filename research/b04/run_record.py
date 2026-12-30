"""Rebuild fixture outputs and record exact inputs, code, environment and results."""
import hashlib
import json
import platform
import re
import stat
import subprocess
import sys
from pathlib import Path
import PIL

ROOT = Path(__file__).resolve().parent


SOURCE_FILES = (
    ".gitignore", "README.md", "audit_sources.py", "evaluate.py", "make_fixtures.py",
    "replay.py", "run_record.py", "test_replay.py", "knowledge/fixture-v2.json",
)
FIXTURE_FILES = (
    *(f"fixtures/frame-{i:02d}.png" for i in range(12)),
    "fixtures/manifest.json", "evidence/fixture-oracle.json",
)


RESULT_FILES = (
    "results/timeline.jsonl", "results/timeline.html", "results/scores.json",
    "results/tests.txt", "results/replay-sha256.txt", "results/run-record.tmp",
    "results/run-record.json",
)
OUTPUT_DIRS = ("fixtures", "evidence", "results")


def check_output_paths(root):
    """Under a stable root, inspect all existing destinations before the first mutation."""
    for path in (root, *(root / name for name in OUTPUT_DIRS)):
        try:
            info = path.lstat()
        except FileNotFoundError:
            if path == root:
                raise
            continue
        if not stat.S_ISDIR(info.st_mode) or is_reparse_point(info):
            raise ValueError("unsafe output directory")

    for name in (*FIXTURE_FILES, *RESULT_FILES):
        try:
            info = (root / name).lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or is_reparse_point(info) or info.st_nlink != 1:
            raise ValueError("unsafe output file")


def is_reparse_point(info):
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def check_members(root, *, complete):
    """Check names and entry types before any inventory content reads."""
    directories = {"knowledge", "fixtures", "evidence", "results"}
    for folder in ("", "knowledge", "fixtures", "evidence"):
        parent = root / folder
        source = {Path(p).name for p in SOURCE_FILES if Path(p).parent == Path(folder)}
        fixtures = {Path(p).name for p in FIXTURE_FILES if Path(p).parent == Path(folder)}
        subdirs = directories if not folder else set()
        required = source | subdirs
        allowed = required | fixtures
        entries = {entry.name: entry for entry in parent.iterdir()}
        if entries.keys() - allowed or (required | (fixtures if complete else set())) - entries.keys():
            raise ValueError("research inventory membership mismatch")
        for name, entry in entries.items():
            info = entry.lstat()
            check_type = stat.S_ISDIR if name in subdirs else stat.S_ISREG
            if not check_type(info.st_mode) or is_reparse_point(info):
                raise ValueError("unexpected research inventory entry type")


def run(*arguments):
    return subprocess.run([sys.executable,"-E","-s","-B",*arguments],cwd=ROOT,
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,check=True).stdout


def digests(root, paths):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(paths)}


def require_match(before, after, label):
    changes = [name for name in sorted(before.keys() | after.keys())
               if before.get(name) != after.get(name)]
    if changes:
        raise ValueError(f"{label} changed during run: {', '.join(changes)}")


def main(root=ROOT, runner=run):
    check_output_paths(root)
    for directory in OUTPUT_DIRS:
        (root / directory).mkdir(exist_ok=True)
    record_path = root/"results/run-record.json"
    # Outputs are regenerated in place. A failed run must not retain a success record.
    record_path.unlink(missing_ok=True)
    check_members(root, complete=False)
    inputs = digests(root, [root / name for name in SOURCE_FILES])
    runner("make_fixtures.py")
    check_members(root, complete=True)
    fixture_paths = [root / name for name in FIXTURE_FILES]
    fixture_inputs = digests(root, fixture_paths)
    runner("replay.py")
    timeline = digests(root, [root/"results/timeline.jsonl",root/"results/timeline.html"])
    runner("evaluate.py")
    scores = digests(root, [root/"results/scores.json"])
    try:
        log = runner("-m","unittest","-v","test_replay")
    except subprocess.CalledProcessError as error:
        print(error.stdout)
        raise
    check_members(root, complete=True)
    log = re.sub(r"(?m)^(Ran \d+ tests?) in [\d.]+s$",r"\1",log)
    log_path = root/"results/tests.txt"
    log_path.write_text(log,encoding="utf-8")
    outputs = fixture_inputs | timeline | scores | digests(root,[log_path])
    record = dict(scope="B04 synthetic only",python=platform.python_version(),pillow=PIL.__version__,
                  platform=platform.system(),machine=platform.machine(),command="python -E -s -B run_record.py",
                  inputs=inputs,outputs=outputs)
    checksum = "".join(f"{h}  {name}\n" for name,h in record["outputs"].items())
    path = root/"results/replay-sha256.txt"
    path.write_text(checksum,encoding="utf-8")
    record["outputs"].update(digests(root,[path]))
    require_match(fixture_inputs, digests(root, fixture_paths), "generated fixtures")
    require_match(outputs, digests(root,[root/name for name in outputs]), "outputs")
    after = digests(root, [root / name for name in SOURCE_FILES])
    require_match(inputs, after, "source inventory")
    record["inputs_after"] = after
    path = record_path.with_suffix(".tmp")
    path.write_text(json.dumps(record,indent=2)+"\n",encoding="utf-8")
    path.replace(record_path)
    print(log.splitlines()[-3:])
    print("run-record SHA-256",hashlib.sha256(record_path.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
