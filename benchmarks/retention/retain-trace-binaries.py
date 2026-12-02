"""Retain candidate AOT images needed to interpret bounded collector traces."""

import hashlib
import json
import shutil
import sys
from pathlib import Path


def retain(pairs, destination):
    destination.mkdir(parents=True, exist_ok=False)
    retained = []
    pinned = False
    for trial in sorted(pairs.glob("[0-9][0-9]-candidate")):
        try:
            observations = json.loads((trial / "results.json").read_text())
            records = {item["variant"]: item for item in observations}
        except (OSError, ValueError, KeyError, TypeError):
            records = {}
        for variant in ("baseline", "clear", "pin"):
            binary = trial / f"{variant}-aot.exe"
            if not binary.is_file():
                continue
            record = records.get(variant, {})
            aot = [
                item for item in record.get("records", []) if item.get("mode") == "aot"
            ]
            incomplete = (
                not record.get("valid") or len(aot) != 1 or not aot[0].get("valid")
            )
            failed = not incomplete and aot[0].get("status") != "passed"
            keep_pin = variant == "pin" and not pinned
            if not (incomplete or (variant != "pin" and failed) or keep_pin):
                continue
            if variant == "pin":
                pinned = True
            with binary.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            expected = (trial / f"{variant}-binary-sha256.txt").read_text().strip()
            if digest != expected:
                raise ValueError(f"Compiled image hash mismatch: {binary}")
            target = destination / f"{digest}.bin"
            if not target.exists():
                shutil.copyfile(binary, target)
            retained.append(
                {
                    "trial": trial.name,
                    "variant": variant,
                    "sha256": digest,
                    "reason": "incomplete"
                    if incomplete
                    else "positive pin"
                    if variant == "pin"
                    else "retention failure",
                }
            )
    (destination / "manifest.json").write_text(json.dumps(retained, indent=2) + "\n")


if __name__ == "__main__":
    retain(Path(sys.argv[1]), Path(sys.argv[2]))
