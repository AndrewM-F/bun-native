"""Prepare a candidate only in the disposable hosted checkout."""

import hashlib
import os
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
p = root / "packages/solid/src/mount.ts"
s = p.read_text()
if (
    os.environ.get("GITHUB_ACTIONS") != "true"
    or root != Path(os.environ.get("GITHUB_WORKSPACE", "")).resolve()
    or hashlib.sha256(p.read_bytes()).hexdigest()
    != "6395762b787d7929cf616b083d91b171df14e756196f33cf8195391049f2ce55"
):
    raise ValueError("Expected exact disposable hosted source")
anchor = (
    "/** Mount one Solid owner into an independently disposable native container. */"
)
helper = """type ErrorState = {
  mounted: boolean
  initial: { cause: unknown } | undefined
  fail: ((cause: unknown) => void) | undefined
}

function isolatedErrorHandler(state: ErrorState): (cause: unknown) => void {
  return (cause) => {
    if (state.mounted) state.fail?.(cause)
    else state.initial ??= { cause }
  }
}

"""
old = """        onCleanup(dispose)
        // An error from a later reactive update ends only this root, as in
        // React, instead of escaping through whichever setter (usually a
        // native listener) ran it and ending the application. An error while
        // evaluating the component still rejects `ready` synchronously.
        let mounted = false
        let initial: { cause: unknown } | undefined
        catchError(
          () => renderer.insert(container, component()),
          (cause) => {
            if (mounted) fail(cause)
            else initial ??= { cause }
          }
        )
        if (initial) throw initial.cause
        mounted = true"""
new = """        const state: ErrorState = { mounted: false, initial: undefined, fail }
        onCleanup(() => {
          try { dispose() } finally { state.fail = undefined; state.initial = undefined }
        })
        catchError(() => renderer.insert(container, component()), isolatedErrorHandler(state))
        if (state.initial) throw state.initial.cause
        state.mounted = true"""
if s.count(anchor) != 1 or s.count(old) != 1:
    raise RuntimeError("Unexpected pinned Solid source")
s = s.replace(anchor, helper + anchor).replace(old, new)
p.write_text(s)
print("Disposable candidate SHA-256:", hashlib.sha256(p.read_bytes()).hexdigest())
