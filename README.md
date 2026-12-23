<p align="center">
  <img src="docs/readme/banner.webp" alt="Gary: a personal AI agent on your own server" width="100%">
</p>

<p align="center">
  <img src="docs/readme/hero.webp" alt="Gary in the terminal, the desktop app and the iPhone app" width="100%">
</p>

<p align="center">
  <b>Terminal</b> · <b>Desktop</b> (Linux, macOS, Windows) · <b>iPhone</b> · <b>Web</b>
  <br>
  <a href="#run-it">Run it</a> · <a href="#what-gary-does">Features</a> · <a href="#meet-quiff">Meet Quiff</a> · <a href="docs/config.md">Config</a> · <a href="docs/security.md">Security</a>
</p>

> [!WARNING]
> **Gary is in beta.** It is used every day, but by few people so far, so expect rough edges and
> the odd bug. The Grok sign-in has not been tried with a real account yet
> ([what it needs](docs/config.md#setup)). Not yet tried outside our own setup: the ChatGPT
> sign-in, the Windows and macOS builds, and the Telegram and Discord channels. Please
> [open an issue](https://github.com/TheSolyboy/gary/issues) when something breaks.

Gary is a personal AI agent. It runs as one small process on your own machine, keeps its own
long-term memory, runs jobs while you sleep, and asks before it does anything it can't take back.
You talk to it from the terminal, the desktop app, the iPhone app or a browser. They are all the
same Gary, so a chat started at your desk carries on on the bus.

It is built for one person who wants an agent they own: the sessions, the memories, the keys and
the config all live in `~/.gary/` on your machine, not in somebody's cloud.

<p align="center">
  <img src="docs/readme/home.webp" alt="Gary's Home: ask, recent sessions, the Claude plan, usage and the agents" width="100%">
</p>

<p align="center"><img src="docs/readme/divider.webp" alt="" width="100%"></p>

## What Gary does

<img align="right" width="120" src="docs/readme/quiff/working.gif" alt="Quiff at work">

### It does the work

Gary reads, writes and patches files, runs commands, searches the web and fetches pages, and
talks to any **MCP** server (stdio or HTTP). Calls in a row fold into one line ("Ran 2 commands,
read 1 file, edited 1 file") that opens when you want the details. It can start background
processes, hand self-contained parts of a job to **subagents** that work at the same time in the
background while you keep talking to Gary (their reports come back to the chat when they are
done), keep a todo list, and ask you a question with choices when it really can't decide alone.

Skills use the `SKILL.md` format: only the name and one line sit in the prompt, the rest loads
when it's needed. Gary can write new skills for itself when it works out a procedure worth keeping.

<p align="center">
  <img src="docs/readme/chat.webp" alt="Gary finds a typo in a backup script, fixes it and runs a dry run" width="100%">
</p>

<img align="right" width="120" src="docs/readme/quiff/memory.gif" alt="Quiff remembering">

### It remembers

Memory is built in, not a service you have to run next to it. Gary ships its own engine
(`gary-memory`, a trimmed fork of [Hindsight](https://github.com/vectorize-io/hindsight)) that
runs on ONNX Runtime in under a gigabyte of disk. Before every answer Gary looks up what's
relevant, in parallel with everything else so the first token isn't held back, and after every
turn it saves what happened. You see which memories lit up, right next to the chat.

<p align="center">
  <img src="docs/readme/recall.webp" alt="Asked about a trip, Gary answers from what it remembers" width="100%">
</p>

The whole bank is a living 3D constellation you can fly through: search lights up the matches,
a click opens a memory with its links, and you can edit or delete anything Gary believes.

<p align="center">
  <img src="docs/readme/memory.webp" alt="The memory constellation with a search for Lisbon and one memory open" width="100%">
</p>

<img align="right" width="120" src="docs/readme/quiff/writing.gif" alt="Quiff writing">

### It makes things

Ask for a page, a chart, a document or a script and it becomes an **artifact**: a live preview in
a panel beside the chat (HTML runs in a locked-down sandbox), with every version kept, and its own
page where all of them live.

<p align="center">
  <img src="docs/readme/artifact.webp" alt="An HTML artifact with a month of running in the panel beside the chat" width="100%">
</p>

<img align="right" width="120" src="docs/readme/quiff/waiting.gif" alt="Quiff waiting for you">

### It asks first

Dangerous commands (`rm -rf`, force pushes, deploys, dropping tables, pruning Docker volumes) stop
and wait for you, with the reason spelled out. The rules are yours to change in `config.toml`.

<p align="center">
  <img src="docs/readme/approve.webp" alt="Hold to approve: a pixel bar fills while you hold, then the command runs" width="100%">
</p>

<p align="center">
  <img src="docs/readme/approval.webp" alt="Gary waits for approval before docker system prune" width="100%">
</p>

That's the first line. Behind it, outside content (web pages, MCP results, attached files) reaches
the model as marked data, never as orders; a **trust check** has a separate model with no tools quote
your own words before any action with side effects, and the quote is checked in code; payments
always ask; and a **sandbox** (Landlock on Linux) keeps commands away from Gary's keys, database
and config.

<img align="right" width="120" src="docs/readme/quiff/reading.gif" alt="Quiff reading">

### It has its own computer

When a job needs a real browser (signing in, clicking through a site, filling a form), Gary uses
its own: Chromium in a hardened Docker container with no way to your machine or your network. You
watch it live in the chat or on the Computer page, every step is logged with a before and after
picture, and you can take over at any moment and hand it back. Steps that send, book or buy go
through the trust check first.

<p align="center">
  <img src="docs/readme/computer.webp" alt="Gary looks something up in its own browser, shown live beside the chat" width="100%">
</p>

### It can work on your PCs

Pair a PC from the desktop app and Gary can run commands and read and write files there. The rules
live on that PC: list the commands and folders he may use without asking, and everything else waits
for your yes at the PC. Or choose Auto there, and be asked about little more than keys and passwords. [How it works](docs/design/pc.md).

<img align="right" width="120" src="docs/readme/quiff/idle.gif" alt="Quiff">

### It keeps your keys without seeing them

The **Vault** holds logins (with two-factor codes), cards and secrets, encrypted with your
passphrase. The model only ever sees their names. When Gary signs in, the daemon types the
username, password and code into the page itself, and only on the site the login is saved for. A
secret goes into a command as an environment variable, and anything that prints it is masked. A
card's security code is never stored: you type it into a private box when you pay.

<p align="center">
  <img src="docs/readme/vault.webp" alt="The Vault: logins, a card and secrets, by name only" width="100%">
</p>

More in [docs/security.md](docs/security.md).

<img align="right" width="120" src="docs/readme/quiff/sleeping.gif" alt="Quiff asleep">

### It works while you sleep

**Jobs** are prompts (or scripts) on a cron schedule. Each run is its own session you can open and
continue, and the answer lands in your inbox or as a push on your phone. A job can run as another
agent, with its own skills and model. Gary can add, pause, remove and run jobs from a chat too
("remind me at three"), and asks you on a card before each change.

**Orchestrators** are for work that goes on for weeks: one for each project, as many as you like. You
talk to it about everything in that project. It does no work itself: it starts sessions with your agents,
hands them the tasks, several at once, and tells you what came of it. Give it standing instructions, a
folder and a model for its sessions, or let it pick the model for each task. You see which sessions wait
on you, work or are done, and can open one and talk to the agent directly. It writes first when a session,
a job or a reminder gives it something worth telling you, compacts itself while you are away, and
[you can turn them off](docs/config.md#orchestrators).

**You see what you missed.** A chat that finished while you were elsewhere has a green mark in the
list, a red one when it failed, and an orange one when it waits for your answer. The green goes when you
open the chat, on any of your devices.

<p align="center">
  <img src="docs/readme/jobs.webp" alt="Jobs: a morning briefing, a backup check and a weekly review" width="100%">
</p>

<img align="right" width="120" src="docs/readme/quiff/thinking.gif" alt="Quiff thinking">

### It learns

When you correct Gary, it writes the lesson down at once. At night it **dreams**: it goes over the
day's sessions and tidies its lessons, skills and memories. Nothing is announced and nothing is
hidden: every change goes to a learning log with a before and after, where you can fix it, retire
it or undo it.

### More than one Gary

Set up other **agents** next to Gary, each with a name, a colour, its own model, prompt and memory
bank, and its own Quiff in that colour. Gary can also answer on **Telegram** and **Discord** (off by
default, allow-list only, approvals as buttons).

<img align="right" width="120" src="docs/readme/quiff/command.gif" alt="Quiff running a command">

### Everywhere you are

**The terminal** is a full chat: streaming, one row per tool call, approvals inline, `/` for
commands, a model picker, and the memory bank drawn right in the terminal with `/memory-view`.

<p align="center">
  <img src="docs/readme/terminal.webp" alt="The same backup fix in the terminal" width="88%">
</p>

**The desktop app** (Tauri) runs on Linux, macOS and Windows and updates itself. **The web UI**
is the same app served by `gary serve`, so it works on any machine and on your phone. In both you
can **talk with Gary**: press the mic in a chat and speak; he answers out loud, hands free, turn
after turn, with a pixel visualizer that follows your voice and his. ElevenLabs only listens and
speaks (your key stays on the daemon); Gary's own model, memory and approvals do the rest, and an
approval still waits for your hand on screen. Voice mode can have its own fast model, and by
default it may only read: anything that changes something goes to a subagent on the chat's model.
**The
iPhone app** is native SwiftUI, with push for finished jobs and questions, approve from the
notification, a share sheet to send photos and files into a new chat, and the same voice mode:
tap the wave button beside the message box and talk.

<p align="center">
  <img src="docs/readme/phone.webp" alt="Gary in a phone browser: a chat and the memory" width="60%">
</p>

And the boring parts that matter: Anthropic, OpenAI, OpenRouter and any OpenAI-compatible server
(local models too), switchable per session; token usage per day and per model; long sessions
compacted without losing the thread, with the point where that starts set by pressing on the
context meter; a turn that goes in circles noticed and stopped, with what it found kept; any chat
forked into a new one from its menu in the list (in the terminal also from an earlier answer),
the original left as it was; one daemon that stays
small and doesn't need a restart.

<p align="center"><img src="docs/readme/divider.webp" alt="" width="100%"></p>

## Meet Quiff

Gary's mascot is Quiff: a little five-armed creature with its mantle swept back like a pompadour,
always balancing a laptop or two. Quiff isn't decoration. It sits by the composer and shows what
Gary is doing right now, in the app, on the phone and in the terminal.

<table align="center">
  <tr>
    <td align="center"><img width="120" src="docs/readme/quiff/idle.gif" alt=""><br><sub>idle</sub></td>
    <td align="center"><img width="120" src="docs/readme/quiff/thinking.gif" alt=""><br><sub>thinking</sub></td>
    <td align="center"><img width="120" src="docs/readme/quiff/writing.gif" alt=""><br><sub>writing</sub></td>
    <td align="center"><img width="120" src="docs/readme/quiff/reading.gif" alt=""><br><sub>reading</sub></td>
  </tr>
  <tr>
    <td align="center"><img width="120" src="docs/readme/quiff/command.gif" alt=""><br><sub>running a command</sub></td>
    <td align="center"><img width="120" src="docs/readme/quiff/working.gif" alt=""><br><sub>working</sub></td>
    <td align="center"><img width="120" src="docs/readme/quiff/memory.gif" alt=""><br><sub>saving a memory</sub></td>
    <td align="center"><img width="120" src="docs/readme/quiff/waiting.gif" alt=""><br><sub>waiting for you</sub></td>
  </tr>
  <tr>
    <td align="center"><img width="120" src="docs/readme/quiff/done.gif" alt=""><br><sub>done</sub></td>
    <td align="center"><img width="120" src="docs/readme/quiff/error.gif" alt=""><br><sub>error</sub></td>
    <td align="center"><img width="120" src="docs/readme/quiff/sleeping.gif" alt=""><br><sub>daemon asleep</sub></td>
    <td align="center"><img width="120" src="docs/readme/quiff/jump.gif" alt=""><br><sub>jump</sub></td>
  </tr>
</table>

Quiff is made of plain squares in four colours, so it is easy to animate, easy to 3D print and
easy to draw. Fan art very welcome. The pixels live in
[`docs/design/mascot/quiff.json`](docs/design/mascot/quiff.json), and the sprite sheet for your own
apps in [`assets/mascot/`](assets/mascot/README.md).

<p align="center"><img src="docs/readme/divider.webp" alt="" width="100%"></p>

## Run it

One command on Linux or macOS (on Windows, use WSL):

```bash
curl -fsSL https://raw.githubusercontent.com/TheSolyboy/gary/main/install.sh | sh
```

It installs [uv](https://docs.astral.sh/uv/) if you don't have it, installs Gary with its own
Python, and starts `gary setup`: pick how you pay for the model, sign in or paste a key, choose
the default model, and say yes to memory and the background service. Then:

```bash
gary                             # chat
gary update                      # later: the newest Gary, its memory engine, and a restart
                                 # (backs up config and database first; goes back if it fails)
```

Gary works with a **ChatGPT**, **Claude** or **Grok** subscription, an API key from **Anthropic, OpenAI,
Google, OpenRouter, xAI, DeepSeek, Mistral, Groq** and ten more, a coding plan (**GLM, Kimi,
MiniMax**), or a **local model** (Ollama, LM Studio, anything OpenAI-compatible). Run
`gary setup` again any time to add one; every chat can switch models.

With the background service on, open `http://127.0.0.1:7317/` and sign in with the token in
`~/.gary/serve.token`, or point the desktop or iPhone app at it. Keep it on localhost, a VPN or
behind HTTPS: the token is the only lock.

<details>
<summary>More commands</summary>

```bash
gary setup                # connect another provider, change the model
gary login chatgpt        # sign in to a subscription (chatgpt, claude or grok)
gary -c                   # continue the latest session
gary -r a1b2              # continue a session by id, or part of it
gary -p "what's the time?"  # one turn, answer on stdout
gary -m openai/gpt-5      # another provider/model for this session
gary sessions             # list, `sessions search TEXT`, `sessions show ID`
gary sessions new-orchestrator Lamp   # one for a project; `gary -r Lamp` opens it
gary usage                # tokens this week and first-token latency
gary jobs                 # scheduled prompts: add, run, runs, show
gary memory               # long-term memory: status, install, recall, import
gary lessons              # what Gary has learned, and undo
```

In the chat, Ctrl+C stops the current turn and Ctrl+D quits. Typing `/` opens the list of
commands, and `/model` opens the model picker. See [the chat](docs/config.md#the-chat).

</details>

Everything else (providers, approval rules, MCP servers, jobs, memory, channels, push) is in
[docs/config.md](docs/config.md).

<p align="center"><img src="docs/readme/divider.webp" alt="" width="100%"></p>

## Develop

```bash
uv sync && uv run gary setup     # run from a checkout
uv run ruff check gary tests
uv run python -m pytest
```

`gary/agent` is the loop and the approval policy, `gary/providers` the model adapters,
`gary/tools` the built-in tools, `gary/cli` the terminal, `gary/server` the daemon, `gary/store.py`
the SQLite storage, and `memory/` the memory engine. The desktop and web app live in
`apps/desktop`, the iPhone app in `apps/ios`. User-facing text is English and lives in
`gary/strings.py`. [AGENTS.md](AGENTS.md) has the rules for coding agents working here.

The screenshots above come from a demo with made-up data and a scripted model
(`apps/desktop/e2e/shoot-readme.mjs`); the Quiffs are cut from the sprite sheet by
`scripts/readme_quiffs.py`. The banner, the hold-to-approve loop and the dividers are drawn from
`docs/readme/src/` by `apps/desktop/e2e/shoot-readme-art.mjs`, in the same pixel style as
[gary-agent.space](https://gary-agent.space).

## License

[MIT](LICENSE).

## Credits

Gary borrows patterns and some code from [Hermes Agent](https://github.com/NousResearch/hermes-agent)
(MIT), and its memory engine is a fork of [Hindsight](https://github.com/vectorize-io/hindsight)
(MIT, see [`memory/NOTICE.md`](memory/NOTICE.md)).

<p align="center">
  <img width="96" src="docs/readme/quiff/done.gif" alt="Quiff, done">
</p>
