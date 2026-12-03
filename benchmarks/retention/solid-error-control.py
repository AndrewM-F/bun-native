"""Prepare a diagnostic-only Solid error-handler release on pinned source."""

import hashlib
import json
import sys
from pathlib import Path

EXPECTED = "6395762b787d7929cf616b083d91b171df14e756196f33cf8195391049f2ce55"
BEFORE = b"        onCleanup(dispose)\n"
AFTER = (
    b"        let reportFailure: ((cause: unknown) => void) | undefined = fail\n"
    b"        onCleanup(() => { reportFailure = undefined; dispose() })\n"
)
OLD_CALL = b"            if (mounted) fail(cause)\n"
NEW_CALL = b"            if (mounted) reportFailure?.(cause)\n"


def transform(data):
    if (
        hashlib.sha256(data).hexdigest() != EXPECTED
        or data.count(BEFORE) != 1
        or data.count(OLD_CALL) != 1
    ):
        raise ValueError("Unexpected Solid source for error-handler control")
    return data.replace(BEFORE, AFTER).replace(OLD_CALL, NEW_CALL)


def main():
    source = Path(sys.argv[1])
    output = Path(sys.argv[2])
    after = transform(source.read_bytes())
    source.write_bytes(after)
    output.write_text(
        json.dumps(
            {
                "sourceSha256": EXPECTED,
                "candidateSha256": hashlib.sha256(after).hexdigest(),
                "scope": "Diagnostic error-handler release only; unchanged workload and retention assertions",
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
