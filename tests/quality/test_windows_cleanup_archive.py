import hashlib
import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

PATH = (
    Path(__file__).resolve().parents[2] / "scripts/quality/windows-cleanup-archive.py"
)
spec = importlib.util.spec_from_file_location("cleanup_archive", PATH)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class CleanupArchiveTests(unittest.TestCase):
    def test_exact_members_source_and_digests_are_required(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = "a" * 40
            helper, bootstrap = b"helper", b"bootstrap"
            identities = {
                "source": source,
                "helper": hashlib.sha256(helper).hexdigest().upper(),
                "bootstrap": hashlib.sha256(bootstrap).hexdigest().upper(),
            }

            def archive(name, changes=None, extra=None):
                path = root / name
                contents = {
                    "cleanup-helper.exe": helper,
                    "cleanup-bootstrap.dll": bootstrap,
                    "identities.json": json.dumps(identities).encode(),
                }
                contents.update(changes or {})
                if extra:
                    contents[extra] = b"extra"
                with zipfile.ZipFile(path, "w") as bundle:
                    for member, value in contents.items():
                        bundle.writestr(member, value)
                return path

            valid = archive("valid.zip")
            out = root / "valid"
            module.unpack(valid, out, source)
            self.assertEqual((out / "cleanup-helper.exe").read_bytes(), helper)
            self.assertEqual((out / "cleanup-bootstrap.dll").read_bytes(), bootstrap)
            with self.assertRaises(FileExistsError):
                module.unpack(valid, out, source)
            for index, bad in enumerate(
                [
                    archive("changed.zip", {"cleanup-helper.exe": b"changed"}),
                    archive("extra.zip", extra="../outside"),
                    valid,
                ]
            ):
                with self.assertRaises(ValueError):
                    module.unpack(
                        bad, root / f"bad-{index}", "b" * 40 if index == 2 else source
                    )
                self.assertFalse((root / f"bad-{index}").exists())


if __name__ == "__main__":
    unittest.main()
