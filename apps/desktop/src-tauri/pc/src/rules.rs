//! What Gary may do on this PC without anybody being asked, and the decision for each call.
//!
//! Two lists: folders (to read, or to write in too) and commands. Whatever they do not let
//! through is asked about in Ask mode. In Auto it runs, but for what `auto` finds, and with the
//! permissions skipped nothing is asked about. Nothing Gary sends can change the lists or the mode.

use crate::command::{self, Listed};
use crate::{auto, paths};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::path::{Path, PathBuf};

pub const TIMEOUT: u64 = 120;
pub const TIMEOUT_MAX: u64 = 600;
const CONTENT_MAX: usize = 4_000_000;
const COMMAND_MAX: usize = 20_000;

/// How much is asked about.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Mode {
    /// Everything that is not on the lists.
    #[default]
    Ask,
    /// Only keys and passwords, what wipes a disk or the home folder, and Gary's own settings.
    Auto,
    /// Nothing at all.
    Skip,
}

/// A mode this version does not know is Ask, and does not cost the rest of the file.
impl<'de> Deserialize<'de> for Mode {
    fn deserialize<D: serde::Deserializer<'de>>(from: D) -> Result<Mode, D::Error> {
        Ok(match Value::deserialize(from)?.as_str() {
            Some("auto") => Mode::Auto,
            Some("skip") => Mode::Skip,
            _ => Mode::Ask,
        })
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Folder {
    pub path: PathBuf,
    #[serde(default)]
    pub write: bool,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct Rules {
    pub folders: Vec<Folder>,
    pub commands: Vec<String>,
    /// Whether a yes or no given in one of Gary's other apps counts here. Off unless the person
    /// at this PC turns it on.
    pub remote_answers: bool,
}

impl Rules {
    /// The rules as they may be saved: folders by their real path, commands checked.
    pub fn checked(self, windows: bool) -> Result<Rules, String> {
        let mut rules = Rules { remote_answers: self.remote_answers, ..Rules::default() };
        for folder in self.folders {
            if !folder.path.is_absolute() || paths::elsewhere(&folder.path) {
                return Err(format!("{} is not a folder on this PC.", folder.path.display()));
            }
            // a folder that is gone (a disk that is not in) stays on the list as it was
            let path = paths::real(&folder.path).unwrap_or(folder.path);
            match rules.folders.iter_mut().find(|known| known.path == path) {
                Some(known) => known.write = folder.write,
                None => rules.folders.push(Folder { path, write: folder.write }),
            }
        }
        for entry in self.commands {
            let entry = command::check_entry(&entry, windows)?;
            if !rules.commands.contains(&entry) {
                rules.commands.push(entry);
            }
        }
        Ok(rules)
    }

    /// The listed folder a path is in. With one inside another, the inner one counts.
    fn folder(&self, path: &Path) -> Option<&Folder> {
        self.folders
            .iter()
            .filter(|folder| paths::inside(path, &folder.path))
            .max_by_key(|folder| folder.path.components().count())
    }
}

/// What Gary asked for.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Op {
    Run { command: String, cwd: Option<String>, timeout: u64 },
    Read { path: String, offset: usize, limit: usize },
    Write { path: String, content: String },
    List { path: String },
}

impl Op {
    pub fn parse(tool: &str, args: &Value) -> Result<Op, String> {
        let text = |name: &str| -> Result<String, String> {
            args.get(name)
                .and_then(Value::as_str)
                .map(str::to_string)
                .ok_or_else(|| format!("{name} is missing"))
        };
        let number = |name: &str, usual: u64| args.get(name).and_then(Value::as_u64).unwrap_or(usual);
        match tool {
            "pc_run" => {
                let command = text("command")?.trim().to_string();
                if command.is_empty() {
                    return Err("command is empty".into());
                }
                if command.len() > COMMAND_MAX {
                    return Err("command is too long".into());
                }
                if command.contains('\0') {
                    return Err("command holds a null character".into());
                }
                let cwd = text("cwd").ok().filter(|cwd| !cwd.trim().is_empty());
                let timeout = number("timeout", TIMEOUT).clamp(1, TIMEOUT_MAX);
                Ok(Op::Run { command, cwd, timeout })
            }
            "pc_read" => Ok(Op::Read {
                path: text("path")?,
                offset: number("offset", 1).clamp(1, u32::MAX as u64) as usize,
                limit: number("limit", 2000).clamp(1, 5000) as usize,
            }),
            "pc_write" => {
                let content = text("content")?;
                if content.len() > CONTENT_MAX {
                    return Err("content is too long".into());
                }
                Ok(Op::Write { path: text("path")?, content })
            }
            "pc_list" => Ok(Op::List { path: text("path")? }),
            other => Err(format!("this PC has no tool named {other}")),
        }
    }
}

/// What will be done, with every path real.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Act {
    /// `words`: a command from the list, started without a shell where the system allows it.
    Run { command: String, words: Option<Vec<String>>, cwd: PathBuf, timeout: u64 },
    Read { path: PathBuf, offset: usize, limit: usize },
    Write { path: PathBuf, content: String },
    List { path: PathBuf },
}

