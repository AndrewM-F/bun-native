"""Compare source-pinned runtimes with unchanged native adapter workloads."""

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runtime_revisions(pinned, candidate=None, baseline=None):
    baseline = baseline or pinned
    candidate = candidate or pinned
    if not all(
        re.fullmatch(r"[0-9a-f]{40}", value) for value in (pinned, baseline, candidate)
    ):
        raise ValueError("Runtime revisions must be full lowercase commit hashes")
    return {"baseline": baseline, "candidate": candidate}


def launch_module(module, control_module, name):
    return (
        Path(control_module).resolve(strict=True)
        if control_module and name == "candidate"
        else module
    )


def monitored_samples(log):
    records = re.findall(r'"monitoredSamples"\s*:\s*(\d+)', log)
    if len(records) != 1 or int(records[0]) < 1:
        raise ValueError("Missing unique process sampler evidence")
    return int(records[0])


def monitored_peaks(log):
    values = {}
    for key in ("peakTreeBytes", "peakApplicationBytes"):
        matches = re.findall(rf'"{key}"\s*:\s*(\d+)', log)
        if len(matches) != 1 or int(matches[0]) <= 0:
            raise ValueError("Missing unique process memory evidence")
        values[key] = int(matches[0])
    if values["peakApplicationBytes"] > values["peakTreeBytes"]:
        raise ValueError("Application memory exceeds process tree peak")
    return values


def paint_identity(report, nonce):
    identities = []
    for key in ("initialNativePaint", "finalNativePaint"):
        item = report.get(key) or {}
        paint = item.get("paint") or {}
        renderer = item.get("renderer") or {}
        if (
            paint.get("stage") != "native-paint"
            or paint.get("nonce") != nonce
            or not isinstance(paint.get("nodes"), list)
            or renderer.get("nonce") != nonce
        ):
            raise ValueError("Missing matching native paint evidence")
        stable_renderer = {
            k: v
            for k, v in renderer.items()
            if k != "nonce" and k != "time" and not k.endswith(("_ms", "Ms"))
        }
        if not stable_renderer:
            raise ValueError("Missing native renderer identity")
        identities.append({"nodes": paint["nodes"], "renderer": stable_renderer})
    if identities[0]["renderer"] != identities[1]["renderer"]:
        raise ValueError("Renderer changed within the workload")
    return identities


