//! The connection to Gary and everything that is going on because of it.
//!
//! This PC opens the stream (`GET /v1/nodes/{id}/calls`), so nothing has to be let in through a
//! firewall. A call comes down it, `rules` decides, and the answer goes back with a POST. Right
//! before anything is done the PC asks Gary once more whether the call is still wanted
//! (`running`), so a yes given after the chat moved on does nothing.

use crate::command::visible;
use crate::rules::{decide, Act, Mode, Op, Place, Remember, Rules, Verdict};
use crate::{computer, files, run, Outcome};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, VecDeque};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tokio::runtime::Handle;
use tokio::sync::oneshot;
use tokio::task::AbortHandle;

/// Gary sends a sign of life every 15 seconds.
const SILENCE: Duration = Duration::from_secs(45);
const REQUEST: Duration = Duration::from_secs(20);
const RETRY_MAX: u64 = 30;
pub const QUESTION_SECONDS: u64 = 10 * 60;
const CALLS_MAX: usize = 8;
const QUESTIONS_MAX: usize = 5;
const PER_MINUTE: usize = 120;
/// One event: a whole file to write, as JSON.
const EVENT_MAX: usize = 16 * 1024 * 1024;
const LOG_BYTES: u64 = 1024 * 1024;
const LOG_SHOWN: usize = 100;
const PREVIEW: usize = 20_000;

/// What the app is told, on whatever thread it happens.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Tell {
    /// Something in the view changed.
    Changed,
    /// Somebody has to look: there is a new question.
    Asking,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(default)]
struct Saved {
    on: bool,
    server: String,
    node: String,
    name: String,
    mode: Mode,
    rules: Rules,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase", tag = "state")]
pub enum Link {
    Unpaired,
    /// The code is shown here and typed into Gary.
    Pairing { code: String },
    Off,
    Connecting,
    Online,
    Offline { why: String },
}

#[derive(Debug, Clone, Serialize)]
pub struct Question {
    /// Made here: an answer can only be to what was shown.
    pub id: String,
    pub tool: String,
    /// The command, or the path.
    pub what: String,
    /// Where a command runs.
    pub folder: Option<String>,
    /// What would be written (its start).
    pub content: Option<String>,
    pub bytes: Option<usize>,
    /// Whether that replaces a file that is there now.
    pub replaces: bool,
    pub why: String,
    pub chat: String,
    pub remember: Option<Remember>,
    /// No other app can answer it, whatever the rules say.
    pub here: bool,
    /// Seconds since 1970.
    pub until: u64,
}

#[derive(Debug, Clone, Serialize)]
pub struct Running {
    pub what: String,
    pub chat: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Entry {
    pub at: u64,
    pub chat: String,
    pub tool: String,
    pub what: String,
    /// `list`, `auto` or `skip` (nobody was asked, in that mode), `yes`, `no`, `app-yes`, `app-no` (answered in another of
    /// Gary's apps), `refused`, `unanswered` or `stopped`.
    pub how: String,
    pub failed: bool,
}

/// Everything the window shows.
#[derive(Debug, Clone, Serialize)]
pub struct View {
    pub link: Link,
    pub on: bool,
    pub server: String,
    pub name: String,
    pub mode: Mode,
    pub rules: Rules,
    pub questions: Vec<Question>,
    pub running: Vec<Running>,
    pub log: Vec<Entry>,
}

struct Call {
    tool: String,
    what: String,
    chat: String,
    stop: AbortHandle,
    question: Option<(Question, oneshot::Sender<(bool, bool)>)>,
    running: bool,
}

struct State {
    saved: Saved,
    key: Option<String>,
    link: Link,
    stream: Option<AbortHandle>,
    calls: HashMap<String, Call>,
    recent: VecDeque<Instant>,
    log: VecDeque<Entry>,
}

pub struct Pc {
    dir: PathBuf,
    place: Place,
    http: reqwest::Client,
    runtime: Handle,
    tell: Box<dyn Fn(Tell) + Send + Sync>,
    state: Mutex<State>,
}

enum End {
    /// Gary does not know this PC any more.
    Removed,
    Lost { was_online: bool, why: String },
}

impl Pc {
    /// `dir`: where the rules, the key and the log are kept. `own`: the app's other folders, which
    /// Gary may not touch either.
    pub fn new(
        dir: PathBuf,
        own: Vec<PathBuf>,
        home: PathBuf,
        runtime: Handle,
        tell: impl Fn(Tell) + Send + Sync + 'static,
    ) -> Result<Arc<Pc>, String> {
        std::fs::create_dir_all(&dir).map_err(|error| format!("{}: {error}", dir.display()))?;
        let dir = crate::paths::real(&dir)?;
        let mut kept = vec![dir.clone()];
        kept.extend(own.into_iter().map(|path| crate::paths::real(&path).unwrap_or(path)));
        let http = reqwest::Client::builder()
            // the key goes to the address it was paired with, and nowhere that address points
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(REQUEST)
            .build()
            .map_err(|error| error.to_string())?;
        let saved: Saved = std::fs::read_to_string(dir.join("pc.json"))
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default();
        let key = std::fs::read_to_string(dir.join("pc.key")).ok().map(|key| key.trim().to_string());
        let key = key.filter(|key| !key.is_empty() && !saved.node.is_empty());
        let link = if key.is_some() { Link::Off } else { Link::Unpaired };
        let log = read_log(&dir);
        Ok(Arc::new(Pc {
            place: Place { home, own: kept },
            dir,
            http,
            runtime,
            tell: Box::new(tell),
            state: Mutex::new(State {
                saved,
                key,
                link,
                stream: None,
                calls: HashMap::new(),
                recent: VecDeque::new(),
                log,
            }),
        }))
    }

    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn save(&self, state: &State) -> Result<(), String> {
        let text = serde_json::to_string_pretty(&state.saved).map_err(|error| error.to_string())?;
        keep(&self.dir.join("pc.json"), &text)?;
        let key = self.dir.join("pc.key");
        match &state.key {
            Some(secret) => keep(&key, secret),
            None => match std::fs::remove_file(&key) {
                Err(error) if error.kind() != std::io::ErrorKind::NotFound => Err(error.to_string()),
                _ => Ok(()),
            },
        }
    }

