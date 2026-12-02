"""Temporarily instrument the pinned GPUI AppKit drag callback for issue #683.

This source transform is diagnostic only. Its synchronous trace I/O can affect
timing; it records no filenames or paths from the pasteboard.
"""

import hashlib
import sys
from pathlib import Path

EXPECTED = "5d3f576de7cad8861352ecf085b76bfc0fd520faa502aaeceafc59fed6bc85d0"


def transform(source: str) -> str:
    def replace(old: str, new: str) -> None:
        nonlocal source
        if source.count(old) != 1:
            raise ValueError("Unexpected pinned GPUI drag callback")
        source = source.replace(old, new, 1)

    anchor = 'extern "C" fn dragging_entered(\n'
    helper = '''// Temporary, bounded diagnostic for the external drag callback.
fn bn_drag_trace(event: &str, value: usize) {
    use std::io::Write as _;
    use std::sync::atomic::{AtomicUsize, Ordering};
    static COUNT: AtomicUsize = AtomicUsize::new(0);
    let Some(path) = std::env::var_os("BN_DRAG_CALLBACK_TRACE") else { return; };
    let count = COUNT.fetch_add(1, Ordering::Relaxed);
    if count > 512 { return; }
    let event = if count == 512 { "trace_overflow" } else { event };
    if let Ok(mut file) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
        let millis = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
            .map_or(0, |time| time.as_millis());
        let _ = writeln!(file, "{} {} {} {}", millis, std::process::id(), event, value);
    }
}

'''
    replace(anchor, helper + anchor)
    replace(
        '    let is_source_window = is_drag_from_this_window(this, dragging_info);\n'
        '    let window_state = unsafe { get_window_state(this) };\n'
        '    let position = drag_event_position(&window_state, dragging_info);\n'
        '    let paths = external_paths_from_event(dragging_info);',
        '    bn_drag_trace("entered", 0);\n'
        '    let is_source_window = is_drag_from_this_window(this, dragging_info);\n'
        '    let window_state = unsafe { get_window_state(this) };\n'
        '    let position = drag_event_position(&window_state, dragging_info);\n'
        '    let paths = external_paths_from_event(dragging_info);',
    )
    replace(
        '        && send_file_drop_event(window_state, event)\n',
        '        && { let accepted = send_file_drop_event(window_state, event); '
        'bn_drag_trace("delivered", usize::from(accepted)); accepted }\n',
    )
    replace(
        '    if pasteboard.is_null() {\n        return None;\n    }\n',
        '    if std::env::var_os("BN_DRAG_FORCE_UNAVAILABLE").is_some() {\n'
        '        bn_drag_trace("forced_unavailable", 0);\n        return None;\n    }\n'
        '    if pasteboard.is_null() {\n        bn_drag_trace("pasteboard_null", 0);\n'
        '        return None;\n    }\n'
        '    bn_drag_trace("pasteboard_present", 0);\n',
    )
    replace(
        '    let filenames = unsafe { filenames.as_ref() }?;\n',
        '    let filenames = match unsafe { filenames.as_ref() } {\n'
        '        Some(filenames) => filenames,\n'
        '        None => { bn_drag_trace("filenames_null", 0); return None; }\n'
        '    };\n    bn_drag_trace("filenames_count", filenames.len());\n',
    )
    return source


def main() -> None:
    path = Path(sys.argv[1])
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != EXPECTED:
        raise SystemExit("Refusing to instrument an unexpected GPUI source")
    updated = transform(data.decode())
    path.write_text(updated)
    print(hashlib.sha256(updated.encode()).hexdigest())


if __name__ == "__main__":
    main()
