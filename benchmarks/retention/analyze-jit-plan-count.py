"""Analyze bounded plan-count traces without treating correlation as a root path."""

import json
import re
import sys
from pathlib import Path

TRACE = re.compile(r"BN_JIT_PLAN_COUNTS before=(\d+) after=(\d+)")


def checkpoint_counts(log: str) -> dict | None:
    counts = [(int(before), int(after)) for before, after in TRACE.findall(log)]
    # The unchanged bundled workload has four explicit full-GC calls in this
    # sequence: pre-update heap, post-update heap, then the two retention
    # checkpoints. Extra runtime calls make that mapping ambiguous.
    if len(counts) != 4:
        return None
    return {"first": counts[2], "second": counts[3]}


def analyze(root: Path) -> dict:
    rows = []
    for phase in ("calibration", "original-pairs"):
        results = json.loads((root / phase / "results.json").read_text())
        for record in results:
            if not record.get("valid"):
                raise ValueError(f"Invalid {phase} trial")
            if record.get("runtime") != "candidate":
                continue
            retention = record["retention"]
            if not all(
                isinstance(retention.get(key), list)
                for key in ("firstReachable", "stillReachable")
            ):
                raise ValueError("Missing checkpoint observations")
            name = f"{record['comparison']}-{record['pair']:02d}-{record['label']}"
            log = (root / phase / name / "output.log").read_text(errors="replace")
            rows.append(
                {
                    "phase": phase,
                    "pair": record["pair"],
                    "firstReachable": retention["firstReachable"],
                    "stillReachable": retention["stillReachable"],
                    "activePlansBeforeAfter": checkpoint_counts(log),
                }
            )
    return {
        "meaning": "Diagnostic only: source-visible call order maps counts only when exactly four traces occur. Counts and survivors do not identify a retaining path; logging can change timing and stack layout.",
        "unmapped": sum(row["activePlansBeforeAfter"] is None for row in rows),
        "observations": rows,
    }


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: analyze-jit-plan-count.py CONTROL_ROOT OUTPUT_JSON")
    Path(sys.argv[2]).write_text(
        json.dumps(analyze(Path(sys.argv[1])), indent=2) + "\n"
    )
