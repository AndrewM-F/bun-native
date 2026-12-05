"""Compare a disposable Solid callback candidate without weakening retention checks."""

import collections
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path


def main():
    if (
        os.name != "nt"
        or os.environ.get("GITHUB_ACTIONS") != "true"
        or len(sys.argv) != 5
    ):
        raise ValueError(
            "Expected disposable Windows runner, host, two applications and output"
        )
    host, baseline, candidate = (
        Path(value).resolve(strict=True) for value in sys.argv[1:4]
    )
    output = Path(sys.argv[4]).resolve(strict=True)
    if output.parent != Path(os.environ["RUNNER_TEMP"]).resolve(strict=True):
        raise ValueError("Evidence must be in the runner's private temporary directory")
    revision = json.loads(Path("toolchain.json").read_text())["bun"]["revision"]
    records = []
    invalid = False
    for pair in range(20):
        variants = (("baseline", baseline), ("candidate", candidate))
        if pair % 2:
            variants = tuple(reversed(variants))
        for label, binary in variants:
            nonce = str(uuid.uuid4())
            report = output / f"{pair:02}-{label}.json"
            log = output / f"{pair:02}-{label}.log"
            command = [
                str(binary),
                "--host",
                str(host),
                "--output",
                str(report),
                "--nonce",
                nonce,
                "--mode",
                "aot",
                "--iterations",
                "1000",
                "--rotations",
                "1000",
                "--mounts",
                "100",
                "--rows",
                "32",
            ]
            record = {"pair": pair, "variant": label, "valid": False}
            try:
                with log.open("wb") as stream:
                    result = subprocess.run(
                        command,
                        stdout=stream,
                        stderr=subprocess.STDOUT,
                        timeout=180,
                        check=False,
                    )
                data = json.loads(report.read_text(encoding="utf-8-sig"))
                observation = data.get("retentionObservation") or {}
                survivors = observation.get("stillReachable")
                status = data.get("status")
                cleanup = data.get("cleanup") or {}
                keys = (
                    "windows",
                    "nodes",
                    "callbacks",
                    "queuedTransactions",
                    "queuedCallbacks",
                    "activeCallbacks",
                    "serviceRequests",
                )
                expected = (
                    status == "passed" and result.returncode == 0 and survivors == []
                ) or (
                    status == "failed"
                    and result.returncode != 0
                    and isinstance(survivors, list)
                    and len(survivors) > 0
                    and "Disposed view/callback targets remain observable"
                    in str(data.get("error"))
                )
                if (
                    not expected
                    or data.get("nonce") != nonce
                    or data.get("bunRevision") != revision
                    or data.get("declaredMode") != "aot"
                    or any(cleanup.get(key) != 0 for key in keys)
                ):
                    raise ValueError(
                        "Unexpected launch, identity, assertion or cleanup result"
                    )
                record.update(
                    valid=True,
                    status=status,
                    survivors=survivors,
                    cleanup=cleanup,
                    totalWorkloadMs=data.get("totalWorkloadMs"),
                )
            except (
                OSError,
                ValueError,
                subprocess.TimeoutExpired,
                json.JSONDecodeError,
            ) as error:
                record["error"] = str(error)
                invalid = True
            records.append(record)
            (output / "results.json").write_text(
                json.dumps(records, indent=2) + "\n", encoding="utf-8"
            )
    counts = collections.Counter(
        (r["variant"], r.get("status", "invalid")) for r in records
    )
    print(
        json.dumps(
            {
                "scope": "20 native Windows paired JIT-unused AOT workloads; diagnostic candidate, unchanged retention assertion",
                "counts": {
                    f"{variant}:{status}": n for (variant, status), n in counts.items()
                },
                "invalid": invalid,
            }
        )
    )
    if invalid:
        raise RuntimeError("At least one trial was invalid; see retained reports")


if __name__ == "__main__":
    main()
