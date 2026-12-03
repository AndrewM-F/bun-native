"""Verify the pinned XIM source and its reviewed local changes."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "native/vendor/xim"
COMMIT = "16f35a2c881b815a2b6cdfd6687988e84f8447d8"
BEFORE = b'x11rb = { version = "0.13", optional = true }'
AFTER = b'x11rb = { version = "0.14", optional = true }'
PATCH = "ascii-designation.patch"
PATCH_SHA256 = "9ba336e5854ca06f9307c0198580fbeb13fbb7b3e6da905676a6e513cfadfd60"


def verify(package):
    proof = package / "bun-native"
    receipt = json.loads((proof / "upstream.json").read_text())
    if (
        receipt["repository"] != "https://github.com/zed-industries/xim-rs"
        or receipt["commit"] != COMMIT
    ):
        raise ValueError("unexpected XIM upstream identity")
    patch = proof / PATCH
    if (
        receipt["patches"] != {PATCH: PATCH_SHA256}
        or hashlib.sha256(patch.read_bytes()).hexdigest() != PATCH_SHA256
    ):
        raise ValueError("unexpected XIM patch")
    with tempfile.TemporaryDirectory(prefix="bun-native-xim-proof-") as directory:
        root = Path(directory)
        target = root / "xim-ctext/src/lib.rs"
        target.parent.mkdir(parents=True)
        target.write_bytes((package / "xim-ctext/src/lib.rs").read_bytes())
        result = subprocess.run(
            ["git", "apply", "--reverse", "--unidiff-zero", str(patch.resolve())],
            cwd=root,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if result.returncode:
            raise ValueError("cannot reverse the XIM patch")
        original_ctext = target.read_bytes()
    expected = set(receipt["files"]) | {
        "bun-native/upstream.json",
        "bun-native/Cargo.toml.upstream",
        "bun-native/README.md",
        f"bun-native/{PATCH}",
    }
    actual = set()
    for path in package.rglob("*"):
        if path.is_symlink():
            raise ValueError("unexpected XIM symlink")
        if path.is_file():
            actual.add(path.relative_to(package).as_posix())
    if actual != expected:
        raise ValueError("XIM vendor inventory changed")
    for name, record in receipt["files"].items():
        if name == "xim-ctext/src/lib.rs":
            data = original_ctext
        else:
            data = (
                proof / "Cargo.toml.upstream"
                if name == "Cargo.toml"
                else package / name
            ).read_bytes()
        if name == "xim-parser/Cargo.toml":
            data += b"\n"  # Upstream has an extra blank line at EOF.
        elif name == "xim-parser/xim-format.yaml":
            marker = b"      BadSomething: 999\n\n  # Common attribute values"
            if data.count(marker) != 1:
                raise ValueError("unexpected XIM YAML whitespace")
            data = data.replace(marker, marker.replace(b"\n\n", b"\n  \n"))
        if (
            len(data) != record["bytes"]
            or hashlib.sha256(data).hexdigest() != record["sha256"]
        ):
            raise ValueError(f"XIM upstream source changed: {name}")
        if name == "Cargo.toml" and (
            data.count(BEFORE) != 1
            or (package / name).read_bytes() != data.replace(BEFORE, AFTER)
        ):
            raise ValueError("unexpected XIM dependency adjustment")


class XimProvenance(unittest.TestCase):
    def test_vendor_matches_upstream_with_reviewed_changes(self):
        verify(PACKAGE)

    def test_rejects_unreviewed_source_and_manifest_changes(self):
        for name in (
            "src/client.rs",
            "Cargo.toml",
            "xim-ctext/src/lib.rs",
            f"bun-native/{PATCH}",
            "bun-native/Cargo.toml.upstream",
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                copy = Path(directory) / "xim"
                shutil.copytree(PACKAGE, copy)
                with (copy / name).open("ab") as stream:
                    stream.write(b"\n# unreviewed\n")
                with self.assertRaises(ValueError):
                    verify(copy)

    def test_rejects_unlisted_vendor_file(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory) / "xim"
            shutil.copytree(PACKAGE, copy)
            (copy / "unexpected.rs").write_text("// not in the upstream receipt\n")
            with self.assertRaisesRegex(ValueError, "vendor inventory changed"):
                verify(copy)


if __name__ == "__main__":
    unittest.main()
