"""Instrument the fetched pinned GPUI renderer only for this closed diagnostic."""
from pathlib import Path
import hashlib
import os

paths = list((Path.home() / '.cargo/git/checkouts').glob('gpui-*/66c3bc7/crates/gpui_platform_apple/src/metal_renderer.rs'))
if len(paths) != 1:
    raise SystemExit(f'Expected one pinned renderer, found {len(paths)}')
p = paths[0]
s = p.read_text()
before = hashlib.sha256(s.encode()).hexdigest()
old = '''        let Some(drawable) = layer.nextDrawable() else {'''
new = '''        let diagnostic_start = if diagnostic_drawable_enabled() {
            Some((std::time::SystemTime::now(), std::time::Instant::now()))
        } else {
            None
        };
        let next_drawable = layer.nextDrawable();
        if let Some((wall, start)) = diagnostic_start {
            diagnostic_drawable_record(wall, start.elapsed());
        }
        let Some(drawable) = next_drawable else {'''
assert s.count(old) == 1
s = s.replace(old, new)
old = '''    pub fn destroy(&self) {
        // nothing to do
    }'''
new = '''    pub fn destroy(&self) {
        diagnostic_drawable_flush();
    }'''
assert s.count(old) == 1
s = s.replace(old, new)
s += r'''

// Diagnostic branch only: buffered timings, flushed at normal window teardown.
static DIAGNOSTIC_DRAWABLE: std::sync::OnceLock<std::sync::Mutex<Vec<(u128, u128)>>> = std::sync::OnceLock::new();
fn diagnostic_drawable_enabled() -> bool {
    static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ENABLED.get_or_init(|| std::env::var_os("BN_DIAGNOSTIC_GPU_DIR").is_some())
}
fn diagnostic_drawable_record(wall: std::time::SystemTime, duration: std::time::Duration) {
    let Ok(wall) = wall.duration_since(std::time::UNIX_EPOCH) else { return };
    let mut records = DIAGNOSTIC_DRAWABLE.get_or_init(Default::default).lock().unwrap();
    if records.len() < 20_000 { records.push((wall.as_nanos(), duration.as_nanos())); }
    else if records.len() == 20_000 { records.push((0, 0)); }
}
fn diagnostic_drawable_flush() {
    use std::fmt::Write as _;
    let Some(dir) = std::env::var_os("BN_DIAGNOSTIC_GPU_DIR") else { return };
    let Some(records) = DIAGNOSTIC_DRAWABLE.get() else { return };
    let Ok(records) = records.lock() else { return };
    let mut text = String::new();
    for (wall, duration) in records.iter() { let _ = writeln!(text, "{wall}\t{duration}"); }
    let path = std::path::PathBuf::from(dir).join(format!("{}.tsv", std::process::id()));
    let _ = std::fs::write(path, text);
}
'''
p.write_text(s)
out=Path(os.environ['RUNNER_TEMP'])/'phase-diagnostic'
out.mkdir(parents=True,exist_ok=True)
(out/'renderer-hashes.txt').write_text(f'original {before}\nmodified {hashlib.sha256(s.encode()).hexdigest()}\n')
(out/'renderer-instrumented.rs').write_text(s)
