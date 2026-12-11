"""Join numeric plan hashes with names from a separate, source-matched log run.

The log run is perturbed and its addresses are never joined across processes.
Hash collisions, incomplete trace coverage and conditional plan visits remain.
"""

import importlib.util
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("jit_hash", HERE / "analyze-jit-hash.py")
hash_trace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hash_trace)


def source_hashes(path: Path) -> list[str]:
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list) or len(rows) != 3:
        raise ValueError("expected workload, fixture and bundled module hashes")
    hashes = [row["Hash"].lower() for row in rows]
    if any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes):
        raise ValueError("invalid source digest")
    return hashes


def correlate(log_root: Path, hash_root: Path, variant: str) -> dict:
    if variant not in ("original", "omit-first"):
        raise ValueError("unexpected fixture")
    if source_hashes(log_root / f"{variant}-hashes.json") != source_hashes(
        hash_root / f"{variant}-hashes.json"
    ):
        raise ValueError("fixture or bundled source differs between experiments")
    labels = defaultdict(set)
    log_dir = log_root / f"{variant}-baseline-vs-trace"
    for output in log_dir.glob("ab-*-candidate/output.log"):
        text = output.read_text(encoding="utf-8", errors="replace")
        for name, digest in re.findall(
            r"DFG\(Driver\) compiling ([^#:\r\n]+)#([A-Za-z0-9]{6}):\[", text
        ):
            labels[digest].add(name)
    if not labels:
        raise ValueError("compilation log produced no function identities")
    counts = Counter()
    matches = []
    for trial in sorted(
        (hash_root / f"{variant}-baseline-vs-trace").glob("ab-*-candidate")
    ):
        result = json.loads((trial / "result.json").read_text(encoding="utf-8-sig"))
        observation = result["retentionObservation"]
        survivors = observation["stillAddresses"]
        files = observation["secondObservationTraceFiles"]
        counts["trials"] += 1
        counts[f"status_{result['status']}"] += 1
        second_epoch = [
            name for name in files if re.fullmatch(r"bn-gc-\d+-4\.bin", name)
        ]
        if len(second_epoch) != 1:
            raise ValueError("missing or ambiguous second observation trace")
        trace = hash_trace.analyze(trial / "collector-trace" / second_epoch[0])
        if trace["epoch"] != 4:
            raise ValueError("second observation trace has the wrong epoch")
        for index, address in survivors.items():
            for plan in trace["plans"]:
                if address not in plan["values"]:
                    continue
                for block in plan["blocks"]:
                    counts["direct_conditional_paths"] += 1
                    for digest in block["hashes"]:
                        names = sorted(labels[digest])
                        matches.append(
                            {
                                "trial": trial.name,
                                "probe": int(index),
                                "plan": plan["plan"],
                                "codeBlock": block["address"],
                                "hash": digest,
                                "namesFromSeparateLog": names,
                            }
                        )
    return {
        "scope": "conditional same-collection plan values; names are source-hash matches from a perturbed separate run, not proof of a unique GC root",
        "sourceHashes": source_hashes(hash_root / f"{variant}-hashes.json"),
        "counts": dict(counts),
        "matches": matches,
    }


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(
            "usage: correlate-jit-hashes.py LOG_RUN HASH_RUN original|omit-first"
        )
    print(
        json.dumps(
            correlate(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]), indent=2
        )
    )
