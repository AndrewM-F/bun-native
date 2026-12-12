//! Validation for a single name obtained by enumerating an owned directory.
//! This does not replace the stricter public filesystem-grant name policy.

pub(crate) fn enumerated_component(units: &[u16]) -> bool {
    !units.is_empty()
        && units != [b'.' as u16]
        && units != [b'.' as u16, b'.' as u16]
        && !units
            .iter()
            .any(|&c| c == 0 || c == b'/' as u16 || c == b'\\' as u16 || c == b':' as u16)
        && units.len() <= (u16::MAX as usize / 2)
}

#[cfg(test)]
mod tests {
    use super::enumerated_component;

    #[test]
    fn accepts_exact_utf16_including_unpaired_surrogates_and_win32_aliases() {
        for units in [
            vec![0xd800],
            "COM1".encode_utf16().collect(),
            "trail. ".encode_utf16().collect(),
            "東京".encode_utf16().collect(),
        ] {
            assert!(enumerated_component(&units));
        }
    }

    #[test]
    fn rejects_non_component_and_stream_forms() {
        for name in [
            "",
            ".",
            "..",
            "dir/file",
            "dir\\file",
            "file:stream",
            "nul\0x",
        ] {
            assert!(!enumerated_component(
                &name.encode_utf16().collect::<Vec<_>>()
            ));
        }
        assert!(!enumerated_component(&vec![b'x' as u16; 32768]));
    }
}
