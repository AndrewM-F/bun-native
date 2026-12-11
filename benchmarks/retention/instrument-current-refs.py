"""Source-pinned diagnostic for handle-relative recursive deletion on ReFS."""

import hashlib
import json
import sys
from pathlib import Path

MOD_SHA = "e91980a09c61db0b0a41c3a770e1b5d2bdf4d63e3ce790c9ad33d4b169cab432"
FS_SHA = "e05e9d77ac08cef1ad87c63078bc722c6fd88d900b79198198e595fce888eb9e"

BEFORE_MOD = b"""        Err(windows::ntstatus::INVALID_PARAMETER) => {
            let disposition = windows::FILE_DISPOSITION_INFORMATION { DeleteFile: 1 };
            nt::set_file_info(handle.as_raw_handle(), disposition)
        }
"""
AFTER_MOD = b"""        Err(rc) if matches!(
            Win32Error::from_ntstatus(rc),
            Win32Error::NOT_SUPPORTED | Win32Error::INVALID_PARAMETER | Win32Error::INVALID_FUNCTION
        ) => fs::legacy_delete_by_handle(&handle),
"""
FS_START = b"fn delete_by_handle(file: &OwnedHandle) -> Result<(), Win32Error> {\n"
FS_END = b"/// Returns the attributes too:"
AFTER_FS = b"""// Reuse this handle-relative fallback in both recursive and non-recursive
// paths. Keeping raw NTSTATUS preserves the recursive path's existing
// DELETE_PENDING and FILE_DELETED handling.
pub(super) fn legacy_delete_by_handle(file: &OwnedHandle) -> Result<(), NTSTATUS> {
    let file = file.as_raw_handle();
    match set_delete_pending(file) {
        Err(NTSTATUS::CANNOT_DELETE) => {}
        result => return result,
    }
    let access = w::FILE_WRITE_ATTRIBUTES | w::FILE_READ_ATTRIBUTES | w::SYNCHRONIZE;
    let options = w::FILE_OPEN_REPARSE_POINT | w::FILE_SYNCHRONOUS_IO_NONALERT;
    let reopened = open_existing((Some(file), &[]), access, options)?;
    let reopened = reopened.as_raw_handle();
    let old_attributes = nt::query_file_info::<w::FILE_BASIC_INFORMATION>(reopened)?.FileAttributes;
    let new_info = new_basic_info(old_attributes & !w::FILE_ATTRIBUTE_READONLY);
    nt::set_file_info(reopened, new_info)?;
    set_delete_pending(file)
        .inspect_err(|_| _ = nt::set_file_info(reopened, new_basic_info(old_attributes)))
}

fn delete_by_handle(file: &OwnedHandle) -> Result<(), Win32Error> {
    let disposition_ex = w::FILE_DISPOSITION_INFORMATION_EX {
        Flags: super::FILE_DISPOSITION_DELETE
            | super::FILE_DISPOSITION_POSIX_SEMANTICS
            | super::FILE_DISPOSITION_IGNORE_READONLY_ATTRIBUTE,
    };
    match map_nt_error(nt::set_file_info(file.as_raw_handle(), disposition_ex)) {
        Err(
            Win32Error::NOT_SUPPORTED
            | Win32Error::INVALID_PARAMETER
            | Win32Error::INVALID_FUNCTION,
        ) => map_nt_error(legacy_delete_by_handle(file)),
        result => result,
    }
}

"""


def transform(mod: bytes, fs: bytes) -> tuple[bytes, bytes]:
    if (
        hashlib.sha256(mod).hexdigest() != MOD_SHA
        or hashlib.sha256(fs).hexdigest() != FS_SHA
    ):
        raise ValueError("unexpected pinned Bun source")
    if mod.count(BEFORE_MOD) != 1 or fs.count(FS_START) != 1 or fs.count(FS_END) != 1:
        raise ValueError("unexpected source layout")
    start, end = fs.index(FS_START), fs.index(FS_END)
    if start >= end:
        raise ValueError("unexpected helper order")
    return mod.replace(BEFORE_MOD, AFTER_MOD, 1), fs[:start] + AFTER_FS + fs[end:]


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: instrument-current-refs.py BUN_SOURCE MANIFEST")
    root, manifest = map(Path, sys.argv[1:])
    mod_path, fs_path = root / "src/sys/windows/mod.rs", root / "src/sys/windows/fs.rs"
    mod, fs = mod_path.read_bytes(), fs_path.read_bytes()
    adjusted_mod, adjusted_fs = transform(mod, fs)
    if manifest.exists():
        raise ValueError("manifest already exists")
    mod_path.write_bytes(adjusted_mod)
    fs_path.write_bytes(adjusted_fs)
    manifest.write_text(
        json.dumps(
            {
                "bun": "eb788fcfeac80f6e701a25086672237775e02fe3",
                "modOriginal": MOD_SHA,
                "modAdjusted": hashlib.sha256(adjusted_mod).hexdigest(),
                "fsOriginal": FS_SHA,
                "fsAdjusted": hashlib.sha256(adjusted_fs).hexdigest(),
                "scope": "diagnostic handle-relative legacy deletion fallback",
            },
            indent=2,
        )
        + "\n"
    )
