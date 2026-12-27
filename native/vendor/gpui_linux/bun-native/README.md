# Bun Native patched gpui_platform_linux

This standalone copy comes from [GPUI `66c3bc717f3930b216031296cecaadd5b5f78767`](https://github.com/zed-industries/gpui/tree/66c3bc717f3930b216031296cecaadd5b5f78767/crates/gpui_platform_linux), with upstream Apache-2.0 attribution preserved. `migration.patch` records the local integration changes against the unmodified source. `upstream.json` records the upstream file hashes, patch hash and workspace manifest hash; the quality verifier reverses the patches and checks every file.

The standalone manifest expands the upstream workspace dependencies, pins sibling GPUI packages to the same Git revision, and preserves the host's scoped optional credential and X11 binding configuration where applicable.

`click-frame.patch` lets the host claim one frame request during an X11
left-button release. Each visible window's periodic refresh registration owns its
pending request and rate limit. The client checks pending requests after
foreground work and X11 event processing, outside the active GPUI update.
Hiding or closing a window drops the registration and invalidates its requests.
