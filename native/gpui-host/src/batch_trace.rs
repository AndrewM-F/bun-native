//! Opt-in, bounded cross-thread evidence for a stalled native batch.
//! The streamed diagnostic can affect timing; it never extends deadlines.
use bun_native_protocol::{RequestId, WindowId};
use serde_json::json;
use std::fs::{File, OpenOptions};
use std::io::Write;
use std::path::Path;
use std::sync::{Mutex, OnceLock};
use std::time::Instant;

// Diagnostic branch only: retain a full workload without per-event file I/O.
const MAX_RECORDS: usize = 40_000;
static TRACE: OnceLock<Option<Trace>> = OnceLock::new();

struct Trace {
    started: Instant,
    wall_started_ns: u128,
    nonce: String,
    inner: Mutex<State>,
}
struct State {
    file: File,
    records: Vec<Record>,
    failed: bool,
}

struct Record {
    phase: &'static str,
    id: RequestId,
    window_id: WindowId,
    elapsed_ns: u128,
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
            wall_started_ns: std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos(),
            nonce,
            inner: Mutex::new(State {
                file,
                records: Vec::with_capacity(MAX_RECORDS),
                failed: false,
            }),
        })
    }
    fn point(&self, phase: &'static str, id: RequestId, window_id: WindowId) {
        let Ok(mut state) = self.inner.lock() else {
            return;
        };
        if state.failed || state.records.len() >= MAX_RECORDS {
            return;
        }
        let phase = if state.records.len() + 1 == MAX_RECORDS {
            "record_limit"
        } else {
            phase
        };
        state.records.push(Record {
            phase,
            id,
            window_id,
            elapsed_ns: self.started.elapsed().as_nanos(),
        });
    }

    fn write(&self) {
        let Ok(mut state) = self.inner.lock() else {
            return;
        };
        let records = std::mem::take(&mut state.records);
        for (index, item) in records.into_iter().enumerate() {
            let record = json!({"stage":"batch-diagnostic", "nonce":self.nonce, "pid":std::process::id(), "clock":"host_monotonic_relative", "elapsed_ns":item.elapsed_ns.to_string(), "wall_started_ns":self.wall_started_ns.to_string(), "index":index + 1, "phase":item.phase, "request_id":item.id, "window_id":item.window_id});
            if writeln!(state.file, "{record}").is_err() {
                state.failed = true;
                eprintln!("Bun Native batch diagnostic unavailable");
                break;
            }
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

pub(crate) fn write() {
    if let Some(Some(trace)) = TRACE.get() {
        trace.write();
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
        trace.write();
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