/// What "always" on a question would put on the list.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Remember {
    Command(String),
    Folder(Folder),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Verdict {
    Run,
    /// `here`: only the window on this PC can answer, whatever `remote_answers` says.
    Ask { why: String, remember: Option<Remember>, here: bool },
    Refuse(String),
}

/// Where this PC keeps things.
#[derive(Debug, Clone)]
pub struct Place {
    pub home: PathBuf,
    /// The app's own folders (the rules and the key are there). Gary never gets at them with the
    /// file tools, whatever the lists say.
    pub own: Vec<PathBuf>,
}

fn ask(why: impl Into<String>) -> Verdict {
    Verdict::Ask { why: why.into(), remember: None, here: false }
}

/// Decide about one call. Err: it cannot be done at all, and why.
pub fn decide(op: &Op, mode: Mode, rules: &Rules, place: &Place) -> Result<(Act, Verdict), String> {
    let (act, verdict) = by_the_lists(op, rules, place)?;
    if verdict == Verdict::Run {
        return Ok((act, verdict)); // what is on the lists runs in every mode
    }
    let found = match (mode, &act) {
        (Mode::Skip, _) => return Ok((act, Verdict::Run)),
        (Mode::Ask, Act::Run { command, cwd, .. }) => {
            let here = auto::touches_own(command, cwd, place, cfg!(windows));
            let verdict = match verdict {
                Verdict::Ask { why, remember, .. } => Verdict::Ask { why, remember: remember.filter(|_| !here), here },
                other => other,
            };
            return Ok((act, verdict));
        }
        (Mode::Ask, _) => return Ok((act, verdict)),
        (Mode::Auto, Act::Run { command, cwd, .. }) => auto::about_command(command, cwd, place, cfg!(windows)),
        (Mode::Auto, Act::Read { path, .. } | Act::Write { path, .. } | Act::List { path }) => {
            auto::about_file(path, place)
        }
    };
    let Some(auto::Why { text, own }) = found else { return Ok((act, Verdict::Run)) };
    // an exact command can go on the list, and then it is not asked about here either
    let remember = match verdict {
        Verdict::Ask { remember: Some(Remember::Command(command)), .. } if !own => Some(Remember::Command(command)),
        _ => None,
    };
    Ok((act, Verdict::Ask { why: text, remember, here: own }))
}

