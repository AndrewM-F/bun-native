"""Keep the pinned XIM source and its single dependency edit reviewable."""

import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "native/vendor/xim-rs"


def verify(root):
    receipt = json.loads((root / "bun-native/upstream.json").read_text())
    if (
        receipt["repository"] != "https://github.com/zed-industries/xim-rs"
        or receipt["commit"] != "16f35a2c881b815a2b6cdfd6687988e84f8447d8"
    ):
        raise ValueError("Unexpected XIM source identity")
    if receipt["patches"] != {}:
        raise ValueError("Unexpected XIM source patch")
    expected = set(receipt["files"]) | {
        "bun-native/upstream.json",
        "bun-native/README.md",
    }
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("Unexpected XIM symlink")
        if path.is_file():
            actual.add(path.relative_to(root).as_posix())
    if expected != actual:
        raise ValueError("Unexpected XIM vendor inventory")
    for name, expected_digest in receipt["files"].items():
        data = (root / name).read_bytes()
        if name == "Cargo.toml":
            old = b'x11rb = { version = "0.13", optional = true }'
            new = b'x11rb = { version = "0.14", optional = true }'
            if data.count(new) != 1:
                raise ValueError("Unexpected XIM dependency edit")
            data = data.replace(new, old)
        if (
            len(data) != expected_digest["bytes"]
            or hashlib.sha256(data).hexdigest() != expected_digest["sha256"]
        ):
            raise ValueError(f"Unexpected XIM source: {name}")


class XimVendorTest(unittest.TestCase):
    def test_pinned_source_and_dependency_edit(self):
        verify(ROOT)


if __name__ == "__main__":
    unittest.main()
