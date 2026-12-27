"""Enable a source-pinned native Windows trim build for disposable diagnostics."""

import hashlib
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


CHANGES = {
    "scripts/build/aot.ts": (
        "ca6587d50aa58c1a31dc20528e2898525a05b33a1b7ea09c5e4553745d5c4c3a",
        (
            (
                'import { resolve } from "node:path";',
                'import { relative, resolve } from "node:path";',
            ),
            ("`${crateOf(src)}=${src}`", "`${crateOf(src)}=${relative(cfg.cwd, src)}`"),
        ),
    ),
    "src/codegen/builtins/index.ts": (
        "864da17ac07370ef067149e4b3de6fdc5597807d88ff1df3e3ed85208798fdd5",
        (
            (
                "bindgenSources: listOf(sources).sort(compareBytes),",
                'bindgenSources: listOf(sources).map(source => { const at = source.indexOf("="); return source.slice(0, at + 1) + resolve(source.slice(at + 1)); }).sort(compareBytes),',
            ),
        ),
    ),
    "scripts/build/codegen.ts": (
        "49a21a308e1d081578ab3db31242e7f8781d0c32a757febdcd56177d0812895d",
        (
            (
                "`${crates.get(src)}=${src}`",
                "`${crates.get(src)}=${relative(cfg.cwd, src)}`",
            ),
        ),
    ),
    "src/codegen/bindgen.ts": (
        "0ee01d998363b21689ad8d6f51c93e6789ecef191105a359b1c5465e2cc5d764",
        (
            (
                "  .filter(source => source.length > 0)\n  .sort();",
                '  .filter(source => source.length > 0)\n  .map(source => { const at = source.indexOf("="); return source.slice(0, at + 1) + path.resolve(source.slice(at + 1)); })\n  .sort();',
            ),
        ),
    ),
}


def changes_for(root):
    changes = {}
    for name, (expected, replacements) in CHANGES.items():
        path = root / name
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest() != expected:
            raise ValueError(f"Unexpected upstream source identity: {name}")
        changed = original.decode("utf-8")
        for old, new in replacements:
            if changed.count(old) != 1:
                raise ValueError(f"Expected exactly one replacement in {name}")
            changed = changed.replace(old, new)
        changes[name] = (original, changed.encode("utf-8"))
    return changes


def modify_neutral_objects(original):
    if (
        hashlib.sha256(original).hexdigest()
        != "f911f5a3bd16e7fe0e1c86ec523f651483e342a103abc0f8fbcc2e20b6498619"
    ):
        raise ValueError("Unexpected pinned COFF object parser")
    marker = b"""    } else if (machine !== 0x8664 && machine !== 0xaa64) return undefined;
    return new CoffObject(fd, base, header);"""
    if original.count(marker) != 1:
        raise ValueError("Expected exactly one COFF machine guard")
    replacement = b"""    } else if (machine === 0) {
      // Neutral COFF is supported only for data sections without relocations.
      const count = header.readUInt16LE(2);
      const tableAt = 20 + header.readUInt16LE(16);
      if (count === 0 || tableAt + count * 40 > size) return undefined;
      const table = readAt(fd, base + tableAt, count * 40);
      for (let at = 0; at < table.length; at += 40) {
        if (table.readUInt16LE(at + 32) !== 0 || (table.readUInt32LE(at + 36) & 0x20000020) !== 0)
          return undefined;
      }
    } else if (machine !== 0x8664 && machine !== 0xaa64) return undefined;
    return new CoffObject(fd, base, header);"""
    return original.replace(marker, replacement)


