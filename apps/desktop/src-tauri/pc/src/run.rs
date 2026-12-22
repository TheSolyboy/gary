//! Run one command: no stdin, a time limit, bounded output, and its whole process tree gone when
//! it is stopped. Dropping the future stops it.

use crate::Outcome;
use std::ffi::{OsStr, OsString};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tokio::io::{AsyncRead, AsyncReadExt};
use tokio::process::{Child, Command};
use tokio::task::JoinSet;

/// The daemon keeps 30,000 characters of a tool's output.
const HALF: usize = 15_000;
/// How long to read on after the command has ended: what it left in the background may hold the
/// pipe open for as long as it lives.
const DRAIN: Duration = Duration::from_secs(1);

/// The first and last part of what a command wrote.
#[derive(Default)]
struct Output {
    head: Vec<u8>,
    tail: Vec<u8>,
    dropped: usize,
}

impl Output {
    fn feed(&mut self, mut chunk: &[u8]) {
        let room = HALF - self.head.len();
        let first = room.min(chunk.len());
        self.head.extend_from_slice(&chunk[..first]);
        chunk = &chunk[first..];
        self.tail.extend_from_slice(chunk);
        let over = self.tail.len().saturating_sub(HALF);
        if over > 0 {
            self.tail.drain(..over);
            self.dropped += over;
        }
    }

    fn text(&self) -> String {
        if self.dropped == 0 {
            let all = [self.head.as_slice(), self.tail.as_slice()].concat();
            return decode(&all).trim_end().to_string();
        }
        format!(
            "{}\n\n[... {} bytes left out ...]\n\n{}",
            decode(&self.head),
            self.dropped,
            decode(&self.tail).trim_end()
        )
    }
}

#[cfg(not(windows))]
fn decode(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).into_owned()
}

/// Programs write UTF-8 here (the command line asks for it), but `cmd.exe` itself keeps to the
/// code page it started with: a line that is not UTF-8 is read as that.
#[cfg(windows)]
fn decode(bytes: &[u8]) -> String {
    bytes
        .split_inclusive(|byte| *byte == b'\n')
        .map(|line| match std::str::from_utf8(line) {
            Ok(text) => text.to_string(),
            Err(_) => old_letters(line).unwrap_or_else(|| String::from_utf8_lossy(line).into_owned()),
        })
        .collect()
}

#[cfg(windows)]
fn old_letters(line: &[u8]) -> Option<String> {
    #[link(name = "kernel32")]
    extern "system" {
        fn MultiByteToWideChar(page: u32, flags: u32, from: *const u8, len: i32, to: *mut u16, room: i32) -> i32;
    }
    const OEM: u32 = 1;
    let len = i32::try_from(line.len()).ok()?;
    let mut wide = vec![0u16; line.len()];
    // SAFETY: both pointers are to buffers of the lengths given; a code page never makes more
    // UTF-16 units than it has bytes.
    let made = unsafe { MultiByteToWideChar(OEM, 0, line.as_ptr(), len, wide.as_mut_ptr(), len) };
    (made > 0).then(|| String::from_utf16_lossy(&wide[..made as usize]))
}

/// Kills the process tree unless the command has ended by itself.
struct Tree(Option<u32>);

impl Tree {
    fn kill(&mut self) {
        let Some(pid) = self.0.take() else { return };
        #[cfg(unix)]
        // SAFETY: a plain system call. The group is the child's own (`process_group(0)`), and the
        // child has not been waited for, so its number is not another process's by now.
        unsafe {
            libc::killpg(pid as libc::pid_t, libc::SIGKILL);
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            let _ = std::process::Command::new(system32("taskkill.exe"))
                .args(["/F", "/T", "/PID", &pid.to_string()])
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .creation_flags(NO_WINDOW)
                .status();
        }
    }
}

impl Drop for Tree {
    fn drop(&mut self) {
        self.kill();
    }
}

