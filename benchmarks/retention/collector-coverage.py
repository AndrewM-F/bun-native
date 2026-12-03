"""Report whether bounded trace records mention an explicitly held JSC cell.

This intentionally instrumented control is not a benchmark. A match is not a
root attribution; absence does not prove the cell was unmarked or unowned.
"""

import argparse
import collections
import json
import re
import struct
from pathlib import Path


def inspect(
    report,
    directory,
    mode,
    revision,
    weak_refs=False,
    root_callers=False,
    parent_stacks=False,
    fast_edges=False,
):
    if fast_edges and parent_stacks:
        raise ValueError("Fast edge and parent stack modes are separate")
    if fast_edges and not root_callers:
        raise ValueError("Fast edge tracing requires root caller tracing")
    if parent_stacks and not root_callers:
        raise ValueError("Parent stack tracing requires root caller tracing")
    if root_callers and not weak_refs:
        raise ValueError("Root caller tracing requires WeakRef tracing")
    if (
        report.get("mode") != mode
        or report.get("revision") != revision
        or type(report.get("pid")) is not int
        or report["pid"] <= 0
        or not isinstance(report.get("before"), str)
        or not re.fullmatch(r"0x[1-9a-f][0-9a-f]*", report["before"])
        or report.get("after") != report["before"]
    ):
        raise ValueError("Invalid positive-control identity or address")
    address = int(report["before"], 16)
    weak_address = report.get("weakAddress")
    if weak_refs and (
        not isinstance(weak_address, str)
        or not re.fullmatch(r"0x[1-9a-f][0-9a-f]*", weak_address)
    ):
        raise ValueError("Invalid WeakRef positive-control address")
    weak_identity = int(weak_address, 16) if weak_refs else None
    edge_owner = report.get("edgeOwnerAddress")
    edge_targets = report.get("edgeTargets")
    if fast_edges and (
        not isinstance(edge_owner, str)
        or not re.fullmatch(r"0x[1-9a-f][0-9a-f]*", edge_owner)
        or not isinstance(edge_targets, list)
        or len(edge_targets) != 64
        or any(
            not isinstance(x, str) or not re.fullmatch(r"0x[1-9a-f][0-9a-f]*", x)
            for x in edge_targets
        )
        or len(set(edge_targets)) != len(edge_targets)
    ):
        raise ValueError("Invalid fast-edge positive-control identities")
    edge_owner_id = int(edge_owner, 16) if fast_edges else None
    edge_target_ids = {int(x, 16) for x in edge_targets} if fast_edges else set()
    observed_children = set()
    files = sorted(directory.glob("bn-gc-*.bin"))
    if not files:
        raise ValueError("No collector trace files")
    epochs = set()
    results = []
    for path in files:
        match = re.fullmatch(r"bn-gc-(\d+)-(\d+)\.bin", path.name)
        if not match or int(match[1]) != report["pid"]:
            raise ValueError("Trace does not belong to the positive-control process")
        data = path.read_bytes()
        if len(data) < 40:
            raise ValueError("Truncated collector trace")
        magic, version, stride, epoch, attempted, written = struct.unpack_from(
            "<8sIIQQQ", data
        )
        if (
            (magic, version, stride) != (b"BNGCTRC1", 1, 24)
            or epoch != int(match[2])
            or not epoch
            or epoch in epochs
            or not written
            or attempted != written
            or len(data) != 40 + 24 * written
        ):
            raise ValueError("Invalid, duplicate or overflowed collector trace")
        epochs.add(epoch)
        hits = collections.Counter()
        kinds = collections.Counter()
        allowed_kinds = (
            set(range(1, 18)) | {21}
            if fast_edges
            else range(
                1,
                21
                if parent_stacks
                else 18
                if root_callers
                else 16
                if weak_refs
                else 14,
            )
        )
        for source, target, kind, reserved in struct.iter_unpack(
            "<QQII", memoryview(data)[40:]
        ):
            if (
                not target
                or kind not in allowed_kinds
                or reserved
                or (kind in (14, 15, 16, 17, 18, 19, 20) and not source)
            ):
                raise ValueError("Malformed collector trace record")
            kinds[kind] += 1
            if kind == 21 and source == edge_owner_id and target in edge_target_ids:
                observed_children.add(target)
            if source == address:
                hits[("source", kind)] += 1
            if target == address:
                hits[("target", kind)] += 1
            if (
                weak_refs
                and source == weak_identity
                and target == address
                and kind in (14, 15)
            ):
                hits[("weakref-target", kind)] += 1
        results.append(
            {
                "file": path.name,
                "epoch": epoch,
                "records": written,
                "kinds": dict(sorted(kinds.items())),
                "addressMentions": [
                    {"position": position, "kind": kind, "count": count}
                    for (position, kind), count in sorted(hits.items())
                ],
            }
        )
    return {
        "mode": mode,
        "revision": revision,
        "pid": report["pid"],
        "address": report["before"],
        "fastEdgeObserved": any(
            mention["position"] == "target" and mention["kind"] == 21
            for result in results
            for mention in result["addressMentions"]
        )
        if fast_edges
        else None,
        "ownedFastEdgeTargetsObserved": len(observed_children) if fast_edges else None,
        "weakRefObserved": any(
            mention["position"] == "weakref-target" and mention["kind"] in (14, 15)
            for result in results
            for mention in result["addressMentions"]
        )
        if weak_refs
        else None,
        "observed": any(
            (mention["position"] == "target" and mention["kind"] in (1, 2, 3, 4))
            or (mention["position"] == "source" and mention["kind"] in (2, 3))
            or (fast_edges and mention["kind"] == 21)
            for result in results
            for mention in result["addressMentions"]
        ),
        "scope": "Positive target address before collection; a cell mention is not root attribution and absence is not proof of no marking.",
        "epochs": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("traces", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", required=True, choices=("development", "aot"))
    parser.add_argument("--revision", required=True)
    parser.add_argument("--weak-refs", action="store_true")
    parser.add_argument("--root-callers", action="store_true")
    parser.add_argument("--parent-stacks", action="store_true")
    parser.add_argument("--fast-edges", action="store_true")
    args = parser.parse_args()
    result = inspect(
        json.loads(args.report.read_text()),
        args.traces,
        args.mode,
        args.revision,
        args.weak_refs,
        args.root_callers,
        args.parent_stacks,
        args.fast_edges,
    )
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
