"""Bounded Windows-only source-matched guard and code-layout controls."""

import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES = ("depth1", "depth8", "depth32", "nonleaf", "reorder")
EXPECTED_TREE = "eeb21b07d3756f4ed76c4a82805ffb51dae0b36ec23e912f1eb132472e24dfb9"
EXPECTED_FIXTURE = "782018c4412e7437326fa666c52909eff5b0b115c333ec8ea86b2f50162d8fe9"
GUARD = "if child_id == parent_id || !child.children.is_empty() {"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command, env=None, timeout=900):
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        check=False,
        timeout=timeout,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        print(result.stdout, file=sys.stderr)
        print(result.stderr, file=sys.stderr)
        raise subprocess.CalledProcessError(result.returncode, command)
    return result.stdout


def parse(output):
    rows = {case: {} for case in CASES}
    for line in output.splitlines():
        name, trial, nanos = line.split(",")
        trial, nanos = int(trial), int(nanos)
        if (
            name not in rows
            or trial not in range(5, 35)
            or nanos <= 0
            or trial in rows[name]
        ):
            raise ValueError("Invalid or duplicate preflight sample")
        rows[name][trial] = nanos
    if any(set(samples) != set(range(5, 35)) for samples in rows.values()):
        raise ValueError("Incomplete preflight samples")
    return {name: [samples[i] for i in range(5, 35)] for name, samples in rows.items()}


def compare(base, candidate, mode, output):
    same = sha(base) == sha(candidate)
    if same != (mode == "same_binary"):
        raise ValueError(f"Unexpected binary identity for {mode}")
    result = {
        "mode": mode,
        "baselineSha256": sha(base),
        "candidateSha256": sha(candidate),
        "pairs": [],
    }
    for trial in range(25):
        order = [("baseline", base), ("candidate", candidate)]
        if trial % 2:
            order.reverse()
        pair = {"trial": trial, "order": [name for name, _ in order]}
        for name, binary in order:
            pair[name] = parse(run([str(binary)], timeout=60))
        result["pairs"].append(pair)
        output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    result["medianRatios"] = {
        case: statistics.median(
            statistics.median(pair["candidate"][case])
            / statistics.median(pair["baseline"][case])
            for pair in result["pairs"]
        )
        for case in CASES
    }
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


def main():
    if sys.platform != "win32" or len(sys.argv) != 2:
        raise ValueError("Expected Windows and a new absolute output directory")
    output = Path(sys.argv[1])
    if not output.is_absolute() or output.exists():
        raise ValueError("Output must be a new absolute directory")
    output.mkdir(parents=True)
    tree = ROOT / "native/protocol/src/tree.rs"
    fixture = ROOT / "benchmarks/protocol/leaf-ancestor-diagnostic.rs"
    example = ROOT / "native/protocol/examples/leaf_ancestor_perf.rs"
    if (
        sha(tree) != EXPECTED_TREE
        or sha(fixture) != EXPECTED_FIXTURE
        or example.exists()
    ):
        raise ValueError("Unexpected source, fixture, or pre-existing example")
    original = tree.read_bytes()
    text = original.decode("utf-8")
    if text.count(GUARD) != 1:
        raise ValueError("Guard must match exactly once")
    metadata = {
        "head": run(["git", "rev-parse", "HEAD"]).strip(),
        "baselineTree": sha(tree),
        "fixture": sha(fixture),
        "rustc": run(["rustc", "--version", "--verbose"]),
        "cargo": run(["cargo", "--version"]),
        "platform": platform.platform(),
        "cpu": platform.processor(),
        "scope": "in-process preflight, not IPC or presentation",
        "codegenUnits": [1, 4, 16],
        "binaries": {},
    }
    example.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(fixture, example)
    binaries = {}
    try:
        for variant in ("guarded", "unconditional"):
            if variant == "unconditional":
                # The enclosing block remains: only the branch condition changes.
                tree.write_bytes(original.replace(GUARD.encode(), b"if true {", 1))
                metadata["candidateTree"] = sha(tree)
            run(["cargo", "test", "--locked", "-p", "bun-native-protocol"])
            for units in (1, 4, 16):
                env = dict(
                    os.environ,
                    CARGO_PROFILE_RELEASE_CODEGEN_UNITS=str(units),
                    CARGO_TARGET_DIR=str(output / f"target-{variant}-{units}"),
                )
                run(
                    [
                        "cargo",
                        "build",
                        "--locked",
                        "--release",
                        "-p",
                        "bun-native-protocol",
                        "--example",
                        "leaf_ancestor_perf",
                    ],
                    env=env,
                )
                binary = output / f"{variant}-{units}.exe"
                shutil.copyfile(
                    Path(env["CARGO_TARGET_DIR"])
                    / "release/examples/leaf_ancestor_perf.exe",
                    binary,
                )
                binaries[variant, units] = binary
                metadata["binaries"][f"{variant}-{units}"] = sha(binary)
        (output / "metadata.json").write_text(
            json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
        )
        for units in (1, 4, 16):
            baseline = binaries["guarded", units]
            compare(baseline, baseline, "same_binary", output / f"aa-{units}.json")
            compare(
                baseline,
                binaries["unconditional", units],
                "guard_effect",
                output / f"ab-{units}.json",
            )
        for units in (4, 16):
            compare(
                binaries["guarded", 1],
                binaries["guarded", units],
                "same_source_layout",
                output / f"layout-{units}.json",
            )
    finally:
        tree.write_bytes(original)
        example.unlink(missing_ok=True)
        for target in output.glob("target-*"):
            shutil.rmtree(target)


if __name__ == "__main__":
    main()
