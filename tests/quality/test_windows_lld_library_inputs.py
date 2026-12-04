import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "scripts/quality/windows-lld-library-inputs.py"
)
SPEC = importlib.util.spec_from_file_location("windows_lld_library_inputs", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class WindowsLldLibraryInputsTests(unittest.TestCase):
    def test_hashes_only_absolute_libraries_within_allowed_roots(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "SDK with spaces"
            root.mkdir()
            lib = root / "kernel32.lib"
            lib.write_bytes(b"sdk-library")
            outside = Path(temporary) / "other.lib"
            outside.write_bytes(b"outside")
            trace = f'rust-lld: Reading {lib}\n rust-lld: Reading "{lib}"\nrust-lld: Reading {outside}\nrust-lld: Reading kernel32.lib(member.obj)\n'
            result = MODULE.collect(trace, [root])
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["name"], "kernel32.lib")
            self.assertEqual(
                result[0]["sha256"], hashlib.sha256(b"sdk-library").hexdigest()
            )

    def test_missing_library_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary, self.assertRaises(ValueError):
            MODULE.collect("rust-lld: Reading relative.lib\n", [Path(temporary)])


if __name__ == "__main__":
    unittest.main()