/// What the two lists say.
fn by_the_lists(op: &Op, rules: &Rules, place: &Place) -> Result<(Act, Verdict), String> {
    match op {
        Op::Run { command, cwd, timeout } => {
            let raw = match cwd {
                Some(raw) => paths::expand(raw, &place.home)?,
                None => place.home.clone(),
            };
            let far = paths::elsewhere(&raw);
            let cwd = if far { raw } else { paths::real(&raw)? };
            if !far && !cwd.is_dir() {
                return Err(format!("{} is not a folder", cwd.display()));
            }
            let windows = cfg!(windows);
            let words = command::words(command, windows);
            let verdict = if far {
                ask("the folder is on another machine")
            } else {
                about_command(command, words.as_deref(), &cwd, rules, place, windows)
            };
            let words = words.filter(|_| verdict == Verdict::Run);
            Ok((Act::Run { command: command.clone(), words, cwd, timeout: *timeout }, verdict))
        }
        Op::Read { path, offset, limit } => {
            let (path, verdict) = about_file(path, false, false, rules, place)?;
            Ok((Act::Read { path, offset: *offset, limit: *limit }, verdict))
        }
        Op::Write { path, content } => {
            let (path, verdict) = about_file(path, true, false, rules, place)?;
            Ok((Act::Write { path, content: content.clone() }, verdict))
        }
        Op::List { path } => {
            let (path, verdict) = about_file(path, false, true, rules, place)?;
            Ok((Act::List { path }, verdict))
        }
    }
}

fn about_command(
    command: &str,
    words: Option<&[String]>,
    cwd: &Path,
    rules: &Rules,
    place: &Place,
    windows: bool,
) -> Verdict {
    let Some(words) = words else {
        return ask("it is more than one plain command");
    };
    // also without the quotes: rm "-rf" x
    let danger = command::dangerous(command) || command::dangerous(&words.join(" "));
    let here = paths::real(&place.home).is_ok_and(|home| home == cwd) || rules.folder(cwd).is_some();
    let Some(listed) = command::listed(&rules.commands, words, windows) else {
        if danger {
            return ask("it can lose data or reach production");
        }
        // "always" only where it would have been enough
        let remember = (here && command::check_entry(command, windows).is_ok())
            .then(|| Remember::Command(command.to_string()));
        return Verdict::Ask { why: "the command is not on the list".into(), remember, here: false };
    };
    if !here {
        return ask("the folder it runs in is not on the list");
    }
    if listed == Listed::Loosely {
        if danger {
            return ask("it can lose data or reach production");
        }
        // `*` stands for words the person never saw, so what they point at must be listed too
        if let Some(why) = words[1..].iter().find_map(|word| reaches_out(word, cwd, rules, place, windows)) {
            return ask(why);
        }
    }
    Verdict::Run
}

/// Why a word of a command that came in through a `*` is asked about: it names a file outside
/// the listed folders, or one that may hold keys.
fn reaches_out(word: &str, cwd: &Path, rules: &Rules, place: &Place, windows: bool) -> Option<String> {
    // --file=/etc/passwd, and -f/etc/passwd
    let value = word.split_once('=').map_or(word, |(_, value)| value);
    let value = match value.strip_prefix('-') {
        Some(flag) => &flag[flag.find(['/', '\\']).unwrap_or(flag.len())..],
        None => value,
    };
    // @/etc/passwd: the file's content, to curl and others
    let value = value.trim_start_matches('@');
    if value.get(..5).is_some_and(|start| start.eq_ignore_ascii_case("file:")) {
        return Some("it names a file as an address".into());
    }
    if value.is_empty() || (windows && value.len() <= 5 && value.starts_with('/')) {
        return None; // a switch such as /s
    }
    let path = Path::new(value);
    let names_a_path = path.is_absolute() || path.has_root() || value.contains(['/', '\\']) || value.contains("..");
    let path = cwd.join(path);
    if !names_a_path && std::fs::symlink_metadata(&path).is_err() {
        return None; // a plain word
    }
    if paths::elsewhere(&path) {
        return Some("it names another machine".into());
    }
    let Ok(path) = paths::real(&path) else {
        return Some(format!("it is not clear what {value} is"));
    };
    if place.own.iter().any(|own| paths::inside_any_case(&path, own)) {
        return Some("it names Gary's own settings on this PC".into());
    }
    match rules.folder(&path) {
        None => Some(format!("{value} is not in a folder on the list")),
        Some(folder) => paths::sensitive(&path, &folder.path, false).map(|why| format!("{value}: {why}")),
    }
}

