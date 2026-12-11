"""Record addresses at existing weak observations in a disposable workload.

Diagnostic only: address formatting and file reads change timing and may
perturb liveness. These observations are not proof of a collector root.
"""

import sys
from pathlib import Path


def replace_once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError("Unexpected workload source shape")
    return source.replace(old, new, 1)


def instrument(source: str, omit_first: bool) -> str:
    if (
        source.count("function markGcPhase(phase: string)") != 1
        or source.count("existsSync, readdirSync, readFileSync") != 1
    ):
        raise ValueError("Expected phase-marked diagnostic workload")
    source = replace_once(
        source,
        "import { writeRetentionEvidence } from './retention-evidence.ts'",
        "import { cellAddress, writeRetentionEvidence } from './retention-evidence.ts'",
    )
    source = replace_once(
        source,
        "      const firstReachable",
        "      const firstAddresses: Record<number, string> = {}\n"
        "      const stillAddresses: Record<number, string> = {}\n"
        "      const traceFilesAtObservation = () => {\n"
        "        const directory = process.env['BN_COLLECTOR_TRACE_DIR']\n"
        "        return directory ? readdirSync(directory).filter((name) => /^bn-gc-\\d+-\\d+\\.bin$/.test(name)).sort() : []\n"
        "      }\n"
        "      const firstReachable",
    )
    first = (
        "      const firstReachable = probes.flatMap((probe, index) =>\n"
        "        probe.deref() === undefined ? [] : [index]\n"
        "      )"
    )
    if omit_first:
        first = "      const firstReachable: number[] = []"
        source = replace_once(
            source,
            first,
            first + "\n      const firstObservationTraceFiles: string[] = []",
        )
    else:
        first_replacement = (
            "      const firstReachable = probes.flatMap((probe, index) => {\n"
            "        const value = probe.deref()\n"
            "        if (value === undefined) return []\n"
            "        firstAddresses[index] = cellAddress(value).address\n"
            "        return [index]\n"
            "      })\n"
            "      const firstObservationTraceFiles = traceFilesAtObservation()"
        )
        source = replace_once(source, first, first_replacement)
    second = (
        "      const stillReachable = probes.flatMap((probe, index) =>\n"
        "        probe.deref() === undefined ? [] : [index]\n"
        "      )"
    )
    second_replacement = (
        "      const stillReachable = probes.flatMap((probe, index) => {\n"
        "        const value = probe.deref()\n"
        "        if (value === undefined) return []\n"
        "        stillAddresses[index] = cellAddress(value).address\n"
        "        return [index]\n"
        "      })\n"
        "      const secondObservationTraceFiles = traceFilesAtObservation()"
    )
    source = replace_once(source, second, second_replacement)
    return replace_once(
        source,
        "        firstReachable,\n        stillReachable,\n        probesPerMount: 3,",
        "        firstReachable,\n        stillReachable,\n"
        "        firstAddresses, stillAddresses, firstObservationTraceFiles, secondObservationTraceFiles,\n"
        + f"        firstObservationOmitted: {str(omit_first).lower()},\n"
        + "        probesPerMount: 3,",
    )


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("original", "omit-first"):
        raise ValueError("Expected observation mode and disposable workload")
    path = Path(sys.argv[2])
    source = path.read_text(encoding="utf-8")
    path.write_text(
        instrument(source, sys.argv[1] == "omit-first"), encoding="utf-8", newline="\n"
    )
