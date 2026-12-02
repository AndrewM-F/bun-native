"""Add diagnostic GC phase markers to one disposable workload copy."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

source = Path(sys.argv[1])
transform = Path(__file__).with_name("react-dispatch-control.py")
spec = importlib.util.spec_from_file_location("phase_transform", transform)
if not spec or not spec.loader:
    raise ValueError("GC phase marker transform unavailable")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original = source.read_bytes()
marked = module.phase_marked_workload(original.decode().replace("\r\n", "\n")).encode()
source.write_bytes(marked)
print(
    json.dumps(
        {
            "originalSha256": hashlib.sha256(original).hexdigest(),
            "markedSha256": hashlib.sha256(marked).hexdigest(),
        }
    )
)
