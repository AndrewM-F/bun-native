#![cfg(any(target_os = "linux", target_os = "freebsd"))]
mod linux;

pub use linux::{current_platform, linux_platform};

use std::time::{Duration, Instant};

#[derive(Clone, Copy)]
pub struct TimerPoint {
    pub window: u32,
    pub scheduled: Instant,
    pub actual: Instant,
    pub period: Duration,
    pub tick: u64,
}

thread_local! {
    pub static X11_TIMER: std::cell::Cell<Option<TimerPoint>> = const { std::cell::Cell::new(None) };
}
