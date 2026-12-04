"""Apply the existing Windows build workaround to exact canary inputs only."""

import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    "build_adjustment", HERE / "shorten-upstream-build.py"
)
ADJUST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ADJUST)

CANARY_HASHES = {
    "scripts/build/aot.ts": "378856d99a414ab544dbd7ed0e2146c0469fd22c0a5136d694c15577fb23d51e",
    "src/codegen/builtins/index.ts": "bcf3d833652cfcd6bb71c37c3d976c9f2795628e5566cbb541385f141b667d25",
    "scripts/build/codegen.ts": "e54421eb92dfe1a5fe270f5d51940399eef6ba872ea0ac6a8a5c1db696ce10a7",
    "src/codegen/bindgen.ts": "0ee01d998363b21689ad8d6f51c93e6789ecef191105a359b1c5465e2cc5d764",
}
ADJUST.CHANGES = {
    name: (CANARY_HASHES[name], replacements)
    for name, (_, replacements) in ADJUST.CHANGES.items()
}
ADJUST.ICU_SHA256 = "e5208a1de1c84ce23f3b3f77d64536e4474b1d1bf835c089a8b4b34c31ad9dca"
ADJUST.TIMER_SOURCE_SHA256 = (
    "f75bc697966486ba7a25911f25eaa290eefdef5854c96e6adb60a05f39a65c9c"
)

if __name__ == "__main__":
    ADJUST.main()