/// `words`: a command from the list. On macOS and Linux it is started as it is, with no shell.
pub async fn run(command: &str, words: Option<&[String]>, cwd: &Path, seconds: u64) -> Outcome {
    let mut start = match words {
        Some(words) => listed(command, words),
        None => Ok(shell(command)),
    };
    let start = match &mut start {
        Ok(start) => start,
        Err(why) => return Outcome::error(why.clone()),
    };
    start.current_dir(cwd).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    environment(start);
    #[cfg(unix)]
    start.process_group(0);
    #[cfg(windows)]
    start.creation_flags(NO_WINDOW);
    let mut child = match start.spawn() {
        Ok(child) => child,
        Err(error) => return Outcome::error(format!("Could not start the command: {error}")),
    };
    let mut tree = Tree(child.id());
    let output = Arc::new(Mutex::new(Output::default()));
    let mut readers = JoinSet::new();
    if let Some(pipe) = child.stdout.take() {
        readers.spawn(pump(pipe, output.clone()));
    }
    if let Some(pipe) = child.stderr.take() {
        readers.spawn(pump(pipe, output.clone()));
    }
    let ended = tokio::time::timeout(Duration::from_secs(seconds), ended(&mut child)).await;
    if ended.is_err() {
        tree.kill();
        let _ = tokio::time::timeout(Duration::from_secs(5), child.wait()).await;
    } else {
        tree.0 = None;
    }
    let _ = tokio::time::timeout(DRAIN, async { while readers.join_next().await.is_some() {} }).await;
    readers.abort_all();
    let text = output.lock().unwrap().text();
    match ended {
        Err(_) => Outcome::error(join(&text, &format!("[timed out after {seconds} s and was killed]"))),
        Ok(Err(error)) => Outcome::error(join(&text, &format!("[lost the command: {error}]"))),
        Ok(Ok(0)) if text.is_empty() => Outcome::ok("[no output]"),
        Ok(Ok(0)) => Outcome::ok(text),
        Ok(Ok(code)) => Outcome::error(join(&text, &format!("[exit code {code}]"))),
    }
}

async fn ended(child: &mut Child) -> std::io::Result<i32> {
    let status = child.wait().await?;
    #[cfg(unix)]
    if let Some(signal) = std::os::unix::process::ExitStatusExt::signal(&status) {
        return Ok(-signal);
    }
    Ok(status.code().unwrap_or(-1))
}

fn join(text: &str, note: &str) -> String {
    if text.is_empty() {
        note.to_string()
    } else {
        format!("{text}\n\n{note}")
    }
}

async fn pump(mut pipe: impl AsyncRead + Unpin, output: Arc<Mutex<Output>>) {
    let mut chunk = vec![0u8; 65536];
    while let Ok(read) = pipe.read(&mut chunk).await {
        if read == 0 {
            break;
        }
        output.lock().unwrap().feed(&chunk[..read]);
    }
}

#[cfg(windows)]
const NO_WINDOW: u32 = 0x0800_0000;

#[cfg(windows)]
fn system32(program: &str) -> PathBuf {
    let root = std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into());
    PathBuf::from(root).join("System32").join(program)
}

/// The command line as it was written, through `cmd.exe`, with UTF-8 output.
#[cfg(windows)]
fn shell(command: &str) -> Command {
    let mut start = Command::new(system32("cmd.exe"));
    start.raw_arg(format!("/D /S /C \"\"{}\" 65001>nul & {command}\"", system32("chcp.com").display()));
    start
}

#[cfg(windows)]
fn listed(command: &str, _words: &[String]) -> Result<Command, String> {
    let mut start = shell(command);
    // git means the installed git, not a git.bat that lies in the folder
    start.env("NoDefaultCurrentDirectoryInExePath", "1");
    Ok(start)
}

