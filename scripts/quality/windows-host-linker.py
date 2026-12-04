"""Extract the actual host linker from a private rustc linker trace."""

import json
import ntpath
import re
import sys
from pathlib import Path

QUOTED = re.compile(r'"(?:\\.|[^"\\])*"')
HOST = re.compile(r"bun[-_]native[-_]host(?:-[0-9a-f]+)?\.exe", re.IGNORECASE)


def host_linker(trace: str) -> str:
    matches = []
    for line in trace.splitlines():
        if "rustc_codegen_ssa::back::link" not in line or not HOST.search(line):
            continue
        if not re.search(r"[/\-]out:", line, re.IGNORECASE):
            continue
        for token in QUOTED.finditer(line):
            # Command's environment assignments precede its program. A linker
            # appearing only as an argument is not the program Rust invoked.
            if token.start() > 0 and line[token.start() - 1] == "=":
                continue
            try:
                value = json.loads(token.group())
            except json.JSONDecodeError:
                break
            if ntpath.basename(value).lower() == "link.exe" and ntpath.isabs(value):
                matches.append(value)
            break
    if len(matches) != 1:
        raise ValueError(f"Expected one absolute host linker, found {len(matches)}")
    return matches[0]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: windows-host-linker.py PRIVATE_RUSTC_TRACE")
    print(host_linker(Path(sys.argv[1]).read_text(encoding="utf-8-sig")))
