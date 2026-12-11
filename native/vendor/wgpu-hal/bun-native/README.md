# Bun Native patched wgpu-hal 31.0.1

This crate retains the reviewed EGL initialization rollback, owner pbuffer release, and RenderDoc null-table guards on upstream wgpu `c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951`. Upstream Apache-2.0/MIT notices are preserved. `upstream.json` records the Git tree, original file hashes and patch hashes. The quality verifier reconstructs the upstream tree, reverses the patches and checks the standalone manifest against the upstream workspace. The manifest uses registry siblings to match the wgpu 31 dependency graph.
