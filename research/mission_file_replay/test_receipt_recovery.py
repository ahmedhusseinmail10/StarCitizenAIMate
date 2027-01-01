"""Generated recovery probe. Retain the evidence in a new caller-named directory."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from PIL import Image

PREPARE = Path(__file__).with_name("prepare.py")


class Recovery(unittest.TestCase):
    def test_closed_stdout_and_read_only_verification(self):
        ROOT.mkdir(exist_ok=False)
        source = ROOT / "generated.bin"
        source.write_bytes(b"generated only")
        png = ROOT / "generated.png"
        with Image.new("RGB", (980, 525), "white") as image:
            image.save(png)
        plan = dict(lane="generated", mode="still", session="recovery",
                    source_sha256=sha256(source.read_bytes()).hexdigest(),
                    frames=[dict(file=png.name, index=0, source_ms=0, available_ms=0,
                                 png_sha256=sha256(png.read_bytes()).hexdigest())])
        def run(path, *options, stdout=subprocess.PIPE, stderr=subprocess.PIPE, input_source=source):
            return subprocess.run([sys.executable, "-I", "-B", str(PREPARE), "--source", str(input_source),
                                   "--output", str(path), *options], input=json.dumps(plan).encode(),
                                  stdout=stdout, stderr=stderr)

        reference = ROOT / "reference.json"
        normal = run(reference)
        self.assertEqual(normal.returncode, 0, normal.stderr)
        path = ROOT / "lost-receipt.json"
        receiver, sender = os.pipe()
        os.close(receiver)
        with os.fdopen(sender, "wb") as closed_pipe:
            lost = run(path, stdout=closed_pipe)
            lost_verify = run(path, "--verify-existing", stdout=closed_pipe)
            both_path = ROOT / "both-closed.json"
            both = run(both_path, stdout=closed_pipe, stderr=subprocess.STDOUT)
            published = both_path.stat()
            both_verify = run(both_path, "--verify-existing", stdout=closed_pipe, stderr=subprocess.STDOUT)
        self.assertEqual(both_path.read_bytes(), reference.read_bytes())
        self.assertEqual((both_path.stat().st_ino, both_path.stat().st_mtime_ns),
                         (published.st_ino, published.st_mtime_ns))
        self.assertEqual((both.returncode, both_verify.returncode), (3, 3))
        self.assertEqual(lost_verify.returncode, 3)
        self.assertEqual(path.read_bytes(), reference.read_bytes())
        self.assertEqual(lost.returncode, 3, lost.stderr)
        before = path.stat()
        recovered = run(path, "--verify-existing")
        self.assertEqual(recovered.returncode, 0, recovered.stderr)
        self.assertEqual(recovered.stdout, normal.stdout)
        self.assertEqual(recovered.stdout.strip().decode(), sha256(path.read_bytes()).hexdigest())
        self.assertEqual((path.stat().st_ino, path.stat().st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertEqual(run(path).returncode, 1)
        self.assertEqual(path.read_bytes(), reference.read_bytes())
        self.assertEqual((path.stat().st_ino, path.stat().st_mtime_ns), (before.st_ino, before.st_mtime_ns))

        other = ROOT / "different.json"
        other.write_bytes(b"preexisting")
        mismatch = run(other, "--verify-existing")
        self.assertEqual((mismatch.returncode, mismatch.stdout, other.read_bytes()), (1, b"", b"preexisting"))
        plan["source_sha256"] = "0"*64
        wrong_pin = run(path, "--verify-existing")
        self.assertEqual((wrong_pin.returncode, wrong_pin.stdout), (1, b""))
        self.assertEqual(path.read_bytes(), reference.read_bytes())
        plan["source_sha256"] = sha256(source.read_bytes()).hexdigest()
        new = ROOT / "absent.json"
        missing = run(new, "--verify-existing")
        self.assertEqual((missing.returncode, missing.stdout, new.exists()), (1, b"", False))
        retry = run(new)
        self.assertEqual((retry.returncode, retry.stdout), (0, normal.stdout))
        self.assertEqual(new.read_bytes(), reference.read_bytes())
        plan["frames"][0]["index"] = 1
        self.assertEqual(run(path, "--verify-existing").returncode, 1)
        plan["frames"][0]["index"] = 0
        del plan["source_sha256"]
        del plan["frames"][0]["png_sha256"]
        self.assertEqual(run(path, "--verify-existing").returncode, 0)
        changed = ROOT / "changed-source.bin"
        changed.write_bytes(b"different generated source")
        self.assertEqual(run(path, "--verify-existing", input_source=changed).returncode, 1)
        with Image.new("RGB", (980, 525), "black") as image:
            image.save(png)
        self.assertEqual(run(path, "--verify-existing").returncode, 1)
        self.assertEqual(path.read_bytes(), reference.read_bytes())


if __name__ == "__main__":
    ROOT = Path(sys.argv.pop(1)).absolute()
    unittest.main(verbosity=2)
