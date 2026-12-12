//! Private prototype only; production packaging and executable identity are unqualified.
#[cfg(windows)]
fn main() {
    use std::path::PathBuf;
    let raw_args: Vec<_> = std::env::args_os().skip(1).collect();
    if raw_args == ["--stdin-v1"] {
        use std::os::windows::ffi::OsStringExt;
        match bun_native_windows_services::cleanup_wire::read_request(std::io::stdin().lock()) {
            Ok((force, units)) => run_remove(
                std::path::PathBuf::from(std::ffi::OsString::from_wide(&units)),
                force,
            ),
            Err(_) => {
                eprintln!("invalid cleanup request");
                std::process::exit(2);
            }
        }
        return;
    }
    let mut args = raw_args.into_iter();
    let (Some(command), Some(mode), Some(path), None) =
        (args.next(), args.next(), args.next(), args.next())
    else {
        eprintln!("invalid arguments");
        std::process::exit(2);
    };
    let fixture = command == "fixture-unpaired" && mode == "create";
    if !fixture && (command != "remove" || (mode != "force" && mode != "strict")) {
        eprintln!("invalid arguments");
        std::process::exit(2);
    }
    let path = PathBuf::from(path);
    if fixture {
        if !path.is_absolute() {
            eprintln!("absolute target required");
            std::process::exit(2);
        }
        use std::os::windows::ffi::OsStringExt;
        let name = std::ffi::OsString::from_wide(&[0xd800]);
        if let Err(error) = std::fs::write(path.join(name), b"owned") {
            eprintln!("fixture creation failed: {error}");
            std::process::exit(1);
        }
        println!("{{\"status\":\"created\"}}");
        return;
    }
    run_remove(path, mode == "force");
}

#[cfg(windows)]
fn run_remove(path: std::path::PathBuf, force: bool) {
    if !path.is_absolute() {
        eprintln!("absolute target required");
        std::process::exit(2);
    }
    match bun_native_windows_services::fs::remove_owned_tree(&path, false) {
        Ok(()) => println!("{{\"status\":\"removed\"}}"),
        Err(error) if force && error.kind() == std::io::ErrorKind::NotFound => {
            println!("{{\"status\":\"missing-ignored\"}}")
        }
        Err(error) => {
            let code = match error.raw_os_error() {
                Some(2 | 3) => "ENOENT",
                Some(32 | 33) => "EBUSY",
                Some(5) => "EACCES",
                _ => "UNKNOWN",
            };
            println!("{{\"status\":\"error\",\"code\":\"{code}\"}}");
            std::process::exit(1);
        }
    }
}
#[cfg(not(windows))]
fn main() {
    panic!("Windows only")
}
