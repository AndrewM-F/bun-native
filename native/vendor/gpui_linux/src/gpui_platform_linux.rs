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

use gpui::AnyWindowHandle;
use std::cell::Cell;
#[derive(Clone, Copy)]
struct Click {
    xid: u32,
    handle: AnyWindowHandle,
    expires: Instant,
}
thread_local! {
    static RELEASE: Cell<Option<Click>> = const { Cell::new(None) };
    static CLICK: Cell<Option<Click>> = const { Cell::new(None) };
    static PENDING: Cell<Option<Click>> = const { Cell::new(None) };
    pub static WAKE_COUNT: Cell<u32> = const { Cell::new(0) };
    pub static IN_WAKE: Cell<bool> = const { Cell::new(false) };
}

pub fn arm_click(handle: AnyWindowHandle) {
    if let Some(release) = RELEASE.take().filter(|release| release.handle == handle) {
        CLICK.set(Some(release));
    }
}

pub fn clicked_batch(handle: AnyWindowHandle) {
    if let Some(click) = CLICK.get().filter(|click| click.handle == handle) {
        CLICK.set(None);
        if Instant::now() < click.expires {
            PENDING.set(Some(click));
        }
    }
}
