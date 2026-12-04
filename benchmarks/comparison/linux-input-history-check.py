"""Reject incomplete historical input blocks before summarizing their raw samples."""

import hashlib
import json
import math
import statistics
import sys
from pathlib import Path

COMMITS = (
    "d67794d1bde2eeb3621f2cd1f96d1379ea87a400",
    "df31d170925cb51a1c78ba9acda53e1d6a686cd0",
    "df31d170925cb51a1c78ba9acda53e1d6a686cd0",
    "d67794d1bde2eeb3621f2cd1f96d1379ea87a400",
    "d67794d1bde2eeb3621f2cd1f96d1379ea87a400",
    "df31d170925cb51a1c78ba9acda53e1d6a686cd0",
    "df31d170925cb51a1c78ba9acda53e1d6a686cd0",
    "d67794d1bde2eeb3621f2cd1f96d1379ea87a400",
)
HOSTS = ("base", "suspect", "base", "suspect", "suspect", "base", "suspect", "base")
REVISIONS = {
    "d67794d1bde2eeb3621f2cd1f96d1379ea87a400": "b1007f1177fd402fae67387b8548cae5ae9b5707",
    "df31d170925cb51a1c78ba9acda53e1d6a686cd0": "eb788fcfeac80f6e701a25086672237775e02fe3",
}


def paint_identity(value):
    renderer = {
        key: item
        for key, item in value["renderer"].items()
        if key not in ("nonce", "time") and not key.endswith(("_ms", "Ms"))
    }
    nodes = value["paint"]["nodes"]
    if not renderer or not isinstance(nodes, list):
        raise ValueError("paint calibration lacks renderer identity or nodes")
    return renderer, nodes


def check(root, specs=None):
    blocks = []
    paints = None
    target = None
    hosts = {}
    if specs is None:
        specs = [
            {
                "commit": commit,
                "host": HOSTS[index],
                "revision": REVISIONS[commit],
                "dirty": False,
            }
            for index, commit in enumerate(COMMITS)
        ]
    if not specs:
        raise ValueError("comparison has no blocks")
    for index, spec in enumerate(specs):
        commit = spec["commit"]
        directory = root / f"block-{index}"
        if (root / f"block-{index}.exit").read_text().strip() != "0":
            raise ValueError(f"block {index} exited unsuccessfully")
        report = json.loads((directory / "comparison.json").read_text())
        if (
            report["status"] != "passed"
            or report["source"]["commit"] != commit
            or report["source"]["dirty"] is not spec["dirty"]
            or report["toolchain"]["bunRevision"] != spec["revision"]
        ):
            raise ValueError(f"block {index} failed or has the wrong source")
        if target is None:
            target = report["target"]
        elif report["target"] != target:
            raise ValueError(f"block {index} changed its runner environment")
        if any(item["status"] != "passed" for item in report["launches"]):
            raise ValueError(f"block {index} contains a failed launch")
        host = report["nativeHost"]["sha256"]
        host_source = spec["host"]
        if host_source in hosts and hosts[host_source] != host:
            raise ValueError(f"block {index} changed its native host")
        hosts[host_source] = host
        aot = report["builds"]["core"]["aot"]
        artifact = directory / "core" / "application"
        with artifact.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if (
            digest != aot["sha256"]
            or not aot["inspection"]["hasCompiledProgram"]
            or aot["runtimeFeatures"]["jit"] != "unused"
        ):
            raise ValueError(f"block {index} did not run inspected JIT-unused AOT")
        calibration = report["calibrations"]
        if len(calibration) != 2 or {
            (item["adapter"], item["mode"]) for item in calibration
        } != {("core", "development"), ("core", "aot")}:
            raise ValueError(f"block {index} lacks both paint calibrations")
        for item in calibration:
            value = (paint_identity(item["initial"]), paint_identity(item["final"]))
            if paints is None:
                paints = value
            elif value != paints:
                raise ValueError(f"block {index} did not paint the same tree")
        input_launches = report["inputLaunches"]
        summary = {}
        for mode in ("development", "aot"):
            runs = [item for item in report["launches"] if item["mode"] == mode]
            if len(runs) != 4 or sum(item["warmup"] is True for item in runs) != 1:
                raise ValueError(f"block {index} has incomplete {mode} launches")
            if {item["trial"] for item in runs if not item["warmup"]} != {1, 2, 3}:
                raise ValueError(f"block {index} has incorrect {mode} trial identities")
            samples = [item for item in input_launches if item["mode"] == mode]
            if (
                len(samples) != 15
                or {item["trial"] for item in samples} != set(range(1, 16))
                or any(
                    item["status"] != "passed"
                    or not isinstance(
                        item["commandStartToPaintObservedMs"], (int, float)
                    )
                    or not math.isfinite(item["commandStartToPaintObservedMs"])
                    or item["commandStartToPaintObservedMs"] < 0
                    for item in samples
                )
            ):
                raise ValueError(f"block {index} has incomplete {mode} input")
            summary[mode] = [item["commandStartToPaintObservedMs"] for item in samples]
        if (
            len(input_launches) != 30
            or len(report["launches"]) != 8
            or any(
                item["adapter"] != "core"
                for item in input_launches + report["launches"]
            )
        ):
            raise ValueError(f"block {index} has unexpected launches")
        blocks.append(
            {
                "index": index,
                "commit": commit,
                "host": host_source,
                "samples_ms": summary,
            }
        )
    if len(set(hosts.values())) != len(hosts):
        raise ValueError("comparison variants did not use distinct native hosts")
    return {
        "blocks": blocks,
        "block_medians_ms": [
            {
                mode: statistics.median(samples)
                for mode, samples in block["samples_ms"].items()
            }
            for block in blocks
        ],
        "scope": "driver command start to observed native paint; not physical presentation",
    }


if __name__ == "__main__":
    result = check(Path(sys.argv[1]))
    print(json.dumps(result, indent=2, allow_nan=False))
