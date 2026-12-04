"""Summarize every paired first-GC duration, including retention failures."""

import json
import math
import random
import statistics
import sys
from pathlib import Path


def summarize(root: Path, expected_pairs: int) -> dict:
    records = json.loads((root / "results.json").read_text())
    pairs = {}
    for record in records:
        if not record.get("valid") or record.get("comparison") != "ab":
            raise ValueError("Invalid or unexpected trial")
        number, label = record["pair"], record["label"]
        if label not in ("baseline", "candidate") or label in pairs.setdefault(
            number, {}
        ):
            raise ValueError("Duplicate or unexpected arm")
        report = json.loads(
            (root / f"ab-{number:02d}-{label}" / "result.json").read_text()
        )
        value = report.get("firstRetentionGcMs")
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
        ):
            raise ValueError("Missing or invalid first-GC duration")
        pairs[number][label] = {"ms": value, "status": report["status"]}
    if sorted(pairs) != list(range(expected_pairs)) or any(
        set(pair) != {"baseline", "candidate"} for pair in pairs.values()
    ):
        raise ValueError("Missing paired observations")
    rows = [
        {
            "pair": number,
            "baseline": pair["baseline"],
            "candidate": pair["candidate"],
            "differenceMs": pair["candidate"]["ms"] - pair["baseline"]["ms"],
        }
        for number, pair in sorted(pairs.items())
    ]
    differences = [row["differenceMs"] for row in rows]
    rng = random.Random(629)
    bootstrap = sorted(
        statistics.median(rng.choices(differences, k=len(differences)))
        for _ in range(5000)
    )
    return {
        "pairs": rows,
        "medianDifferenceMs": statistics.median(differences),
        "bootstrap95MedianDifferenceMs": [bootstrap[125], bootstrap[4874]],
    }


def analyze(root: Path) -> dict:
    return {
        "meaning": "Diagnostic timing of the first existing retention GC, not application presentation; instrumented fixture and A/A controls are retained. Every valid pair, including failures, is included.",
        "calibration": summarize(root / "calibration", 30),
        "full": summarize(root / "original-pairs", 100),
        "calibrationAA": summarize(root / "calibration-aa", 30),
        "fullAA": summarize(root / "original-aa", 100),
    }


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: analyze-first-gc-duration.py CONTROL_ROOT OUTPUT_JSON")
    Path(sys.argv[2]).write_text(
        json.dumps(analyze(Path(sys.argv[1])), indent=2) + "\n"
    )
