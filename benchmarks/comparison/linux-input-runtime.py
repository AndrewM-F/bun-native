"""Source-verified, same-host Bun runtime comparison for Linux input latency."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "linux_input_history", Path(__file__).with_name("linux-input-history-check.py")
)
HISTORY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HISTORY)
CURRENT = "2c6573032ee32feb20c1ffbbb9a44213a407c81aec284d4dee5355f29e277397"
OLD = "00c3f707aae8abe9ca75cd2e162f5e1c7c34362a03675da39afead60d856066a"
PATCHED = "0e92cc2c88466bcaae0fea2931d72ce2a5bea43a9d709371ab2323cc30d9d07d"
COMMIT = "df31d170925cb51a1c78ba9acda53e1d6a686cd0"
OLD_REVISION = "b1007f1177fd402fae67387b8548cae5ae9b5707"
CURRENT_REVISION = "eb788fcfeac80f6e701a25086672237775e02fe3"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def patched_config(current, old):
    if sha(current) != CURRENT or sha(old) != OLD:
        raise ValueError("unexpected input toolchain configuration")
    current_config = json.loads(current)
    old_config = json.loads(old)
    if {k: v for k, v in current_config.items() if k != "bun"} != {
        k: v for k, v in old_config.items() if k != "bun"
    }:
        raise ValueError("non-Bun toolchains differ")
    arguments = current_config["bun"]["compileArguments"]
    current_config["bun"] = old_config["bun"]
    current_config["bun"]["compileArguments"] = arguments
    patched = (json.dumps(current_config, indent=2) + "\n").encode()
    if sha(patched) != PATCHED:
        raise ValueError("unexpected patched configuration")
    return patched


def check(root, host):
    specs = [
        {"commit": COMMIT, "host": "shared", "revision": revision, "dirty": dirty}
        for revision, dirty in (
            (OLD_REVISION, True),
            (CURRENT_REVISION, False),
            (CURRENT_REVISION, False),
            (OLD_REVISION, True),
        )
    ]
    result = HISTORY.check(root, specs)
    with host.open("rb") as stream:
        expected_host = hashlib.file_digest(stream, "sha256").hexdigest()
    common = None
    for index, spec in enumerate(specs):
        report = json.loads((root / f"block-{index}/comparison.json").read_text())
        if report["nativeHost"]["sha256"] != expected_host:
            raise ValueError(f"block {index} did not use the verified native host")
        files = report["source"]["files"]
        entries = {item["path"]: item for item in files}
        if len(entries) != len(files):
            raise ValueError(f"block {index} has duplicate source records")
        toolchain = entries.pop("toolchain.json")
        if toolchain["sha256"] != (PATCHED if spec["dirty"] else CURRENT):
            raise ValueError(f"block {index} has the wrong toolchain configuration")
        if common is None:
            common = entries
        elif entries != common:
            raise ValueError(f"block {index} changed source files")
    result["scope"] += "; same source and native host, with a verified Bun pin change"
    return result


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "patch":
        target = Path(sys.argv[2])
        target.write_bytes(
            patched_config(target.read_bytes(), Path(sys.argv[3]).read_bytes())
        )
    elif len(sys.argv) == 4 and sys.argv[1] == "check":
        print(
            json.dumps(
                check(Path(sys.argv[2]), Path(sys.argv[3])), indent=2, allow_nan=False
            )
        )
    else:
        raise SystemExit(
            "usage: linux-input-runtime.py patch CURRENT OLD | check OUTPUT HOST"
        )