def build_schedule(pair_count, performance):
    schedule = []
    for pair in range(pair_count):
        order = (
            ("baseline", "candidate") if pair % 2 == 0 else ("candidate", "baseline")
        )
        schedule.extend((pair, "ab", name, name) for name in order)
        if performance and pair % 2 == 1:
            schedule.extend(
                (pair // 2, "aa", "baseline", label) for label in ("first", "second")
            )
    return schedule


def mode_settings(args):
    if args not in (
        [],
        ["--calibration"],
        ["--performance"],
        ["--solid-development-calibration"],
        ["--solid-development-extended"],
        ["--solid-original-extended"],
        ["--solid-original-calibration"],
        ["--solid-canary-trace"],
        ["--solid-canary-callers"],
        ["--solid-canary-caller-calibration"],
        ["--solid-canary-fast"],
        ["--solid-concurrent-jit"],
        ["--solid-concurrent-calibration"],
        ["--solid-concurrent-calibration-extended"],
        ["--react-concurrent-jit"],
        ["--react-concurrent-calibration"],
        ["--react-concurrent-calibration-extended"],
        ["--react-first-calibration"],
        ["--react-first-observation"],
        ["--react-original-extended"],
        ["--react-canary-trace"],
        ["--react-canary-extended"],
        ["--react-canary-callers"],
        ["--react-canary-fast"],
        ["--aot-jit-present"],
        ["--aot-jit-present-extended"],
        ["--aot-jit-present-calibration"],
        ["--aot-trimmed"],
        ["--aot-trimmed-extended"],
        ["--aot-trimmed-performance"],
        ["--aot-trimmed-trace"],
        ["--aot-trimmed-root-callers"],
        ["--aot-trimmed-parent-stacks"],
        ["--aot-trimmed-fast-edges"],
        ["--aot-trimmed-calibration"],
    ):
        raise ValueError(f"Unexpected arguments: {args!r}")
    aot = args in (
        ["--aot-jit-present"],
        ["--aot-jit-present-calibration"],
        ["--aot-jit-present-extended"],
        ["--aot-trimmed"],
        ["--aot-trimmed-extended"],
        ["--aot-trimmed-performance"],
        ["--aot-trimmed-trace"],
        ["--aot-trimmed-root-callers"],
        ["--aot-trimmed-parent-stacks"],
        ["--aot-trimmed-fast-edges"],
        ["--aot-trimmed-calibration"],
    )
    calibration = args in (
        ["--calibration"],
        ["--solid-development-calibration"],
        ["--solid-original-calibration"],
        ["--solid-concurrent-calibration"],
        ["--solid-concurrent-calibration-extended"],
        ["--solid-canary-caller-calibration"],
        ["--react-concurrent-calibration"],
        ["--react-concurrent-calibration-extended"],
        ["--react-first-calibration"],
        ["--aot-jit-present-calibration"],
        ["--aot-trimmed-calibration"],
    )
    performance = args in (["--performance"], ["--aot-trimmed-performance"])
    mounts = 2 if calibration else 100
    iterations = (
        1000
        if performance
        or (aot and not calibration)
        or args
        in (
            ["--solid-development-extended"],
            ["--solid-original-extended"],
            ["--solid-canary-trace"],
            ["--solid-canary-callers"],
            ["--solid-canary-fast"],
            ["--solid-concurrent-jit"],
            ["--react-concurrent-jit"],
            ["--react-first-observation"],
            ["--react-original-extended"],
            ["--react-canary-trace"],
            ["--react-canary-extended"],
            ["--react-canary-callers"],
            ["--react-canary-fast"],
        )
        else 20
    )
    return aot, calibration, performance, mounts, iterations


def adapter_settings(args):
    adapter = "react"
    if len(args) >= 2 and args[-2] == "--adapter":
        adapter = args[-1]
        args = args[:-2]
    elif args and args[-1].startswith("--adapter="):
        adapter = args[-1].split("=", 1)[1]
        args = args[:-1]
    if adapter not in ("react", "core", "solid"):
        raise ValueError("Unknown adapter")
    if (
        adapter != "react"
        and args
        not in (
            ["--aot-jit-present"],
            ["--aot-jit-present-calibration"],
            ["--aot-jit-present-extended"],
        )
        and not (
            adapter == "solid"
            and args
            in (
                ["--aot-trimmed-fast-edges"],
                ["--aot-trimmed-calibration"],
                ["--aot-trimmed-extended"],
                ["--solid-development-calibration"],
                ["--solid-development-extended"],
                ["--solid-original-extended"],
                ["--solid-original-calibration"],
                ["--solid-canary-trace"],
                ["--solid-canary-callers"],
                ["--solid-canary-caller-calibration"],
                ["--solid-canary-fast"],
                ["--solid-concurrent-jit"],
                ["--solid-concurrent-calibration"],
                ["--solid-concurrent-calibration-extended"],
            )
        )
    ):
        raise ValueError("Unsupported adapter and diagnostic mode")
    if (
        args
        in (
            ["--solid-original-extended"],
            ["--solid-original-calibration"],
            ["--solid-canary-trace"],
            ["--solid-canary-callers"],
            ["--solid-canary-caller-calibration"],
            ["--solid-canary-fast"],
            ["--solid-concurrent-jit"],
            ["--solid-concurrent-calibration"],
            ["--solid-concurrent-calibration-extended"],
        )
        and adapter != "solid"
    ):
        raise ValueError("Solid original mode requires the Solid adapter")
    return adapter, args


def inspect_native_trace(
    directory,
    root_callers=False,
    parent_stacks=False,
    fast_edges=False,
    canary=False,
    jit_plan_markers=False,
    require_jit_marker=False,
):
    """Validate bounded trace records and bind each explicit collection to its epoch."""
    spec = importlib.util.spec_from_file_location(
        "headless_trace_validation",
        Path(__file__).with_name("headless-adapter-control.py"),
    )
    if not spec or not spec.loader:
        raise ValueError("Collector trace validator unavailable")
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)
    traces = validator.inspect_collector_traces(
        directory,
        normal_edges=True,
        scan_slots=True,
        scan_origins=True,
        clear_bounds=not canary,
        unwind=not canary,
        weak_refs=not canary,
        root_callers=root_callers,
        parent_stacks=parent_stacks,
        fast_edges=fast_edges,
        # This JIT-plan experiment runs a development fixture. The compiled
        # image's fast appender need not be used there; report its coverage
        # separately instead of interpreting absent edges as a complete graph.
        require_fast_parent=not jit_plan_markers,
        jit_plan_markers=jit_plan_markers,
    )
    if require_jit_marker and not any(
        entry.get("conditionalJitPlans") for entry in traces
    ):
        raise ValueError("Positive JIT plan marker was not observed")
    if require_jit_marker and not any(
        entry.get("conditionalJitValues") for entry in traces
    ):
        raise ValueError("Positive JIT value marker was not observed")
    labels = [
        "mounted view after 20 warmup updates",
        "view disposed; timing arrays retained",
        "first retention checkpoint",
        "all views disposed; collection after a core queue fence and timer turn; timing/WeakRef instrumentation retained",
    ]
    markers = [
        json.loads(line)
        for line in (directory / "phases.jsonl").read_text().splitlines()
    ]
    if [item["phase"] for item in markers] != labels:
        raise ValueError("Unexpected native collector phase sequence")
    previous = set()
    pid = None
    for epoch, marker in enumerate(markers, 1):
        files = set(marker["files"])
        new = files - previous
        if not previous <= files or len(new) != 1:
            raise ValueError("Expected one trace per native collection")
        match = re.fullmatch(r"bn-gc-(\d+)-(\d+)\.bin", new.pop())
        if not match or int(match[2]) != epoch or (pid and pid != match[1]):
            raise ValueError("Unexpected native collector trace identity")
        pid = match[1]
        previous = files
    for entry in traces:
        match = re.fullmatch(r"bn-gc-(\d+)-(\d+)\.bin", entry["file"])
        if (
            not match
            or int(match[1]) <= 0
            or match[1] != pid
            or int(match[2]) != entry["epoch"]
        ):
            raise ValueError("Collector filename and trace header do not match")
    all_files = {entry["file"] for entry in traces}
    if not previous <= all_files:
        raise ValueError("Missing native collector phase trace")
    extra_epochs = []
    for name in all_files - previous:
        match = re.fullmatch(r"bn-gc-(\d+)-(\d+)\.bin", name)
        if not match or match[1] != pid:
            raise ValueError("Unexpected post-checkpoint trace identity")
        extra_epochs.append(int(match[2]))
    if sorted(extra_epochs) != list(range(5, 5 + len(extra_epochs))):
        raise ValueError("Nonconsecutive post-checkpoint traces")
    return traces


