"""Rebuild fixture outputs and record exact inputs, code, environment and results."""
import hashlib
import json
import platform
import re
import subprocess
import sys
from pathlib import Path
import PIL

ROOT = Path(__file__).resolve().parent


def run(*arguments):
    return subprocess.run([sys.executable,"-E","-s","-B",*arguments],cwd=ROOT,
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,check=True).stdout


def digests(root, paths):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(paths)}


def source_snapshot(root):
    paths = [*root.glob("*.py"), *root.glob("*.md"), *(root/"knowledge").glob("*.json")]
    return digests(root, paths)


def generated_snapshot(root):
    paths = [*(root/"fixtures").glob("frame-*.png"), root/"fixtures/manifest.json",
             root/"evidence/fixture-oracle.json"]
    return digests(root, paths)


def require_match(before, after, label):
    changes = [name for name in sorted(before.keys() | after.keys())
               if before.get(name) != after.get(name)]
    if changes:
        raise ValueError(f"{label} changed during run: {', '.join(changes)}")


def main(root=ROOT, runner=run):
    for directory in ("fixtures", "evidence", "results"):
        (root / directory).mkdir(exist_ok=True)
    record_path = root/"results/run-record.json"
    # Outputs are regenerated in place. A failed run must not retain a success record.
    record_path.unlink(missing_ok=True)
    inputs = source_snapshot(root)
    runner("make_fixtures.py")
    fixture_inputs = generated_snapshot(root)
    runner("replay.py")
    timeline = digests(root, [root/"results/timeline.jsonl",root/"results/timeline.html"])
    runner("evaluate.py")
    scores = digests(root, [root/"results/scores.json"])
    try:
        log = runner("-m","unittest","-v","test_replay")
    except subprocess.CalledProcessError as error:
        print(error.stdout)
        raise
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
    require_match(fixture_inputs, generated_snapshot(root), "generated fixtures")
    require_match(outputs, digests(root,[root/name for name in outputs]), "outputs")
    after = source_snapshot(root)
    require_match(inputs, after, "source inventory")
    record["inputs_after"] = after
    path = record_path.with_suffix(".tmp")
    path.write_text(json.dumps(record,indent=2)+"\n",encoding="utf-8")
    path.replace(record_path)
    print(log.splitlines()[-3:])
    print("run-record SHA-256",hashlib.sha256(record_path.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
