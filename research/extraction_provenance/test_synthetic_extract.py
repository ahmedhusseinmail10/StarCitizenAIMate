import copy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synthetic_extract as experiment


class FrameIdentityTests(unittest.TestCase):
    def check_exports(self, root, expected_blue):
        pin = experiment.generate_clip(root)
        manifest = experiment.extract(root, pin)
        experiment.verify(root, pin, manifest)
        # Read the fixed filenames, independently of the receipt's index and hashes.
        for index, blue in expected_blue.items():
            with self.subTest(index=index):
                image = cv2.imread(str(root / "exports" / f"frame-{index:02d}.png"))
                self.assertIsNotNone(image)
                observed = float(np.median(image[32:40, 16:48, 0]))
                self.assertAlmostEqual(observed, blue, delta=5,
                                       msg=f"Index {index}: decoded blue {observed}, expected {blue} +/- 5")

    def test_selected_frame_identities(self):
        with TemporaryDirectory() as directory:
            self.check_exports(Path(directory), {2: 44, 9: 128})

    def test_boundary_frame_identities(self):
        with TemporaryDirectory() as directory, patch.object(experiment, "INDICES", (0, 11)):
            self.check_exports(Path(directory), {0: 20, 11: 152})


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.pin = experiment.generate_clip(self.root)
        self.manifest = experiment.extract(self.root, self.pin)

    def verify(self, manifest=None):
        return experiment.verify(self.root, self.pin, self.manifest if manifest is None else manifest)

    def test_repeat_from_fresh_capture_and_disposable_root(self):
        receipt = self.verify()
        self.assertEqual([row["index"] for row in receipt["frames"]], [2, 9])
        self.assertNotEqual(receipt["frames"][0]["decoded_sha256"], receipt["frames"][1]["decoded_sha256"])
        self.assertIsNone(receipt["pts"])
        self.assertIsNone(receipt["timebase"])
        self.assertEqual(self.verify(), receipt)
        self.assertEqual(experiment.run(), receipt)

    def test_same_size_substitution_with_correct_hashes(self):
        first, second = self.manifest["frames"]
        self.assertEqual((first["width"], first["height"]), (second["width"], second["height"]))
        exports = self.root / "exports"
        replacement = (exports / second["export"]).read_bytes()
        (exports / first["export"]).write_bytes(replacement)
        with self.assertRaisesRegex(ValueError, "export differs"):
            self.verify()
        first["export_sha256"] = experiment.digest(replacement)
        self.assertEqual(first["export_sha256"], second["export_sha256"])
        with self.assertRaisesRegex(ValueError, "manifest differs"):
            self.verify()
        first["decoded_sha256"] = second["decoded_sha256"]
        with self.assertRaisesRegex(ValueError, "manifest differs"):
            self.verify()

    def test_changed_source_even_with_updated_manifest(self):
        (self.root / "generated.avi").unlink()
        other_pin = experiment.generate_clip(self.root, variant=75)
        self.assertNotEqual(other_pin, self.pin)
        self.manifest["source_sha256"] = other_pin
        with self.assertRaisesRegex(ValueError, "source digest mismatch"):
            self.verify()

    def test_incorrect_index(self):
        self.manifest["frames"][0]["index"] = 3
        with self.assertRaisesRegex(ValueError, "manifest differs"):
            self.verify()

    def test_wrong_decoded_digest(self):
        self.manifest["frames"][0]["decoded_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "manifest differs"):
            self.verify()

    def test_incomplete_or_unexpected_outputs(self):
        partial = copy.deepcopy(self.manifest)
        partial["frames"].pop()
        with self.assertRaisesRegex(ValueError, "manifest differs"):
            self.verify(partial)
        exports = self.root / "exports"
        extra = exports / "extra.png"
        extra.write_bytes(b"unexpected")
        with self.assertRaisesRegex(ValueError, "membership"):
            self.verify()
        extra.unlink()
        (exports / self.manifest["frames"][0]["export"]).unlink()
        with self.assertRaisesRegex(ValueError, "membership"):
            self.verify()


if __name__ == "__main__":
    unittest.main(verbosity=2)
