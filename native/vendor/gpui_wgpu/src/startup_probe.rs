//! Manual #1038 diagnostic. Flush once at shutdown, after the measured operations.
use std::{
    sync::{Mutex, OnceLock},
    time::Instant,
};

struct Trace {
    path: String,
    nonce: String,
    vulkan_only: bool,
    start: Instant,
    events: Mutex<Vec<(&'static str, u128)>>,
}
static TRACE: OnceLock<Trace> = OnceLock::new();

pub fn init() {
    let start = Instant::now();
    if let Ok(path) = std::env::var("BN_PROBE_FILE") {
        let nonce = std::env::var("BN_PROBE_NONCE").unwrap();
        let vulkan_only = std::env::var("BN_PROBE_MODE").unwrap() == "vulkan";
        assert!(
            TRACE
                .set(Trace {
                    path,
                    nonce,
                    vulkan_only,
                    start,
                    events: Mutex::new(Vec::with_capacity(64))
                })
                .is_ok()
        );
    }
}

pub fn vulkan_only() -> bool {
    TRACE.get().is_some_and(|trace| trace.vulkan_only)
}

pub fn mark(label: &'static str) {
    if let Some(trace) = TRACE.get() {
        let mut events = trace.events.lock().unwrap();
        if events.len() < 64 {
            events.push((label, trace.start.elapsed().as_nanos()));
        }
    }
}

pub fn flush() {
    use std::io::Write;
    if let Some(trace) = TRACE.get() {
        let mut file = std::fs::File::create_new(&trace.path).unwrap();
        writeln!(
            file,
            "{} {} {}",
            trace.nonce,
            std::process::id(),
            trace.vulkan_only
        )
        .unwrap();
        for (label, nanos) in trace.events.lock().unwrap().iter() {
            writeln!(file, "{label} {nanos}").unwrap();
        }
    }
}