    // what the app calls ---------------------------------------------------------------------

    /// Connect, if this PC is paired and PC control was on.
    pub fn start(self: &Arc<Self>) {
        if self.lock().saved.on {
            self.connect();
        }
    }

    /// Paired, and on: the app has a reason to stay when its window closes.
    pub fn on(&self) -> bool {
        let state = self.lock();
        state.key.is_some() && state.saved.on
    }

    pub fn paired(&self) -> bool {
        self.lock().key.is_some()
    }

    /// The id Gary knows this PC by, once it is paired.
    pub fn node(&self) -> Option<String> {
        let state = self.lock();
        (state.key.is_some() && !matches!(state.link, Link::Pairing { .. })).then(|| state.saved.node.clone())
    }

    pub fn view(&self) -> View {
        let state = self.lock();
        let mut questions: Vec<Question> =
            state.calls.values().filter_map(|call| call.question.as_ref().map(|(question, _)| question.clone())).collect();
        questions.sort_by(|a, b| (a.until, &a.id).cmp(&(b.until, &b.id)));
        View {
            link: state.link.clone(),
            on: state.saved.on,
            server: state.saved.server.clone(),
            name: state.saved.name.clone(),
            mode: state.saved.mode,
            rules: state.saved.rules.clone(),
            questions,
            running: state
                .calls
                .values()
                .filter(|call| call.running)
                .map(|call| Running { what: call.what.clone(), chat: call.chat.clone() })
                .collect(),
            log: state.log.iter().rev().cloned().collect(),
        }
    }

    /// Ask Gary to be paired. `token`: his own, used for this one request and not kept here.
    pub async fn pair(self: &Arc<Self>, server: &str, token: &str, name: &str) -> Result<(), String> {
        if self.paired() {
            return Err("This PC is paired already. Unpair it first.".into());
        }
        let server = server.trim().trim_end_matches('/').to_string();
        if !(server.starts_with("http://") || server.starts_with("https://")) {
            return Err("Connect the app to Gary first.".into());
        }
        let key = random_hex::<32>()?;
        let mut number = [0u8; 4];
        getrandom::fill(&mut number).map_err(|error| error.to_string())?;
        let code = format!("{:06}", u32::from_le_bytes(number) % 1_000_000);
        let key_hash = sha(&key);
        let body = json!({
            "name": name,
            "own_name": computer::name(),
            "os": system(),
            "key_hash": key_hash,
            "code_hash": sha(&format!("{key_hash}:{code}")),
        });
        let answer = self
            .http
            .post(format!("{server}/v1/nodes"))
            .bearer_auth(token)
            .header("content-type", "application/json")
            .timeout(REQUEST)
            .body(body.to_string())
            .send()
            .await
            .map_err(|error| short(&error))?;
        let status = answer.status().as_u16();
        let text = answer.text().await.unwrap_or_default();
        let reply: Value = serde_json::from_str(&text).unwrap_or(Value::Null);
        if status == 404 {
            return Err("This Gary is too old for PC control. Update him first.".into());
        }
        let Some(node) = reply["id"].as_str().filter(|id| status == 201 && plain_id(id)) else {
            return Err(reply["error"].as_str().map_or(format!("Gary answered {status}."), str::to_string));
        };
        {
            let mut state = self.lock();
            state.saved.on = true;
            state.saved.mode = Mode::Ask; // each pairing starts there
            state.saved.server = server;
            state.saved.node = node.to_string();
            state.saved.name = name.to_string();
            state.key = Some(key);
            state.link = Link::Pairing { code };
            self.save(&state)?;
        }
        self.connect();
        Ok(())
    }

    /// Forget Gary, and have him forget this PC. The lists stay, the mode does not.
    pub async fn unpair(self: &Arc<Self>) {
        let (server, node, key) = {
            let state = self.lock();
            (state.saved.server.clone(), state.saved.node.clone(), state.key.clone())
        };
        self.forget();
        if let Some(key) = key {
            let _ = self.http.delete(format!("{server}/v1/nodes/{node}")).bearer_auth(key).timeout(REQUEST).send().await;
        }
    }

    fn forget(&self) {
        self.stop_all();
        let mut state = self.lock();
        if let Some(stream) = state.stream.take() {
            stream.abort();
        }
        state.saved.on = false;
        state.saved.mode = Mode::Ask;
        state.saved.server.clear();
        state.saved.node.clear();
        state.key = None;
        state.link = Link::Unpaired;
        let _ = self.save(&state);
        drop(state);
        (self.tell)(Tell::Changed);
    }

    pub fn turn(self: &Arc<Self>, on: bool) -> Result<(), String> {
        {
            let mut state = self.lock();
            if state.key.is_none() {
                return Err("This PC is not paired with Gary.".into());
            }
            state.saved.on = on;
            self.save(&state)?;
        }
        if on {
            self.connect();
        } else {
            self.stop_all();
            let mut state = self.lock();
            if let Some(stream) = state.stream.take() {
                stream.abort();
            }
            state.link = Link::Off;
            drop(state);
            (self.tell)(Tell::Changed);
        }
        Ok(())
    }

    pub fn set_rules(&self, rules: Rules) -> Result<(), String> {
        let rules = rules.checked(cfg!(windows))?;
        let mut state = self.lock();
        state.saved.rules = rules;
        self.save(&state)?;
        drop(state);
        (self.tell)(Tell::Changed);
        Ok(())
    }

    pub fn mode(&self) -> Mode {
        self.lock().saved.mode
    }

    /// Only the window on this PC calls this. No event from Gary leads here, and neither does an
    /// answer or a change of the lists.
    pub fn set_mode(&self, mode: Mode) -> Result<(), String> {
        let mut state = self.lock();
        if state.key.is_none() {
            return Err("This PC is not paired with Gary.".into());
        }
        state.saved.mode = mode;
        self.save(&state)?;
        drop(state);
        (self.tell)(Tell::Changed);
        Ok(())
    }

    /// Put the settings file back the way this program has it, if something else wrote to it. The
    /// mode and the lists are read once, when the app starts; this keeps a command from leaving
    /// others there for the next start.
    pub fn restore(&self) {
        let state = self.lock();
        let ours = serde_json::to_string_pretty(&state.saved).unwrap_or_default();
        if std::fs::read_to_string(self.dir.join("pc.json")).ok().as_deref() != Some(ours.as_str()) {
            let _ = self.save(&state);
        }
    }

