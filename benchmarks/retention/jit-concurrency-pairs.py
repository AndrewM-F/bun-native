"""Compare JIT compilation scheduling without weakening retention checks."""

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
        or len(sys.argv) != 8
        or sys.argv[5] not in ("aot", "development")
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
    revisions = {
        "baseline": json.loads(Path("toolchain.json").read_text())["bun"]["revision"],
        "candidate": json.loads(Path("toolchain.json").read_text())["bun"]["revision"],
    }
    mode = sys.argv[5]
    compilers = {
        "baseline": Path(sys.argv[6]).resolve(strict=True),
        "candidate": Path(sys.argv[7]).resolve(strict=True),
    }
    if baseline != candidate or compilers["baseline"] != compilers["candidate"]:
        raise ValueError("Both variants must use the same application and runtime")
    if any(key.startswith("BUN_JSC_") for key in os.environ):
        raise ValueError("Unexpected inherited JSC options")
    if mode != "development" or os.environ.get("BN_JIT_CONCURRENCY_CONTROL") not in (
        "same",
        "off",
        "on",
    ):
        raise ValueError("Expected development same-runtime concurrency control")
    development = True
    records = []
    invalid = False
    for pair in range(30 if mode == "development" else 20):
        variants = (("baseline", baseline), ("candidate", candidate))
        if pair % 2:
            variants = tuple(reversed(variants))
        for label, binary in variants:
            nonce = str(uuid.uuid4())
            report = output / f"{mode}-{pair:02}-{label}.json"
            log = output / f"{mode}-{pair:02}-{label}.log"
            command = (
                [str(compilers[label]), str(binary)] if development else [str(binary)]
            ) + [
                "--host",
                str(host),
                "--output",
                str(report),
                "--nonce",
                nonce,
                "--mode",
                mode,
                "--iterations",
                "20" if development else "1000",
                "--rotations",
                "20" if development else "1000",
                "--mounts",
                "2" if development else "100",
                "--rows",
                "32",
            ]
            env = dict(os.environ)
            setting = os.environ["BN_JIT_CONCURRENCY_CONTROL"]
            if label == "candidate" and setting != "same":
                env["BUN_JSC_useConcurrentJIT"] = "1" if setting == "on" else "0"
            if development:
                command.append("--calibration")
                env["BUN_NATIVE_EVIDENCE_LOG"] = str(
                    output / f"{mode}-{pair:02}-{label}-native.jsonl"
                )
                env["BUN_NATIVE_EVIDENCE_NONCE"] = nonce
            record = {"pair": pair, "variant": label, "valid": False}
            try:
                with log.open("wb") as stream:
                    result = subprocess.run(
                        command,
                        env=env,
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
                    or data.get("bunRevision") != revisions[label]
                    or data.get("declaredMode") != mode
                    or any(cleanup.get(key) != 0 for key in keys)
                ):
                    raise ValueError(
                        "Unexpected launch, identity, assertion or cleanup result"
                    )
                if development:
                    for field in ("initialNativePaint", "finalNativePaint"):
                        evidence = data.get(field) or {}
                        paint = evidence.get("paint") or {}
                        renderer = evidence.get("renderer") or {}
                        if (
                            paint.get("stage") != "native-paint"
                            or paint.get("nonce") != nonce
                            or renderer.get("nonce") != nonce
                            or not isinstance(paint.get("nodes"), list)
                        ):
                            raise ValueError(
                                "Missing matching native paint calibration"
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
            (output / f"{mode}-results.json").write_text(
                json.dumps(records, indent=2) + "\n", encoding="utf-8"
            )
    counts = collections.Counter(
        (r["variant"], r.get("status", "invalid")) for r in records
    )
    print(
        json.dumps(
            {
                "scope": f"Native Windows paired {mode} workloads; same runtime, unchanged retention assertion, concurrency control {os.environ['BN_JIT_CONCURRENCY_CONTROL']}",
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
