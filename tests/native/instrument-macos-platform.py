"""Diagnostic-only instrumentation of the exact pinned GPUI checkout on a runner."""
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
changes = [
    (
        '    pub fn new(headless: bool) -> Self {\n        let marker = main_thread_marker()',
        '''    pub fn new(headless: bool) -> Self {
        let startup_clock = (std::env::var("BUN_NATIVE_HOST_STARTUP_TRACE").as_deref() == Ok("1"))
            .then(std::time::Instant::now);
        let mut startup_samples = Vec::new();
        macro_rules! startup_point {
            () => { if let Some(clock) = startup_clock { startup_samples.push(clock.elapsed().as_nanos()); } };
        }
        let marker = main_thread_marker()''',
    ),
    ('        let dispatcher = Arc::new(AppleDispatcher::new());',
     '        startup_point!();\n        let dispatcher = Arc::new(AppleDispatcher::new());\n        startup_point!();'),
    ('        let keyboard_layout = MacKeyboardLayout::new();',
     '        startup_point!();\n        let keyboard_layout = MacKeyboardLayout::new();\n        startup_point!();'),
    ('        let keyboard_mapper = Rc::new(MacKeyboardMapper::new(keyboard_layout.id()));',
     '        let keyboard_mapper = Rc::new(MacKeyboardMapper::new(keyboard_layout.id()));\n        startup_point!();'),
    ('        Self(state, marker)\n    }',
     r'''        startup_point!();
        if let Some(path) = startup_clock.and_then(|_| std::env::var_os("BUN_NATIVE_EVIDENCE_LOG")) {
            if let Ok(mut file) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
                let line = format!("{{\"stage\":\"mac-platform-phases\",\"samples_ns\":{:?}}}\n", startup_samples);
                let _ = std::io::Write::write_all(&mut file, line.as_bytes());
            }
        }
        Self(state, marker)
    }'''),
]
for old, new in changes:
    if source.count(old) != 1:
        raise SystemExit(f'expected exactly one source anchor, found {source.count(old)}: {old!r}')
    source = source.replace(old, new, 1)
path.write_text(source)
