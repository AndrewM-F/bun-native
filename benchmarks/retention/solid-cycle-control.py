"""Release the lifecycle driver's disposed fixture reference as a control."""

import hashlib
import json
import sys
from pathlib import Path

EXPECTED = "b456eb567b92c560b1f6bcc947d67a35652b4e98f84227242647636a28b8b18e"
CHANGES = (
    (
        b"        const view = await mount(window, initial)\n",
        b"        let view = await mount(window, initial)\n",
    ),
    (
        b"        return view.probes\n",
        b"        const disposedProbes = view.probes\n        view = undefined!\n        return disposedProbes\n",
    ),
)


def transform(data):
    if hashlib.sha256(data).hexdigest() != EXPECTED:
        raise ValueError("Unexpected lifecycle workload")
    for before, after in CHANGES:
        if data.count(before) != 1:
            raise ValueError("Unexpected lifecycle control marker")
        data = data.replace(before, after)
    return data


def main():
    source, output = map(Path, sys.argv[1:3])
    after = transform(source.read_bytes())
    source.write_bytes(after)
    output.write_text(
        json.dumps(
            {
                "sourceSha256": EXPECTED,
                "candidateSha256": hashlib.sha256(after).hexdigest(),
                "scope": "Release lifecycle fixture reference after disposal; same probes and checkpoints",
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