def main():
    if os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError("Native control requires a disposable Windows Actions runner")
    if any(key.startswith("BUN_JSC_") for key in os.environ):
        raise ValueError("Unexpected inherited JSC options")
    jsc_control = os.environ.get("BN_RETENTION_JSC_CONTROL", "useConcurrentJIT")
    if jsc_control not in ("useConcurrentJIT", "useOSREntryToDFG"):
        raise ValueError("Unexpected retention JSC control")
    aliases = {
        "--solid-sync-calibration": "--solid-original-calibration",
        "--react-sync-calibration": "--react-first-calibration",
        "--aot-current-calibration": "--aot-trimmed-calibration",
        "--aot-current-extended": "--aot-trimmed-extended",
    }
    raw_args = sys.argv[6:]
    selected_alias = raw_args[0] if raw_args and raw_args[0] in aliases else None
    if selected_alias:
        raw_args = [aliases[selected_alias], *raw_args[1:]]
    adapter, mode_args = adapter_settings(raw_args)
    aot, calibration, performance, mounts, iterations = mode_settings(mode_args)
    pair_count = (
        100
        if selected_alias == "--aot-current-extended"
        else 30
        if selected_alias
        else 100
        if mode_args in (["--react-original-extended"], ["--solid-original-extended"])
        else 80
        if mode_args == ["--react-canary-extended"]
        else 50
        if mode_args == ["--solid-canary-trace"]
        else 30
        if mode_args
        in (
            ["--solid-concurrent-jit"],
            ["--react-concurrent-jit"],
            ["--solid-concurrent-calibration-extended"],
            ["--react-concurrent-calibration-extended"],
        )
        else 30
        if mode_args
        in (
            ["--solid-canary-callers"],
            ["--solid-canary-caller-calibration"],
            ["--solid-canary-fast"],
        )
        else 30
        if mode_args == ["--react-first-observation"]
        else 24
        if mode_args in (["--aot-trimmed-parent-stacks"], ["--aot-trimmed-fast-edges"])
        else 12
        if performance
        or mode_args
        in (
            ["--aot-jit-present-extended"],
            ["--solid-development-extended"],
            ["--react-canary-trace"],
            ["--react-canary-callers"],
            ["--react-canary-fast"],
            ["--aot-trimmed-extended"],
            ["--aot-trimmed-trace"],
            ["--aot-trimmed-root-callers"],
        )
        else 3
    )
    parent_stacks = mode_args == ["--aot-trimmed-parent-stacks"]
    fast_edges = mode_args in (
        ["--aot-trimmed-fast-edges"],
        ["--react-canary-fast"],
        ["--solid-canary-fast"],
    )
    root_callers = (
        parent_stacks
        or fast_edges
        or mode_args
        in (
            ["--aot-trimmed-root-callers"],
            ["--react-canary-callers"],
            ["--solid-canary-callers"],
            ["--solid-canary-caller-calibration"],
        )
    )
    concurrent_control = mode_args in (
        ["--solid-concurrent-jit"],
        ["--react-concurrent-jit"],
        ["--solid-concurrent-calibration"],
        ["--react-concurrent-calibration"],
        ["--solid-concurrent-calibration-extended"],
        ["--react-concurrent-calibration-extended"],
    )
    canary_trace = mode_args in (
        ["--react-canary-trace"],
        ["--react-canary-extended"],
        ["--solid-canary-trace"],
    )
    tracing = root_callers or canary_trace or mode_args == ["--aot-trimmed-trace"]
    host, module, baseline, candidate = [
        Path(x).resolve(strict=True) for x in sys.argv[1:5]
    ]
    root = Path(sys.argv[5]).resolve()
    root.mkdir(parents=True, exist_ok=False)
    runtimes = {"baseline": baseline, "candidate": candidate}
    control_module = os.environ.get("BN_CONTROL_MODULE")
    control_kind = os.environ.get("BN_CONTROL_KIND")
    monitor = os.environ.get("BN_MONITOR_CONTROLLER")
    canary_sample = os.environ.get("BN_CANARY_BOTH_SAMPLED") == "1"
    if canary_sample and (
        not monitor or not os.environ.get("BN_CANDIDATE_BUN_REVISION")
    ):
        raise ValueError(
            "Sampled canary comparisons require a bound candidate revision"
        )
    if monitor and (
        adapter != "solid"
        or (baseline != candidate and not control_module and not canary_sample)
    ):
        raise ValueError("Monitor comparison requires matching Solid sources")
    if monitor:
        monitor = str(Path(monitor).resolve(strict=True))
    if bool(control_module) != bool(control_kind) or (
        control_kind
        and control_kind
        not in (
            "parent-links",
            "error-handler",
            "fixture-references",
            "cycle-reference",
            "combined",
            "first-observation",
        )
    ):
        raise ValueError("Invalid Solid control identity")
    if control_module and not (
        (
            adapter == "react"
            and control_kind == "first-observation"
            and mode_args
            in (["--react-first-calibration"], ["--react-first-observation"])
        )
        or (
            adapter == "solid"
            and control_kind != "first-observation"
            and mode_args
            in (
                ["--aot-trimmed-calibration"],
                ["--aot-trimmed-extended"],
                ["--aot-jit-present-calibration"],
                ["--aot-jit-present-extended"],
                ["--solid-development-calibration"],
                ["--solid-development-extended"],
            )
        )
    ):
        raise ValueError("Solid control requires an untraced Solid mode")
    revision = json.loads(Path("toolchain.json").read_text())["bun"]["revision"]
    revisions = runtime_revisions(
        revision,
        os.environ.get("BN_CANDIDATE_BUN_REVISION"),
        os.environ.get("BN_BASE_BUN_REVISION"),
    )
    execution = (
        "JIT-removed AOT diagnostic"
        if mode_args
        in (
            ["--aot-trimmed"],
            ["--aot-trimmed-extended"],
            ["--aot-trimmed-performance"],
            ["--aot-trimmed-trace"],
            ["--aot-trimmed-root-callers"],
            ["--aot-trimmed-parent-stacks"],
            ["--aot-trimmed-fast-edges"],
            ["--aot-trimmed-calibration"],
        )
        else "compiled-program diagnostic; JIT status requires separate inspection"
        if aot
        else "development"
    )
    (root / "plan.json").write_text(
        json.dumps(
            {
                "hostSha256": sha(host),
                "moduleSha256": sha(module),
                "candidateModuleSha256": sha(Path(control_module).resolve(strict=True))
                if control_module
                else sha(module),
                "comparisonKind": "source-matched runtime control; both sampled"
                if canary_sample
                else f"source-matched Solid {control_kind} control; both sampled"
                if monitor and control_module
                else "same-executable Windows process sampler control"
                if monitor
                else f"source-matched {adapter} {control_kind} control"
                if control_module
                else "runtime control",
                "runtimeSha256": {k: sha(v) for k, v in runtimes.items()},
                "runtimeRevisions": revisions,
                "baselineJscOptions": {"useConcurrentJIT": "1"}
                if concurrent_control and jsc_control == "useOSREntryToDFG"
                else {},
                "candidateJscOptions": (
                    {"useConcurrentJIT": "1", jsc_control: "0"}
                    if jsc_control == "useOSREntryToDFG"
                    else {jsc_control: "0"}
                )
                if concurrent_control
                else {},
                "pairs": pair_count,
                "diagnosticAlias": selected_alias,
                "order": "alternating AB/BA; one baseline A/A pair after every two AB pairs"
                if performance
                else "alternating AB/BA",
                "scope": f"Actual native {adapter} {execution} workload, {iterations} updates and rotations, {mounts} mount cycles, calibration={calibration}, DFG {'default' if performance or aot or mode_args in (['--solid-development-extended'], ['--solid-original-extended'], ['--solid-original-calibration'], ['--solid-canary-trace'], ['--solid-canary-callers'], ['--solid-canary-caller-calibration'], ['--solid-canary-fast'], ['--solid-concurrent-jit'], ['--react-concurrent-jit'], ['--solid-concurrent-calibration'], ['--react-concurrent-calibration'], ['--solid-concurrent-calibration-extended'], ['--react-concurrent-calibration-extended'], ['--react-first-calibration'], ['--react-first-observation'], ['--react-original-extended'], ['--react-canary-trace'], ['--react-canary-extended'], ['--react-canary-callers'], ['--react-canary-fast']) else 'disabled'}; not cross-product or physical presentation qualification.",
            },
            indent=2,
        )
        + "\n"
    )
    records = []
    expected_paint = None
    schedule = build_schedule(pair_count, performance)
    for pair, comparison, name, label in schedule:
        dest = root / f"{comparison}-{pair:02}-{label}"
        dest.mkdir()
        report = dest / "result.json"
        nonce = str(uuid.uuid4())
        command = [str(runtimes[name])]
        if not aot:
            command.append(str(launch_module(module, control_module, name)))
        command += [
            "--host",
            str(host),
            "--output",
            str(report),
            "--nonce",
            nonce,
            "--mode",
            "aot" if aot else "development",
            "--iterations",
            str(iterations),
            "--rotations",
            str(iterations),
            "--mounts",
            str(mounts),
            "--rows",
            "32",
        ]
        if calibration:
            command.append("--calibration")
        monitored = monitor and (name == "candidate" or control_module or canary_sample)
        if monitored:
            command = ["bun", monitor, *command]
        env = dict(os.environ)
        if concurrent_control and jsc_control == "useOSREntryToDFG":
            env["BUN_JSC_useConcurrentJIT"] = "1"
        if concurrent_control and name == "candidate":
            env[f"BUN_JSC_{jsc_control}"] = "0"
        env.pop("BN_COLLECTOR_TRACE_DIR", None)
        if tracing and name == "candidate":
            trace_dir = dest / "collector-trace"
            trace_dir.mkdir()
            env["BN_COLLECTOR_TRACE_DIR"] = str(trace_dir)
        if (
            not performance
            and not aot
            and mode_args
            not in (
                ["--solid-development-extended"],
                ["--solid-original-extended"],
                ["--solid-original-calibration"],
                ["--solid-canary-trace"],
                ["--solid-canary-callers"],
                ["--solid-canary-caller-calibration"],
                ["--solid-canary-fast"],
                ["--solid-concurrent-jit"],
                ["--react-concurrent-jit"],
                ["--solid-concurrent-calibration"],
                ["--react-concurrent-calibration"],
                ["--solid-concurrent-calibration-extended"],
                ["--react-concurrent-calibration-extended"],
                ["--react-first-calibration"],
                ["--react-first-observation"],
                ["--react-original-extended"],
                ["--react-canary-trace"],
                ["--react-canary-extended"],
                ["--react-canary-callers"],
                ["--react-canary-fast"],
            )
        ):
            env["BUN_JSC_useDFGJIT"] = "0"
        env.pop("BUN_NATIVE_EVIDENCE_LOG", None)
        env.pop("BUN_NATIVE_EVIDENCE_NONCE", None)
        if calibration:
            env["BUN_NATIVE_EVIDENCE_LOG"] = str(dest / "native.jsonl")
            env["BUN_NATIVE_EVIDENCE_NONCE"] = nonce
        record = {
            "pair": pair,
            "comparison": comparison,
            "label": label,
            "runtime": name,
            "valid": False,
        }
        try:
            with (dest / "output.log").open("wb") as log:
                result = subprocess.run(
                    command,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=600,
                    check=False,
                )
            data = json.loads(report.read_text())
            if monitored:
                monitor_log = (dest / "output.log").read_text(errors="replace")
                record["monitoredSamples"] = monitored_samples(monitor_log)
                if canary_sample:
                    record["memory"] = monitored_peaks(monitor_log)
            retention = data.get("retentionObservation")
            cleanup = data.get("cleanup") or {}
            if calibration:
                paint = paint_identity(data, nonce)
                if expected_paint is None:
                    expected_paint = paint
                elif paint != expected_paint:
                    raise ValueError(
                        "Native paint or renderer differs between launches"
                    )
            if tracing and name == "candidate":
                record["collectorTraces"] = inspect_native_trace(
                    trace_dir,
                    root_callers=root_callers,
                    parent_stacks=parent_stacks,
                    fast_edges=fast_edges,
                    canary=canary_trace,
                    jit_plan_markers=os.environ.get("BN_COLLECTOR_JIT_PLAN_MARKERS")
                    == "1",
                )
            if os.environ.get("BN_COLLECTOR_JIT_PLAN_MARKERS") == "1":
                if not isinstance(retention, dict):
                    raise ValueError("Missing diagnostic retention observation")
                spec = importlib.util.spec_from_file_location(
                    "jit_probe_addresses",
                    Path(__file__).with_name("validate-jit-probe-addresses.py"),
                )
                if not spec or not spec.loader:
                    raise ValueError("Probe address validator unavailable")
                address_validator = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(address_validator)
                address_validator.validate(
                    retention, trace_dir if tracing and name == "candidate" else None
                )
            record.update(
                exit=result.returncode,
                status=data.get("status"),
                retention=retention,
                cleanup=cleanup,
            )
            record["valid"] = (
                data.get("nonce") == nonce
                and data.get("adapter") == adapter
                and data.get("declaredMode") == ("aot" if aot else "development")
                and data.get("bunRevision") == revisions[name]
                and str(data.get("executable", "")).lower()
                == str(runtimes[name]).lower()
                and data.get("workload", {}).get("iterations") == iterations
                and data.get("workload", {}).get("rotations") == iterations
                and data.get("workload", {}).get("mounts") == mounts
                and data.get("lifecycles", {}).get("rowsCreated") == 32 * mounts
                and data.get("lifecycles", {}).get("rowsDisposed") == 32 * mounts
                and isinstance(retention, dict)
                and isinstance(retention.get("stillReachable"), list)
                and all(
                    cleanup.get(k) == 0
                    for k in (
                        "windows",
                        "nodes",
                        "callbacks",
                        "queuedTransactions",
                        "queuedCallbacks",
                        "activeCallbacks",
                        "serviceRequests",
                    )
                )
                and (
                    (
                        result.returncode == 0
                        and data.get("status") == "passed"
                        and not retention["stillReachable"]
                    )
                    or (
                        result.returncode != 0
                        and data.get("status") == "failed"
                        and bool(retention["stillReachable"])
                        and "Disposed view/callback targets remain observable"
                        in data.get("error", "")
                    )
                )
            )
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            subprocess.TimeoutExpired,
        ) as error:
            record["error"] = str(error)
        records.append(record)
        (root / "results.json").write_text(json.dumps(records, indent=2) + "\n")
        print(json.dumps(record), flush=True)
    if not all(r["valid"] for r in records):
        raise SystemExit(
            "At least one native workload lacked valid retention and cleanup evidence"
        )


if __name__ == "__main__":
    main()
