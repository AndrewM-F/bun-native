"""Instrument an immutable diagnostic source and produce a one-line A/B variant."""
import hashlib
import sys
from pathlib import Path

ROOT = Path('.')
SPECS = {
    'tests/native/macos-drag-source.m': '1c0a395d622080be1f3c59ad5018971a5a80ae7e8cdff7d15ff6e8c0f18b70f6',
    'tests/native/macos-drag-session-test.m': 'a0aa41bdf63f69053ed131402ea08dbef2c9ac459e298766ef9fde6da4ff9334',
    'tests/native/drag-source.ts': 'aad039554fdf6ec08c94a05d130d93d8f852a69f6f3711ab2d35cfe6d10d7c51',
    'native/vendor/gpui_macos/src/window.rs': '967f76c17c3bff706187414c2b00a9ea5e9a570a60ce0595e05fad4bb4031929',
}

def replace_once(value: str, old: str, new: str) -> str:
    if value.count(old) != 1:
        raise ValueError(f'Expected exactly one occurrence: {old!r}')
    return value.replace(old, new, 1)

def main() -> None:
    output = Path(sys.argv[1])
    contents = {}
    for name, digest in SPECS.items():
        raw = (ROOT / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f'Unexpected source hash: {name}')
        contents[name] = raw.decode()
    name = 'tests/native/macos-drag-source.m'
    source = contents[name]
    source = replace_once(source, 'static NSInteger sessionMoves;', 'static NSInteger sessionMoves;\nstatic NSInteger sessionSequence;')
    source = replace_once(source, '        sessionMoves = 0;', '        sessionMoves = 0;\n        sessionSequence = -1;')
    source = replace_once(source, '    (void)session;\n    @synchronized(sessionLock) {\n        sessionMoves++;', '    @synchronized(sessionLock) {\n        sessionSequence = session.draggingSequenceNumber;\n        sessionMoves++;')
    source = replace_once(source, 'static NSInteger session_moves(CGPoint *point) {', 'static NSInteger session_sequence(void) {\n    @synchronized(sessionLock) { return sessionSequence; }\n}\n\nstatic NSInteger session_moves(CGPoint *point) {')
    source = replace_once(source, '@"sourceReposts": @(sourceReposts), @"reposts": @(reposts)};', '@"sourceReposts": @(sourceReposts), @"reposts": @(reposts), @"sequence": @(session_sequence())};')
    line = '    session.draggingFormation = NSDraggingFormationNone;\n'
    candidate = replace_once(source, line, '')
    contents[name] = source
    name = 'tests/native/macos-drag-session-test.m'
    test = contents[name]
    test = replace_once(test, '@implementation FakeSession\n', '@implementation FakeSession\n- (NSInteger)draggingSequenceNumber { return 42; }\n')
    test = replace_once(test, 'if (sessionMoves != 0) {', 'if (sessionMoves != 0 || session_sequence() != -1) {')
    test = replace_once(test, 'if (session_moves(&point) != 1 || point.x != 362 || point.y != 355) {', 'if (session_moves(&point) != 1 || session_sequence() != 42 || point.x != 362 || point.y != 355) {')
    contents[name] = test
    name = 'tests/native/drag-source.ts'
    contents[name] = replace_once(contents[name], "        this.trace.push(`${command.slice(0, 60)} -> ${line.slice(0, 240)}`)", "        if (this.backend === 'appkit' && command.startsWith('enter '))\n          console.log('AppKit drag session:', JSON.stringify({ command, sequence: reply['sequence'] }))\n        this.trace.push(`${command.slice(0, 60)} -> ${line.slice(0, 240)}`)")
    name = 'native/vendor/gpui_macos/src/window.rs'
    host = contents[name]
    for event in ('entered', 'updated'):
        marker = f'    log::info!(target: "bun_native::drag_entry", "callback_{event}");'
        extra = f'\n    let sequence: isize = unsafe {{ msg_send![dragging_info, draggingSequenceNumber] }};\n    log::info!(target: "bun_native::drag_entry", "callback_{event}_sequence={{sequence}}");'
        host = replace_once(host, marker, marker + extra)
    host = replace_once(host, 'extern "C" fn dragging_exited(this: &AnyObject, _: Sel, _: *mut AnyObject) {', 'extern "C" fn dragging_exited(this: &AnyObject, _: Sel, dragging_info: *mut AnyObject) {')
    marker = '    log::info!(target: "bun_native::drag_entry", "callback_exited");'
    host = replace_once(host, marker, marker + '\n    if !dragging_info.is_null() {\n        let sequence: isize = unsafe { msg_send![dragging_info, draggingSequenceNumber] };\n        log::info!(target: "bun_native::drag_entry", "callback_exited_sequence={sequence}");\n    }')
    contents[name] = host
    for name, value in contents.items():
        (ROOT / name).write_text(value)
    output.write_text(candidate)

if __name__ == '__main__':
    main()
