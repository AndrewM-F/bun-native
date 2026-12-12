"""Unpack only the qualified cleanup files after the archive's provenance is verified."""

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

LIMITS = {
    "cleanup-helper.exe": 8 * 1024 * 1024,
    "cleanup-bootstrap.dll": 1024 * 1024,
    "identities.json": 64 * 1024,
}


def unpack(archive: Path, output: Path, source: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("expected a full source commit")
    if not 0 < archive.stat().st_size <= 10 * 1024 * 1024:
        raise ValueError("invalid cleanup archive size")
    with zipfile.ZipFile(archive) as bundle:
        entries = bundle.infolist()
        if len(entries) != len(LIMITS) or {entry.filename for entry in entries} != set(
            LIMITS
        ):
            raise ValueError(
                "cleanup archive must contain exactly the three expected files"
            )
        content = {}
        for entry in entries:
            if entry.is_dir() or not 0 < entry.file_size <= LIMITS[entry.filename]:
                raise ValueError("invalid cleanup asset size or type")
            content[entry.filename] = bundle.read(entry)
    identities = json.loads(content["identities.json"])
    if not isinstance(identities, dict) or identities.get("source") != source:
        raise ValueError("cleanup source identity does not match")
    for name, key in (
        ("cleanup-helper.exe", "helper"),
        ("cleanup-bootstrap.dll", "bootstrap"),
    ):
        if identities.get(key) != hashlib.sha256(content[name]).hexdigest().upper():
            raise ValueError(f"cleanup digest mismatch: {name}")
    output.mkdir()  # Never adopt an existing directory.
    for name in ("cleanup-helper.exe", "cleanup-bootstrap.dll"):
        with (output / name).open("xb") as file:
            file.write(content[name])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("source")
    args = parser.parse_args()
    unpack(args.archive, args.output, args.source)


if __name__ == "__main__":
    main()
