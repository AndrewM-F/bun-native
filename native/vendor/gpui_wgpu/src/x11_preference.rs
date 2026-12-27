//! Linux X11 first-window preference. Explicit device choices take priority.
use raw_window_handle::RawWindowHandle;
use std::ffi::{OsStr, OsString};

const TARGET: &str = "gpui_renderer_wgpu::wgpu_renderer";

/// A miss leaves the normal Vulkan + GL adapter selection to the caller.
pub(super) fn try_vulkan<T, E: std::fmt::Display>(
    window: RawWindowHandle,
    compositor_hint: bool,
    env: impl Fn(&str) -> Option<OsString>,
    initialize: impl FnOnce() -> Result<T, E>,
) -> Option<T> {
    if !matches!(window, RawWindowHandle::Xcb(_) | RawWindowHandle::Xlib(_))
        || compositor_hint
        || env("BUN_NATIVE_X11_PREFER_VULKAN").as_deref() != Some(OsStr::new("1"))
        || env("GPUI_DEVICE_ID").is_some()
    {
        return None;
    }

    log::info!(target: TARGET, "Trying Vulkan first on X11");
    match initialize() {
        Ok(renderer) => Some(renderer),
        Err(error) => {
            log::info!(target: TARGET, "Retrying X11 with Vulkan and GL: {error}");
            None
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use raw_window_handle::{WaylandWindowHandle, XcbWindowHandle, XlibWindowHandle};
    use std::{num::NonZeroU32, ptr::NonNull};

    fn enabled(key: &str) -> Option<OsString> {
        (key == "BUN_NATIVE_X11_PREFER_VULKAN").then(|| "1".into())
    }

    #[test]
    fn only_explicit_x11_preference_without_device_hints_attempts_vulkan() {
        let x11 = RawWindowHandle::Xlib(XlibWindowHandle::new(1));
        let wayland = RawWindowHandle::Wayland(WaylandWindowHandle::new(NonNull::dangling()));
        let unexpected = || -> Result<(), &str> { panic!("unexpected Vulkan attempt") };
        for value in [None, Some("0"), Some("true"), Some("")] {
            assert!(try_vulkan(x11, false, |_| value.map(Into::into), unexpected).is_none());
        }
        assert!(try_vulkan(wayland, false, enabled, unexpected).is_none());
        assert!(try_vulkan(x11, true, enabled, unexpected).is_none());
        assert!(try_vulkan(x11, false, |_| Some("1".into()), unexpected).is_none());
    }

    #[test]
    fn both_x11_handles_support_success_and_one_fallback_on_error() {
        for handle in [
            RawWindowHandle::Xcb(XcbWindowHandle::new(NonZeroU32::MIN)),
            RawWindowHandle::Xlib(XlibWindowHandle::new(1)),
        ] {
            let renderer = try_vulkan(handle, false, enabled, || Ok::<_, &str>("vk"));
            assert_eq!(renderer, Some("vk"));
            let mut attempted = false;
            let renderer = try_vulkan(handle, false, enabled, || {
                attempted = true;
                Err("no compatible surface")
            })
            .unwrap_or("normal");
            assert!(attempted);
            assert_eq!(renderer, "normal");
        }
    }
}
