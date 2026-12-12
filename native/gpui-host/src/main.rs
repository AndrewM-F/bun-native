mod batch_trace;
mod channel;
mod command_receive;
mod evidence;
#[cfg(any(target_os = "macos", test))]
mod frame_pacing;
mod host_startup;
mod input;
mod phases;
#[cfg(target_os = "macos")]
mod sample_watch;
mod services;
mod session;
mod startup_log;
mod state;
mod style;
mod view;

use bun_native_protocol::{Command, ErrorCode, Event};
use channel::Incoming;
use gpui::{App, QuitMode};
use session::Session;
use std::time::Duration;

const COMMANDS_PER_TURN: usize = 16;
const COMMAND_TIME_BUDGET: Duration = Duration::from_millis(4);
const COMMAND_YIELD_DELAY: Duration = Duration::from_millis(1);

fn main() {
    let mut host_startup = host_startup::HostStartup::from_environment();
    #[cfg(windows)]
    if let Some(code) = services::console_interrupt_helper(std::env::args_os().skip(1)) {
        std::process::exit(code);
    }
    let policy = match services::policy(std::env::args_os().skip(1)) {
        Ok(policy) => policy,
        Err(message) => {
            eprintln!("Bun Native: {message}");
            std::process::exit(2);
        }
    };
    if let Some(trace) = &mut host_startup {
        trace.point(0);
    }
    startup_log::install_from_environment();
    phases::install_from_environment();
    batch_trace::install_from_environment();
    #[cfg(target_os = "macos")]
    sample_watch::start();
    let (commands, events) = channel::connect();
    let evidence = evidence::Evidence::from_environment();
    if let Some(trace) = &mut host_startup {
        trace.point(1);
    }
    #[cfg(target_os = "macos")]
    let application = {
        // Device discovery and platform setup are independent; join before
        // selecting the frame source or allowing GPUI to open a window.
        let (platform, device) = std::thread::scope(|scope| {
            let device = scope.spawn(bun_native_macos_surface::system_metal_device_name);
            let platform = gpui_platform::current_platform(false);
            (
                platform,
                device.join().expect("Metal device discovery panicked"),
            )
        });
        frame_pacing::configure(device.as_deref());
        gpui::Application::with_platform(platform)
    };
    #[cfg(not(target_os = "macos"))]
    let application = gpui_platform::application();
    if let Some(trace) = &mut host_startup {
        trace.point(2);
    }
    application
        .with_quit_mode(QuitMode::Explicit)
        .run(move |cx: &mut App| {
            if let Some(trace) = &mut host_startup {
                trace.point(3);
            }
            input::bind_keys(cx);
            view::bind_keys(cx);
            let mut session = Session::new(events, evidence, policy, cx);
            if let Some(trace) = &mut host_startup {
                trace.point(4);
            }
            cx.spawn(async move |cx| {
                let executor = cx.background_executor().clone();
                let mut turn_started = executor.now();
                let mut commands_in_turn = 0;
                let mut budget_exhausted = false;
                while let Ok((incoming, suspended)) = command_receive::receive(&commands).await {
                    let batch = match &incoming {
                        Incoming::Command(command) => match command.command() {
                            Command::Batch { id, window_id, .. } => Some((*id, *window_id)),
                            _ => None,
                        },
                        _ => None,
                    };
                    if let Some((id, window_id)) = batch {
                        #[cfg(target_os = "macos")]
                        sample_watch::end(id.get());
                        batch_trace::point(
                            if suspended {
                                "receive_suspended"
                            } else {
                                "receive_ready"
                            },
                            id,
                            window_id,
                        );
                    }
                    if suspended {
                        // A pending receive returned control to the executor.
                        turn_started = executor.now();
                        commands_in_turn = 0;
                    } else if budget_exhausted {
                        // Ready receives do not yield to native input or paint.
                        if let Some((id, window_id)) = batch {
                            batch_trace::point("yield_started", id, window_id);
                        }
                        executor.timer(COMMAND_YIELD_DELAY).await;
                        if let Some((id, window_id)) = batch {
                            batch_trace::point("yield_finished", id, window_id);
                        }
                        turn_started = executor.now();
                        commands_in_turn = 0;
                    }
                    if let Some(trace) = &mut host_startup {
                        trace.point(5);
                    }
                    let pending = cx.update(|cx| match incoming {
                        Incoming::Command(command) => session.dispatch(command, cx),
                        Incoming::InvalidFrame => {
                            session.finish(
                                Event::Error {
                                    id: None,
                                    code: ErrorCode::InvalidCommand,
                                    message: "invalid, oversized or truncated command frame".into(),
                                },
                                cx,
                            );
                            None
                        }
                        Incoming::Disconnected => {
                            session.disconnect(cx);
                            None
                        }
                    });
                    if let Some(pending) = pending {
                        let (context, result) = pending.resolve().await;
                        cx.update(|cx| session.complete_open(context, result, cx));
                    }
                    if let Some(mut trace) = host_startup.take() {
                        trace.point(6);
                        trace.write();
                    }
                    if session.finishing() {
                        break;
                    }
                    commands_in_turn += 1;
                    budget_exhausted = commands_in_turn >= COMMANDS_PER_TURN
                        || executor.now() - turn_started >= COMMAND_TIME_BUDGET;
                }
                crate::batch_trace::write();
                phases::write();
            })
            .detach();
        });
}
