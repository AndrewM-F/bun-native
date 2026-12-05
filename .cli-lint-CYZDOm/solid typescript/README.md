# solid typescript

This project uses the surrounding Bun Native checkout and its pinned dependencies.
Run `bun install --frozen-lockfile` in the checkout first; no Rust compiler is needed when you supply a prebuilt host.

- `bun run check` checks TypeScript or checked JavaScript.
- `bun run format` applies Bun's built-in formatter; `bun run format:check` only reports differences.
- `bun run lint` runs the checkout's pinned oxlint with the checkout's lint rules, or this project's own `.oxlintrc.json`.
- `bun run dev --host /absolute/path/to/bun-native-host` bundles and opens the app once. Close the window or press Ctrl-C to end it.
- Add `--watch` to remount after source edits with joined teardown. State resets on every successful edit; state-preserving hot reload is not implemented.
- `bun run build --host /absolute/path/to/bun-native-host --host-profile release` creates an unsigned same-platform AOT app in `dist`. The output directory must be empty.

This app uses the Solid adapter (`@bun-native/solid`). Components run once and signals update only the native nodes that read them. Pass the component itself to `render(App, window)`. `solid-js/web` and DOM components are not available. Build the interface from native elements such as `box`, `text`, `button` and `input`; CSS selectors and browser events do not apply.

Keep the template's optional development IPC hooks: they report readiness and clean up the renderer and owned host before a replacement starts. The host is supplied explicitly and never downloaded or rebuilt.

See the checkout's [getting-started guide](../../docs/getting-started.md) for the SolidJS walkthrough, debugging and upgrade steps, and `docs/developer-tooling.md` for requirements and limitations.
