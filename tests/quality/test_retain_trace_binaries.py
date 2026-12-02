"""Retain the exact images needed for surviving and positive-control traces."""

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SOURCE = (
    Path(__file__).resolve().parents[2]
    / "benchmarks/retention/retain-trace-binaries.py"
)
SPEC = importlib.util.spec_from_file_location("retain_trace_binaries", SOURCE)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RetainTraceBinariesTests(unittest.TestCase):
    def test_incomplete_control_retains_existing_image(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            trial = root / "pairs/00-candidate"
            trial.mkdir(parents=True)
            image = b"incomplete"
            (trial / "baseline-aot.exe").write_bytes(image)
            (trial / "baseline-binary-sha256.txt").write_text(
                hashlib.sha256(image).hexdigest()
            )
            MODULE.retain(root / "pairs", root / "images")
            manifest = json.loads((root / "images/manifest.json").read_text())
            self.assertEqual(manifest[0]["reason"], "incomplete")

    def test_retains_failed_image_and_one_positive_control(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pairs = root / "pairs"
            for trial in range(2):
                directory = pairs / f"{trial:02}-candidate"
                directory.mkdir(parents=True)
                records = []
                for variant in ("baseline", "clear", "pin"):
                    image = f"{trial}-{variant}".encode()
                    (directory / f"{variant}-aot.exe").write_bytes(image)
                    (directory / f"{variant}-binary-sha256.txt").write_text(
                        hashlib.sha256(image).hexdigest()
                    )
                    failed = variant == "pin" or (trial == 1 and variant == "clear")
                    records.append(
                        {
                            "variant": variant,
                            "valid": True,
                            "records": [
                                {
                                    "mode": "aot",
                                    "valid": True,
                                    "status": "failed" if failed else "passed",
                                }
                            ],
                        }
                    )
                (directory / "results.json").write_text(json.dumps(records))
            destination = root / "images"
            MODULE.retain(pairs, destination)
            manifest = json.loads((destination / "manifest.json").read_text())
            self.assertEqual(
                [(r["trial"], r["variant"]) for r in manifest],
                [("00-candidate", "pin"), ("01-candidate", "clear")],
            )
            for item in manifest:
                self.assertEqual(
                    hashlib.sha256(
                        (destination / (item["sha256"] + ".bin")).read_bytes()
                    ).hexdigest(),
                    item["sha256"],
                )

    def test_rejects_changed_image(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            trial = root / "pairs/00-candidate"
            trial.mkdir(parents=True)
            (trial / "pin-aot.exe").write_bytes(b"changed")
            (trial / "pin-binary-sha256.txt").write_text("wrong")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                MODULE.retain(root / "pairs", root / "images")


if __name__ == "__main__":
    unittest.main()
