"""Add trace phase identities to an otherwise unchanged diagnostic workload."""

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    "react_control", HERE / "react-dispatch-control.py"
)
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


def prepare(source, omit):
    source = CONTROL.first_observation_workload(source, omit)
    return CONTROL.phase_marked_workload(source)


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("original", "omit-first"):
        raise ValueError("Expected mode, workload input and output")
    source = Path(sys.argv[2]).read_text(encoding="utf-8")
    Path(sys.argv[3]).write_text(
        prepare(source, sys.argv[1] == "omit-first"), encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    main()