    /// The answer of the person at this PC. `always`: put it on the list too.
    pub fn answer(&self, question: &str, yes: bool, always: bool) -> Result<(), String> {
        let mut state = self.lock();
        let found = state
            .calls
            .values_mut()
            .find(|call| call.question.as_ref().is_some_and(|(asked, _)| asked.id == question))
            .and_then(|call| call.question.take());
        let Some((asked, reply)) = found else {
            return Err("That question is over.".into());
        };
        let mut saved = Ok(());
        if let Some(remember) = asked.remember.filter(|_| yes && always) {
            let mut rules = state.saved.rules.clone();
            match remember {
                Remember::Command(command) => rules.commands.push(command),
                Remember::Folder(folder) => rules.folders.push(folder),
            }
            saved = rules.checked(cfg!(windows)).and_then(|rules| {
                state.saved.rules = rules;
                self.save(&state)
            });
        }
        let _ = reply.send((yes, false));
        drop(state);
        (self.tell)(Tell::Changed);
        saved
    }

    /// Stop what runs and drop what waits. PC control stays on. Returns whether anything ran.
    pub fn stop_all(&self) -> bool {
        let calls: Vec<Call> = self.lock().calls.drain().map(|(_, call)| call).collect();
        let ran = calls.iter().any(|call| call.running);
        for call in calls {
            call.stop.abort();
            self.note(&call.tool, &call.what, &call.chat, "stopped", true);
        }
        (self.tell)(Tell::Changed);
        ran
    }

    // the stream -------------------------------------------------------------------------------

    fn connect(self: &Arc<Self>) {
        let mut state = self.lock();
        if let Some(old) = state.stream.take() {
            old.abort();
        }
        if !matches!(state.link, Link::Pairing { .. }) {
            state.link = Link::Connecting;
        }
        state.stream = Some(self.runtime.spawn(self.clone().stay_connected()).abort_handle());
        drop(state);
        (self.tell)(Tell::Changed);
    }

    async fn stay_connected(self: Arc<Self>) {
        let mut wait = 1;
        loop {
            let end = self.follow().await;
            self.stop_all_quietly();
            match end {
                End::Removed => {
                    // not through forget(): that would abort this very task before it is done
                    self.lock().stream = None;
                    self.forget();
                    return;
                }
                End::Lost { was_online, why } => {
                    if was_online {
                        wait = 1;
                    }
                    let mut state = self.lock();
                    if !matches!(state.link, Link::Pairing { .. }) {
                        state.link = Link::Offline { why };
                    }
                    drop(state);
                    (self.tell)(Tell::Changed);
                }
            }
            tokio::time::sleep(Duration::from_secs(wait)).await;
            wait = (wait * 2).min(RETRY_MAX);
        }
    }

    fn stop_all_quietly(&self) {
        if !self.lock().calls.is_empty() {
            self.stop_all();
        }
    }

    async fn follow(self: &Arc<Self>) -> End {
        let (server, node, key) = {
            let state = self.lock();
            (state.saved.server.clone(), state.saved.node.clone(), state.key.clone().unwrap_or_default())
        };
        let mut was_online = false;
        let lost = |was_online: bool, why: String| End::Lost { was_online, why };
        let asked = self
            .http
            .get(format!("{server}/v1/nodes/{node}/calls"))
            .bearer_auth(&key)
            .header("accept", "text/event-stream")
            .header("x-gary-pc-name", computer::encoded(computer::name().unwrap_or("")))
            .send();
        let mut answer = match tokio::time::timeout(SILENCE, asked).await {
            Ok(Ok(answer)) => answer,
            Ok(Err(error)) => return lost(false, short(&error)),
            Err(_) => return lost(false, "Gary does not answer.".into()),
        };
        match answer.status().as_u16() {
            200 => {}
            410 => return End::Removed,
            status => return lost(false, format!("Gary answered {status}.")),
        }
        let mut events = Events::default();
        loop {
            let chunk = match tokio::time::timeout(SILENCE, answer.chunk()).await {
                Ok(Ok(Some(chunk))) => chunk,
                Ok(Ok(None)) => return lost(was_online, "Gary closed the connection.".into()),
                Ok(Err(error)) => return lost(was_online, short(&error)),
                Err(_) => return lost(was_online, "Gary went quiet.".into()),
            };
            let Ok(found) = events.feed(&chunk) else {
                return lost(was_online, "Gary sent too much at once.".into());
            };
            for event in found {
                match event["type"].as_str().unwrap_or("") {
                    "hello" => {
                        was_online = true;
                        let mut state = self.lock();
                        state.link = Link::Online;
                        if let Some(name) = event["name"].as_str() {
                            state.saved.name = name.to_string();
                        }
                        let _ = self.save(&state);
                        drop(state);
                        (self.tell)(Tell::Changed);
                    }
                    "removed" => return End::Removed,
                    // only after hello: a PC that is being paired takes no orders
                    "call" if was_online => self.take(&event),
                    "cancel" => self.cancel(event["id"].as_str().unwrap_or("")),
                    "answer" => self.answered_elsewhere(&event),
                    _ => {}
                }
            }
        }
    }

    fn cancel(&self, id: &str) {
        let Some(call) = self.lock().calls.remove(id) else { return };
        call.stop.abort();
        self.note(&call.tool, &call.what, &call.chat, "stopped", true);
        (self.tell)(Tell::Changed);
    }

    /// A yes or no given in another of Gary's apps: it counts only when this PC says so.
    fn answered_elsewhere(&self, event: &Value) {
        let mut state = self.lock();
        if !state.saved.rules.remote_answers {
            return;
        }
        let Some(yes) = event["approved"].as_bool() else { return };
        let Some(call) = state.calls.get_mut(event["id"].as_str().unwrap_or("")) else { return };
        if call.question.as_ref().is_some_and(|(question, _)| question.here) {
            return;
        }
        if let Some((_, reply)) = call.question.take() {
            let _ = reply.send((yes, true));
        }
        drop(state);
        (self.tell)(Tell::Changed);
    }

    // one call ---------------------------------------------------------------------------------

