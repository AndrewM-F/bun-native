"""Enable a source-pinned native Windows trim build for disposable diagnostics."""

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path


def patch_exact(original, expected, marker, replacement):
    if hashlib.sha256(original).hexdigest() != expected or original.count(marker) != 1:
        raise ValueError("Unexpected pinned source or ambiguous marker")
    return original.replace(marker, replacement, 1)


def modify_spawn(original):
    marker = b"      const linked = spawnSync(compiler, [...request.first, ...rewritten, ...request.last], {"
    replacement = rb"""      const linkArgs = [...request.first, ...rewritten, ...request.last];
      let spawnArgs = linkArgs;
      if (process.platform === "win32" && isCoff) {
        const boundary = linkArgs.indexOf("/link");
        if (boundary < 0 || boundary !== linkArgs.lastIndexOf("/link"))
          throw new BuildError("expected one Windows linker boundary");
        const quote = (arg: string) => {
          if (/[\r\n\0]/.test(arg)) throw new BuildError("invalid response-file argument");
          return '"' + arg.replace(/(\\*)"/g, '$1$1\\"').replace(/(\\+)$/g, '$1$1') + '"';
        };
        const driverResponse = join(work, `${request.name}.driver-arguments.rsp`);
        const linkerResponse = join(work, `${request.name}.linker-arguments.rsp`);
        if (linkerResponse.includes(",")) throw new BuildError("response path contains a comma");
        writeFileSync(driverResponse, linkArgs.slice(0, boundary).map(quote).join("\n") + "\n");
        writeFileSync(linkerResponse, linkArgs.slice(boundary + 1).map(quote).join("\n") + "\n");
        spawnArgs = [`@${driverResponse}`, `/clang:-Wl,@${linkerResponse}`];
        if (process.env.RUNNER_TEMP) writeFileSync(join(process.env.RUNNER_TEMP, `canary-trim-${request.name}-invocation.json`), JSON.stringify({ count: linkArgs.length, characters: linkArgs.reduce((n, arg) => n + arg.length, 0), driverCount: boundary, linkerCount: linkArgs.length - boundary - 1 }));
      }
      const linked = spawnSync(compiler, spawnArgs, {"""
    return patch_exact(
        original,
        "1ede9c93d05ffae3e35fa465161205d6239de963486780a0f2f41188cf966f09",
        marker,
        replacement,
    )


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: instrument-canary-native-trim.py BUN_SOURCE MANIFEST")
    workspace = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve(strict=True)
    temp = Path(os.environ.get("RUNNER_TEMP", ".")).resolve(strict=True)
    root = Path(sys.argv[1]).resolve(strict=True)
    manifest = Path(sys.argv[2]).resolve()
    if (
        os.name != "nt"
        or os.environ.get("GITHUB_ACTIONS") != "true"
        or root != workspace / "bun-source"
    ):
        raise ValueError("Control requires the disposable Windows Actions checkout")
    if manifest.parent != temp or manifest.exists():
        raise ValueError("Unexpected manifest path")
    paths = {
        "config": root / "scripts/build/config.ts",
        "linker": root / "scripts/build/trim/linker-coff.ts",
        "objects": root / "scripts/build/trim/coff-objects.ts",
        "spawn": root / "scripts/build/trim/link.ts",
    }
    original = {name: path.read_bytes() for name, path in paths.items()}
    config = patch_exact(
        original["config"],
        "671ed6f26b91e864799fb30b99d85cc2f598bf8697ebd2cd583b6c0f28349fe1",
        b'      linksWithLld({ darwin, crossTarget }) &&\n      host.os !== "windows",',
        b"      linksWithLld({ darwin, crossTarget }),",
    )
    linker = patch_exact(
        original["linker"],
        "2563d517c2f68f6c8a111db90895a62165a105ba4b6ca0c1ff5f8fd0e9faf606",
        b'  const libraryFolders = [\n    ...getFlagValues("/libpath:"),',
        b'  const libraryFolders = [\n    ...(process.platform === "win32" ? (process.env.LIB ?? "").split(";").filter(Boolean) : []),\n    ...getFlagValues("/libpath:"),',
    )
    spec = importlib.util.spec_from_file_location(
        "native_trim_control", Path(__file__).with_name("instrument-native-trim.py")
    )
    prior = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prior)
    objects = prior.modify_neutral_objects(original["objects"])
    adjusted = {
        "config": config,
        "linker": linker,
        "objects": objects,
        "spawn": modify_spawn(original["spawn"]),
    }
    for name, path in paths.items():
        path.write_bytes(adjusted[name])
    manifest.write_text(
        json.dumps(
            {
                "kind": "diagnostic-only: native Windows trimmable build",
                "originalSha256": {
                    name: hashlib.sha256(data).hexdigest()
                    for name, data in original.items()
                },
                "adjustedSha256": {
                    name: hashlib.sha256(data).hexdigest()
                    for name, data in adjusted.items()
                },
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
