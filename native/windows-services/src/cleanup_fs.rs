//! Handle-relative removal of owned Windows trees.

use super::*;
use std::os::windows::ffi::OsStrExt as _;
use std::os::windows::io::{AsHandle as _, AsRawHandle as _};

fn open_cleanup(
    parent: BorrowedHandle<'_>,
    name: &OsStr,
    access: Access,
) -> Result<OwnedHandle, Status> {
    let wide: Vec<u16> = name.encode_wide().collect();
    if !crate::cleanup_names::enumerated_component(&wide) {
        return Err(Status(STATUS_OBJECT_NAME_INVALID));
    }
    open_units(
        parent,
        &wide,
        access,
        Share::All,
        Create::Existing,
        Shape::Any,
    )
}

// Private, handle-relative recursive cleanup. The entry-name policy is kept
// separate from public grants: names are produced by directory enumeration.
fn cleanup_error(status: Status) -> io::Error {
    // SAFETY: any NTSTATUS is accepted and the function returns a Win32 code.
    io::Error::from_raw_os_error(unsafe { RtlNtStatusToDosError(status.0) } as i32)
}

fn open_same(
    parent: BorrowedHandle<'_>,
    name: &OsStr,
    original: BorrowedHandle<'_>,
    access: Access,
) -> io::Result<OwnedHandle> {
    let second = open_cleanup(parent, name, access).map_err(cleanup_error)?;
    if file_id(original)? != file_id(second.as_handle())? {
        return Err(io::Error::other(
            "cleanup entry changed during handle reopen",
        ));
    }
    Ok(second)
}

fn set_readonly(handle: BorrowedHandle<'_>, readonly: bool) -> io::Result<()> {
    let current: FILE_BASIC_INFO = query(handle, FileBasicInfo)?;
    let attrs = if readonly {
        (current.FileAttributes & !FILE_ATTRIBUTE_NORMAL) | FILE_ATTRIBUTE_READONLY
    } else {
        current.FileAttributes & !FILE_ATTRIBUTE_READONLY
    };
    let info = FILE_BASIC_INFO {
        FileAttributes: if attrs == 0 {
            FILE_ATTRIBUTE_NORMAL
        } else {
            attrs
        },
        ..Default::default()
    };
    // SAFETY: the structure matches FileBasicInfo and remains live during the call.
    if unsafe {
        SetFileInformationByHandle(
            handle.as_raw_handle(),
            FileBasicInfo,
            (&raw const info).cast::<c_void>(),
            size_of::<FILE_BASIC_INFO>() as u32,
        )
    } == 0
    {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

struct CleanupDelete<'a> {
    parent: BorrowedHandle<'a>,
    name: &'a OsStr,
    original: OwnedHandle,
    attributes: Option<OwnedHandle>,
}
impl crate::cleanup_policy::DeleteEntry for CleanupDelete<'_> {
    fn delete(&mut self) -> io::Result<()> {
        delete(
            self.attributes
                .as_ref()
                .unwrap_or(&self.original)
                .as_handle(),
        )
    }
    fn is_readonly(&mut self) -> io::Result<bool> {
        Ok(info(self.original.as_handle())?.attributes & FILE_ATTRIBUTE_READONLY != 0)
    }
    fn clear_readonly(&mut self) -> io::Result<()> {
        let attributes = open_same(
            self.parent,
            self.name,
            self.original.as_handle(),
            Access::CLEANUP_ATTRIBUTES,
        )?;
        set_readonly(attributes.as_handle(), false)?;
        self.attributes = Some(attributes);
        Ok(())
    }
    fn restore_readonly(&mut self) -> io::Result<()> {
        let handle = self
            .attributes
            .as_ref()
            .ok_or_else(|| io::Error::other("missing attribute handle"))?;
        set_readonly(handle.as_handle(), true)
    }
}

struct CleanupFrame {
    name: OsString,
    original: OwnedHandle,
    listing: Option<OwnedHandle>,
    entries: Vec<Entry>,
    next: usize,
}
fn cleanup_frame(parent: BorrowedHandle<'_>, name: OsString) -> io::Result<CleanupFrame> {
    let original = open_cleanup(parent, &name, Access::DELETE).map_err(cleanup_error)?;
    let properties = info(original.as_handle())?;
    let (listing, entries) = if properties.directory && !properties.reparse_point() {
        let listing = open_same(parent, &name, original.as_handle(), Access::CLEANUP_LIST)?;
        let entries = list(listing.as_handle(), usize::MAX)?
            .ok_or_else(|| io::Error::other("directory listing limit exceeded"))?;
        (Some(listing), entries)
    } else {
        (None, Vec::new())
    };
    Ok(CleanupFrame {
        name,
        original,
        listing,
        entries,
        next: 0,
    })
}