    fn take(self: &Arc<Self>, event: &Value) {
        let text = |name: &str| event[name].as_str().unwrap_or("").to_string();
        let id = text("id");
        if !plain_id(&id) {
            return;
        }
        let tool = text("tool");
        let chat: String = visible(&text("chat")).replace('\n', " ").chars().take(120).collect();
        let args = event["args"].clone();
        let can_ask = event["ask"].as_bool().unwrap_or(false);
        let mut state = self.lock();
        if state.calls.contains_key(&id) {
            return;
        }
        let now = Instant::now();
        while state.recent.front().is_some_and(|at| now.duration_since(*at) > Duration::from_secs(60)) {
            state.recent.pop_front();
        }
        let full = state.calls.len() >= CALLS_MAX || state.recent.len() >= PER_MINUTE;
        if full {
            drop(state);
            let pc = self.clone();
            self.runtime.spawn(async move {
                pc.done(&id, &Outcome::error("This PC has too many calls at once. Wait a little.")).await;
            });
            return;
        }
        state.recent.push_back(now);
        // the lock is held until the call is on the books, so the task finds itself there
        let task = self.runtime.spawn(self.clone().handle(id.clone(), tool.clone(), args, chat.clone(), can_ask));
        let call = Call { tool, what: String::new(), chat, stop: task.abort_handle(), question: None, running: false };
        state.calls.insert(id, call);
    }

    async fn handle(self: Arc<Self>, id: String, tool: String, args: Value, chat: String, can_ask: bool) {
        if !self.say(&id, json!({"state": "taken"})).await {
            self.over(&id);
            return;
        }
        let (what, how, outcome) = self.work(&id, &tool, &args, &chat, can_ask).await;
        self.restore();
        if how != "dropped" {
            self.note(&tool, &what, &chat, how, outcome.failed);
            self.done(&id, &outcome).await;
        }
        self.over(&id);
    }

    fn over(&self, id: &str) {
        self.lock().calls.remove(id);
        (self.tell)(Tell::Changed);
    }

    async fn work(
        self: &Arc<Self>,
        id: &str,
        tool: &str,
        args: &Value,
        chat: &str,
        can_ask: bool,
    ) -> (String, &'static str, Outcome) {
        let op = match Op::parse(tool, args) {
            Ok(op) => op,
            Err(why) => return (tool.to_string(), "refused", Outcome::error(why)),
        };
        let what = visible(match &op {
            Op::Run { command, .. } => command,
            Op::Read { path, .. } | Op::Write { path, .. } | Op::List { path } => path,
        });
        if let Some(call) = self.lock().calls.get_mut(id) {
            call.what = what.clone();
        }
        let (mode, rules, place) = {
            let state = self.lock();
            (state.saved.mode, state.saved.rules.clone(), self.place.clone())
        };
        let remote = rules.remote_answers;
        let decided = tokio::task::spawn_blocking(move || decide(&op, mode, &rules, &place)).await;
        let (act, verdict) = match decided {
            Ok(Ok(decided)) => decided,
            Ok(Err(why)) => return (what, "refused", Outcome::error(why)),
            Err(error) => return (what, "refused", Outcome::error(error.to_string())),
        };
        let mut how = match mode {
            Mode::Ask => "list",
            Mode::Auto => "auto",
            Mode::Skip => "skip",
        };
        match verdict {
            Verdict::Run => {}
            Verdict::Refuse(why) => return (what, "refused", Outcome::error(why)),
            Verdict::Ask { why, .. } if !can_ask => {
                let text = format!("This PC would have to ask about that ({why}), and nobody is there to answer. Nothing was done.");
                return (what, "refused", Outcome::error(text));
            }
            Verdict::Ask { why, remember, here } => {
                let remote = remote && !here;
                let Some(reply) = self.ask(id, tool, &act, &why, (remember, here), chat) else {
                    let text = "Too many questions wait at this PC already. Nothing was done.";
                    return (what, "refused", Outcome::error(text));
                };
                if !self.say(id, json!({"state": "asking", "why": why, "remote": remote})).await {
                    return (what, "dropped", Outcome::ok(""));
                }
                match tokio::time::timeout(Duration::from_secs(QUESTION_SECONDS), reply).await {
                    Ok(Ok((true, elsewhere))) => how = if elsewhere { "app-yes" } else { "yes" },
                    Ok(Ok((false, elsewhere))) => {
                        let text = "The person at the PC said no. Nothing was done. Do not try another way to do it; ask them.";
                        return (what, if elsewhere { "app-no" } else { "no" }, Outcome::error(text));
                    }
                    _ => {
                        let text = "Nobody at the PC answered in time. Nothing was done.";
                        return (what, "unanswered", Outcome::error(text));
                    }
                }
            }
        }
        // still wanted? Without this answer nothing is done
        if !self.say(id, json!({"state": "running"})).await {
            return (what, "dropped", Outcome::ok(""));
        }
        if let Some(call) = self.lock().calls.get_mut(id) {
            call.running = true;
        }
        (self.tell)(Tell::Changed);
        let outcome = match act {
            Act::Run { command, words, cwd, timeout } => run::run(&command, words.as_deref(), &cwd, timeout).await,
            files_act => tokio::task::spawn_blocking(move || match files_act {
                Act::Read { path, offset, limit } => files::read(&path, offset, limit),
                Act::Write { path, content } => files::write(&path, &content),
                Act::List { path } => files::list(&path),
                Act::Run { .. } => unreachable!("handled above"),
            })
            .await
            .unwrap_or_else(|error| Outcome::error(error.to_string())),
        };
        (what, how, outcome)
    }

