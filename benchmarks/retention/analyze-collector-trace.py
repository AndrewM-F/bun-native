"""Find paths recorded within one bounded GC trace.

Target addresses can come from a later snapshot and may have been reused. Trace
edges are incomplete and lack VM or thread identity. Slot tracing, when present,
records candidates but does not attribute them to threads. A missing path is not
proof of absence, and even a path does not establish a production root.
"""

import argparse
import collections
import importlib.util
import json
import struct
from pathlib import Path


def trace_paths(
    path,
    targets,
    scan_slots=False,
    scan_origins=False,
    clear_bounds=False,
    unwind=False,
    weak_refs=False,
    root_callers=False,
    parent_stacks=False,
    fast_edges=False,
    jit_plan_markers=False,
):
    if jit_plan_markers and not fast_edges:
        raise ValueError("JIT plan markers require fast-edge tracing")
    if fast_edges and parent_stacks:
        raise ValueError("Fast edge and parent stack modes are separate")
    if fast_edges and not root_callers:
        raise ValueError("Fast edge tracing requires root caller tracing")
    if parent_stacks and not root_callers:
        raise ValueError("Parent stack tracing requires root caller tracing")
    if root_callers and not weak_refs:
        raise ValueError("Root caller tracing requires WeakRef tracing")
    if weak_refs and not unwind:
        raise ValueError("WeakRef tracing requires unwind tracing")
    if unwind and not clear_bounds:
        raise ValueError("Unwind tracing requires clear-bound tracing")
    if clear_bounds and not scan_origins:
        raise ValueError("Clear-bound tracing requires origin tracing")
    if scan_origins and not scan_slots:
        raise ValueError("Origin tracing requires slot tracing")
    data = path.read_bytes()
    if len(data) < 40:
        raise ValueError("Truncated trace header")
    magic, version, stride, epoch, attempted, written = struct.unpack_from(
        "<8sIIQQQ", data
    )
    if (
        (magic, version, stride) != (b"BNGCTRC1", 1, 24)
        or not epoch
        or not written
        or attempted != written
        or len(data) != 40 + written * stride
    ):
        raise ValueError("Invalid or overflowed trace")
    roots = set()
    unattributed = collections.defaultdict(set)
    incoming = collections.defaultdict(set)
    slots = collections.defaultdict(set)
    spans = set()
    origins = collections.defaultdict(set)
    clear_ranges = set()
    frame_anchors = set()
    frames = set()
    frame_pcs = collections.defaultdict(set)
    frame_images = collections.defaultdict(set)
    weak_events = []
    caller_events = []
    stack_targets = {}
    stack_pcs = collections.defaultdict(list)
    pc_images = collections.defaultdict(set)
    kinds = set()
    allowed_kinds = (
        set(range(1, 18)) | {21}
        if fast_edges
        else set(range(1, 21))
        if parent_stacks
        else set(range(1, 18))
        if root_callers
        else {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15}
        if weak_refs
        else {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13}
        if unwind
        else {1, 2, 3, 4, 5, 6, 7, 8, 9, 10}
        if clear_bounds
        else {1, 2, 3, 4, 5, 6, 7, 8}
        if scan_origins
        else {1, 2, 3, 4, 5}
        if scan_slots
        else {1, 2, 3}
    )
    if jit_plan_markers:
        allowed_kinds |= {22, 23, 24}
        spec = importlib.util.spec_from_file_location(
            "jit_plan_markers", Path(__file__).with_name("analyze-jit-plan-markers.py")
        )
        marker_analysis = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(marker_analysis)
        marker_details = marker_analysis.analyze(data)
        conditional_plans = marker_details["blocks"]
        conditional_values = marker_details["conditionalValues"]
    else:
        conditional_plans = []
    for source, target, kind, reserved in struct.iter_unpack(
        "<QQII", memoryview(data)[40:]
    ):
        if not target or kind not in allowed_kinds or reserved:
            raise ValueError("Malformed trace record")
        kinds.add(kind)
        if kind == 1:
            roots.add(target)
        elif kind in (2, 3, 21):
            if source:
                incoming[target].add((source, kind))
            else:
                unattributed[target].add(kind)
        elif kind == 4:
            if not source:
                raise ValueError("Missing scan slot")
            slots[target].add(source)
        elif kind == 5:
            if not source or source >= target:
                raise ValueError("Invalid scanned span")
            spans.add((source, target))
        elif kind in (6, 7, 8):
            if not source or source == target:
                raise ValueError("Invalid origin span")
            origins[tuple(sorted((source, target)))].add(
                {
                    6: "conducting-stack",
                    7: "saved-registers",
                    8: "copied-thread-stacks",
                }[kind]
            )
        elif kind in (9, 10):
            if not source or source >= target:
                raise ValueError("Invalid clear range or frame anchor")
            (clear_ranges if kind == 9 else frame_anchors).add((source, target))
        elif kind == 11:
            if not source or source >= target:
                raise ValueError("Invalid unwind frame range")
            frames.add((source, target))
        elif kind in (12, 13):
            if not source:
                raise ValueError("Invalid unwind frame metadata")
            (frame_pcs if kind == 12 else frame_images)[source].add(target)
        elif kind in (14, 15):
            if not source:
                raise ValueError("Missing WeakRef identity")
            weak_events.append(
                {"weakRef": hex(source), "target": hex(target), "current": kind == 14}
            )
        elif kind in (16, 17):
            if not source:
                raise ValueError("Missing caller address")
            caller_events.append(
                {"pc": hex(source), "target": hex(target), "hidden": kind == 16}
            )
        elif kind == 18:
            if not source or source in stack_targets:
                raise ValueError("Invalid parent stack identity")
            stack_targets[source] = target
        elif kind == 19:
            if not source:
                raise ValueError("Missing parent stack identity")
            stack_pcs[source].append(target)
        elif kind == 20:
            if not source:
                raise ValueError("Missing parent stack PC")
            pc_images[source].add(target)
    expected = {1, 2, 3, 4, 5} if scan_slots else {1, 2, 3}
    if clear_bounds:
        expected |= {9, 10}
    if unwind:
        expected |= {12}
    if not expected.issubset(kinds) or (
        scan_origins and not kinds.intersection({6, 7, 8})
    ):
        raise ValueError("Trace lacks one or more requested event kinds")
    if parent_stacks and (
        set(stack_targets) != set(stack_pcs)
        or any(not any(pc in pc_images for pc in pcs) for pcs in stack_pcs.values())
    ):
        raise ValueError("Incomplete or unbound parent stack")
    paths = []
    for target in targets:
        queue = collections.deque([target])
        visited = {target}
        child = {}
        found = None
        unattributed_found = None
        while queue:
            node = queue.popleft()
            if node in unattributed and unattributed_found is None:
                unattributed_found = node
            if node in roots and found is None:
                found = node
            if found is not None and unattributed_found is not None:
                break
            for parent, kind in sorted(incoming[node]):
                if parent not in visited:
                    visited.add(parent)
                    child[parent] = (node, kind)
                    queue.append(parent)
        path_records = None
        if found is not None:
            root = {"address": hex(found), "event": "conservative-match"}
            if scan_slots:
                root["candidateSlots"] = [
                    {
                        "slot": hex(slot),
                        "candidateSpans": [
                            {
                                "start": hex(start),
                                "end": hex(end),
                                "originEvents": sorted(origins[(start, end)]),
                            }
                            if scan_origins
                            else [hex(start), hex(end)]
                            for start, end in sorted(spans)
                            if start <= slot < end
                        ],
                    }
                    for slot in sorted(slots[found])
                ]
                if clear_bounds:
                    for slot_record in root["candidateSlots"]:
                        slot = int(slot_record["slot"], 16)
                        slot_record["insideClearRanges"] = [
                            [hex(start), hex(end)]
                            for start, end in sorted(clear_ranges)
                            if start <= slot < end
                        ]
                        if unwind:
                            slot_record["candidateFrames"] = [
                                {
                                    "start": hex(start),
                                    "end": hex(end),
                                    "pcs": [hex(x) for x in sorted(frame_pcs[start])],
                                    "imageBases": [
                                        hex(x) for x in sorted(frame_images[start])
                                    ],
                                }
                                for start, end in sorted(frames)
                                if start <= slot < end
                            ]
            path_records = [root]
            while found != target:
                found, kind = child[found]
                path_records.append(
                    {
                        "address": hex(found),
                        "event": "hidden"
                        if kind == 2
                        else "fast"
                        if kind == 21
                        else "ordinary",
                    }
                )
        unattributed_path = None
        if unattributed_found is not None:
            node = unattributed_found
            unattributed_path = [
                {
                    "address": hex(node),
                    "event": "unattributed-append",
                    "kinds": sorted(unattributed[node]),
                }
            ]
            while node != target:
                node, kind = child[node]
                unattributed_path.append(
                    {
                        "address": hex(node),
                        "event": "hidden"
                        if kind == 2
                        else "fast"
                        if kind == 21
                        else "ordinary",
                    }
                )
        paths.append(
            {
                "target": hex(target),
                "path": path_records,
                "unattributedPath": unattributed_path,
            }
        )
    return {
        "file": str(path),
        "epoch": epoch,
        "records": written,
        "weakRefEvents": weak_events,
        "nullParentCallerEvents": caller_events,
        **(
            {
                "conditionalJitPlans": conditional_plans,
                "conditionalJitValues": conditional_values,
            }
            if jit_plan_markers
            else {}
        ),
        "parentStacks": [
            {
                "id": hex(identifier),
                "target": hex(target),
                "frames": [
                    {
                        "pc": hex(pc),
                        "imageBases": [hex(base) for base in sorted(pc_images[pc])],
                    }
                    for pc in stack_pcs[identifier]
                ],
            }
            for identifier, target in sorted(stack_targets.items())
            if target in targets
        ],
        "parentStacksFilteredToTargets": bool(parent_stacks),
        "paths": paths,
        "clearRanges": [[hex(a), hex(b)] for a, b in sorted(clear_ranges)],
        "frameAnchors": [[hex(a), hex(b)] for a, b in sorted(frame_anchors)],
        "unwindFrames": [
            {
                "start": hex(a),
                "end": hex(b),
                "pcs": [hex(x) for x in sorted(frame_pcs[a])],
                "imageBases": [hex(x) for x in sorted(frame_images[a])],
            }
            for a, b in sorted(frames)
        ],
        "unwindPcs": {
            hex(a): [hex(x) for x in sorted(v)] for a, v in sorted(frame_pcs.items())
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("target", nargs="+", type=lambda value: int(value, 0))
    parser.add_argument("--scan-slots", action="store_true")
    parser.add_argument("--scan-origins", action="store_true")
    parser.add_argument("--clear-bounds", action="store_true")
    parser.add_argument("--unwind", action="store_true")
    parser.add_argument("--weak-refs", action="store_true")
    parser.add_argument("--root-callers", action="store_true")
    parser.add_argument("--parent-stacks", action="store_true")
    parser.add_argument("--fast-edges", action="store_true")
    parser.add_argument("--jit-plan-markers", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            trace_paths(
                args.trace,
                args.target,
                scan_slots=args.scan_slots,
                scan_origins=args.scan_origins,
                clear_bounds=args.clear_bounds,
                unwind=args.unwind,
                weak_refs=args.weak_refs,
                root_callers=args.root_callers,
                parent_stacks=args.parent_stacks,
                fast_edges=args.fast_edges,
                jit_plan_markers=args.jit_plan_markers,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
