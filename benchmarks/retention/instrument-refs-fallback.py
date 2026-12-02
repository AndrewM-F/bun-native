"""Apply one source-pinned ReFS fallback to a disposable Bun checkout."""

import hashlib
import json
import os
import sys
from pathlib import Path

ORIGINAL_SHA256 = "d7bc3f9eabd1d61eb1cff46e07ae8340712c2381d11820c5a0984b4c251a22d4"
BEFORE = b"x if x == windows::ntstatus::INVALID_PARAMETER => {}"
AFTER = (
    b"x if x == windows::ntstatus::INVALID_PARAMETER || x.0 as u32 == 0xc00000bb => {}"
)


def transform(data):
    if data.count(BEFORE) != 1:
        raise ValueError("Expected exactly one pinned disposition fallback")
    return data.replace(BEFORE, AFTER)


def main():
    if os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError(
            "The source build requires an isolated Windows Actions checkout"
        )
    source = Path(sys.argv[1]) / "src/sys/windows/mod.rs"
    manifest = Path(sys.argv[2])
    original = source.read_bytes()
    if hashlib.sha256(original).hexdigest() != ORIGINAL_SHA256:
        raise ValueError("Unexpected Bun source identity")
    adjusted = transform(original)
    source.write_bytes(adjusted)
    manifest.write_text(
        json.dumps(
            {
                "path": "src/sys/windows/mod.rs",
                "originalSha256": ORIGINAL_SHA256,
                "adjustedSha256": hashlib.sha256(adjusted).hexdigest(),
                "status": "0xc00000bb STATUS_NOT_SUPPORTED",
                "scope": "diagnostic only; native Windows legacy delete fallback",
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
