# Vendored XIM source

This is the MIT-licensed `zed-industries/xim-rs` tree at commit
`16f35a2c881b815a2b6cdfd6687988e84f8447d8`, already pinned by GPUI. Its
manifest changes the X11 dependency from 0.13 to 0.14 so the Linux host,
GPUI and XIM share one version. The upstream CI and editor configuration are
omitted. `upstream.json` records the original file hashes; the quality test
checks the inventory, source bytes and the manifest adjustment. Two upstream
whitespace-only defects are normalized for the repository's whitespace gate.
`ascii-designation.patch` fixes the decoder treating the `ESC ( B` ASCII
designation as text, including after Japanese input, and preserves literal
initial text that resembles a designation. The verifier reverses that
reviewed patch before comparing the original upstream source hash.
Remove this local copy when a compatible GPUI/XIM revision supports the upgrade.
