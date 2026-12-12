//! Diagnostic-only sampling of this host when a batch remains queued.
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

static PENDING: AtomicU64 = AtomicU64::new(0);

pub(crate) fn start() {
    let Some(dir) = std::env::var_os("BN_DIAGNOSTIC_SAMPLE_DIR") else {
        return;
    };
    let dir = std::path::PathBuf::from(dir);
    if !dir.is_absolute() || !dir.is_dir() {
        return;
    }
    std::thread::spawn(move || {
        loop {
            std::thread::sleep(Duration::from_millis(2));
            let id = PENDING.load(Ordering::Acquire);
            if id == 0 {
                continue;
            }
            std::thread::sleep(Duration::from_millis(8));
            if PENDING.load(Ordering::Acquire) != id {
                continue;
            }
            let pid = std::process::id();
            let stem = format!("host-{pid}-request-{id}");
            let timestamp = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos();
            let _ = std::fs::write(
                dir.join(format!("{stem}.meta")),
                format!("pid={pid}\nrequest={id}\ntrigger_epoch_ns={timestamp}\n"),
            );
            let path = dir.join(format!("{stem}.txt"));
            if let Ok(file) = std::fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(path)
            {
                let _ = std::process::Command::new("/usr/bin/sample")
                    .arg(pid.to_string())
                    .arg("1")
                    .stdout(file)
                    .stderr(std::process::Stdio::null())
                    .status();
            }
            break;
        }
    });
}

pub(crate) fn begin(id: u64) {
    PENDING.store(id, Ordering::Release);
}
pub(crate) fn end(id: u64) {
    let _ = PENDING.compare_exchange(id, 0, Ordering::AcqRel, Ordering::Acquire);
}
