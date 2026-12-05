"""Reject missing or overflowed traces from the pinned listener control."""

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    "native_pairs", HERE / "native-runtime-pairs.py"
)
PAIRS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PAIRS)

if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or (
        len(sys.argv) == 3
        and sys.argv[2] not in ("--callers", "--fast-edges", "--jit-plan-markers")
    ):
        raise ValueError(
            "Expected trace directory and optional --callers, --fast-edges or --jit-plan-markers"
        )
    callers = len(sys.argv) == 3
    fast = callers and sys.argv[2] in ("--fast-edges", "--jit-plan-markers")
    markers = callers and sys.argv[2] == "--jit-plan-markers"
    PAIRS.inspect_native_trace(
        Path(sys.argv[1]),
        canary=not callers,
        root_callers=callers,
        fast_edges=fast,
        jit_plan_markers=markers,
        require_jit_marker=markers,
    )