// Anchor each parent component to an already opened directory. Opening the
// whole parent path at once would follow an ancestor junction before the
// no-reparse child traversal starts.
fn open_cleanup_parent(path: &Path) -> io::Result<OwnedHandle> {
    if !path.is_absolute() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "absolute parent required",
        ));
    }
    let root = path
        .ancestors()
        .last()
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "parent has no root"))?;
    let mut directory = open_directory(root)?;
    let relative = path
        .strip_prefix(root)
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "invalid parent root"))?;
    for component in relative.components() {
        let std::path::Component::Normal(name) = component else {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "unsafe parent component",
            ));
        };
        let next = open_cleanup(directory.as_handle(), name, Access::CLEANUP_TRAVERSE)
            .map_err(cleanup_error)?;
        let properties = info(next.as_handle())?;
        if !properties.directory || properties.reparse_point() {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "reparse or non-directory parent",
            ));
        }
        directory = next;
    }
    Ok(directory)
}

/// Remove one owned tree, refusing unsafe names and never traversing reparse points.
/// Only missing targets are suppressed when `force` is true.
pub fn remove_owned_tree(path: &Path, force: bool) -> io::Result<()> {
    let parent_path = path
        .parent()
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "target has no parent"))?;
    let name = path
        .file_name()
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "target has no file name"))?;
    let parent = match open_cleanup_parent(parent_path) {
        Ok(parent) => parent,
        Err(error) if force && error.kind() == io::ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(error),
    };
    let first = match cleanup_frame(parent.as_handle(), name.to_os_string()) {
        Ok(frame) => frame,
        Err(error) if force && error.kind() == io::ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(error),
    };
    let mut stack = vec![first];
    while let Some(frame) = stack.last_mut() {
        if frame.next < frame.entries.len() {
            let name = frame.entries[frame.next].name.clone();
            frame.next += 1;
            let listing = frame
                .listing
                .as_ref()
                .ok_or_else(|| io::Error::other("missing directory handle"))?;
            match cleanup_frame(listing.as_handle(), name) {
                Ok(child) => stack.push(child),
                Err(error) if error.kind() == io::ErrorKind::NotFound => (),
                Err(error) => return Err(error),
            }
            continue;
        }
        let frame = stack.pop().expect("nonempty stack");
        // Close the listing before legacy directory deletion.
        drop(frame.listing);
        let parent_handle = stack
            .last()
            .and_then(|f| f.listing.as_ref())
            .map_or(parent.as_handle(), |h| h.as_handle());
        let mut entry = CleanupDelete {
            parent: parent_handle,
            name: &frame.name,
            original: frame.original,
            attributes: None,
        };
        crate::cleanup_policy::delete_with_restore(&mut entry)?;
    }
    Ok(())
}

#[cfg(test)]
mod cleanup_restore_tests {
    use super::*;
    use crate::cleanup_policy::DeleteEntry;
    use std::os::windows::io::AsHandle as _;

    struct FailAfterClear<'a>(CleanupDelete<'a>);
    impl DeleteEntry for FailAfterClear<'_> {
        fn delete(&mut self) -> io::Result<()> {
            Err(io::Error::from_raw_os_error(ERROR_ACCESS_DENIED as i32))
        }
        fn is_readonly(&mut self) -> io::Result<bool> {
            self.0.is_readonly()
        }
        fn clear_readonly(&mut self) -> io::Result<()> {
            self.0.clear_readonly()
        }
        fn restore_readonly(&mut self) -> io::Result<()> {
            self.0.restore_readonly()
        }
    }

    #[test]
    #[ignore = "requires an owned Windows filesystem fixture"]
    fn cleanup_force_restore_on_owned_volume() {
        let root = std::env::var_os("BN_CLEANUP_TEST_ROOT").expect("owned test root required");
        let root = std::path::PathBuf::from(root);
        assert!(root.is_absolute());
        let file = root.join("restore-control.txt");
        assert!(!file.exists());
        std::fs::write(&file, b"owned").unwrap();
        let mut permissions = std::fs::metadata(&file).unwrap().permissions();
        permissions.set_readonly(true);
        std::fs::set_permissions(&file, permissions).unwrap();
        let parent = open_directory(&root).unwrap();
        let name = OsStr::new("restore-control.txt");
        let original = open_cleanup(parent.as_handle(), name, Access::DELETE).unwrap();
        let mut entry = FailAfterClear(CleanupDelete {
            parent: parent.as_handle(),
            name,
            original,
            attributes: None,
        });
        assert!(crate::cleanup_policy::delete_with_restore(&mut entry).is_err());
        assert_ne!(
            info(entry.0.original.as_handle()).unwrap().attributes & FILE_ATTRIBUTE_READONLY,
            0
        );
        println!("owned read-only attribute restored after injected deletion failure");
    }
}
