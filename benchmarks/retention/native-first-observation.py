"""Prepare native-only controls; never change the production assertion."""

import sys
from pathlib import Path


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError("Expected exactly one diagnostic marker")
    return source.replace(before, after, 1)


def omit_first(source):
    before = (
        "      const firstReachable = probes.flatMap((probe, index) =>\n"
        "        probe.deref() === undefined ? [] : [index]\n"
        "      )\n"
    )
    return replace_once(source, before, "      const firstReachable: number[] = []\n")


def empty_iteration(source):
    before = (
        "      const firstReachable = probes.flatMap((probe, index) =>\n"
        "        probe.deref() === undefined ? [] : [index]\n"
        "      )\n"
    )
    return replace_once(
        source,
        before,
        "      const firstReachable: number[] = probes.flatMap(() => [])\n",
    )


def traversal_control(source, expression):
    before = (
        "      const firstReachable = probes.flatMap((probe, index) =>\n"
        "        probe.deref() === undefined ? [] : [index]\n"
        "      )\n"
    )
    return replace_once(
        source,
        before,
        f"      {expression}\n      const firstReachable: number[] = []\n",
    )


def visit_only(source):
    return traversal_control(source, "probes.forEach(() => undefined)")


def allocate_only(source):
    return traversal_control(source, "Array.from({ length: probes.length }, () => [])")


def pin_solid_root(source):
    before = "  await view.ready\n"
    return replace_once(
        source,
        before,
        before
        + "  ;(globalThis as unknown as { __retentionControlPin?: object }).__retentionControlPin = view\n",
    )


def pin_listener(source):
    before = "  if (!content.current) throw new Error('React content ref was not attached at native readiness')\n"
    return replace_once(
        source,
        before,
        before
        + "  ;(globalThis as unknown as { __retentionControlPin?: object }).__retentionControlPin = listener\n",
    )


def time_first_gc(source):
    before = "      Bun.gc(true)\n      const firstReachable = probes.flatMap"
    after = (
        "      const firstRetentionGcStarted = performance.now()\n"
        "      Bun.gc(true)\n"
        "      result['firstRetentionGcMs'] = performance.now() - firstRetentionGcStarted\n"
        "      const firstReachable = probes.flatMap"
    )
    return replace_once(source, before, after)


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in (
        "omit-first",
        "empty-iteration",
        "visit-only",
        "allocate-only",
        "pin-listener",
        "pin-solid-root",
        "time-first-gc",
    ):
        raise ValueError("Expected mode, source and output")
    source = Path(sys.argv[2]).read_text(encoding="utf-8")
    output = {
        "omit-first": omit_first,
        "empty-iteration": empty_iteration,
        "visit-only": visit_only,
        "allocate-only": allocate_only,
        "pin-listener": pin_listener,
        "pin-solid-root": pin_solid_root,
        "time-first-gc": time_first_gc,
    }[sys.argv[1]](source)
    Path(sys.argv[3]).write_text(output, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