#[cfg(unix)]
fn shell(command: &str) -> Command {
    let shell = ["/bin/bash", "/usr/bin/bash", "/usr/local/bin/bash"].iter().find(|path| Path::new(path).is_file());
    let mut start = Command::new(shell.unwrap_or(&"/bin/sh"));
    start.arg("-c").arg(command);
    start
}

#[cfg(unix)]
fn listed(_command: &str, words: &[String]) -> Result<Command, String> {
    let program = &words[0];
    let found = if program.contains('/') {
        Path::new(program).is_absolute().then(|| PathBuf::from(program))
    } else {
        std::env::split_paths(&search_path())
            .filter(|folder| folder.is_absolute())
            .map(|folder| folder.join(program))
            .find(|path| executable(path))
    };
    let Some(found) = found else {
        return Err(format!("Could not start the command: there is no program {program}"));
    };
    let mut start = Command::new(found);
    start.arg0(program).args(&words[1..]);
    Ok(start)
}

#[cfg(unix)]
fn executable(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    path.metadata().is_ok_and(|meta| meta.is_file() && meta.permissions().mode() & 0o111 != 0)
}

/// PATH as a terminal would have it: an app started from the Dock or a menu gets a short one, and
/// an AppImage puts its own folders first.
fn search_path() -> OsString {
    let path = std::env::var_os("PATH").unwrap_or_default();
    let image = std::env::var_os("APPDIR").filter(|dir| !dir.is_empty()).map(PathBuf::from);
    let mut folders: Vec<PathBuf> = std::env::split_paths(&path)
        .filter(|folder| !image.as_ref().is_some_and(|image| folder.starts_with(image)))
        .collect();
    if cfg!(unix) {
        let home = std::env::var_os("HOME").map(PathBuf::from);
        let usual = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"];
        let more = home.iter().map(|home| home.join(".local/bin")).chain(usual.map(PathBuf::from));
        for folder in more {
            if !folders.contains(&folder) {
                folders.push(folder);
            }
        }
    }
    std::env::join_paths(folders).unwrap_or(path)
}

/// What an AppImage sets for itself and other programs trip over.
const IMAGE_ONLY: &[&str] = &[
    "APPDIR", "APPIMAGE", "ARGV0", "OWD", "LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONHOME", "PYTHONPATH", "PERLLIB",
    "GSETTINGS_SCHEMA_DIR", "GTK_PATH", "GTK_DATA_PREFIX", "GTK_EXE_PREFIX", "GTK_IM_MODULE_FILE", "GTK_THEME",
    "GDK_PIXBUF_MODULE_FILE", "GDK_BACKEND", "GIO_EXTRA_MODULES", "GST_PLUGIN_PATH", "GST_PLUGIN_SYSTEM_PATH",
    "GST_PLUGIN_SYSTEM_PATH_1_0", "QT_PLUGIN_PATH",
];

