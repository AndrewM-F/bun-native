"""Instrument only the exact current canary's disposable collector sources."""

import importlib.util
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    "collector_trace", HERE / "instrument-collector.py"
)
TRACE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRACE)

SOURCES = {
    "roots": (
        "webkit-source/Source/JavaScriptCore/heap/ConservativeRoots.cpp",
        "14cdfdbaeab4ec68ff6dbc0b36c3729c669a0ea397497f4ff956a946b5d195f1",
    ),
    "visitor": (
        "webkit-source/Source/JavaScriptCore/heap/SlotVisitorInlines.h",
        "4d8bff93828c52d141a631f2c261a349b0c122b0aab81290262566d339ff901b",
    ),
    "bindings": (
        "bun-source/src/jsc/bindings/bindings.cpp",
        "03f34e487785f3434fea6bd1cb96a2ec56422205d0987537a2094b2d83f0c032",
    ),
    "declaration": (
        "webkit-source/Source/JavaScriptCore/heap/ConservativeRoots.h",
        "8eeb7811f90757a592c57fc6220e139ebabc95196f4c5c6985f63c9f50c460ab",
    ),
    "machine": (
        "webkit-source/Source/JavaScriptCore/heap/MachineStackMarker.cpp",
        "068866a50d240448155fa40f16779c35fd3903f5e3f9c9f9e5881585047fe9e0",
    ),
}


WEAK_SOURCE = (
    "webkit-source/Source/JavaScriptCore/runtime/JSWeakObjectRef.cpp",
    "75cf87f1f6986795288992a3e38ce152b658d91ff4d09137504414d031affad2",
)


def plan(root, callers=False):
    sources = {}
    for key, (relative, expected) in SOURCES.items():
        data = (root / relative).read_bytes()
        if TRACE.sha(data) != expected:
            raise ValueError(f"Unexpected canary collector source: {relative}")
        sources[key] = data
    roots, visitor, bindings = TRACE.transform(
        sources["roots"],
        sources["visitor"],
        sources["bindings"],
        normal_edges=True,
        scan_slots=True,
        modern=True,
    )
    declaration = TRACE.replace_once(
        sources["declaration"],
        b"TinyBloomFilter<uintptr_t> boxedWasmCalleeFilter, MarkHook&) WTF_REQUIRES_SHARED_CAPABILITY(markerWithWorldStoppedRole);",
        b"TinyBloomFilter<uintptr_t> boxedWasmCalleeFilter, MarkHook&, const void* = nullptr) WTF_REQUIRES_SHARED_CAPABILITY(markerWithWorldStoppedRole);",
    )
    machine = TRACE.transform_machine(sources["machine"])
    adjusted = dict(
        zip(SOURCES, (roots, visitor, bindings, declaration, machine), strict=True)
    )
    if callers:
        weak = (root / WEAK_SOURCE[0]).read_bytes()
        if TRACE.sha(weak) != WEAK_SOURCE[1]:
            raise ValueError("Unexpected canary WeakRef source")
        adjusted["visitor"] = TRACE.transform_null_parent_callers(visitor)
        adjusted["bindings"] = TRACE.transform_unwind(
            TRACE.transform_clear_bounds(bindings)
        )
        adjusted["weak"] = TRACE.transform_weak_refs(weak)
    return adjusted


def main():
    if (
        os.name != "nt"
        or os.environ.get("GITHUB_ACTIONS") != "true"
        or len(sys.argv) not in (2, 3)
        or (len(sys.argv) == 3 and sys.argv[2] != "--callers")
    ):
        raise ValueError(
            "Requires a disposable Windows Actions source checkout and manifest"
        )
    root = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    manifest = Path(sys.argv[1]).resolve()
    if (
        manifest.parent != Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        or manifest.exists()
    ):
        raise ValueError("Unexpected manifest path")
    callers = len(sys.argv) == 3
    adjusted = plan(root, callers=callers)
    source_paths = SOURCES | ({"weak": WEAK_SOURCE} if callers else {})
    header = root / "webkit-source/Source/JavaScriptCore/heap/BNCollectorTraceBuffer.h"
    if header.exists():
        raise ValueError("Trace header already exists")
    data = (HERE / "collector-trace-buffer.h").read_bytes()
    unwind_path = root / "bun-source/src/jsc/bindings/BNCollectorUnwind.h"
    unwind_data = (HERE / "collector-unwind.h").read_bytes() if callers else None
    if callers and unwind_path.exists():
        raise ValueError("Unwind header already exists")
    manifest.write_text(
        json.dumps(
            {
                "bun": "eb788fcfeac80f6e701a25086672237775e02fe3",
                "webkit": "0a29185701b5388b499ea9112f5003a3549e3423",
                "sources": {
                    name: {
                        "originalSha256": source_paths[name][1],
                        "adjustedSha256": TRACE.sha(value),
                    }
                    for name, value in adjusted.items()
                },
                "headerSha256": TRACE.sha(data),
                "eventKinds": list(range(1, 18)) if callers else list(range(1, 9)),
                "unwindHeaderSha256": TRACE.sha(unwind_data) if callers else None,
                "scope": "development conservative scan and optional caller trace; incomplete edges and overflow invalidate absence claims",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    header.write_bytes(data)
    if callers:
        unwind_path.write_bytes(unwind_data)
    for name, value in adjusted.items():
        (root / source_paths[name][0]).write_bytes(value)


if __name__ == "__main__":
    main()
