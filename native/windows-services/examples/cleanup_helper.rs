//! Private prototype only; production packaging and executable identity are unqualified.
#[cfg(windows)]
fn main() {
    use std::path::PathBuf;
    let mut args = std::env::args_os().skip(1);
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
    if !path.is_absolute() {
        eprintln!("absolute target required");
        std::process::exit(2);
    }
    if fixture {
        use std::os::windows::ffi::OsStringExt;
        let name = std::ffi::OsString::from_wide(&[0xd800]);
        if let Err(error) = std::fs::write(path.join(name), b"owned") {
            eprintln!("fixture creation failed: {error}");
            std::process::exit(1);
        }
        println!("{{\"status\":\"created\"}}");
        return;
    }
    // Keep strict missing distinct from successful removal when force=true.
    let force = mode == "force";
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
