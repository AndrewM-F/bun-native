//! Opt-in diagnostic for the application's own HWND. Only expose composition
//! flags while the original procedure is processing that message. Never read
//! the character in WPARAM, query surrounding text, or intercept input.
#![allow(
    unsafe_code,
    reason = "thread-owned Win32 subclass with no retained pointers"
)]

use std::cell::Cell;
use windows_sys::Win32::{
    Foundation::{HWND, LPARAM, LRESULT, WPARAM},
    System::Threading::GetCurrentThreadId,
    UI::{
        Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
        WindowsAndMessaging::{GetWindowThreadProcessId, WM_IME_COMPOSITION, WM_NCDESTROY},
    },
};

thread_local! {
    static DISPATCH: Cell<Option<(usize, u32)>> = const { Cell::new(None) };
}

/// Attach only from the UI thread that owns this window. The reference value
/// is the integer window ID, never a Rust address or an OS handle.
pub fn observe(handle: isize, window: u64) -> bool {
    let Ok(id) = usize::try_from(window) else {
        return false;
    };
    let hwnd = handle as HWND;
    let mut pid = 0;
    // SAFETY: Win32 validates the opaque handle. The callback is static and
    // does not own memory. No other thread can destroy this window mid-call.
    unsafe {
        !hwnd.is_null()
            && GetWindowThreadProcessId(hwnd, &mut pid) == GetCurrentThreadId()
            && pid == std::process::id()
            && SetWindowSubclass(hwnd, Some(dispatch), 1, id) != 0
    }
}

pub fn composition_flags(window: u64) -> Option<u32> {
    let (id, flags) = DISPATCH.get()?;
    (id as u64 == window).then_some(flags)
}

unsafe extern "system" fn dispatch(
    hwnd: HWND,
    message: u32,
    wparam: WPARAM,
    lparam: LPARAM,
    subclass: usize,
    id: usize,
) -> LRESULT {
    // SAFETY: called by comctl32 with this registration's HWND and ID. Remove
    // on teardown and forward every message, with all arguments unchanged.
    if message == WM_NCDESTROY {
        unsafe { RemoveWindowSubclass(hwnd, Some(dispatch), subclass) };
    }
    // Mask unrelated reentrant messages, then restore the outer dispatch.
    let previous = DISPATCH.replace((message == WM_IME_COMPOSITION).then_some((id, lparam as u32)));
    let result = unsafe { DefSubclassProc(hwnd, message, wparam, lparam) };
    DISPATCH.set(previous);
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn composition_scope_is_window_specific_and_does_not_accept_null_handles() {
        assert!(!observe(0, 1));
        assert_eq!(composition_flags(1), None);
        DISPATCH.set(Some((1, 8)));
        assert_eq!(composition_flags(1), Some(8));
        assert_eq!(composition_flags(2), None);
        DISPATCH.set(None);
    }
}