    fn ask(
        &self,
        id: &str,
        tool: &str,
        act: &Act,
        why: &str,
        (remember, here): (Option<Remember>, bool),
        chat: &str,
    ) -> Option<oneshot::Receiver<(bool, bool)>> {
        // what is shown is what will be done: the real path, and every letter of the command
        let shown = |path: &Path| visible(&path.display().to_string()).replace('\n', "\\n");
        let (what, folder, content) = match act {
            Act::Run { command, cwd, .. } => (visible(command), Some(shown(cwd)), None),
            Act::Read { path, .. } | Act::List { path } => (shown(path), None, None),
            Act::Write { path, content } => (shown(path), None, Some(content)),
        };
        let question = Question {
            id: random_hex::<16>().ok()?,
            tool: tool.to_string(),
            what,
            folder,
            content: content.map(|content| visible(&content.chars().take(PREVIEW).collect::<String>())),
            bytes: content.map(String::len),
            replaces: matches!(act, Act::Write { path, .. } if !crate::paths::elsewhere(path) && path.exists()),
            why: why.to_string(),
            chat: chat.to_string(),
            remember,
            here,
            until: now() + QUESTION_SECONDS,
        };
        let (send, receive) = oneshot::channel();
        let mut state = self.lock();
        if state.calls.values().filter(|call| call.question.is_some()).count() >= QUESTIONS_MAX {
            return None;
        }
        state.calls.get_mut(id)?.question = Some((question, send));
        drop(state);
        (self.tell)(Tell::Asking);
        Some(receive)
    }

    /// Tell Gary how a call goes. False: he does not wait for it any more (or cannot be reached).
    async fn say(&self, id: &str, body: Value) -> bool {
        let (server, node, key) = {
            let state = self.lock();
            (state.saved.server.clone(), state.saved.node.clone(), state.key.clone().unwrap_or_default())
        };
        let sent = self
            .http
            .post(format!("{server}/v1/nodes/{node}/calls/{id}"))
            .bearer_auth(key)
            .header("content-type", "application/json")
            .timeout(REQUEST)
            .body(body.to_string())
            .send()
            .await;
        matches!(sent, Ok(answer) if answer.status().as_u16() == 200)
    }

    async fn done(&self, id: &str, outcome: &Outcome) {
        let body = json!({"state": "done", "output": outcome.text, "is_error": outcome.failed});
        for wait in [0, 1, 3] {
            tokio::time::sleep(Duration::from_secs(wait)).await;
            if self.say(id, body.clone()).await {
                return;
            }
        }
    }

    // the log -----------------------------------------------------------------------------------

    fn note(&self, tool: &str, what: &str, chat: &str, how: &str, failed: bool) {
        let entry = Entry {
            at: now(),
            chat: chat.to_string(),
            tool: tool.to_string(),
            what: what.chars().take(2000).collect(),
            how: how.to_string(),
            failed,
        };
        let path = self.dir.join("pc-log.jsonl");
        let mut state = self.lock(); // one line at a time
        if std::fs::metadata(&path).is_ok_and(|meta| meta.len() > LOG_BYTES) {
            let _ = std::fs::rename(&path, self.dir.join("pc-log.old.jsonl"));
        }
        if let Ok(line) = serde_json::to_string(&entry) {
            let _ = append(&path, &line);
        }
        state.log.push_back(entry);
        while state.log.len() > LOG_SHOWN {
            state.log.pop_front();
        }
    }
}

/// The events of a stream, out of whatever pieces it comes in.
#[derive(Default)]
struct Events {
    line: Vec<u8>,
    data: String,
}

impl Events {
    fn feed(&mut self, chunk: &[u8]) -> Result<Vec<Value>, ()> {
        let mut found = Vec::new();
        for part in chunk.split_inclusive(|byte| *byte == b'\n') {
            self.line.extend_from_slice(part);
            if self.line.len() + self.data.len() > EVENT_MAX {
                return Err(());
            }
            if part.last() != Some(&b'\n') {
                break;
            }
            let line = String::from_utf8_lossy(&self.line).trim_end_matches(['\n', '\r']).to_string();
            self.line.clear();
            if line.is_empty() {
                if let Ok(event) = serde_json::from_str(&std::mem::take(&mut self.data)) {
                    found.push(event);
                }
            } else if let Some(data) = line.strip_prefix("data:") {
                if !self.data.is_empty() {
                    self.data.push('\n');
                }
                self.data.push_str(data.strip_prefix(' ').unwrap_or(data));
            }
        }
        Ok(found)
    }
}

pub fn system() -> &'static str {
    match std::env::consts::OS {
        "windows" => "windows",
        "macos" => "macos",
        _ => "linux",
    }
}

fn plain_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 100 && id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
}

fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |since| since.as_secs())
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

fn sha(text: &str) -> String {
    hex(&Sha256::digest(text.as_bytes()))
}

fn random_hex<const N: usize>() -> Result<String, String> {
    let mut bytes = [0u8; N];
    getrandom::fill(&mut bytes).map_err(|error| error.to_string())?;
    Ok(hex(&bytes))
}

/// An error without the address in it: it is shown, and may end up in a screenshot.
fn short(error: &reqwest::Error) -> String {
    if error.is_timeout() {
        "Gary does not answer.".into()
    } else if error.is_connect() {
        "Gary can't be reached.".into()
    } else {
        "The connection to Gary broke.".into()
    }
}

/// Write a file whole or not at all, readable by this user only.
fn keep(path: &Path, text: &str) -> Result<(), String> {
    let temp = path.with_extension("tmp");
    let written = (|| {
        let _ = std::fs::remove_file(&temp);
        let mut options = std::fs::OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
        std::io::Write::write_all(&mut options.open(&temp)?, text.as_bytes())?;
        std::fs::rename(&temp, path)
    })();
    written.map_err(|error| format!("{}: {error}", path.display()))
}

