import importlib.util
import tempfile
import unittest
from pathlib import Path

PATH = (
    Path(__file__).resolve().parents[2] / "benchmarks/protocol/guard-layout-control.py"
)
SPEC = importlib.util.spec_from_file_location("guard_layout_control", PATH)
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class GuardLayoutTest(unittest.TestCase):
    def test_parser_requires_every_unique_positive_sample(self):
        output = "\n".join(
            f"{case},{trial},42" for case in CONTROL.CASES for trial in range(5, 35)
        )
        self.assertEqual(len(CONTROL.parse(output)["nonleaf"]), 30)
        for bad in (
            output + "\nnonleaf,5,42",
            output.replace("nonleaf,5,42\n", ""),
            output.replace("nonleaf,5,42", "nonleaf,5,0"),
        ):
            with self.assertRaises(ValueError):
                CONTROL.parse(bad)

    def test_binary_identity_is_required_for_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / "binary"
            base.write_bytes(b"one")
            other = Path(directory) / "other"
            other.write_bytes(b"two")
            with self.assertRaises(ValueError):
                CONTROL.compare(base, base, "guard_effect", Path(directory) / "result")
            with self.assertRaises(ValueError):
                CONTROL.compare(base, other, "same_binary", Path(directory) / "result")


if __name__ == "__main__":
    unittest.main()
