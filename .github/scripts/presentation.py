"""Measure pending presentation callbacks in the isolated, single-window Mac diagnostic."""

import hashlib
import sys
from pathlib import Path

source = Path(sys.argv[1])
s = source.read_bytes()
assert (
    hashlib.sha256(s).hexdigest()
    == "e6184c0362fc82c05a570115229e8278a566cc9a811eb6f2094fa37b17d2649f"
)
text = s.decode()
old = "        let Some(drawable) = layer.nextDrawable() else {"
assert text.count(old) == 1
text = text.replace(
    old,
    """        let tracing = *TRACE_PRESENT.get_or_init(|| std::env::var_os("BN_PRESENT_CALLBACK").is_some());
        let seq = FRAME.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        frame_note(0, seq, 0);
        let next = layer.nextDrawable();
        frame_note(1, seq, u64::from(next.is_some()));
        let Some(drawable) = next else {""",
)
old = "        if self.presents_with_transaction {"
assert text.count(old) == 1
text = text.replace(
    old,
    """        if tracing {
            let cb = RcBlock::new(move |item: ptr::NonNull<ProtocolObject<dyn MTLDrawable>>| {
                // SAFETY: Metal supplies a live drawable for this callback only.
                let time = unsafe { item.as_ref() }.presentedTime();
                frame_note(3, seq, (time * 1e9) as u64);
            });
            // SAFETY: Metal copies the block. It captures only a u64 and retains no drawable.
            unsafe { drawable.addPresentedHandler(RcBlock::as_ptr(&cb)); }
        }
        frame_note(2, seq, u64::from(self.presents_with_transaction));
"""
    + old,
)
old = """    pub fn destroy(&self) {
        // nothing to do
    }"""
assert text.count(old) == 1
text = text.replace(
    old,
    """    pub fn destroy(&self) {
        let Some(dir) = std::env::var_os("BN_METAL_TRACES") else { return };
        let file = std::path::PathBuf::from(dir).join(format!("{}.json", std::process::id()));
        let events = EVENTS.lock().unwrap().clone();
        let callback = TRACE_PRESENT.get().copied().unwrap_or(false);
        let origin = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
            - START.get_or_init(std::time::Instant::now).elapsed().as_nanos();
        let rows = events.iter().map(|(kind, seq, ns, value)| format!("[{kind},{seq},{ns},{value}]")).collect::<Vec<_>>().join(",");
        let json = format!(r#"{{"candidate":{callback},"origin_ns":{origin},"events":[{rows}]}}"#);
        let _ = std::fs::write(file, json);
    }""",
)
text += """
static START: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();
static TRACE_PRESENT: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
static FRAME: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static EVENTS: std::sync::Mutex<Vec<(u8,u64,u128,u64)>> = std::sync::Mutex::new(Vec::new());
fn frame_note(kind:u8, seq:u64, value:u64) {
    let ns = START.get_or_init(std::time::Instant::now).elapsed().as_nanos();
    let mut log = EVENTS.lock().unwrap();
    if log.len() < 65536 { log.push((kind, seq, ns, value)); }
}
"""
source.write_text(text)
