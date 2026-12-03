"""Prepare a diagnostic-only Solid fixture reference-release control."""

import hashlib
import json
import sys
from pathlib import Path

EXPECTED = "ffa87a9e3f09fc2744d9a678fac09a51278e890b90d0192a91e7b6aa305d3704"
CHANGES = (
    (b"  const listener = () => {\n", b"  let listener: () => void = () => {\n"),
    (b"  const view = render(\n", b"  let view = render(\n"),
    (
        b"  await view.ready\n  return {\n",
        (
            b"  let disposedMutations: typeof view.diagnostics.mutations | undefined\n"
            b"  let disposal: Promise<void> | undefined\n"
            b"  await view.ready\n  return {\n"
        ),
    ),
    (
        b"    dispose: () => view.dispose(),\n",
        (
            b"    dispose() {\n"
            b"      if (!disposal)\n"
            b"        disposal = (async () => {\n"
            b"          await view.dispose()\n"
            b"          disposedMutations = { ...view.diagnostics.mutations }\n"
            b"          view = undefined!\n"
            b"          listener = undefined!\n"
            b"          content = undefined!\n"
            b"        })()\n"
            b"      return disposal\n"
            b"    },\n"
        ),
    ),
    (
        b"      mutations: { ...view.diagnostics.mutations },\n",
        b"      mutations: { ...(disposedMutations ?? view.diagnostics.mutations) },\n",
    ),
)


def transform(data):
    if hashlib.sha256(data).hexdigest() != EXPECTED:
        raise ValueError("Unexpected Solid fixture for reference-release control")
    for before, after in CHANGES:
        if data.count(before) != 1:
            raise ValueError("Unexpected Solid fixture control marker")
        data = data.replace(before, after)
    return data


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
                "scope": "Diagnostic release of fixture-owned references; same probes and retention assertions",
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
