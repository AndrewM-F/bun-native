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
    if len(sys.argv) != 2:
        raise ValueError("Expected trace directory")
    PAIRS.inspect_native_trace(Path(sys.argv[1]), canary=True)
