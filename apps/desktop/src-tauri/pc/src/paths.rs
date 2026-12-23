//! Which file a path really means, and whether that is inside a folder on the list.
//!
//! Every decision is made on the real path: links are followed and `..` is gone before a path is
//! compared with the list, and the file is opened by that real path afterwards.

use std::ffi::OsString;
use std::path::{Component, Path, PathBuf, Prefix};

/// A path as Gary wrote it: absolute, or from the home folder with `~`.
pub fn expand(raw: &str, home: &Path) -> Result<PathBuf, String> {
    let raw = raw.trim();
    if raw.is_empty() || raw.contains('\0') {
        return Err("path is empty".into());
    }
    let path = if raw == "~" {
        home.to_path_buf()
    } else if let Some(rest) = raw.strip_prefix("~/").or_else(|| raw.strip_prefix("~\\")) {
        home.join(rest)
    } else {
        PathBuf::from(raw)
    };
    if !path.is_absolute() {
        return Err(format!("{raw} is not an absolute path (or one that starts with ~)"));
    }
    if cfg!(windows) {
        for part in path.components() {
            if let Component::Normal(name) = part {
                let name = name.to_string_lossy();
                // a second stream of a file, and names Windows quietly changes or keeps for devices
                if name.contains(':') || name.ends_with('.') || name.ends_with(' ') || device(&name) {
                    return Err(format!("{raw} is not a path Gary can use"));
                }
            }
        }
    }
    Ok(path)
}

fn device(name: &str) -> bool {
    let stem = name.split('.').next().unwrap_or("").trim_end().to_ascii_uppercase();
    matches!(stem.as_str(), "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$")
        || (stem.len() == 4
            && (stem.starts_with("COM") || stem.starts_with("LPT"))
            && stem.as_bytes()[3].is_ascii_digit())
}

/// A path on another machine (`\\server\share`) or a device (`\\.\x`). Only looking at one makes
/// Windows sign in to that server, so it is asked about before anything touches it.
pub fn elsewhere(path: &Path) -> bool {
    match path.components().next() {
        Some(Component::Prefix(prefix)) => {
            !matches!(prefix.kind(), Prefix::Disk(_) | Prefix::VerbatimDisk(_))
        }
        _ => false,
    }
}

/// The real path: links followed. A file that does not exist yet is taken from the nearest
/// folder that does.
pub fn real(path: &Path) -> Result<PathBuf, String> {
    let mut rest: Vec<OsString> = Vec::new();
    let mut at = path.to_path_buf();
    loop {
        match std::fs::canonicalize(&at) {
            Ok(found) => {
                let mut found = plain(found);
                for part in rest.iter().rev() {
                    found.push(part);
                }
                return Ok(found);
            }
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                if std::fs::symlink_metadata(&at).is_ok() {
                    return Err(format!("{} is a link that leads nowhere", at.display()));
                }
                // `..` cannot be taken out of a path that is not there
                let Some(Component::Normal(name)) = at.components().next_back() else {
                    return Err(format!("{} does not exist", path.display()));
                };
                rest.push(name.to_os_string());
                if !at.pop() {
                    return Err(format!("{} does not exist", path.display()));
                }
            }
            Err(error) => return Err(format!("{}: {error}", at.display())),
        }
    }
}

