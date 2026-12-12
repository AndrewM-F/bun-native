//! Bounded binary request for the private cleanup helper. Paths remain raw UTF-16.
use std::io::{self, Read};

const MAGIC: &[u8; 8] = b"BNCLEAN1";
const MAX_UNITS: usize = 32_767;
const HEADER: usize = 13;

/// PowerShell's redirected input may emit a UTF-8 preamble before raw bytes.
/// Accept that exact transport prefix, then use the strict binary parser.
pub fn read_redirected_request(mut input: impl Read) -> io::Result<(bool, Vec<u16>)> {
    let mut bytes = Vec::new();
    input
        .by_ref()
        .take((HEADER + MAX_UNITS * 2 + 4) as u64)
        .read_to_end(&mut bytes)?;
    let frame = bytes.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(&bytes);
    read_request(frame)
}

/// Read exactly one bounded request: magic, force byte, little-endian count and UTF-16 units.
pub fn read_request(mut input: impl Read) -> io::Result<(bool, Vec<u16>)> {
    let mut bytes = Vec::new();
    input
        .by_ref()
        .take((HEADER + MAX_UNITS * 2 + 1) as u64)
        .read_to_end(&mut bytes)?;
    let invalid = || io::Error::new(io::ErrorKind::InvalidInput, "invalid cleanup request");
    if bytes.len() < HEADER || &bytes[..8] != MAGIC || bytes[8] > 1 {
        return Err(invalid());
    }
    let count = u32::from_le_bytes(bytes[9..13].try_into().map_err(|_| invalid())?) as usize;
    if count == 0 || count > MAX_UNITS || bytes.len() != HEADER + count * 2 {
        return Err(invalid());
    }
    let units: Vec<u16> = bytes[HEADER..]
        .as_chunks::<2>()
        .0
        .iter()
        .map(|c| u16::from_le_bytes([c[0], c[1]]))
        .collect();
    if units.contains(&0) {
        return Err(invalid());
    }
    Ok((bytes[8] == 1, units))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn frame(force: u8, units: &[u16]) -> Vec<u8> {
        let mut data = MAGIC.to_vec();
        data.push(force);
        data.extend_from_slice(&(units.len() as u32).to_le_bytes());
        for unit in units {
            data.extend_from_slice(&unit.to_le_bytes());
        }
        data
    }
    #[test]
    fn retains_unpaired_utf16_without_argument_quoting() {
        let units = [b'C' as u16, b':' as u16, b'\\' as u16, 0xd800, b' ' as u16];
        assert_eq!(
            read_request(&frame(1, &units)[..]).unwrap(),
            (true, units.to_vec())
        );
        assert_eq!(
            read_request(&frame(0, &units)[..]).unwrap(),
            (false, units.to_vec())
        );
    }
    #[test]
    fn rejects_truncation_trailing_bytes_nul_and_invalid_flags() {
        let good = frame(1, &[b'x' as u16]);
        for data in [
            &good[..good.len() - 1],
            &[good.as_slice(), &[0]].concat()[..],
            &frame(2, &[b'x' as u16])[..],
            &frame(0, &[0])[..],
            &frame(0, &[])[..],
        ] {
            assert_eq!(
                read_request(data).unwrap_err().kind(),
                io::ErrorKind::InvalidInput
            );
        }
    }
    #[test]
    fn rejects_oversized_path_before_accepting_payload() {
        let data = frame(1, &vec![b'x' as u16; MAX_UNITS + 1]);
        assert_eq!(
            read_request(&data[..]).unwrap_err().kind(),
            io::ErrorKind::InvalidInput
        );
    }

    #[test]
    fn redirected_input_accepts_only_the_exact_utf8_preamble() {
        let good = frame(1, &[b'x' as u16]);
        let with_bom = [[0xef, 0xbb, 0xbf].as_slice(), good.as_slice()].concat();
        assert_eq!(
            read_redirected_request(&with_bom[..]).unwrap(),
            (true, vec![b'x' as u16])
        );
        assert_eq!(
            read_redirected_request(&good[..]).unwrap(),
            (true, vec![b'x' as u16])
        );
        for prefix in [
            &[0xef, 0xbb][..],
            &[0xef, 0xbb, 0xbe][..],
            &[0xef, 0xbb, 0xbf, 0][..],
        ] {
            let invalid = [prefix, good.as_slice()].concat();
            assert_eq!(
                read_redirected_request(&invalid[..]).unwrap_err().kind(),
                io::ErrorKind::InvalidInput
            );
        }
    }
}