fn about_file(
    raw: &str,
    write: bool,
    list: bool,
    rules: &Rules,
    place: &Place,
) -> Result<(PathBuf, Verdict), String> {
    let path = paths::expand(raw, &place.home)?;
    if paths::elsewhere(&path) {
        return Ok((path, ask("it is on another machine")));
    }
    let path = paths::real(&path)?;
    if place.own.iter().any(|own| paths::inside_any_case(&path, own)) {
        return Ok((path, Verdict::Refuse("Gary's own settings on this PC are not his to touch.".into())));
    }
    let folder = match rules.folder(&path) {
        Some(folder) if folder.write || !write => folder,
        found => {
            let why = if found.is_some() {
                "the folder is on the list for reading only"
            } else {
                "it is not in a folder on the list"
            };
            // "always" is about the folder the file is in; never the home folder or a whole disk
            let parent = if list { Some(path.as_path()) } else { path.parent() };
            let home = paths::real(&place.home).unwrap_or_else(|_| place.home.clone());
            let remember = parent
                .filter(|parent| !paths::inside(&home, parent) && parent.is_dir())
                .filter(|parent| paths::sensitive(&path, &home, write).is_none() && !parent.as_os_str().is_empty())
                .map(|parent| Remember::Folder(Folder { path: parent.to_path_buf(), write }));
            return Ok((path, Verdict::Ask { why: why.into(), remember, here: false }));
        }
    };
    let verdict = match paths::sensitive(&path, &folder.path, write) {
        Some(why) => ask(why),
        None => Verdict::Run,
    };
    Ok((path, verdict))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    struct World {
        _temp: tempfile::TempDir,
        place: Place,
        rules: Rules,
        mode: Mode,
    }

    /// A home with `code` (read and write), `papers` (read) and `other` (not on the list).
    fn world(commands: &[&str]) -> World {
        let temp = tempfile::tempdir().unwrap();
        let home = paths::real(temp.path()).unwrap();
        for folder in ["code/app", "papers", "other", "own"] {
            std::fs::create_dir_all(home.join(folder)).unwrap();
        }
        for file in ["code/a.txt", "code/.env", "papers/b.txt", "other/c.txt", "own/pc.json"] {
            std::fs::write(home.join(file), "x").unwrap();
        }
        let rules = Rules {
            folders: vec![
                Folder { path: home.join("code"), write: true },
                Folder { path: home.join("papers"), write: false },
            ],
            commands: commands.iter().map(|c| c.to_string()).collect(),
            remote_answers: false,
        };
        let place = Place { own: vec![home.join("own")], home };
        World { _temp: temp, place, rules, mode: Mode::Ask }
    }

    impl World {
        fn run(&self, command: &str, cwd: &str) -> Verdict {
            let op = Op::Run { command: command.into(), cwd: Some(cwd.into()), timeout: 5 };
            decide(&op, self.mode, &self.rules, &self.place).unwrap().1
        }

        fn read(&self, path: &str) -> Verdict {
            let op = Op::Read { path: path.into(), offset: 1, limit: 10 };
            decide(&op, self.mode, &self.rules, &self.place).unwrap().1
        }

        fn write(&self, path: &str) -> Verdict {
            let op = Op::Write { path: path.into(), content: "x".into() };
            decide(&op, self.mode, &self.rules, &self.place).unwrap().1
        }
    }

    fn asks(verdict: Verdict) -> bool {
        matches!(verdict, Verdict::Ask { .. })
    }

    #[test]
    fn with_no_rules_everything_is_asked_about() {
        let mut world = world(&[]);
        world.rules = Rules::default();
        assert!(asks(world.run("git status", "~")));
        assert!(asks(world.read("~/code/a.txt")));
        assert!(asks(world.write("~/code/a.txt")));
    }

    #[test]
    fn a_listed_command_runs_at_home_and_in_a_listed_folder() {
        let world = world(&["git status"]);
        assert_eq!(world.run("git status", "~"), Verdict::Run);
        assert_eq!(world.run("git status", "~/code/app"), Verdict::Run);
        assert!(asks(world.run("git status", "~/other")));
        assert!(asks(world.run("git push", "~/code")));
        assert!(asks(world.run("git status && git push", "~/code")));
    }

    #[test]
    fn a_dangerous_command_runs_only_when_listed_word_for_word() {
        let world = world(&["git *", "rm -rf build"]);
        assert_eq!(world.run("git log", "~/code"), Verdict::Run);
        assert!(asks(world.run("git push --force", "~/code")));
        assert_eq!(world.run("rm -rf build", "~/code"), Verdict::Run);
        assert!(asks(world.run("rm -rf app", "~/code")));
        assert!(asks(world.run("git push \"--force\"", "~/code")));
    }

    #[test]
    fn what_a_star_lets_in_must_stay_in_the_listed_folders() {
        let world = world(&["cat *"]);
        let secret = world.place.home.join("other").join("c.txt").display().to_string();
        assert_eq!(world.run("cat a.txt", "~/code"), Verdict::Run);
        assert_eq!(world.run("cat -n a.txt", "~/code"), Verdict::Run);
        assert!(asks(world.run("cat ../other/c.txt", "~/code")));
        assert!(asks(world.run(&format!("cat \"{secret}\""), "~/code")));
        assert!(asks(world.run(&format!("cat \"--file={secret}\""), "~/code")));
        assert!(asks(world.run(&format!("cat \"@{secret}\""), "~/code")));
        assert!(asks(world.run("cat file:///x", "~/code")));
        assert!(asks(world.run("cat .env", "~/code")));
        assert!(asks(world.run("cat own/pc.json", "~")));
    }

    #[test]
    fn files_go_by_their_folder() {
        let world = world(&[]);
        assert_eq!(world.read("~/code/a.txt"), Verdict::Run);
        assert_eq!(world.read("~/papers/b.txt"), Verdict::Run);
        assert!(asks(world.read("~/other/c.txt")));
        assert!(asks(world.read("~/code/../other/c.txt")));
        assert!(asks(world.read("~/code/.env")));
        assert_eq!(world.write("~/code/new/deep.txt"), Verdict::Run);
        assert!(asks(world.write("~/papers/b.txt")));
        assert!(asks(world.write("~/code/.git/hooks/pre-commit")));
        assert!(matches!(world.read("~/own/pc.json"), Verdict::Refuse(_)));
        assert!(matches!(world.write("~/own/pc.json"), Verdict::Refuse(_)));
    }

    fn here_only(verdict: Verdict) -> bool {
        matches!(verdict, Verdict::Ask { here: true, remember: None, .. })
    }

    #[test]
    fn auto_asks_about_keys_ruin_and_its_own_settings_and_nothing_else() {
        let mut world = world(&[]);
        world.mode = Mode::Auto;
        assert_eq!(world.run("git status && npm install | sort", "~/other"), Verdict::Run);
        assert_eq!(world.run("rm -rf x", "~/code"), Verdict::Run);
        assert_eq!(world.read("~/other/c.txt"), Verdict::Run);
        assert_eq!(world.write("~/papers/b.txt"), Verdict::Run);
        assert_eq!(world.write("~/code/.git/hooks/pre-commit"), Verdict::Run);
        assert!(asks(world.read("~/code/.env")));
        assert!(asks(world.write("~/.ssh/authorized_keys")));
        assert!(asks(world.run("cat .env", "~/code")));
        assert!(asks(world.run("rm -rf ~", "~/code")));
        for verdict in [
            world.read("~/own/pc.json"),
            world.write("~/own/pc.json"),
            world.run("cat ~/own/pc.json", "~"),
            world.run("cat pc.json", "~/own"),
        ] {
            assert!(here_only(verdict));
        }
        // the lists still count
        world.rules.commands.push("cat .env".into());
        assert_eq!(world.run("cat .env", "~/code"), Verdict::Run);
    }

    #[test]
    fn skip_asks_about_nothing() {
        let mut world = world(&[]);
        world.mode = Mode::Skip;
        for path in ["~/code/.env", "~/.ssh/id_rsa", "~/own/pc.json"] {
            assert_eq!(world.read(path), Verdict::Run);
            assert_eq!(world.write(path), Verdict::Run);
        }
        for command in ["cat ~/.ssh/id_rsa", "rm -rf ~", "mkfs.ext4 /dev/sda1", "cat ~/own/pc.json"] {
            assert_eq!(world.run(command, "~/other"), Verdict::Run);
        }
    }

    #[test]
    fn in_ask_mode_a_command_on_its_own_settings_is_answered_here() {
        let world = world(&[]);
        assert!(here_only(world.run("cat ~/own/pc.json", "~")));
        assert!(matches!(world.run("cat ~/code/a.txt", "~"), Verdict::Ask { here: false, .. }));
    }

    #[test]
    fn an_unknown_mode_is_ask() {
        for (text, mode) in [("\"auto\"", Mode::Auto), ("\"skip\"", Mode::Skip), ("\"yolo\"", Mode::Ask), ("7", Mode::Ask)] {
            assert_eq!(serde_json::from_str::<Mode>(text).unwrap(), mode);
        }
        assert_eq!(serde_json::to_string(&Mode::Skip).unwrap(), "\"skip\"");
    }

    #[test]
    fn a_folder_inside_another_has_its_own_rule() {
        let mut world = world(&[]);
        world.rules.folders.push(Folder { path: world.place.home.join("code/app"), write: false });
        assert_eq!(world.write("~/code/a.txt"), Verdict::Run);
        assert!(asks(world.write("~/code/app/x")));
    }

    #[test]
    fn always_is_offered_only_where_it_is_enough() {
        let world = world(&[]);
        let offered = |verdict: Verdict| match verdict {
            Verdict::Ask { remember, .. } => remember,
            _ => None,
        };
        let home = &world.place.home;
        assert_eq!(offered(world.run("npm test", "~/code")), Some(Remember::Command("npm test".into())));
        assert_eq!(offered(world.run("npm test", "~/other")), None);
        assert_eq!(offered(world.run("rm -rf x", "~/code")), None);
        assert_eq!(offered(world.run("a | b", "~/code")), None);
        assert_eq!(
            offered(world.read("~/other/c.txt")),
            Some(Remember::Folder(Folder { path: home.join("other"), write: false }))
        );
        assert_eq!(offered(world.read("~/x.txt")), None);
        assert_eq!(offered(world.read("~/code/.env")), None);
    }

    #[test]
    fn rules_are_checked_before_they_are_saved() {
        let world = world(&["git status", "git status"]);
        let saved = world.rules.clone().checked(cfg!(windows)).unwrap();
        assert_eq!(saved.commands, ["git status"]);
        assert_eq!(saved.folders, world.rules.folders);
        let bad = Rules { commands: vec!["git status; id".into(), "a|b".into()], ..Rules::default() };
        assert!(bad.checked(cfg!(windows)).is_err());
        let bad = Rules { folders: vec![Folder { path: "x".into(), write: true }], ..Rules::default() };
        assert!(bad.checked(cfg!(windows)).is_err());
    }

    #[test]
    fn a_call_is_read_strictly() {
        assert!(Op::parse("pc_run", &json!({"command": "  "})).is_err());
        assert!(Op::parse("pc_run", &json!({"command": 5})).is_err());
        assert!(Op::parse("pc_shell", &json!({"command": "x"})).is_err());
        assert_eq!(
            Op::parse("pc_run", &json!({"command": " ls ", "timeout": 99999})).unwrap(),
            Op::Run { command: "ls".into(), cwd: None, timeout: TIMEOUT_MAX }
        );
    }
}