/// `\\?\C:\x` as `C:\x`, which is what people write.
fn plain(path: PathBuf) -> PathBuf {
    if cfg!(windows) {
        if let Some(rest) = path.to_str().and_then(|text| text.strip_prefix(r"\\?\")) {
            if rest.as_bytes().get(1) == Some(&b':') {
                return PathBuf::from(rest);
            }
        }
    }
    path
}

fn parts(path: &Path) -> Vec<String> {
    path.components()
        .map(|part| {
            let text = part.as_os_str().to_string_lossy().into_owned();
            if cfg!(windows) {
                text.to_lowercase()
            } else {
                text
            }
        })
        .collect()
}

/// Whether `path` is `folder` or in it, part by part (`/a/bc` is not in `/a/b`).
pub fn inside(path: &Path, folder: &Path) -> bool {
    parts(path).starts_with(&parts(folder))
}

/// Like `inside`, whatever the case of the letters: for the folders that are never opened. A Mac
/// has one file under both `Library` and `library`.
pub fn inside_any_case(path: &Path, folder: &Path) -> bool {
    let low = |path: &Path| parts(path).iter().map(|part| part.to_lowercase()).collect::<Vec<_>>();
    low(path).starts_with(&low(folder))
}

pub(crate) const SECRET: &[&str] = &[
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".gary", ".password-store", "keychains",
    ".netrc", "_netrc", ".git-credentials", ".npmrc", ".pypirc", ".pgpass", "login data", "cookies",
    "logins.json", "key4.db", "gcloud",
];
pub(crate) const SECRET_ENDS: &[&str] = &[".pem", ".key", ".p12", ".pfx", ".kdbx", ".ppk", ".keystore", ".jks"];
/// Files that run by themselves later: a hook, a shell's or an editor's start file.
const STARTS: &[&str] = &[
    ".git", ".husky", ".vscode", ".idea", ".envrc", ".bashrc", ".bash_profile", ".bash_login", ".profile",
    ".zshrc", ".zprofile", ".zshenv", ".zlogin", ".bash_aliases", "autostart", "systemd", "launchagents",
    "launchdaemons", "startup", "powershell", "windowspowershell",
];

/// Why a file inside a listed folder is asked about all the same: it holds keys, or (when
/// writing) it is one that something runs later. Only what lies under the folder counts, so the
/// person can put such a folder itself on the list.
pub fn sensitive(path: &Path, folder: &Path, write: bool) -> Option<&'static str> {
    let all = parts(path);
    let below = &all[parts(folder).len().min(all.len())..];
    for name in below {
        let name = name.to_lowercase();
        let env = name == ".env"
            || (name.starts_with(".env.") && !name.ends_with(".example") && !name.ends_with(".sample"));
        let key = name.starts_with("id_") && !name.ends_with(".pub");
        if env || key || SECRET.contains(&name.as_str()) || SECRET_ENDS.iter().any(|end| name.ends_with(end)) {
            return Some("it may hold keys or passwords");
        }
        if write && STARTS.contains(&name.as_str()) {
            return Some("something runs it by itself later");
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_folder_holds_what_is_under_it_and_nothing_beside_it() {
        assert!(inside(Path::new("/a/b/c"), Path::new("/a/b")));
        assert!(inside(Path::new("/a/b"), Path::new("/a/b")));
        assert!(!inside(Path::new("/a/bc"), Path::new("/a/b")));
        assert!(!inside(Path::new("/a"), Path::new("/a/b")));
        assert!(inside_any_case(Path::new("/A/b/C"), Path::new("/a/B")));
        assert!(!inside_any_case(Path::new("/a/bc"), Path::new("/a/b")));
    }

    #[test]
    fn only_whole_paths() {
        let home = std::env::temp_dir();
        assert_eq!(expand("~", &home).unwrap(), home);
        assert_eq!(expand("~/x", &home).unwrap(), home.join("x"));
        for raw in ["", "x/y", "./x", "~other/x", "a\0b"] {
            assert!(expand(raw, &home).is_err(), "{raw:?}");
        }
    }

    #[test]
    fn dots_and_links_are_followed_first() {
        let temp = tempfile::tempdir().unwrap();
        let root = real(temp.path()).unwrap();
        std::fs::create_dir_all(root.join("in/deep")).unwrap();
        std::fs::create_dir(root.join("out")).unwrap();
        std::fs::write(root.join("out/secret"), "x").unwrap();
        let out = |name: &str| root.join("out").join(name);
        assert_eq!(real(&root.join("in").join("..").join("out").join("secret")).unwrap(), out("secret"));
        assert_eq!(
            real(&root.join("in").join("new").join("file")).unwrap(),
            root.join("in").join("new").join("file")
        );
        // out of a folder that is not there: refused, or taken for where it really leads
        let sly = real(&root.join("in").join("none").join("..").join("..").join("out").join("new"));
        assert!(sly.is_err() || sly == Ok(out("new")), "{sly:?}");
        #[cfg(unix)]
        {
            use std::os::unix::fs::symlink;
            symlink(root.join("out"), root.join("in/link")).unwrap();
            assert_eq!(real(&root.join("in/link/secret")).unwrap(), out("secret"));
            assert_eq!(real(&root.join("in/link/new")).unwrap(), out("new"));
            symlink(root.join("gone"), root.join("in/dead")).unwrap();
            assert!(real(&root.join("in/dead")).is_err());
            assert!(real(&root.join("in/dead/x")).is_err());
        }
    }

    #[test]
    fn keys_and_start_files_are_known_below_the_folder_only() {
        let home = Path::new("/home/me");
        let at = |rest: &str| home.join(rest);
        for rest in [".ssh/config", "code/.env", "code/.env.local", "x/id_ed25519", "a/server.PEM"] {
            assert!(sensitive(&at(rest), home, false).is_some(), "{rest}");
        }
        for rest in ["code/main.rs", "code/.env.example", ".ssh2", "x/id_rsa.pub", ".git/config", ".bashrc"] {
            assert!(sensitive(&at(rest), home, false).is_none(), "{rest}");
        }
        for rest in ["code/.git/hooks/pre-commit", ".bashrc", ".config/autostart/x.desktop"] {
            assert!(sensitive(&at(rest), home, true).is_some(), "{rest}");
        }
        assert!(sensitive(&at(".ssh/config"), &at(".ssh"), false).is_none());
    }

    #[cfg(windows)]
    #[test]
    fn windows_paths() {
        let home = Path::new(r"C:\Users\me");
        assert!(inside(Path::new(r"c:\users\ME\x"), home));
        assert!(elsewhere(Path::new(r"\\server\share\x")));
        assert!(elsewhere(Path::new(r"\\.\COM1")));
        assert!(!elsewhere(Path::new(r"C:\x")));
        for raw in [r"C:x", r"C:\a\b.txt:hidden", r"C:\a\NUL", r"C:\a\com1.txt", r"C:\a\b.", r"\a"] {
            assert!(expand(raw, home).is_err(), "{raw}");
        }
        assert_eq!(expand("~/a/b", home).unwrap(), Path::new(r"C:\Users\me\a\b"));
    }
}
