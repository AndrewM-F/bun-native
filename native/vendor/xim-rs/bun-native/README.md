# Patched zed-xim

This copy is from `zed-industries/xim-rs` at `16f35a2c881b815a2b6cdfd6687988e84f8447d8`; the upstream MIT license is retained in `LICENSE`. Editor settings, upstream CI configuration, and the upstream ignore file are omitted. The only source change widens the root `Cargo.toml` x11rb requirement from 0.13 to 0.14 so GPUI and the host share one protocol library. The original file hashes are in `upstream.json`; the quality test reconstructs and checks every upstream file. Remove this local patch when the pinned GPUI/XIM dependency supports x11rb 0.14.
