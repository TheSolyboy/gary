//! Read, write and list, by the real path the decision was made on.

use crate::{paths, Outcome};
use std::io::{Read, Write};
use std::path::Path;

/// The daemon keeps 30,000 characters of a tool's output.
const CHARS_MAX: usize = 30_000;
const BYTES_MAX: u64 = 50 * 1024 * 1024;
const ENTRIES_MAX: usize = 500;

/// A path decided about earlier still leads to the same place (a question may have waited for
/// minutes, and a link may have been put there since).
fn unmoved(path: &Path) -> Result<(), String> {
    if paths::elsewhere(path) || paths::real(path)? == path {
        return Ok(());
    }
    Err(format!("{} now leads somewhere else, so nothing was done", path.display()))
}

pub fn read(path: &Path, offset: usize, limit: usize) -> Outcome {
    match try_read(path, offset, limit) {
        Ok(text) => Outcome::ok(text),
        Err(why) => Outcome::error(why),
    }
}

fn try_read(path: &Path, offset: usize, limit: usize) -> Result<String, String> {
    unmoved(path)?;
    let say = |error: std::io::Error| format!("{}: {error}", path.display());
    let meta = std::fs::metadata(path).map_err(say)?;
    if meta.is_dir() {
        return Err(format!("{} is a folder; use pc_list", path.display()));
    }
    if !meta.is_file() {
        return Err(format!("{} is not an ordinary file", path.display()));
    }
    if meta.len() > BYTES_MAX {
        return Err(format!("{} is too large to read ({} bytes)", path.display(), meta.len()));
    }
    let mut data = Vec::new();
    std::fs::File::open(path).and_then(|file| file.take(BYTES_MAX).read_to_end(&mut data)).map_err(say)?;
    if data.iter().take(8000).any(|byte| *byte == 0) {
        return Err(format!("{} is not a text file ({} bytes)", path.display(), data.len()));
    }
    let text = String::from_utf8_lossy(&data);
    let total = text.lines().count();
    if total == 0 {
        return Ok("[empty file]".into());
    }
    if offset > total {
        return Err(format!("the file has only {total} lines"));
    }
    let mut out = String::new();
    let mut last = offset - 1;
    for (index, line) in text.lines().enumerate().skip(offset - 1).take(limit) {
        let line = format!("{:>6}\t{line}\n", index + 1);
        if !out.is_empty() && out.len() + line.len() > CHARS_MAX {
            break;
        }
        out.push_str(&line);
        last = index + 1;
    }
    if last < total {
        out.push_str(&format!("[lines {offset}-{last} of {total}; go on with offset {}]", last + 1));
    }
    Ok(out.trim_end().to_string())
}

pub fn write(path: &Path, content: &str) -> Outcome {
    match try_write(path, content) {
        Ok(text) => Outcome::ok(text),
        Err(why) => Outcome::error(why),
    }
}

fn try_write(path: &Path, content: &str) -> Result<String, String> {
    unmoved(path)?;
    let say = |error: std::io::Error| format!("{}: {error}", path.display());
    let old = std::fs::metadata(path).ok();
    if old.as_ref().is_some_and(|meta| !meta.is_file()) {
        return Err(format!("{} is not an ordinary file", path.display()));
    }
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(say)?;
    }
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.custom_flags(libc::O_NOFOLLOW);
    }
    options.open(path).and_then(|mut file| file.write_all(content.as_bytes())).map_err(say)?;
    let did = if old.is_some() { "Replaced" } else { "Created" };
    Ok(format!("{did} {} ({} lines, {} bytes)", path.display(), content.lines().count(), content.len()))
}

pub fn list(path: &Path) -> Outcome {
    match try_list(path) {
        Ok(text) => Outcome::ok(text),
        Err(why) => Outcome::error(why),
    }
}

fn try_list(path: &Path) -> Result<String, String> {
    unmoved(path)?;
    let entries = std::fs::read_dir(path).map_err(|error| format!("{}: {error}", path.display()))?;
    let mut found: Vec<(bool, String, String)> = Vec::new();
    for entry in entries.flatten() {
        let name = crate::command::visible(&entry.file_name().to_string_lossy()).replace('\n', "\\n");
        // the entry itself: a link is shown as one, and not followed
        let Ok(meta) = entry.metadata() else {
            found.push((false, name, String::new()));
            continue;
        };
        if meta.is_dir() {
            found.push((true, name, "/".into()));
        } else if meta.is_symlink() {
            found.push((false, name, "  (link)".into()));
        } else {
            found.push((false, name, format!("  {} bytes", meta.len())));
        }
    }
    if found.is_empty() {
        return Ok("[empty folder]".into());
    }
    found.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.to_lowercase().cmp(&b.1.to_lowercase())));
    let total = found.len();
    let mut lines: Vec<String> =
        found.into_iter().take(ENTRIES_MAX).map(|(_, name, note)| format!("{name}{note}")).collect();
    if total > ENTRIES_MAX {
        lines.push(format!("[{} more]", total - ENTRIES_MAX));
    }
    Ok(lines.join("\n"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn write_read_and_list() {
        let temp = tempfile::tempdir().unwrap();
        let root = paths::real(temp.path()).unwrap();
        let file = root.join("new").join("a.txt");
        assert!(write(&file, "one\ntwo\nthree\n").text.starts_with("Created"));
        assert!(write(&file, "one\ntwo\nthree\nblåbær").text.starts_with("Replaced"));
        assert_eq!(read(&file, 1, 2000).text, "     1\tone\n     2\ttwo\n     3\tthree\n     4\tblåbær");
        let part = read(&file, 2, 1).text;
        assert!(part.contains("two") && !part.contains("three") && part.contains("offset 3"), "{part}");
        assert!(read(&file, 9, 1).failed);
        std::fs::write(root.join("b.bin"), [1, 0, 2]).unwrap();
        assert!(read(&root.join("b.bin"), 1, 10).failed);
        assert!(read(&root, 1, 10).failed);
        assert_eq!(list(&root).text, "new/\nb.bin  3 bytes");
        assert!(list(&file).failed);
        assert!(write(&root, "x").failed);
    }

    #[cfg(unix)]
    #[test]
    fn a_link_put_there_later_is_not_followed() {
        let temp = tempfile::tempdir().unwrap();
        let root = paths::real(temp.path()).unwrap();
        std::fs::write(root.join("secret"), "x").unwrap();
        std::os::unix::fs::symlink(root.join("secret"), root.join("a")).unwrap();
        assert!(read(&root.join("a"), 1, 10).failed);
        assert!(write(&root.join("a"), "y").failed);
        assert_eq!(std::fs::read_to_string(root.join("secret")).unwrap(), "x");
        assert!(list(&root).text.contains("a  (link)"));
    }
}