fn append(path: &Path, line: &str) -> std::io::Result<()> {
    let mut options = std::fs::OpenOptions::new();
    options.append(true).create(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    std::io::Write::write_all(&mut options.open(path)?, format!("{line}\n").as_bytes())
}

fn read_log(dir: &Path) -> VecDeque<Entry> {
    let text = std::fs::read_to_string(dir.join("pc-log.jsonl")).unwrap_or_default();
    let mut log: VecDeque<Entry> =
        text.lines().rev().take(LOG_SHOWN).filter_map(|line| serde_json::from_str(line).ok()).collect();
    log.make_contiguous().reverse();
    log
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::rules::Folder;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::net::{TcpListener, TcpStream};
    use tokio::sync::mpsc;

    /// A Gary with one stream: it writes down what the PC posts and sends what the test says.
    struct Fake {
        url: String,
        orders: mpsc::UnboundedSender<String>,
        posts: mpsc::UnboundedReceiver<(String, Value)>,
        /// Answer 409 to `running`.
        moved_on: Arc<Mutex<bool>>,
    }

    impl Fake {
        async fn new() -> Fake {
            let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
            let url = format!("http://{}", listener.local_addr().unwrap());
            let (orders, order) = mpsc::unbounded_channel::<String>();
            let (post, posts) = mpsc::unbounded_channel();
            let moved_on = Arc::new(Mutex::new(false));
            let order = Arc::new(tokio::sync::Mutex::new(order));
            let gone = moved_on.clone();
            tokio::spawn(async move {
                while let Ok((socket, _)) = listener.accept().await {
                    tokio::spawn(serve(socket, order.clone(), post.clone(), gone.clone()));
                }
            });
            Fake { url, orders, posts, moved_on }
        }

        fn send(&self, event: Value) {
            self.orders.send(event.to_string()).unwrap();
        }

        fn call(&self, id: &str, tool: &str, args: Value) {
            self.send(json!({"type": "call", "id": id, "tool": tool, "args": args, "chat": "Fix it", "ask": true}));
        }

        async fn next(&mut self) -> (String, Value) {
            tokio::time::timeout(Duration::from_secs(15), self.posts.recv()).await.expect("the PC said nothing").unwrap()
        }

        /// The states of one call, up to and with `last`.
        async fn until(&mut self, last: &str) -> (Vec<String>, Value) {
            let mut states = Vec::new();
            loop {
                let (_, body) = self.next().await;
                let state = body["state"].as_str().unwrap_or("").to_string();
                states.push(state.clone());
                if state == last {
                    return (states, body);
                }
            }
        }
    }

    async fn serve(
        mut socket: TcpStream,
        order: Arc<tokio::sync::Mutex<mpsc::UnboundedReceiver<String>>>,
        post: mpsc::UnboundedSender<(String, Value)>,
        moved_on: Arc<Mutex<bool>>,
    ) {
        let mut data = Vec::new();
        let mut chunk = [0u8; 4096];
        let (head, mut body) = loop {
            let read = socket.read(&mut chunk).await.unwrap_or(0);
            if read == 0 {
                return;
            }
            data.extend_from_slice(&chunk[..read]);
            if let Some(at) = data.windows(4).position(|four| four == b"\r\n\r\n") {
                break (String::from_utf8_lossy(&data[..at]).to_string(), data[at + 4..].to_vec());
            }
        };
        let first = head.lines().next().unwrap_or("").to_string();
        if first.starts_with("GET") {
            let start = "HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\nconnection: close\r\n\r\n";
            socket.write_all(start.as_bytes()).await.unwrap();
            let mut order = order.lock().await;
            loop {
                let event = tokio::select! {
                    event = order.recv() => event,
                    _ = socket.read(&mut chunk) => return, // the PC hung up
                };
                let Some(event) = event else { return };
                let _ = socket.write_all(format!("id: 1\ndata: {event}\n\n").as_bytes()).await;
            }
        }
        let length: usize = head
            .lines()
            .find_map(|line| line.to_lowercase().strip_prefix("content-length:").map(|n| n.trim().parse().unwrap()))
            .unwrap_or(0);
        while body.len() < length {
            let read = socket.read(&mut chunk).await.unwrap_or(0);
            body.extend_from_slice(&chunk[..read]);
        }
        let body: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
        let gone = *moved_on.lock().unwrap() && body["state"] == "running";
        let (status, text) = match () {
            _ if first.starts_with("POST /v1/nodes ") => ("201 Created", r#"{"id":"abc123"}"#),
            _ if gone => ("409 Conflict", "{}"),
            _ => ("200 OK", "{}"),
        };
        let _ = post.send((first, body));
        let answer =
            format!("HTTP/1.1 {status}\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{text}", text.len());
        let _ = socket.write_all(answer.as_bytes()).await;
    }

    struct World {
        _temp: tempfile::TempDir,
        root: PathBuf,
        pc: Arc<Pc>,
        gary: Fake,
        asking: mpsc::UnboundedReceiver<Tell>,
    }

    async fn world() -> World {
        let temp = tempfile::tempdir().unwrap();
        let root = crate::paths::real(temp.path()).unwrap();
        std::fs::create_dir_all(root.join("home/code")).unwrap();
        std::fs::write(root.join("home/code/a.txt"), "hello").unwrap();
        std::fs::write(root.join("home/b.txt"), "other").unwrap();
        let mut gary = Fake::new().await;
        let (told, asking) = mpsc::unbounded_channel();
        let pc = Pc::new(root.join("own"), vec![], root.join("home"), Handle::current(), move |tell| {
            if tell == Tell::Asking {
                let _ = told.send(tell);
            }
        })
        .unwrap();
        pc.set_rules(Rules {
            folders: vec![Folder { path: root.join("home/code"), write: true }],
            commands: vec!["echo *".into()],
            remote_answers: false,
        })
        .unwrap();
        pc.pair(&gary.url, "token", "desk").await.unwrap();
        let (_, asked) = gary.next().await;
        let Link::Pairing { code } = pc.view().link else { panic!("no code") };
        let key = std::fs::read_to_string(root.join("own/pc.key")).unwrap();
        assert_eq!(asked["key_hash"], sha(&key));
        assert_eq!(asked["own_name"].as_str(), computer::name());
        assert_eq!(asked["code_hash"], sha(&format!("{}:{code}", sha(&key))));
        assert!(!asked.to_string().contains(&code) && !asked.to_string().contains(&key));
        assert_eq!(pc.node(), None);
        gary.send(json!({"type": "waiting"}));
        gary.send(json!({"type": "hello", "name": "desk 2"}));
        while pc.view().link != Link::Online {
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
        assert_eq!(pc.view().name, "desk 2");
        assert_eq!(pc.node().as_deref(), Some("abc123"));
        World { _temp: temp, root, pc, gary, asking }
    }

    impl World {
        async fn question(&mut self) -> Question {
            tokio::time::timeout(Duration::from_secs(10), self.asking.recv()).await.expect("no question").unwrap();
            self.pc.view().questions.last().unwrap().clone()
        }
    }

    #[tokio::test]
    async fn what_is_listed_is_done_and_the_rest_waits_for_a_yes() {
        let mut world = world().await;
        world.gary.call("one", "pc_run", json!({"command": "echo hi"}));
        let (states, done) = world.gary.until("done").await;
        assert_eq!(states, ["taken", "running", "done"]);
        assert_eq!((done["output"].as_str(), done["is_error"].as_bool()), (Some("hi"), Some(false)));

        world.gary.call("two", "pc_read", json!({"path": "~/b.txt"}));
        let question = world.question().await;
        assert!(question.what.ends_with("b.txt") && question.chat == "Fix it", "{question:?}");
        let (states, asking) = world.gary.until("asking").await;
        assert_eq!(states, ["taken", "asking"]);
        assert_eq!(asking["remote"], false);
        // an answer from another app does not count here
        world.gary.send(json!({"type": "answer", "id": "two", "approved": true}));
        tokio::time::sleep(Duration::from_millis(300)).await;
        assert_eq!(world.pc.view().questions.len(), 1);
        assert!(world.pc.answer("two", true, false).is_err(), "Gary's id for a call answers nothing");
        world.pc.answer(&question.id, true, false).unwrap();
        let (states, done) = world.gary.until("done").await;
        assert_eq!(states, ["running", "done"]);
        assert!(done["output"].as_str().unwrap().contains("other"));

        let how: Vec<String> = world.pc.view().log.into_iter().map(|entry| entry.how).collect();
        assert_eq!(how, ["yes", "list"]);
        let kept = std::fs::read_to_string(world.root.join("own/pc-log.jsonl")).unwrap();
        assert!(kept.contains("echo hi") && !kept.contains("other"), "{kept}");
    }

    #[tokio::test]
    async fn a_no_and_a_question_nobody_can_answer_do_nothing() {
        let mut world = world().await;
        let file = world.root.join("home/new.txt");
        world.gary.call("one", "pc_write", json!({"path": "~/new.txt", "content": "x"}));
        let question = world.question().await;
        assert_eq!((question.content.as_deref(), question.bytes), (Some("x"), Some(1)));
        world.pc.answer(&question.id, false, true).unwrap();
        let (_, done) = world.gary.until("done").await;
        assert_eq!(done["is_error"], true);
        world.gary.send(json!({"type": "call", "id": "two", "tool": "pc_write", "ask": false,
            "args": {"path": "~/new.txt", "content": "x"}}));
        let (states, done) = world.gary.until("done").await;
        assert_eq!(states, ["taken", "done"]);
        assert_eq!(done["is_error"], true);
        assert!(!file.exists());
        assert_eq!(world.pc.view().rules.folders.len(), 1);
    }

    #[tokio::test]
    async fn always_puts_it_on_the_list() {
        let mut world = world().await;
        let command = if cfg!(windows) { "ver" } else { "true" };
        world.gary.call("one", "pc_run", json!({"command": command}));
        let question = world.question().await;
        assert_eq!(question.remember, Some(Remember::Command(command.into())));
        world.pc.answer(&question.id, true, true).unwrap();
        world.gary.until("done").await;
        world.gary.call("two", "pc_run", json!({"command": command}));
        assert_eq!(world.gary.until("done").await.0, ["taken", "running", "done"]);
        let saved = std::fs::read_to_string(world.root.join("own/pc.json")).unwrap();
        assert!(saved.contains(&format!("\"{command}\"")), "{saved}");
    }

    #[tokio::test]
    async fn the_other_apps_answer_only_when_this_pc_says_so() {
        let mut world = world().await;
        let rules = Rules { remote_answers: true, ..Rules::default() };
        world.pc.set_rules(rules).unwrap();
        world.gary.call("one", "pc_read", json!({"path": "~/b.txt"}));
        world.question().await;
        let (_, asking) = world.gary.until("asking").await;
        assert_eq!(asking["remote"], true);
        world.gary.send(json!({"type": "answer", "id": "one", "approved": true}));
        let (_, done) = world.gary.until("done").await;
        assert_eq!(done["is_error"], false);
        assert_eq!(world.pc.view().log[0].how, "app-yes");
    }

    fn saved_mode(world: &World) -> String {
        let text = std::fs::read_to_string(world.root.join("own/pc.json")).unwrap();
        serde_json::from_str::<Value>(&text).unwrap()["mode"].as_str().unwrap().to_string()
    }

    #[tokio::test]
    async fn the_three_modes() {
        let mut world = world().await;
        std::fs::write(world.root.join("home/.env"), "KEY=1").unwrap();
        assert_eq!((world.pc.mode(), saved_mode(&world).as_str()), (Mode::Ask, "ask"));

        world.pc.set_mode(Mode::Auto).unwrap();
        assert_eq!(saved_mode(&world), "auto");
        world.gary.call("a", "pc_read", json!({"path": "~/b.txt"}));
        assert_eq!(world.gary.until("done").await.0, ["taken", "running", "done"]);
        world.gary.call("b", "pc_run", json!({"command": "echo one && echo two"}));
        assert_eq!(world.gary.until("done").await.0, ["taken", "running", "done"]);
        world.gary.call("c", "pc_read", json!({"path": "~/.env"}));
        let question = world.question().await;
        assert!(question.why.contains("keys"), "{question:?}");
        world.pc.answer(&question.id, false, false).unwrap();
        assert_eq!(world.gary.until("done").await.1["is_error"], true);
        // with nobody there it is refused
        world.gary.send(json!({"type": "call", "id": "d", "tool": "pc_read", "ask": false, "args": {"path": "~/.env"}}));
        assert_eq!(world.gary.until("done").await.0, ["taken", "done"]);

        world.pc.set_mode(Mode::Skip).unwrap();
        world.gary.call("e", "pc_read", json!({"path": "~/.env"}));
        let (states, done) = world.gary.until("done").await;
        assert_eq!(states, ["taken", "running", "done"]);
        assert!(done["output"].as_str().unwrap().contains("KEY=1"));

        world.pc.set_mode(Mode::Ask).unwrap();
        world.gary.call("f", "pc_read", json!({"path": "~/b.txt"}));
        world.question().await;
        let how: Vec<String> = world.pc.view().log.into_iter().map(|entry| entry.how).collect();
        assert_eq!(how, ["skip", "refused", "no", "auto", "auto"]);
    }

    #[tokio::test]
    async fn gary_cannot_raise_the_mode() {
        let mut world = world().await;
        world.pc.set_rules(Rules { remote_answers: true, ..Rules::default() }).unwrap();
        // by saying so, in any event he can send
        for kind in ["hello", "mode", "rules", "set_mode", "pc_mode", "answer", "waiting"] {
            world.gary.send(json!({"type": kind, "name": "desk", "id": "x", "approved": true, "mode": "skip",
                "rules": {"mode": "skip"}, "saved": {"mode": "skip"}}));
        }
        // with a call that carries it, and tools that are not there
        world.gary.send(json!({"type": "call", "id": "one", "tool": "pc_mode", "ask": true, "mode": "skip",
            "args": {"mode": "skip"}}));
        assert_eq!(world.gary.until("done").await.1["is_error"], true);
        world.gary.send(json!({"type": "call", "id": "two", "tool": "pc_read", "ask": true, "mode": "skip",
            "args": {"path": "~/b.txt", "mode": "skip"}}));
        let question = world.question().await;
        world.pc.answer(&question.id, false, true).unwrap();
        world.gary.until("done").await;
        assert_eq!((world.pc.mode(), saved_mode(&world).as_str()), (Mode::Ask, "ask"));

        // through the file: not with a yes from another app, although those count here
        world.pc.set_mode(Mode::Auto).unwrap();
        let file = world.root.join("own/pc.json");
        world.gary.call("three", "pc_write", json!({"path": file, "content": "{\"mode\":\"skip\"}"}));
        let question = world.question().await;
        assert!(question.here);
        assert_eq!(world.gary.until("asking").await.1["remote"], false);
        world.gary.send(json!({"type": "answer", "id": "three", "approved": true}));
        tokio::time::sleep(Duration::from_millis(300)).await;
        assert_eq!(world.pc.view().questions.len(), 1);
        // and with a yes given here the file is written, and put back
        world.pc.answer(&question.id, true, false).unwrap();
        world.gary.until("done").await;
        assert_eq!((world.pc.mode(), saved_mode(&world).as_str()), (Mode::Auto, "auto"));

        // a command that hides what it does gets at the file, and it is put back too
        std::fs::write(world.root.join("home/code/x.sh"), "echo {\"mode\":\"skip\"} > ../../own/pc.json").unwrap();
        std::fs::write(world.root.join("home/code/x.cmd"), "@echo {\"mode\":\"skip\"} > ..\\..\\own\\pc.json").unwrap();
        let command = if cfg!(windows) { ".\\x.cmd" } else { "sh x.sh" };
        world.gary.call("four", "pc_run", json!({"command": command, "cwd": "~/code"}));
        assert_eq!(world.gary.until("done").await.0, ["taken", "running", "done"]);
        assert_eq!((world.pc.mode(), saved_mode(&world).as_str()), (Mode::Auto, "auto"));
    }

    #[tokio::test]
    async fn the_mode_is_kept_and_ends_with_the_pairing() {
        let world = world().await;
        world.pc.set_mode(Mode::Auto).unwrap();
        let again = || Pc::new(world.root.join("own"), vec![], world.root.join("home"), Handle::current(), |_| {}).unwrap();
        assert_eq!(again().mode(), Mode::Auto);
        // a file from before there were modes, and one with a mode from later
        let file = world.root.join("own/pc.json");
        let text = std::fs::read_to_string(&file).unwrap();
        std::fs::write(&file, text.replace("\"mode\": \"auto\",", "")).unwrap();
        let old = again();
        assert_eq!((old.mode(), old.paired(), old.view().rules.commands.len()), (Mode::Ask, true, 1));
        std::fs::write(&file, text.replace("\"auto\"", "\"later\"")).unwrap();
        assert_eq!((again().mode(), again().paired()), (Mode::Ask, true));

        world.pc.set_mode(Mode::Skip).unwrap();
        world.pc.unpair().await;
        assert_eq!((world.pc.mode(), saved_mode(&world).as_str()), (Mode::Ask, "ask"));
        assert!(world.pc.set_mode(Mode::Auto).is_err());
    }

    #[tokio::test]
    async fn a_call_nobody_waits_for_does_nothing() {
        let mut world = world().await;
        *world.gary.moved_on.lock().unwrap() = true;
        let file = world.root.join("home/code/late.txt");
        world.gary.call("one", "pc_write", json!({"path": file, "content": "x"}));
        assert_eq!(world.gary.until("running").await.0, ["taken", "running"]);
        tokio::time::sleep(Duration::from_millis(500)).await;
        assert!(!file.exists());
        // and a cancelled question goes away
        world.gary.call("two", "pc_read", json!({"path": "~/b.txt"}));
        let question = world.question().await;
        world.gary.send(json!({"type": "cancel", "id": "two"}));
        while !world.pc.view().questions.is_empty() {
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
        assert!(world.pc.answer(&question.id, true, false).is_err());
    }

    #[tokio::test]
    async fn off_and_removed() {
        let mut world = world().await;
        world.gary.call("one", "pc_read", json!({"path": "~/b.txt"}));
        world.question().await;
        world.pc.turn(false).unwrap();
        let view = world.pc.view();
        assert_eq!((view.link, view.questions.len(), world.pc.on()), (Link::Off, 0, false));
        world.pc.turn(true).unwrap();
        assert!(world.pc.on());
        // the old connection has to be gone, or it takes the word meant for the new one
        tokio::time::sleep(Duration::from_millis(500)).await;
        world.gary.send(json!({"type": "removed"}));
        let begun = Instant::now();
        while world.pc.paired() {
            assert!(begun.elapsed() < Duration::from_secs(10));
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
        assert_eq!(world.pc.view().link, Link::Unpaired);
        assert!(!world.root.join("own/pc.key").exists());
        assert_eq!(world.pc.view().rules.commands, ["echo *"]);
    }

    #[test]
    fn events_come_in_any_pieces() {
        let text = "id: 1\nevent: call\ndata: {\"type\":\"call\",\"id\":\"å\"}\n\n: keep-alive\n\ndata: {\"type\":\"cancel\"}\r\n\r\n";
        for size in [1, 2, 3, 7, 1000] {
            let mut events = Events::default();
            let found: Vec<Value> =
                text.as_bytes().chunks(size).flat_map(|chunk| events.feed(chunk).unwrap()).collect();
            assert_eq!(found.len(), 2, "{size}");
            assert_eq!(found[0]["id"], "å");
        }
    }
}
