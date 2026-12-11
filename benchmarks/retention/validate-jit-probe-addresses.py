"""Validate diagnostic survivor addresses and explicit-GC phase identities.

An address observed after a checkpoint is not by itself a root path, and an
untraced automatic GC or instrumentation-induced timing change remains possible.
"""

import json
import re
import sys
from pathlib import Path


def validate(observation: dict, trace_dir: Path | None) -> None:
    for prefix, reachable in (("first", "firstReachable"), ("still", "stillReachable")):
        indices = observation.get(reachable)
        addresses = observation.get(prefix + "Addresses")
        if not isinstance(indices, list) or not isinstance(addresses, dict):
            raise TypeError("Missing diagnostic observation or addresses")
        if any(type(index) is not int or index < 0 for index in indices):
            raise ValueError("Malformed reachable probe index")
        if set(addresses) != {str(index) for index in indices} or len(indices) != len(
            set(indices)
        ):
            raise ValueError("Address and reachable probe identities disagree")
        if any(
            not isinstance(value, str)
            or not re.fullmatch(r"0x[0-9a-f]+", value)
            or int(value, 16) == 0
            for value in addresses.values()
        ):
            raise ValueError("Malformed observed cell address")
    omitted = observation.get("firstObservationOmitted")
    if type(omitted) is not bool:
        raise TypeError("Missing first-observation mode")
    if omitted and observation["firstReachable"]:
        raise ValueError("Omitted observation reported reachable probes")
    first_files = observation.get("firstObservationTraceFiles")
    second_files = observation.get("secondObservationTraceFiles")
    if not isinstance(first_files, list) or not isinstance(second_files, list):
        raise TypeError("Missing observation trace identities")
    if trace_dir is None:
        if first_files or second_files:
            raise ValueError("Untraced baseline reported trace files")
        return
    phases = [
        json.loads(line)
        for line in (trace_dir / "phases.jsonl").read_text().splitlines()
    ]
    labels = [
        "mounted view after 20 warmup updates",
        "view disposed; timing arrays retained",
        "first retention checkpoint",
        "all views disposed; collection after a core queue fence and timer turn; timing/WeakRef instrumentation retained",
    ]
    if [phase.get("phase") for phase in phases] != labels:
        raise ValueError("Unexpected checkpoint phases")
    # Omit-first intentionally performs no first observation.
    expected_first = [] if omitted else phases[2].get("files")
    if first_files != expected_first or second_files != phases[3].get("files"):
        raise ValueError("Explicit GC traces changed before observation")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(
            "usage: validate-jit-probe-addresses.py REPORT TRACE_DIRECTORY"
        )
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
    validate(report["retentionObservation"], Path(sys.argv[2]))
