//! Which source paces the macOS host's frames.
//!
//! GPUI 0.3 paces macOS 14+ windows with a view `CADisplayLink`, and uses
//! `CVDisplayLink` on earlier systems. Retain the existing paravirtual-device
//! fallback to `CVDisplayLink` while the new renderer is qualified. The old
//! `CAMetalDisplayLink` path exhibited stale paints on that device; the new
//! path has not yet been qualified by that historical evidence.

/// `MTLDevice.name` of the virtual GPU of Apple's Virtualization framework,
/// as the hosted runners report it (`CAMetalLayer.device` in the renderer
/// evidence).
const PARAVIRTUAL_DEVICE: &str = "Apple Paravirtual device";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum FrameSource {
    /// GPUI's view display link on macOS 14+.
    ViewDisplayLink,
    /// GPUI's `CVDisplayLink` path, requested by the host.
    CvDisplayLink,
}

impl FrameSource {
    pub(crate) fn for_device(name: Option<&str>, view_link_supported: bool) -> Self {
        if !view_link_supported || name == Some(PARAVIRTUAL_DEVICE) {
            Self::CvDisplayLink
        } else {
            Self::ViewDisplayLink
        }
    }

    /// Whether the host dirties the backing layer so AppKit's deferred
    /// `displayLayer:` pass draws external commits.
    ///
    /// The view `CADisplayLink` can pause while idle and needs that pass. The
    /// `CVDisplayLink` keeps ticking and draws any refreshed window on its next
    /// frame. On the paravirtual device a `displayLayer:` pass while the window
    /// was visible was the last frame shown: main run 43152733468 (overlays,
    /// development) painted revision 2 in that synchronous pass 2 ms after the
    /// invalidation and never painted again, so the modal dialog stayed off
    /// screen; the Solid dark theme ended the same way.
    pub(crate) fn invalidates_layer(self) -> bool {
        self == Self::ViewDisplayLink
    }

    pub(crate) fn name(self) -> &'static str {
        match self {
            Self::ViewDisplayLink => "CADisplayLink",
            Self::CvDisplayLink => "CVDisplayLink",
        }
    }
}

#[cfg(target_os = "macos")]
static CHOSEN: std::sync::OnceLock<FrameSource> = std::sync::OnceLock::new();

/// Choose the frame source before GPUI opens any window.
#[cfg(target_os = "macos")]
pub(crate) fn configure(device: Option<&str>) {
    // Isolated hosted comparison, #983. Only remove the paravirtual override.
    let device = if std::env::var_os("BN_DIAGNOSTIC_VIEW_LINK").is_some() {
        None
    } else {
        device
    };
    let source = FrameSource::for_device(device, gpui_macos::view_display_link_supported());
    if source == FrameSource::CvDisplayLink {
        gpui_macos::disable_view_display_link();
    }
    let _ = CHOSEN.set(source);
}

/// The frame source chosen by [`configure`], for the renderer evidence.
#[cfg(target_os = "macos")]
pub(crate) fn chosen() -> Option<FrameSource> {
    CHOSEN.get().copied()
}

/// Whether external commits dirty the backing layer, see
/// [`FrameSource::invalidates_layer`]. GPUI's default applies until
/// [`configure`] runs.
#[cfg(target_os = "macos")]
pub(crate) fn invalidates_layer() -> bool {
    chosen().is_none_or(FrameSource::invalidates_layer)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frame_source_matches_device_and_platform_support() {
        assert_eq!(
            FrameSource::for_device(Some("Apple Paravirtual device"), true),
            FrameSource::CvDisplayLink
        );
        for name in [
            Some("Apple M4 Max"),
            Some("Apple M1"),
            Some("AMD Radeon Pro 5500M"),
            None,
        ] {
            assert_eq!(
                FrameSource::for_device(name, true),
                FrameSource::ViewDisplayLink,
                "{name:?}"
            );
        }
        assert_eq!(
            FrameSource::for_device(Some("Apple M1"), false),
            FrameSource::CvDisplayLink
        );
        assert!(FrameSource::ViewDisplayLink.invalidates_layer());
        assert!(!FrameSource::CvDisplayLink.invalidates_layer());
        assert_eq!(FrameSource::CvDisplayLink.name(), "CVDisplayLink");
        assert_eq!(FrameSource::ViewDisplayLink.name(), "CADisplayLink");
    }
}
