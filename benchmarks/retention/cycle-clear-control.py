"""Apply exactly one disposable cycle-local change on a runner checkout."""

import sys
from pathlib import Path


def transform(source):
    before = "        const view = await mount(window, initial)\n"
    after = (
        "        let view: MeasuredView | undefined = await mount(window, initial)\n"
    )
    old_return = "        return view.probes\n"
    new_return = "        const disposedProbes = view.probes\n        view = undefined\n        return disposedProbes\n"
    if source.count(before) != 1 or source.count(old_return) != 1:
        raise ValueError("Unexpected benchmark source; refusing transformation")
    return source.replace(before, after).replace(old_return, new_return)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise ValueError("Expected the disposable runner checkout")
    path = Path(sys.argv[1]).resolve(strict=True) / "benchmarks/solid/workload.ts"
    source = path.read_bytes().decode("utf-8")
    path.write_bytes(transform(source).encode("utf-8"))
