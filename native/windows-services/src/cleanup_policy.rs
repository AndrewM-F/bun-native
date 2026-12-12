//! Read-only deletion policy, independent of the Windows handle implementation.
use std::io;

pub(crate) trait DeleteEntry {
    fn delete(&mut self) -> io::Result<()>;
    fn is_readonly(&mut self) -> io::Result<bool>;
    fn clear_readonly(&mut self) -> io::Result<()>;
    fn restore_readonly(&mut self) -> io::Result<()>;
}

pub(crate) fn delete_with_restore(entry: &mut impl DeleteEntry) -> io::Result<()> {
    let initial = match entry.delete() {
        Ok(()) => return Ok(()),
        Err(error) => error,
    };
    if !entry.is_readonly()? {
        return Err(initial);
    }
    entry.clear_readonly()?;
    match entry.delete() {
        Ok(()) => Ok(()),
        Err(error) => match entry.restore_readonly() {
            Ok(()) => Err(error),
            Err(restore) => Err(io::Error::other(format!(
                "deletion failed ({error}); read-only restoration failed ({restore})"
            ))),
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::VecDeque;
    #[derive(Default)]
    struct Fake {
        readonly: bool,
        outcomes: VecDeque<io::ErrorKind>,
        calls: Vec<&'static str>,
        restore_fails: bool,
    }
    impl DeleteEntry for Fake {
        fn delete(&mut self) -> io::Result<()> {
            self.calls.push("delete");
            match self.outcomes.pop_front() {
                Some(kind) => Err(kind.into()),
                None => Ok(()),
            }
        }
        fn is_readonly(&mut self) -> io::Result<bool> {
            self.calls.push("query");
            Ok(self.readonly)
        }
        fn clear_readonly(&mut self) -> io::Result<()> {
            self.calls.push("clear");
            self.readonly = false;
            Ok(())
        }
        fn restore_readonly(&mut self) -> io::Result<()> {
            self.calls.push("restore");
            if self.restore_fails {
                Err(io::ErrorKind::PermissionDenied.into())
            } else {
                self.readonly = true;
                Ok(())
            }
        }
    }
    #[test]
    fn leaves_successful_deletion_alone() {
        let mut f = Fake {
            readonly: true,
            ..Default::default()
        };
        delete_with_restore(&mut f).unwrap();
        assert_eq!(f.calls, ["delete"]);
    }
    #[test]
    fn does_not_retry_an_ordinary_failure() {
        let mut f = Fake {
            outcomes: [io::ErrorKind::PermissionDenied].into(),
            ..Default::default()
        };
        assert_eq!(
            delete_with_restore(&mut f).unwrap_err().kind(),
            io::ErrorKind::PermissionDenied
        );
        assert_eq!(f.calls, ["delete", "query"]);
    }
    #[test]
    fn clears_only_after_a_failed_readonly_deletion() {
        let mut f = Fake {
            readonly: true,
            outcomes: [io::ErrorKind::PermissionDenied].into(),
            ..Default::default()
        };
        delete_with_restore(&mut f).unwrap();
        assert_eq!(f.calls, ["delete", "query", "clear", "delete"]);
    }
    #[test]
    fn restores_readonly_after_retry_fails() {
        let mut f = Fake {
            readonly: true,
            outcomes: [io::ErrorKind::PermissionDenied, io::ErrorKind::WouldBlock].into(),
            ..Default::default()
        };
        assert_eq!(
            delete_with_restore(&mut f).unwrap_err().kind(),
            io::ErrorKind::WouldBlock
        );
        assert!(f.readonly);
        assert_eq!(f.calls, ["delete", "query", "clear", "delete", "restore"]);
    }
    #[test]
    fn reports_failed_restoration_explicitly() {
        let mut f = Fake {
            readonly: true,
            restore_fails: true,
            outcomes: [io::ErrorKind::PermissionDenied, io::ErrorKind::WouldBlock].into(),
            ..Default::default()
        };
        assert!(
            delete_with_restore(&mut f)
                .unwrap_err()
                .to_string()
                .contains("restoration failed")
        );
    }
}
