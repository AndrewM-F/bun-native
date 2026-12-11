"""Create a source-pinned diagnostic variant of the window unwatch callback."""

import hashlib
import sys
from pathlib import Path

EXPECTED = "e75cedfc7285f7b134bed4d1e861b125b29a5024b25188583eeb077ce545ad6b"
OLD = b"""  return () => {
    lifetime.listeners.delete(registration)
    registration.listener = undefined
  }
}
"""
NEW = b"""  return releaseWindow.bind(undefined, lifetime, registration)
}

function releaseWindow(lifetime: Lifetime, registration: Registration): void {
  lifetime.listeners.delete(registration)
  registration.listener = undefined
}
"""

if len(sys.argv) != 2:
    raise SystemExit("usage: bound-window-unwatch.py WINDOW_LIFETIME_SOURCE")
path = Path(sys.argv[1])
source = path.read_bytes()
if hashlib.sha256(source).hexdigest() != EXPECTED or source.count(OLD) != 1:
    raise ValueError("unexpected pinned window-lifetime source")
result = source.replace(OLD, NEW, 1)
path.write_bytes(result)
print(f"window-lifetime sha256: {EXPECTED} -> {hashlib.sha256(result).hexdigest()}")