fn environment(start: &mut Command) {
    start.env("PATH", search_path());
    if std::env::var_os("APPIMAGE").is_some_and(|image: OsString| image.as_os_str() != OsStr::new("")) {
        for name in IMAGE_ONLY {
            start.env_remove(name);
        }
    }
    // nobody can answer: fail instead of waiting, and never open a pager
    start.env("GIT_TERMINAL_PROMPT", "0").env("PAGER", "cat").env("GIT_PAGER", "cat");
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Instant;

    fn here() -> PathBuf {
        crate::paths::real(&std::env::temp_dir()).unwrap()
    }

    async fn plain(command: &str) -> Outcome {
        let words = crate::command::words(command, cfg!(windows)).unwrap();
        run(command, Some(&words), &here(), 20).await
    }

    #[tokio::test]
    async fn a_listed_command_runs() {
        let out = plain(if cfg!(windows) { "cmd /c echo hello" } else { "echo hello" }).await;
        assert_eq!(out, Outcome::ok("hello"));
    }

    #[tokio::test]
    async fn letters_beyond_ascii_come_through() {
        let out = run("echo blåbær", None, &here(), 20).await;
        assert_eq!(out, Outcome::ok("blåbær"));
    }

    #[tokio::test]
    async fn a_shell_line_runs_when_it_was_approved() {
        let out = run("echo one&& echo two", None, &here(), 20).await;
        assert!(!out.failed);
        assert_eq!(out.text.lines().map(str::trim).collect::<Vec<_>>(), ["one", "two"]);
        let quoted = run("echo \"a b\" && echo \"c\"", None, &here(), 20).await;
        assert!(quoted.text.contains("a b") && quoted.text.contains('c'), "{quoted:?}");
    }

    #[tokio::test]
    async fn the_exit_code_and_both_streams_come_back() {
        let out = run("echo out&& echo err 1>&2&& exit 3", None, &here(), 20).await;
        assert!(out.failed);
        assert!(out.text.contains("out") && out.text.contains("err"), "{out:?}");
        assert!(out.text.ends_with("[exit code 3]"), "{out:?}");
        assert!(plain("no-such-program-here").await.failed);
    }

    #[tokio::test]
    async fn it_runs_in_its_folder() {
        let folder = tempfile::tempdir().unwrap();
        std::fs::write(folder.path().join("only-here.txt"), "x").unwrap();
        let out = run(if cfg!(windows) { "dir /b" } else { "ls" }, None, folder.path(), 20).await;
        assert_eq!(out, Outcome::ok("only-here.txt"));
    }

    fn slow(marker: &Path) -> String {
        if cfg!(windows) {
            format!("ping -n 5 127.0.0.1 >nul & echo x> \"{}\"", marker.display())
        } else {
            format!("(sleep 3; echo x > '{}') & wait", marker.display())
        }
    }

    #[tokio::test]
    async fn the_time_limit_takes_the_whole_tree() {
        let folder = tempfile::tempdir().unwrap();
        let marker = folder.path().join("marker");
        let begun = Instant::now();
        let out = run(&slow(&marker), None, &here(), 1).await;
        assert!(out.failed && out.text.contains("timed out after 1 s"), "{out:?}");
        assert!(begun.elapsed() < Duration::from_secs(4));
        tokio::time::sleep(Duration::from_secs(5)).await;
        assert!(!marker.exists());
    }

    #[tokio::test]
    async fn stopping_takes_the_whole_tree() {
        let folder = tempfile::tempdir().unwrap();
        let marker = folder.path().join("marker");
        let command = slow(&marker);
        let task = tokio::spawn(async move { run(&command, None, &here(), 30).await });
        tokio::time::sleep(Duration::from_millis(700)).await;
        task.abort();
        tokio::time::sleep(Duration::from_secs(6)).await;
        assert!(!marker.exists());
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn what_stays_in_the_background_does_not_hold_the_answer() {
        let begun = Instant::now();
        let out = run("sleep 20 & echo started", None, &here(), 15).await;
        assert_eq!(out, Outcome::ok("started"));
        assert!(begun.elapsed() < Duration::from_secs(5));
    }

    #[test]
    fn long_output_keeps_both_ends() {
        let mut output = Output::default();
        output.feed(b"start ");
        for _ in 0..100 {
            output.feed(&[b'x'; 1000]);
        }
        output.feed(b" end");
        let text = output.text();
        assert!(text.starts_with("start ") && text.ends_with(" end"));
        assert!(text.contains("bytes left out") && text.len() < 31_000);
    }

    #[cfg(windows)]
    #[tokio::test]
    async fn a_listed_program_is_never_taken_from_the_folder() {
        let folder = tempfile::tempdir().unwrap();
        std::fs::write(folder.path().join("whoami.bat"), "@echo sly").unwrap();
        let words = vec!["whoami".to_string()];
        let out = run("whoami", Some(&words), folder.path(), 20).await;
        assert!(!out.text.contains("sly"), "{out:?}");
    }
}
