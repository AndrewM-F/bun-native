#![cfg(any(target_os = "linux", target_os = "freebsd"))]
mod linux;

pub use linux::{current_platform, linux_platform};

#[cfg(feature = "x11")]
mod click_frame;
#[cfg(feature = "x11")]
pub use click_frame::ClickFrame;
pub use gpui_renderer_wgpu::startup_probe;
