//! Opt-in, bounded cross-thread evidence for a stalled native open or batch.
//! The streamed diagnostic can affect timing; it never extends deadlines.
use bun_native_protocol::{RequestId, WindowId};
use serde_json::json;
use std::fs::{File, OpenOptions};
use std::io::Write;
use std::path::Path;
use std::sync::{Mutex, OnceLock};
use std::time::Instant;

const MAX_RECORDS: usize = 256;
static TRACE: OnceLock<Option<Trace>> = OnceLock::new();

struct Trace {
    started: Instant,
    nonce: String,
    inner: Mutex<State>,
}
struct State {
    file: File,
    records: usize,
    failed: bool,
}

impl Trace {
    fn create(path: &Path, nonce: String) -> std::io::Result<Self> {
        if !path.is_absolute()
            || nonce.is_empty()
            || nonce.len() > 128
            || nonce.chars().any(char::is_control)
        {
            return Err(std::io::Error::new(
                std::io::ErrorKind::InvalidInput,
                "invalid trace configuration",
            ));
        }
        let file = OpenOptions::new().write(true).create_new(true).open(path)?;
        Ok(Self {
            started: Instant::now(),
            nonce,
            inner: Mutex::new(State {
                file,
                records: 0,
                failed: false,
            }),
        })
    }
    fn point(&self, phase: &'static str, id: RequestId, window_id: WindowId) {
        let Ok(mut state) = self.inner.lock() else {
            return;
        };
        if state.failed || state.records >= MAX_RECORDS {
            return;
        }
        state.records += 1;
        let phase = if state.records == MAX_RECORDS {
            "record_limit"
        } else {
            phase
        };
        let record = json!({"stage":"batch-diagnostic", "nonce":self.nonce, "pid":std::process::id(), "clock":"host_monotonic_relative", "elapsed_ns":self.started.elapsed().as_nanos().to_string(), "index":state.records, "phase":phase, "request_id":id, "window_id":window_id});
        if writeln!(state.file, "{record}").is_err() {
            state.failed = true;
            eprintln!("Bun Native batch diagnostic unavailable");
        }
    }
}

pub(crate) fn install_from_environment() {
    let trace = std::env::var_os("BUN_NATIVE_BATCH_TRACE").and_then(|path| {
        let nonce = match std::env::var("BUN_NATIVE_EVIDENCE_NONCE") {
            Ok(nonce) => nonce,
            Err(_) => {
                eprintln!("Bun Native batch diagnostic unavailable: missing evidence nonce");
                return None;
            }
        };
        match Trace::create(Path::new(&path), nonce) {
            Ok(trace) => Some(trace),
            Err(error) => {
                eprintln!("Bun Native batch diagnostic unavailable: {error}");
                None
            }
        }
    });
    let _ = TRACE.set(trace);
}

pub(crate) fn point(phase: &'static str, id: RequestId, window_id: WindowId) {
    if let Some(Some(trace)) = TRACE.get() {
        trace.point(phase, id, window_id);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;

    #[test]
    fn streamed_markers_correlate_threads_and_report_the_bound() {
        let path = std::env::temp_dir().join(format!(
            "bun-batch-trace-{}-{}.jsonl",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let correlation = std::process::id().to_string();
        assert!(Trace::create(Path::new("relative.jsonl"), correlation.clone()).is_err());
        assert!(Trace::create(&path, format!("{correlation}\n")).is_err());
        let trace = Arc::new(Trace::create(&path, correlation.clone()).unwrap());
        assert!(Trace::create(&path, correlation.clone()).is_err());
        let id = RequestId::try_from(3).unwrap();
        let window = WindowId::try_from(1).unwrap();
        let reader = trace.clone();
        std::thread::spawn(move || reader.point("reader_received", id, window))
            .join()
            .unwrap();
        trace.point("batch_dispatch", id, window);
        trace.point("batch_prepared", id, window);
        trace.point("batch_applied", id, window);
        trace.point("batch_reply_send_returned", id, window);
        for _ in 0..MAX_RECORDS {
            trace.point("batch_dispatch", id, window);
        }
        drop(trace);
        let data = std::fs::read_to_string(&path).unwrap();
        std::fs::remove_file(&path).unwrap();
        let rows: Vec<serde_json::Value> = data
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();
        assert_eq!(rows.len(), MAX_RECORDS);
        assert_eq!(rows[0]["phase"], "reader_received");
        assert_eq!(rows[0]["request_id"], 3);
        assert_eq!(rows[0]["window_id"], 1);
        assert_eq!(rows[0]["nonce"].as_str(), Some(correlation.as_str()));
        assert_eq!(rows[4]["phase"], "batch_reply_send_returned");
        assert_eq!(rows.last().unwrap()["phase"], "record_limit");
    }
}
