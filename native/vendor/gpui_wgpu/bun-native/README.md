# Bun Native patched gpui_renderer_wgpu

This standalone copy comes from [GPUI `66c3bc717f3930b216031296cecaadd5b5f78767`](https://github.com/zed-industries/gpui/tree/66c3bc717f3930b216031296cecaadd5b5f78767/crates/gpui_renderer_wgpu), with upstream Apache-2.0 attribution preserved. `migration.patch` records the local integration changes against the unmodified source. `upstream.json` records the upstream file hashes, patch hash and workspace manifest hash; the quality verifier reverses the patch and checks every file.

The standalone manifest expands the upstream workspace dependencies, pins sibling GPUI packages to the same Git revision, and preserves the host's scoped optional credential and X11 binding configuration where applicable.

`x11-preference.patch` adds an opt-in Vulkan attempt for the first Linux X11
window. The renderer publishes its shared context only after successful setup.
The host's Linux tests compile the same preference module to cover eligibility
and fallback. See the [host guide](../../../gpui-host/README.md#linux-x11-renderer-startup).
