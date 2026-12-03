"""Apply one source-pinned ReFS fallback to a disposable Bun checkout."""

import hashlib
import json
import os
import sys
from pathlib import Path

ORIGINAL_SHA256 = "d7bc3f9eabd1d61eb1cff46e07ae8340712c2381d11820c5a0984b4c251a22d4"
BEFORE = b"x if x == windows::ntstatus::INVALID_PARAMETER => {}"
AFTER = (
    b"x if x == windows::ntstatus::INVALID_PARAMETER || x.0 as u32 == 0xc00000bb => {}"
)
LOG_MARKER = (
    b'        bun_sys::syslog!(\n            "NtSetInformationFile({}, DELETE) = {:?}",'
)
# This handle-based recovery follows libuv's fs__unlink_rmdir approach
# (libuv 8023581113b276e7c1aee3f82da57ca0893faab1, MIT license).
READONLY_RECOVERY = b"""        // ReFS may require the legacy disposition, which cannot delete a
        // read-only file. Reopen the existing handle, never the path, so a
        // replaced path or reparse point cannot redirect attribute changes.
        if rc.0 as u32 == 0xc0000121 {
            #[link(name = "kernel32")]
            unsafe extern "system" {
                fn ReOpenFile(original: HANDLE, access: DWORD, share: DWORD, flags: DWORD) -> HANDLE;
            }
            let attributes_handle = unsafe {
                ReOpenFile(tmp_handle, 0x180, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, 0x02200000)
            };
            if attributes_handle != externs::INVALID_HANDLE_VALUE && !attributes_handle.is_null() {
                let _attributes_guard = scopeguard::guard(attributes_handle, |h| unsafe {
                    let _ = externs::CloseHandle(h);
                });
                let mut details: windows::BY_HANDLE_FILE_INFORMATION = bun_core::ffi::zeroed();
                if unsafe { externs::GetFileInformationByHandle(attributes_handle, &mut details) } != 0
                    && details.dwFileAttributes & windows::FILE_ATTRIBUTE_READONLY != 0
                {
                    let mut basic: windows::FILE_BASIC_INFORMATION = bun_core::ffi::zeroed();
                    basic.FileAttributes = (details.dwFileAttributes & !windows::FILE_ATTRIBUTE_READONLY) | 0x20;
                    let changed = unsafe {
                        ntdll::NtSetInformationFile(
                            attributes_handle, &mut io, core::ptr::from_mut(&mut basic).cast::<c_void>(),
                            size_of::<windows::FILE_BASIC_INFORMATION>() as u32, windows::FILE_INFORMATION_CLASS(4),
                        )
                    };
                    if changed == windows::ntstatus::SUCCESS {
                        rc = unsafe {
                            ntdll::NtSetInformationFile(
                                tmp_handle, &mut io, core::ptr::from_mut(&mut file_dispo).cast::<c_void>(),
                                size_of::<windows::FILE_DISPOSITION_INFORMATION>() as u32,
                                windows::FileInformationClass::FileDispositionInformation,
                            )
                        };
                    }
                }
            }
        }
"""


def transform(data, readonly=False):
    if data.count(BEFORE) != 1:
        raise ValueError("Expected exactly one pinned disposition fallback")
    adjusted = data.replace(BEFORE, AFTER)
    if readonly:
        if adjusted.count(LOG_MARKER) != 1:
            raise ValueError("Expected exactly one legacy disposition log")
        adjusted = adjusted.replace(LOG_MARKER, READONLY_RECOVERY + LOG_MARKER)
    return adjusted


def main():
    if os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError(
            "The source build requires an isolated Windows Actions checkout"
        )
    source = Path(sys.argv[1]) / "src/sys/windows/mod.rs"
    manifest = Path(sys.argv[2])
    original = source.read_bytes()
    if hashlib.sha256(original).hexdigest() != ORIGINAL_SHA256:
        raise ValueError("Unexpected Bun source identity")
    if len(sys.argv) not in (3, 4) or (
        len(sys.argv) == 4 and sys.argv[3] != "--readonly"
    ):
        raise ValueError("Expected source, manifest and optional --readonly")
    readonly = len(sys.argv) == 4
    adjusted = transform(original, readonly=readonly)
    source.write_bytes(adjusted)
    manifest.write_text(
        json.dumps(
            {
                "path": "src/sys/windows/mod.rs",
                "originalSha256": ORIGINAL_SHA256,
                "adjustedSha256": hashlib.sha256(adjusted).hexdigest(),
                "status": "0xc00000bb STATUS_NOT_SUPPORTED",
                "readonlyRecovery": readonly,
                "scope": "diagnostic only; native Windows legacy delete fallback",
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