# Disposable patch for oven-sh/libuv 8023581113b276e7c1aee3f82da57ca0893faab1.
PATCH = b'--- a/src/win/core.c\n+++ b/src/win/core.c\n@@ -459,11 +459,47 @@\n }\n \n \n-static void uv__poll(uv_loop_t* loop, DWORD timeout) {\n+/* Diagnostic only. Every measured process receives one ASCII digit. */\n+static __declspec(noinline) unsigned int bn_poll_mode(void) {\n+  char mode[2];\n+  static volatile LONG marked;\n+  if (GetEnvironmentVariableA("BN_POLL_BUFFER", mode, sizeof(mode)) != 1 ||\n+      mode[0] < \'0\' || mode[0] > \'5\')\n+    return 0;\n+  if (InterlockedCompareExchange(&marked, 1, 0) == 0) {\n+    char message[] = "BN_POLL_BUFFER=0\\n";\n+    DWORD written;\n+    message[sizeof(message) - 3] = mode[0];\n+    WriteFile(GetStdHandle(STD_ERROR_HANDLE), message,\n+              (DWORD) sizeof(message) - 1, &written, NULL);\n+  }\n+  return (unsigned int) (mode[0] - \'0\');\n+}\n+\n+\n+/* 0: disabled, 1: entry only, 2: unwritten tail only, 3: both,\n+ * 4/5: both stages limited to the lower/upper half respectively.\n+ * Never read or overwrite entries returned by GetQueuedCompletionStatusEx. */\n+static __declspec(noinline) void bn_poll_clear(OVERLAPPED_ENTRY* entries,\n+                                             ULONG used,\n+                                             unsigned int mode,\n+                                             unsigned int stage) {\n+  ULONG limit = mode == 4 ? 64 : 128;\n+  if (mode < 4 && (mode & stage) == 0)\n+    return;\n+  if (mode == 5 && used < 64)\n+    used = 64;\n+  if (used < limit)\n+    SecureZeroMemory(entries + used, (limit - used) * sizeof(*entries));\n+}\n+\n+\n+static __forceinline void uv__poll(uv_loop_t* loop, DWORD timeout,\n+                                   OVERLAPPED_ENTRY* overlappeds,\n+                                   unsigned int buffer_mode) {\n   uv__loop_internal_fields_t* lfields;\n   BOOL success;\n   uv_req_t* req;\n-  OVERLAPPED_ENTRY overlappeds[128];\n   OVERLAPPED* overlapped;\n   ULONG count;\n   ULONG i;\n@@ -530,7 +566,7 @@\n       uv__detect_system_wakeup_ensure();\n     success = GetQueuedCompletionStatusEx(loop->iocp,\n                                           overlappeds,\n-                                          ARRAY_SIZE(overlappeds),\n+                                          128,\n                                           &count,\n                                           timeout,\n                                           FALSE);\n@@ -589,6 +625,7 @@\n     }\n     break;\n   }\n+  bn_poll_clear(overlappeds, success ? count : 0, buffer_mode, 2);\n }\n \n \n@@ -767,7 +804,10 @@\n   DWORD timeout;\n   int r;\n   int can_sleep;\n-\n+  OVERLAPPED_ENTRY overlappeds[128];\n+  unsigned int buffer_mode = bn_poll_mode();\n+\n+  bn_poll_clear(overlappeds, 0, buffer_mode, 1);\n   r = uv__loop_alive(loop);\n   if (!r)\n     uv_update_time(loop);\n@@ -794,7 +834,7 @@\n \n     uv__metrics_inc_loop_count(loop);\n \n-    uv__poll(loop, timeout);\n+    uv__poll(loop, timeout, overlappeds, buffer_mode);\n \n     /* Process immediate callbacks (e.g. write_cb) a small fixed number of\n      * times to avoid loop starvation.*/\n'


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: prepare.py BUN_SOURCE MANIFEST")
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
    if manifest != temp / "runtime" / "manifest.json" or manifest.exists():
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
        "250214955aa10df16dbd06a9858948e8b1fb42e201e70f90af7408a605114826",
        b'      linksWithLld({ darwin, crossTarget }) &&\n      host.os !== "windows",',
        b"      linksWithLld({ darwin, crossTarget }),",
    )
    linker = patch_exact(
        original["linker"],
        "0c3456653c73da79e97ee9b3481ee0e280420ed0ed87960af3768d6af1e50052",
        b'  const libraryFolders = [\n    ...getFlagValues("/libpath:"),',
        b'  const libraryFolders = [\n    ...(process.platform === "win32" ? (process.env.LIB ?? "").split(";").filter(Boolean) : []),\n    ...getFlagValues("/libpath:"),',
    )
    objects = modify_neutral_objects(original["objects"])
    adjusted = {
        "config": config,
        "linker": linker,
        "objects": objects,
        "spawn": modify_spawn(original["spawn"]),
    }
    for name, (before, after) in changes_for(root).items():
        original[name], adjusted[name], paths[name] = before, after, root / name
    webkit = "4d45755fed4aeef19e95beb90d3d0c884a2812bd"
    archive = "53a5dd02d84c5b159fc17bc9d2c510145631e2f953ecaf962d9f85385bdbf158"
    deps = root / "scripts/build/deps"
    assert f'WEBKIT_VERSION = "{webkit}"' in (deps / "webkit.ts").read_text()
    # This version predates webkit.sha256. Verify bytes before extraction.
    paths["download"] = root / "scripts/build/download.ts"
    original["download"] = paths["download"].read_bytes()
    marker = b"    await downloadWithRetry(url, tarballPath, name);"
    adjusted["download"] = patch_exact(
        original["download"],
        "19c2331234da15774e8f5891947798eacfadb7b4a4403e8defea0ae1393e872d",
        marker,
        marker
        + f"""
    if (url.includes("/oven-sh/WebKit/")) {{
      if (!url.endsWith("/autobuild-{webkit}/bun-webkit-windows-amd64-lto-aot.tar.gz") ||
          createHash("sha256").update(readFileSync(tarballPath)).digest("hex") !== "{archive}")
        throw new BuildError("Unexpected WebKit prebuild");
      writeFileSync(resolve(process.env.RUNNER_TEMP!, "runtime", "webkit.sha256"), "{archive}");
    }}""".encode(),
    ).replace(
        b"existsSync, readFileSync }", b"existsSync, readFileSync, writeFileSync }"
    )
    variant = "buffer"
    paths["libuv"] = deps / "libuv.ts"
    original["libuv"] = paths["libuv"].read_bytes()
    assert (
        b'const LIBUV_COMMIT = "8023581113b276e7c1aee3f82da57ca0893faab1";'
        in original["libuv"]
    )
    marker = b'    "patches/libuv/win-poll-no-reendgame-after-close.patch",\n'
    candidate = patch_exact(
        original["libuv"],
        "41a30294437a2dcb4dc0fef635aa2625afea4ae87ae12a682f46f52fa84234c0",
        marker,
        marker + b'    "patches/libuv/win-poll-buffer.patch",\n',
    )
    patch_file = root / "patches/libuv/win-poll-buffer.patch"
    assert not patch_file.exists()
    adjusted["libuv"] = candidate
    assert hashlib.sha256(PATCH).hexdigest() == "444f7fee6615380da66b1b35472807fab5ab91fc51b1ff345ea9b5b861ef214b"
    patch_file.write_bytes(PATCH)
    for name, path in paths.items():
        path.write_bytes(adjusted[name])
    manifest.write_text(
        json.dumps(
            {
                "variant": variant,
                "patch": hashlib.sha256(PATCH).hexdigest(),
                "webkit": webkit,
                "archive": archive,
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
