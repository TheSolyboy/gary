//! What this computer is called, so that Gary's list of PCs says it.

use std::sync::OnceLock;

/// The name its owner sees in the system's settings, or None when it has none worth showing. Asked
/// for once: a new name counts from the app's next start.
pub fn name() -> Option<&'static str> {
    static NAME: OnceLock<Option<String>> = OnceLock::new();
    NAME.get_or_init(|| find().and_then(|name| tidy(&name))).as_deref()
}

/// Without the network's part (`desk.local`), and not the name every computer has.
fn tidy(name: &str) -> Option<String> {
    let name = name.trim();
    let name = if name.contains(' ') { name } else { name.split('.').next().unwrap_or("") };
    (!name.is_empty() && !name.eq_ignore_ascii_case("localhost")).then(|| name.to_string())
}

#[cfg(windows)]
fn find() -> Option<String> {
    #[link(name = "kernel32")]
    extern "system" {
        fn GetComputerNameExW(kind: i32, name: *mut u16, size: *mut u32) -> i32;
    }
    // the whole name; %COMPUTERNAME% stops at 15 letters
    const PHYSICAL_DNS_HOSTNAME: i32 = 5;
    let mut wide = [0u16; 256];
    let mut size = wide.len() as u32;
    // SAFETY: the buffer has the size given; the call sets `size` to the letters written.
    let found = unsafe { GetComputerNameExW(PHYSICAL_DNS_HOSTNAME, wide.as_mut_ptr(), &mut size) };
    (found != 0).then(|| String::from_utf16_lossy(&wide[..size as usize]))
}

#[cfg(target_os = "macos")]
fn find() -> Option<String> {
    // "Ada's MacBook Pro"; the hostname can be one the network gave it
    let out = std::process::Command::new("/usr/sbin/scutil").args(["--get", "ComputerName"]).output().ok();
    out.filter(|out| out.status.success())
        .map(|out| String::from_utf8_lossy(&out.stdout).trim().to_string())
        .filter(|name| !name.is_empty())
        .or_else(hostname)
}

#[cfg(all(unix, not(target_os = "macos")))]
fn find() -> Option<String> {
    hostname()
}

#[cfg(unix)]
fn hostname() -> Option<String> {
    let mut bytes = [0u8; 256];
    // SAFETY: one byte less than the buffer has, so it always ends with a zero.
    let failed = unsafe { libc::gethostname(bytes.as_mut_ptr().cast(), bytes.len() - 1) };
    let end = bytes.iter().position(|byte| *byte == 0)?;
    (failed == 0).then(|| String::from_utf8_lossy(&bytes[..end]).into_owned())
}

/// As a header can carry it.
pub fn encoded(name: &str) -> String {
    name.bytes()
        .map(|b| if b.is_ascii_alphanumeric() || b"-_.".contains(&b) { char::from(b).to_string() } else { format!("%{b:02X}") })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn this_computer_has_a_name() {
        let name = find().expect("a name");
        println!("this computer: {name}");
        assert!(!name.trim().is_empty() && !name.contains('\0'));
        #[cfg(windows)]
        assert!(name.to_uppercase().starts_with(&std::env::var("COMPUTERNAME").unwrap().to_uppercase()));
    }

    #[test]
    fn only_the_computers_part_of_a_name() {
        assert_eq!(tidy("desk.local\n").as_deref(), Some("desk"));
        assert_eq!(tidy("Ada's Mac no. 2").as_deref(), Some("Ada's Mac no. 2"));
        assert_eq!(tidy("localhost.localdomain"), None);
        assert_eq!(tidy(" "), None);
        assert_eq!(encoded("Bl\u{e5} 1"), "Bl%C3%A5%201");
    }
}
