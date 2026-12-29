# Configuration

Gary keeps everything personal outside the repo, in `~/.gary/` (set `GARY_HOME` to move it):

| File | Holds |
|---|---|
| `config.toml` | model, providers, approval rules, web search backend |
| `.env` | API keys as `KEY=value` lines, loaded at startup (`ELEVENLABS_API_KEY` for voice) |
| `gary.db` | sessions, messages and token usage (SQLite) |
| `history` | what you have typed in the chat, for arrow up (mode 0600) |
| `models.json` | the models each provider said it offers, for the model picker |
| `backups/` | `gary update`'s backups of `config.toml` and `gary.db`, one folder per update (`update-<time>-<old commit>/`), the last 3 kept. If the restarted service does not answer `/v1/health`, the update puts the old Gary and the backup back by itself; `gary update --rollback` does it by hand |
| `themes/` | themes you installed from the marketplace (`market/`, each with its stylesheet and pictures) and themes you made by hand (a `.json` file, or a folder with the files next to it) |

Gary runs without a `config.toml`. With `ANTHROPIC_API_KEY` in `~/.gary/.env` or in the
environment, `gary` starts a chat on the default model.

## Setup

`gary setup` writes `config.toml` and `.env` for you, and plain `gary` starts it when nothing is
set up yet. It asks how the model is paid for, connects it, picks the default model, and offers
your time zone, the memory engine and a background service (systemd on Linux, launchd on
macOS). Run it again to
add a provider or change the model. The installer (`install.sh`) runs it at the end.

| How | Providers | Signs in with |
|---|---|---|
| Subscription | ChatGPT (Plus, Pro, Team), Claude (Pro, Max), Grok (SuperGrok, X Premium+) | `gary login chatgpt` / `gary login claude` / `gary login grok` |
| API key | Anthropic, OpenAI, OpenRouter, Google Gemini, xAI, DeepSeek, Mistral, Groq, Cerebras, Together, Fireworks, Moonshot, Z.ai, Qwen, MiniMax, NVIDIA, Hugging Face, Vercel AI Gateway | a key in `.env` |
| Coding plan | GLM Coding Plan, Kimi Code, MiniMax Coding Plan | the plan's own key |
| Local | Ollama, LM Studio, any OpenAI-compatible server | nothing |

The list lives in `gary/providers/presets.py`; each entry is only a starting point for a
`[providers.<name>]` table, and the config is what counts afterwards.

**ChatGPT** (`type = "codex"`): Gary signs in with OpenAI's device code, the way the Codex app
does, and keeps its own login in `codex/auth.json` in the Gary home (never `~/.codex`, since a
refresh token is single-use). Requests go to the Codex backend's Responses API with
`originator: gary-agent`, as OpenAI asks of other apps. `gary logout chatgpt` forgets the login.

**Claude**: Anthropic does not allow other apps on a Claude plan, and the wizard says so before it
goes on. It can use the login Claude Code already has, sign in through the browser (Gary's own
login, in `claude/.credentials.json`), or take a token from `claude setup-token`. See
[Anthropic credentials](#anthropic-credentials).

**Grok** (`type = "grok"`): runs on a Grok subscription through xAI's own `grok` command, which
xAI documents for [scripts, bots and other apps](https://docs.x.ai/build/overview). Install it on
the machine Gary runs on (`curl -fsSL https://x.ai/cli/install.sh | bash`), then sign in with a
code in Settings > Providers or with `gary login grok`. The sign-in is Gary's own, in `grok/` in the
Gary home (never `~/.grok`), and only the command itself reads it. `gary logout grok` forgets it.
It is off until you sign in, and Gary needs nothing from xAI while it is off.

Before you use it:

- **Plans:** xAI names SuperGrok and X Premium+ for the `grok` command. Whether plain X Premium is
  enough is not confirmed. The usage comes from the plan's own weekly pool, shared with Grok's apps.
- **Terms:** xAI documents the command for use from other programs, but its
  [terms](https://spacexsi.com/legal/terms-of-service) and
  [acceptable use policy](https://spacexsi.com/legal/acceptable-use-policy) do not mention Gary, and
  the policy forbids unauthorized automated access. Read them and decide for yourself: it is your
  account.
- **Not tried with a real account yet:** it is tested with the real command (1.0.116) against a
  stand-in for xAI's servers. It leans on parts of the command that xAI may change.

```toml
[providers.grok]
type = "grok"
# command = "~/.grok/bin/grok"   # when it is not on the PATH or where xAI installs it
# extra_usage = true             # go on with credits the account has bought (off: Gary stops)
```

- The command is an agent with tools of its own. Here it has none: it runs in an empty folder with a
  locked config, sees one tool that reaches Gary's, and every other request from it is refused.
  Gary's loop runs each call, with the same approvals and sandbox as for any model.
- No API key is used or passed on. When the plan's included usage is gone Gary stops and says when it
  starts over, also when the account has credits. The number is read at most once a minute, so
  a request under way can pass the limit a little. For Grok by the token there is the `xai` provider.
- Models, context windows and thinking levels are the ones xAI lists for the account.
- It takes pictures but no PDFs, and it has no setting for `max_tokens`.
- The command uses about 140 MB while Grok is in use, and is ended five minutes after.

## Example

```toml
# Your time zone (IANA). The nightly dream and jobs without their own zone keep this clock.
# Unset: this machine's clock, which on a cloud server is usually UTC. gary setup asks.
# timezone = "America/New_York"
# Written provider/model, split at the first slash.
model = "anthropic/claude-opus-5-5"
# effort = "medium"        # low, medium, high, xhigh or max. Anthropic, Codex, and OpenAI-compatible
#                          # providers with reasoning_effort = true. /effort overrides it per session.
# max_tokens = 64000
# max_steps = 200          # model requests per turn before Gary stops and asks
#                          # (a turn that goes in circles stops sooner: see [progress])

# anthropic, openai and openrouter exist already and read ANTHROPIC_API_KEY, OPENAI_API_KEY and
# OPENROUTER_API_KEY. Add a table to change one, or to add an OpenAI-compatible server.
[providers.lokal]
type = "openai"
base_url = "http://localhost:11434/v1"
# api_key_env = "LOKAL_API_KEY"
# models = ["qwen3:14b"]   # what the model picker in the chat offers for this provider
# max_tokens_field = "max_tokens"   # sent only when set; OpenAI itself wants max_completion_tokens
# vision = true            # the model reads images (default: yes for Anthropic, OpenAI and
#                          # OpenRouter, no for other OpenAI-compatible servers)
# pdf = true               # the model reads PDFs as documents (same defaults); without it a PDF
#                          # is saved and the model is told where
# reasoning_effort = true  # send the chosen effort as reasoning_effort (default: false)
# reasoning_content = true # keep the model's reasoning and send it back (default: false)

[approval]
mode = "ask"               # ask, deny (never run what needs approval) or allow (never ask)
# defaults = false         # drop the built-in rules and use only your own

[[approval.rules]]
pattern = 'systemctl\s+(restart|stop)'
reason = "stopper eller restarter en tjeneste"
# tools = ["terminal"]     # default. ["*"] matches every tool.

# The trust check (docs/design/security.md): before an action with side effects, a model with no
# tools checks your own words for permission and must quote you. Payments always ask; that is
# not a setting.
[trust]
# enabled = true
# model = "claude/claude-haiku-5-5"   # default: the session's own model
# timeout = 15             # seconds; no answer in time means Gary asks you

[security]
# sandbox = true           # Linux with Landlock: commands can't read Gary's keys, database or
#                          # Vault, or change config.toml. Elsewhere it does nothing.
# protect = ["~/.ssh"]     # more paths commands may not read
# vault = true             # the Vault (logins, cards, secrets the model never sees)

# Gary's computer: a browser in a Docker container. Its image is built on first use, and again
# if a prune removed it (by hand: docker build -t gary-computer scripts/computer). Off until you
# turn it on.
[computer]
# enabled = false
# idle_minutes = 10        # stopped after this long without a step
# width = 1280
# height = 800
# memory_mb = 0            # the container's memory limit; 0 is 2048, or half of a smaller machine.
#                          # Near the limit, tabs in the background are closed first; a page that
#                          # still doesn't fit crashes alone and Gary goes on without it
# image = "gary-computer"
# name = ""                # the container's name; default gary-computer-<hash of the home>

[web]
search = "duckduckgo"      # duckduckgo (no key), searxng or brave
# searxng_url = "http://localhost:8888"
# brave_api_key_env = "BRAVE_API_KEY"
```

## The chat

`gary` in a terminal draws the conversation with a look: a header, one row per tool call, code
on a lifted surface, and a status line under the prompt with the model, how full the context is
and the tokens used this week. It clears the screen and draws from the top, with the prompt and
the status line on the last rows. It stays in the terminal's normal screen, not an alternate
one, so the terminal's own scrollback, selection and copying work as in any shell.

When the window changes size, Gary clears the screen and the scrollback and draws the whole
conversation again for the new width, also in the middle of an answer and with the menu open.
Scrolling back then shows the conversation once, at the new width, and no longer what the shell
printed before `gary` started. Very long chats are drawn again from their last 2000 rows.

Gary, as the mascot he is, stands in the header (breathing and blinking for as long as the first
screen of the chat is in view) and over the status line while a turn runs, where he shows what
he is doing: `thinking`, `writing`, `running a command`, `reading`, `working` (other tools),
`remembering` (recall and memory tools), `waiting for you` (an approval), and a hop for `done`
or a droop when something went wrong. He is drawn in half blocks, two pixels to a cell, and only
his own cells are redrawn when he moves. With `-p`, a pipe, `NO_COLOR` or `TERM=dumb` there is no
mascot. To turn it off:

```toml
[ui]
mascot = false
```

| Command | Does |
|---|---|
| `/help` | lists the commands |
| `/new` | starts a new session |
| `/model [name]` | switches model; without a name it opens the model picker |
| `/agent [name]` | talk to another agent: starts a new session with it (the current one is dropped if nothing was said in it); without a name it opens a list (`/agents` works too) |
| `/effort [level]` | sets reasoning effort for this session: `low`, `medium`, `high`, `xhigh`, `max`, or `default` to follow `effort` in the config again; without a level it opens a list (`/reasoning` works too). Anthropic and Codex models, and OpenAI-compatible providers with `reasoning_effort = true` (see below); anywhere else it is ignored |
| `/resume [session]` | continues an earlier session; without an id it opens a list |
| `/compress` | compacts the session now |
| `/fork [n]` | forks the chat: a new chat with a copy of this one up to the last answer, or `n` answers further back, and goes on there; the original stays as it was (`/branch` works too, as in Claude Code). See [docs/design/fork.md](design/fork.md) |
| `/usage` | tokens in this session and this week |
| `/sessions` | the latest sessions |
| `/memory-view` | draws the memory bank as a cloud of memories (`/memory` works too); see below |
| `/exit` | leaves Gary (`/quit` works too) |

Typing `/` opens the list of commands, and it narrows as you type. Arrow keys choose, Tab fills
in, Enter runs, Esc closes. The start of a name is enough: `/mo` and Enter is `/model`.

**The model picker** lists the providers that are set up, each with its models, and says
whether a provider runs on the Claude subscription or on an API key. The models come from the
provider itself: Gary asks Anthropic for its model list, and asks an OpenAI-compatible server at
`<base_url>/models`. The answer is kept in `~/.gary/models.json` and asked for again when it is
a day old, in the background, so the prompt never waits for the network. When `gary serve`
runs, the daemon does the asking (`GET /v1/models`) and the terminal gets the list from it.

A provider gets its models in this order:

1. its `models` list in `config.toml`, if it has one. Use it to keep a long list short, for
   example for OpenRouter, or for a server that has no `/models`.
2. what the provider answered.
3. for providers of type `anthropic`, a built-in list of the current Claude models.

`extra_models` adds models on top of that list, first in the picker, without replacing it. Use
it for a model only your account may use, such as Claude Mythos after you are approved for
Anthropic's Cyber Verification Program:

```toml
[providers.claude]
type = "anthropic"
subscription = true
extra_models = ["claude-mythos-5-2"]
```

A provider on the Claude subscription is never asked. It shows what Anthropic answered for an
`anthropic` provider with an API key, and the built-in list when there is none. The default
model, the model in use and models used in recent sessions are always in the list, and any
other model can still be typed: `/model openrouter/vendor/name`. A provider whose API key is
missing is left out. A provider that does not answer keeps the list it had, and is asked again
after an hour.

**Memory in the chat.** When memory is on, the status line shows how many memories Hindsight
has made from this session (`memory 12`). It is asked for when the prompt is shown and while a
turn is being saved, with one cheap request, and a slow or stopped Hindsight never holds the
prompt back: the number is just left out. After a turn, automatic saving runs in the background
and the status line says `saving to memory…` until Hindsight has extracted the facts, then
`saved to memory` for a few seconds (or `could not save to memory`, dim). Automatic recall gets
its own quiet row before the answer, such as `◇ recalled 5 memories · 320 ms`, or says that
memory came too late or is not running.

`/memory-view` draws the bank as a cloud of memories in Gary's own look: every memory is an
orange dot that grows bigger and brighter with the number of links it has (dimmed dot orange,
then `--o`, then `--o2`), every link a faint warm line that grows brighter where many cross, over
a soft warm haze. The header has the logo, `Memory`, the bank and its count, and the filters as
chips on the right; the footer says how many memories are loaded (and on screen, when some are
not), how many links are drawn, and the zoom. It opens with the newest 200 memories.

In a terminal that can show **sixel** pictures (Windows Terminal 1.22 and later, xterm, WezTerm,
foot, mlterm, and tmux built with sixel) the cloud is a real picture, drawn with Pillow: smooth
dots with a soft glow, the selected memory with a ring and its strongest links lit, and its panel
with a rounded frame. Gary asks the terminal when the view opens (DA1, `ESC [ c`: a `4` in the
answer means sixel, and `CSI 16 t` for the size of a cell in pixels) and sizes the picture to the
cells it covers. Everywhere else, or with `view_graphics = "text"`, the cloud is drawn with
braille dots (2×4 per cell) in the same colours, with the same header, panel, keys and mouse.

| Key | Does |
|---|---|
| ←↑↓→ | select the nearest memory in that direction; a panel shows its type, date and the start of it, and its strongest links light up |
| Enter | open the selected memory: whole text, type, date, entities, tags, for an observation how many memories back it, and its links by type. Esc goes back |
| `+` `-` | zoom (also PgUp/PgDn) |
| `h` `j` `k` `l`, Shift+arrows | pan |
| `0` | back to the whole cloud |
| `m` | load 200 more memories |
| `1` `2` `3` `4` | all, world, experience, observation |
| `s` | only memories from this session, or all again |
| any other key, or `/` | search with Hindsight's `q`; matches light up and the rest dims, Enter jumps to the first match, Esc clears |
| Esc | back, clear the search, then close |

The mouse works while the view is open (Windows Terminal over SSH too): click selects, the wheel
zooms around the pointer, and dragging pans. When the view closes the mouse is let go again, so
the chat keeps the terminal's own text selection. Below 60×20 there is no room for a cloud and
the view says so in one line. Without 24-bit colour it uses the 256 colours.

The picture is drawn and sent once for each zoom, pan, filter or search; moving the selection
sends only small patches where the ring, its links and the panel were and are, and the panel's
text is written as text on top. Before the view turns to text there (the detail, a message) and
when it closes, the cells under the picture are erased, so nothing is left on the screen. A
picture larger than 1000 pixels either way is sent in tiles, since some terminals drop bigger
ones. The cell size is asked for when the view opens; change the font size with the view closed.
Over tmux, the picture needs a tmux built with sixel; otherwise tmux answers DA1 without a `4`
and the view is text.

No positions come from Hindsight, so the view lays the memories out itself (force-directed, in
pure Python, from a fixed start so the same bank looks the same each time) and keeps the result
in `cache/constellation.json` in the Gary home, keyed by the set of memories. The view only
reads: it never writes, never starts a consolidation, and never starts Hindsight. When memory is
off or Hindsight does not answer, it says so in one line instead. Through `gary serve` the daemon
reads the bank (`GET /v1/memory/graph`, with the links packed small) and the terminal shows the
same.

**Colours.** Gary uses 24-bit colour when the terminal says it has it (`COLORTERM=truecolor`,
or Windows Terminal), and the 256 colours otherwise. Over SSH the terminal's `COLORTERM` is
usually not passed on, so set `COLORTERM=truecolor` in the remote shell to get the same colours
there. The look assumes a dark terminal.

**Plain output.** `gary -p`, output piped to another program, `NO_COLOR` set to anything, or
`TERM=dumb` gives plain text without escape codes, and the chat then reads lines the plain way,
without the menu. `gary -p` prints the model's answer to stdout untouched.

Ctrl+C stops a turn, and on an empty line it only reminds you how to leave. Ctrl+D leaves.

## Reasoning on an OpenAI-compatible provider

Two switches in a `[providers.<name>]` table of `type = "openai"` (a local server, OpenRouter,
anything that speaks `/chat/completions`). Both are **off unless you say `true`**: some endpoints
refuse a request that holds a field they do not know, and a failed request is worse than an
effort that is ignored. A value that is not `true` or `false` is an error when the config loads.

```toml
# A local Qwen3 on llama.cpp or vLLM, thinking mode with tool calls
[providers.qwen]
type = "openai"
base_url = "http://localhost:8080/v1"
models = ["qwen3-30b-a3b"]
reasoning_effort = true     # /effort and the effort picker reach the server
reasoning_content = true    # its reasoning goes back with the tool call it led to
```

- `reasoning_effort = true` sends the chosen effort (the chat's `/effort` or the app's picker,
  else the top-level `effort`) as `reasoning_effort` in the request. Chat Completions endpoints
  stop at three levels, so `low`, `medium` and `high` go as they are and `xhigh` and `max` go as
  `high`. Nothing is sent when no effort is chosen. A value you put in `extra_body` yourself
  always wins: `extra_body = { reasoning_effort = "minimal" }` replaces it, and a `reasoning` key
  in `extra_body` (the OpenRouter form, `{ effort = "low" }`) means Gary sends nothing of its own.
  Whether the server then does anything with it depends on the server and the model.
- `reasoning_content = true` keeps what the model reasons (`reasoning_content` in the stream, or
  `reasoning` as newer vLLM, Ollama and OpenRouter call it) and sends it back as
  `reasoning_content` on the assistant message that carries the tool call, before the tool
  result. Qwen's documentation asks for this in thinking mode, and some servers use it across a
  multi-step tool exchange. With it off the reasoning is not stored at all.

The reasoning is stored in the chat next to the answer, the way Anthropic's thinking blocks are,
as a `reasoning` block that records which provider and model wrote it. It follows the same
rules as those blocks: only that provider and model are ever sent it, so a chat switched to
another model or provider halfway does not carry it over, and a provider with the switch off
never sees it. Compaction removes it from the messages it keeps (as it does thinking blocks), a
request the API rejects over thinking blocks is sent again without it, and the stored original
stays. The apps do not show it: they show no thinking for any provider.

## Agents

One Gary can hold several agents, each with its own name, colour (its mascot wears it in the apps),
model, effort, instructions and memory bank. Gary himself is always there and uses the top-level
`model` and `effort`; sessions made before agents are his.

```toml
[agents.merlin]
name = "Merlin"
colour = "#8f78f0"
model = "claude/claude-sonnet-5-5"   # default: the top-level model
effort = "high"                      # default: the top-level effort
prompt = "agents/merlin.md"          # a file in the Gary home, added to the system prompt
bank = "merlin"                      # default: [memory] bank
```

A session belongs to the agent it was started with: `gary --agent merlin`, `/agent` in the chat
(starts a new session with the agent picked), the agent picker in the app's composer on Home and
in a new chat, a click on an agent's tile on Home, or `{agent}` on `POST /v1/sessions`. Each agent may have a memory bank of its own (`bank`); without one it shares Gary's. The Memory
screen and Home's memory band have a picker for which bank to show (kept per app or browser), and
every `/v1/memory/...` route takes `?bank=` (`GET /v1/memory/banks` lists the banks and who uses
them). In the terminal, `/memory-view` shows the bank of the session's agent. `GET /v1/agents` lists them with their
state (idle, working, offline). Settings > Agents adds, edits and removes them; removing an agent
keeps its sessions (they are answered by Gary from then on) and its prompt file.

## Channels: Telegram and Discord

`gary serve` can answer on Telegram and Discord. Both are off by default; switch them on in
Settings > Channels or here, and put the bot token in `.env` (Settings does that, mode 600):
`GARY_TELEGRAM_TOKEN` (from @BotFather) and `GARY_DISCORD_TOKEN` (Developer Portal > Bot, with
the Message Content intent on).

```toml
[channels.telegram]
enabled = true
allow = [123456789]        # user ids that get an answer; empty means nobody
agent = "gary"             # which agent answers here
# api_url = "https://api.telegram.org"   # another Bot API server

[channels.discord]
enabled = true
allow = [123456789012345678]
agent = "merlin"
```

A Telegram chat, or a Discord DM or server channel (where the bot is mentioned), is a Gary
session; `/new` starts a new one and `/stop` stops the turn. Answers come in pieces within each
platform's limit (text before a tool call is sent when the tool starts); an action that needs
approval comes with Approve and Deny buttons only allowed users can press; photos and files
sent to the bot go in as attachments. Changes apply without a restart. `GET /v1/channels` shows
whether each is connected, the bot's name and the last error; `POST /v1/channels/<name>/test`
sends a test message to the first allowed user. Which session a chat is lives in
`channels.json` in the Gary home.

## Push to the iPhone app

`gary serve` sends notifications to the iPhone app through Apple's APNs: when a job finishes
(with the first line it answered), when Gary needs an approval (with Approve and Deny, answered
straight from the notification), and when a turn ends while the app is in the background. Off
until all of this is set:

```toml
[push]
enabled = true
key = "apns/AuthKey_ABC123DEFG.p8"   # the token key from the Apple developer account; ~ and
                                     # relative paths are from the Gary home. Never in a repo.
key_id = "ABC123DEFG"                # the key's id (in its file name, and in the account)
team_id = "ABCDE12345"               # the team that owns the app
topic = "com.example.gary"            # the app's bundle id (this is the default)
```

It needs the `push` extra (`h2` and `cryptography`): `uv sync --extra push`, or
`pip install "gary-agent[push]"`. Phones register with `POST /v1/devices` (the app does it when
notifications are allowed) and are kept in `devices.json` in the Gary home (mode 600); a phone
that deleted the app is forgotten when APNs says so. A build from Xcode registers as `sandbox`,
TestFlight and the App Store as `production`, and each goes to Apple's server for it. A failed
notification never stops a turn or a job. Restart `gary serve` after changing `[push]`.

## Settings from the apps

The Settings page in the desktop app and the web UI changes this file through `gary serve`
(`GET` and `PATCH /v1/config`): the default model and effort, `[approval] mode`, `[memory]
enabled`, `auto_retain` and `bank`, `enabled` on each MCP server, `[review]` (`enabled`,
`max_rounds`, `model`), `[titles] model`, `[suggestions] enabled` and `[orchestrator]` (`enabled`,
`compact_at`, `idle_minutes`). The file is edited in place
(tomlkit), so comments and order stay; every change is checked by the same code that loads the
config before it is written, and written atomically. Model, effort and the approval mode apply at
once; memory and MCP servers when `gary serve` restarts, which the page says. Provider keys
(`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`) go to `.env` (mode 600) with
`PUT /v1/config/secrets/<NAME>`; the API only ever says whether one is set.

## Your PCs

Gary can run commands and reach files on your own PCs through the desktop app there. There is
nothing to set in `config.toml`: open the app on the PC, then **Settings > PCs > Gary on this PC**,
pair it with the code it shows, and set there what he may do without asking. The daemon keeps the
paired PCs in `nodes.json` in Gary's home. See [the design note](design/pc.md) for what this does
and does not protect against.

## Themes

The apps (desktop, web UI and the phone) take their look from a theme. A theme is a small package:
one JSON file of named colours, numbers and choices from fixed lists, and optionally a stylesheet
and some pictures next to it (see [themes.md](themes.md) for what is in one and why that is safe).
The daemon holds the choice, so every app follows it.

```toml
[appearance]
theme = "gary"                       # the active theme's id; gary is the built-in look

[themes]
market = "https://gary-agent.space"  # the marketplace's website; "" turns the marketplace off
```

Theme ids: `gary` (built in, never removed), `owner/repo` or `owner/repo/folder` (a marketplace
theme: `gary-theme.json` in that public GitHub repo, lower case), and `file/<name>` (a file
`~/.gary/themes/<name>.json`, or a folder `~/.gary/themes/<name>/` with `gary-theme.json`, the
stylesheet and the pictures in it, that you made yourself to try a theme before you publish it; a
folder called `market` is not a theme). A theme that is chosen but gone, or no longer passes the
checks (its stylesheet and pictures included), shows as `gary` until it is fixed.
`[appearance] theme` is set by `PUT /v1/themes/active`; `[themes] market` by `PATCH /v1/config`
(`{"themes": {"market": "..."}}`). Both are checked when the config is loaded: a bad id or an
address that is not http(s) is a config error.

The daemon installs a theme itself: it asks GitHub for the repo's head commit (or takes the
`sha` it is given), downloads `gary-theme.json` at that commit, checks it with the same code the
marketplace uses, whatever the website listed, and only then downloads the stylesheet and the
pictures it names (at most 20 pictures, 2 MB each and 8 MB together, a stylesheet of at most
256 KB) and checks those. Requests to GitHub never follow a redirect and take at most 6 seconds
each (60 for all the files of one theme). A theme is kept in `~/.gary/themes/market/` as a record
(`<owner>~<repo>.json`) and a folder with its files (`<owner>~<repo>.files/`); deleting it removes
both. `GARY_THEMES_GITHUB_API` and `GARY_THEMES_GITHUB_RAW` point the daemon at another host (for
tests).

Routes (API level 24, 27 for the package, all behind the usual token): `GET /v1/themes` lists the
built-in theme, the installed ones and your files, with `active`; `PUT /v1/themes/active` `{id}`
chooses one; `POST /v1/themes/install` `{id, sha?}` installs or updates one; `DELETE
/v1/themes/{id}` (the id url-encoded) removes one with its files; `GET
/v1/themes/asset?id=&name=` is one file of an installed theme, its stylesheet (`text/css`) or a
picture (`image/png`, `image/jpeg` or `image/webp`), only by a name its JSON lists and checked
again as it is read; `GET /v1/themes/market?q=&sort=new|top` is the website's list, each theme
checked again and marked `installed`, `update` and `has_css`, kept in memory for 5 minutes. The
list is in `gary/server/app.py`. Gary's own tools may read themes but cannot change them.

## Voice

You can talk with Gary. Gary's own brain stays in charge (the model, memory, tools and approvals);
a provider only listens and speaks: your recording becomes text, the text is a normal turn in the
open chat, and the answer is turned into speech. It is not the provider's own conversational
agent. One provider exists today, ElevenLabs. Off until you turn it on in Settings > Voice or here:

```toml
[voice]
enabled = false
provider = "elevenlabs"
voice = ""                         # a voice id; empty: the first stock ("premade") voice of your ElevenLabs account
tts_model = "eleven_flash_v2_5"    # text to speech
stt_model = "scribe_v2"            # speech to text (scribe_v2 or scribe_v3)
language = ""                      # a short code like en or no; empty: the provider detects it
model = ""                         # a spoken turn's own model: provider/model, "chat" for the chat's own, empty for a fast model by itself
effort = ""                        # its effort (low ... max); empty: low with the fast model, else the chat's
read_only = true                   # "Voice may only read" (below)
trace = true                       # voice mode sends its trace (no words, no audio), kept under cache/voice-traces/
key_terms = []                     # words to hear right ("Haugesund"); Gary, the agents and MCP servers are added
keep_clips = false                 # keep the last 20 spoken clips in cache/voice-clips/, for finding faults
```

The key is the secret `ELEVENLABS_API_KEY` in `.env`. Settings sets it with `PUT
/v1/config/secrets/ELEVENLABS_API_KEY`; it stays on the daemon and the apps only learn whether
it is set. `GARY_VOICE_ELEVENLABS_URL` points the daemon at another ElevenLabs host (tests).

Routes (API level 25, behind the usual token): `GET /v1/voice` says whether voice is `enabled`
and `ready` (on, and a key is set) with the settings; `GET /v1/voice/voices` lists the account's
voices (kept 10 minutes); `POST /v1/voice/transcribe` takes the recording as the request body
(`audio/webm`, `ogg`, `mp4`, `mpeg` or `wav`, at most 25 MB) and answers `{text, language, ms}`;
`POST /v1/voice/speak` `{text, voice?}` (1 to 3000 characters) answers `audio/mpeg` as ElevenLabs
makes it, so playing can start before the clip is done. All of them answer 409 with a plain
sentence when voice is off or has no key, and an error from the provider is JSON before the first
audio byte. Gary's own tools cannot use these routes.

Since API level 26 the voice list also has each voice's `category` and `default`, the voice that
speaks when none is chosen: the account's first stock ("premade") voice, so a voice you cloned
for something else never speaks for Gary unless you pick it. `GET /v1/voice/usage` answers what
the account has spent this period, `{used, limit, left, resets_at, tier, unit: "characters"}`
(ElevenLabs bills text to speech by the character), which Settings > Voice shows and voice mode
warns about when little is left.

A spoken message goes to `POST /v1/sessions/{id}/turns` with `"voice": true`. For that turn the
model's request has one more short instruction after your message: you are talking and the answer
is read aloud, so answer in short spoken sentences, in the language you spoke, with no markdown,
lists, code, links or emoji unless you ask. The instruction is added to the request only. It is
not stored with your message, not in the memory, and not in the system prompt, so the prompt cache
and the history are as they were.

### The voice model, and what it may do (API level 28)

A spoken turn runs on `model` and `effort` when they are set. (API level 28: empty meant the
chat's own model and effort. Since API level 29 an empty `model` is a fast model chosen by itself
and `"chat"` is the chat's own; see the third round below. The effort of the chat is the one
chosen for it, else the top-level `effort`.) A typed turn in the same chat runs on the chat's own as always; the chat's model is
never changed by a spoken turn. The point is a fast model for talking. Usage is counted under the
model that ran. A voice model that cannot be used (its provider is not set up) ends the spoken
turn with a sentence that says so and points to Settings > Voice.

With `read_only = true` (the default, "Voice may only read" in Settings) nothing the voice model
does itself in a spoken turn can change a file, a process, a setting, a memory or anything outside
the machine. Gary enforces it for every call, before approvals and the trust check; the model is
told so up front. A call runs only when Gary knows it only reads:

- tools marked read-only: `read_file`, `search_files`, `web_search`, `web_fetch`, `vault_list`
  (names only), `memory_recall`, `skill_view`, `mcp_describe`; `process` and `artifact` for list
  and read; `jobs` for list, runs and show;
- an MCP tool its server marks `readOnlyHint` (the server's word; a tool without it is refused);
- an agent's own tool with `read_only = true`;
- the computer's `screenshot`, `page` and `wait` (opening a page runs its scripts with Gary's
  logins, so it is refused);
- the turn's own tools: the task list, a question to you, next-step buttons, `send_file` and
  `delegate` (in an orchestrator `sessions`);
- the terminal, held to reading by the system (below).

Everything else is refused, including `write_file`, `patch_file`, `memory_retain`,
`memory_reflect` (it may keep an opinion it forms), learning, skill changes and any tool that does
not say it only reads. A refused call answers the model that it may only read and should hand the
job over; you see it as a failed step.

**The terminal** in a read-only spoken turn starts through the sandbox launcher in a reading mode,
whatever `[security] sandbox` says: the kernel lets the command read and run programs but write
only to `/dev/null` and a scratch folder made for that one command (`TMPDIR`, removed when it
ends); it cannot open a socket (no network, no D-Bus, no Docker or ssh-agent, not Gary's own
API), signal another process, trace one, change a file's owner, mode or times, use shared memory
or message queues, make namespaces, mount, or leave its process group, and it has no
capabilities, so sudo does nothing. Gary's protected files stay out of reach as in every command.
So redirection, `tee`, `sed -i`, `git commit`, `git push`, `curl -X POST`, an interpreter or a
script all fail where they would change something, and `cat`, `grep`, `git log`, `ps` and the like
work. It needs Linux with Landlock on x86_64 or aarch64; elsewhere the terminal is refused in a
read-only spoken turn. Background commands and Vault secrets are refused in it too.

**Harder jobs go to a subagent.** For anything that changes something, or needs more than a
quick look, the voice model says in a sentence that it hands it over and calls `delegate`. In a
spoken turn the subagent always runs on the chat's own model and effort, whatever model the voice
model asks for, with every tool and the approval rules of a typed turn; an approval it needs is
shown on screen as always (never answered by voice). The spoken turn waits for it and the voice
model says the outcome.

With `read_only = false` a spoken turn has the tools a typed turn has, still on the voice model.

In the desktop app and the web UI, Settings > Voice has all three (the model and effort pickers
start with "Automatic" and "Same as the chat" since API level 29, and "Voice may only read" has a
switch with one line saying what it means), and a Gary below API level 28 gets a line saying it is
too old for them. The voice panel
says which model is talking and, when reading only is on, "Reads only"; while a subagent works for
it, a strip names the subagent, the model it runs on and what it is doing, and the subagent's
approval is the card over the visualizer, with its name.

A spoken message is stored as you said it, with `meta.voice: true` (the notes are never stored).
In a spoken turn every earlier spoken message gets the same notes again in the request, so each
spoken turn starts exactly as the last one ended and the provider reads its prompt cache instead of
writing the conversation again (measured on Haiku: the first step of a second spoken turn read
6387 cached tokens and wrote 365; before this it read 0 and wrote 6073). A typed turn has no notes,
so after spoken turns its first request writes the cache again from the first spoken message on.
When the two models differ, each keeps its own prompt cache (the system prompt and the tools are
the same for both), so switching costs one cache write of the messages the other model has not
seen. Thinking blocks stay with the model that wrote them: a spoken turn on another model does not
get the chat's earlier thinking, and the chat's model never gets the voice model's (the stored
messages keep it all).

**Which model wrote an answer (API level 30).** The session's model is the chat's setting; a
spoken turn is written by the voice model, a fallback by the next model of the list, and a chat can
change model between two turns. So each model step starts with a `step_started {model}` event
(`provider/model`, again after a fallback took over), and each stored assistant message keeps the
model in `meta.model`. The apps head each answer with that model, say "answered by" when a second
model wrote on in the same turn, and show the chat's own model, as before, over an answer with no
record (a message of a chat from before level 30). The top bar and the pickers keep showing the
chat's model.

**A spoken turn has a clock.** The person waits in silence, and a model that does not know where
to look can search for minutes (a question about a light took three). The voice model is told to
answer within seconds or hand over; after 12 seconds of work it is told once more with a tool's
results, and after 30 its tools are refused, except `delegate`, `sessions` and `clarify`. A call that only reads is stopped after 10
seconds, a file search after 6 (30 in a typed turn) with what it has found. Time spent
waiting for the person does not count, and a request already sent to the model is not cut off. It is
also told which model it is. For a thing asked often, give the agent a read-only tool of its own
(`[agents.gary.local_tools.<name>]` with `read_only = true`): the answer then takes a few seconds.

### Voice, third round (API level 29)

What broke when the owner talked to his own Gary (Opus, memory, next steps and reviews on), and
what a spoken turn does now:

- **A spoken turn is over when its answer is.** Next-step buttons have no use while talking: the
  voice model is told not to offer them, and when it answers and then offers some anyway the turn
  ends with that answer instead of asking the model once more (the steps are left out of the
  stored answer, and no buttons are shown). A spoken turn is never reviewed: a review and its fix
  turns took 30 seconds after the answer on Opus, while voice mode waited to listen. Ask for a
  review in a typed message. The "no answer" nudge only ever comes when nothing was said yet.
- **Memory never holds a spoken answer back for more than about a second**, the first message of
  a chat included. What the search finds later goes into the turn's next request (with the results
  of a tool) or, when the turn is over, into the chat's next turn; a search still running when the
  turn ends goes on in the memory engine, and the next turn takes it when its own is late.
- **A model of its own without setting one up.** With `model` empty a spoken turn runs on the fast
  model of the chat's own provider: the first of its models whose name has `haiku`, then `flash`,
  `mini`, `nano`, `lite` or `small` (Haiku 5.5 for a Claude chat), at `effort` or else low. A
  provider without one keeps the chat's own model and effort. `model = "chat"` is "Same as the
  chat"; a provider/model is that model. `GET /v1/voice` has `fast`, the model each provider would
  talk on. Settings > Voice and the voice panel both change it.
- **The language reaches the voice.** The apps send the language his words were heard in with the
  message (`language` on the turn, kept as `meta.language`) and with each clip (`language` on
  `POST /v1/voice/speak`); `language` set here wins over both. The model is told to answer in it
  (a short "Hallo?" was answered in German before). Text to speech gets it as `language_code`
  (ElevenLabs ignores it for a model that does not take it; it is not sent to
  `eleven_multilingual_v2` and the English-only models). Transcribe answers the short code (`no`,
  `en`), not ElevenLabs' `nor`. With no voice chosen the voice is one ElevenLabs has checked in the
  language spoken (with the speech model in use first), then the first stock voice; a voice you
  cloned never speaks by itself. `GET /v1/voice/models` lists the account's speech models with
  their languages, for the choice in Settings > Voice; `eleven_flash_v2_5` stays the default as the
  only low-latency model ElevenLabs lists for both Norwegian and English.
- **The trace.** Voice mode in the apps sends what it does to `POST /v1/voice/trace`: every phase
  change with its reason, each request to the daemon and how long it took, the microphone's level
  when it decided someone started or stopped, clip timings and errors. No audio and no words: the
  daemon keeps only flat events of short values and drops keys such as `text`. One file per voice
  session in `cache/voice-traces/` in the Gary home (JSON lines), at most 256 KB each, the newest 20
  kept; `GET /v1/voice/traces` lists them. `trace = false` (a switch in Settings > Voice) keeps
  nothing.

### Hearing you (API level 31)

The fourth round, from a trace of the owner's phone: the message never ended in a room that got
louder, what he said while a clip was being turned into text was lost, and the words came back
wrong.

- **End of speech follows the room while he talks.** A frame is speech when it is clearly over the
  room's floor, and the floor is never below the quietest level of the last 2 s, nor below a level
  that has held within 8 dB for 1 s (a fan, a hum, a phone whose gain rose). Inside a message a
  frame counts only when it is within 18 dB of his own voice in that message, and a weaker sound
  (a beat under him, a click) breaks a quiet spell only after 100 ms of it. A message ends 1.1 s
  after his last word; one whose loudest part was never clearly over the room as it is at its end
  is dropped. In tests a room 30 dB louder from his last word on ends it 2.1 s after him, a steady
  noise or music that started earlier 1.1 s after him, and a 0.7 s pause never ends it. The same
  detector is in the desktop (`lib/voiceEnd.ts`), the phone (`VoiceEnd.swift`) and the daemon
  (`gary/voice/ending.py`); `tests/voice_ending_cases.json` holds the cases all three must give the
  same events for (`scripts/voice_ending_cases.py` writes it). Every number is in one place in
  each (`ENDING`). While he is heard, a tap (or Send now, or Space) sends what was heard so far.
- **On the phone a small model says what is speech.** A car's fan, engine and road go up and down
  by 15 to 25 dB from one moment to the next, so by the level alone a message either never started
  or never ended. The phone now runs Silero VAD (MIT, 1.2 MB, carried in the app; GaryKit's
  `SpeechSense.swift`) on the microphone's sound, 32 ms at a time, and that decides what is speech
  (`SpeechTune`: 0.5 starts a message, 0.35 goes on with it); the lengths above are the same. No
  sound leaves the phone for it. The desktop still goes by the level.
  `scripts/voice_noise_bench.py` measures both on Norwegian speech (FLEURS, and a made voice) in
  fan, engine and road noise 15 to 0 dB under the voice: of 264 sentences the level alone found
  and ended 110, the model 261; when the noise came while he talked, the message ended 1.9 s
  after his last word in the middle case and 7.9 s in the worst, now 1.2 s and 2.1 s.
  `tests/voice_speech_cases.json` holds the phone's and the Python port's shared cases.
- **A pause to think.** When his words come back without the end of a sentence (no full stop, or
  "and", "at", "som" last), the phone waits 1 s more before it sends them, and what he says
  meanwhile goes with them (`VoicePause`). A tap sends at once.
- **By hand, in noise.** On the phone a tap on the light while Gary listens starts a recording that
  goes on until the next tap (or Done); holding it sends when he lets go. A recording marked by hand
  is sent when it is a second long or more, also when the noise hides that somebody talks.
- **The model that answers knows it was spoken.** The voice note tells it that the words come from
  speech to text and that a word which does not fit is one that sounds like it.
- **The microphone is heard without gaps.** It stays open while a clip is turned into text: what
  he says meanwhile is recorded and goes with it as one message, and a clip with no words costs
  nothing. Each message's recording starts 600 ms before its start was noticed (`lead_ms`). The
  browser records 16 kHz mono WAV (32 KB a second); the phone records AAC at the most the encoder
  takes for its microphone, up to 64 kbit/s (left to itself a car's 24 kHz microphone got 31, which
  with a fan 5 dB under the voice cost a local Whisper 39% of the words against 30% at 64 kbit/s
  and 30% without compression).
- **Speech to text is `scribe_v2`** by default: on 24 real recordings of spoken Norwegian from a
  phone at a distance, `scribe_v3` got the content wrong in several where `scribe_v2` with key
  terms agreed with itself on 97% of the words. `stt_model` stays a choice (Settings > Voice >
  Hearing model; `stt_models` in `GET /v1/voice` lists what can be chosen).
- **Key terms** go with every clip (ElevenLabs' `keyterms`): his own (`key_terms`, Settings >
  Voice), then this home's names, Gary, the agents and the MCP servers, and
  "Grok", "Claude" and "subagent" (`auto_terms` in `GET /v1/voice`), at most 100 in all. A term is at most 50 characters and 5 words, without `< > { }
  [ ]` or a backslash. ElevenLabs charges 20% more for a clip with key terms (and over 100 of them,
  at least 20 seconds a clip, which is why Gary sends at most 100). They are sent as one form
  field per term; the reference does not say how a list goes in a form, so this is the one thing
  here to check on the first real call.
- **Kept recordings, for finding faults.** `keep_clips = true` (Settings > Voice, off by default)
  keeps his last 20 spoken clips in `cache/voice-clips/` in the Gary home, nowhere else: the audio
  as it arrived and a `.json` with what it was heard as, the model, the language and the voice
  trace it belongs to (`POST /v1/voice/transcribe?trace=<id>`). The oldest go first, and all of
  them are deleted when the switch goes off. `GET /v1/voice/clips` lists them.
- **Replaying them.** `scripts/voice_replay.py <folder>` says, per clip, where end of speech would
  start and end a message (the Python port, in the apps' 30 ms frames) and, with `--models
  scribe_v2,scribe_v3` and `ELEVENLABS_API_KEY` in the environment, what each model hears, with
  the key terms of `--home`'s config. WAV is read directly; the phone's m4a needs ffmpeg.
- **The trace** also has the detector's settings once a session (`ending`, `ending_more`) and a
  line about the microphone about once a second while he is heard, every 5 s otherwise (`level`:
  the level, the floor, his voice, the speech and quiet so far, the phase), and `send_now`.

## Attachments

Files sent with a message (the desktop app's paperclip, drag and drop or paste, or
`POST /v1/uploads`) are kept in `uploads/<session>/<id>/` in the Gary home, never inside the
messages. Before each request they become what the model reads: images as images, PDFs as
documents, text files as text (the first 60 000 characters), and anything else as a note with
the file's path so the model's tools can open it. A model whose provider cannot read images
gets a clear error before the turn starts. Limits: 20 MB per file, 5 MB per image, 10 files
and 40 MB per message. Uploads that were never sent are removed after a day.

## MCP servers

Each table under `mcp_servers` is one server, reached over Streamable HTTP (`url`) or started as
a child process that speaks MCP on stdio (`command`). `${NAME}` is replaced with the environment
variable of that name, so tokens can stay in `~/.gary/.env`.

```toml
[mcp_servers.codemagic]
url = "http://127.0.0.1:8080/mcp"
headers = { Authorization = "Bearer ${CODEMAGIC_MCP_TOKEN}" }
# timeout = 120            # seconds for one request, including a tool call
# enabled = false

[mcp_servers.files]
command = "npx"
args = ["-y", "@modelcontextprotocol/server-filesystem", "/srv/data"]
env = { SOME_KEY = "${SOME_KEY}" }
```

Gary connects to all of them at once when a chat starts and waits at most 4 seconds. A server
that has not answered by then is reported, and tried again the next time its tools are asked for.
It is also remembered in `~/.gary/mcp-down.json`, and the starts in the next 10 minutes do not wait
for it, so a laptop that is switched off does not slow every `gary -p` down. The system prompt only lists each tool as
`server/tool` with one line of description. The model fetches the parameters with `mcp_describe`
when it needs them and runs the tool with `mcp_call`, so many servers do not make the prompt
long. Approval rules see an MCP call as `server/tool {"arguments": ...}` under the tool name
`mcp_call`:

```toml
[[approval.rules]]
pattern = '^codemagic/start_build'
reason = "starter et bygg"
tools = ["mcp_call"]
```

## The daemon: `gary serve`

`gary serve` runs one long-lived process that holds the agent, the MCP connections and the job
scheduler, and answers on HTTP. When it is running, `gary` in the terminal connects to it instead
of building everything itself, so the cost of loading the model SDK and connecting to the MCP
servers is paid once. When it is not running, `gary` works on its own as before.

```toml
[serve]
host = "127.0.0.1"         # where to listen. Put a tunnel or a VPN in front for other machines.
port = 7317
cors_origins = []          # more web origins that may call the API from a browser engine
web = true                 # the web UI under / and its sign-in; false turns both off
```

The desktop app is a web page in a webview, so the daemon answers CORS for its origins:
`tauri://localhost`, `http://tauri.localhost` and `https://tauri.localhost` (the built app on
macOS/Linux and Windows) and `http://localhost:1420` / `http://127.0.0.1:1420` (its dev server).
`cors_origins` adds more, for example a browser dashboard behind your own domain. CORS only
decides which pages may read the answers; every request still needs the token.

Routes the desktop app uses besides the ones the terminal does: `GET /v1/health` says `api`
(the API level; the app refuses a daemon that is too old), `GET /v1/usage?days=28` has `daily`
token totals, `GET /v1/sessions/{id}` has `context_window` and `compact_at`, stored tool calls
carry the same `summary` the live stream shows, `GET /v1/models` lists `efforts`,
`POST /v1/jobs`, `PATCH /v1/jobs/{id}` and `DELETE /v1/jobs/{id}` edit jobs with the same checks
as `gary jobs add`, and `GET /v1/skills` and `GET /v1/skills/{name}` read the installed skills.

The Memory screen can change one memory (API level 3; level 4 adds the web UI and its sign-in): `GET /v1/memory/memories/{id}` reads one
fact (a deleted one says `"state": "invalidated"`), `PATCH /v1/memory/memories/{id}` takes any of `text`, `context`, `fact_type` (`world` or
`experience`) and `entities` (a list of names, taken literally), and
`DELETE /v1/memory/memories/{id}` takes a fact out of memory. Hindsight has no way to delete a
single memory (its own `DELETE .../memories` empties the whole bank), so Gary *invalidates* the
fact instead: it leaves recall, the lists, the graph and consolidation, its links and the
observations made from it are pruned, and Hindsight keeps it in its archive with the reason
"deleted in Gary", from where it can be made valid again. A new text is embedded again and its
observations are made again, which costs a few model calls in Hindsight. Observations cannot be
changed: Hindsight makes them from the facts, so a `PATCH` or `DELETE` on one answers 404. These
are the only memory routes that write, and nothing calls them except a person in the app.

Home's Memory section reads three more routes (API level 5): `GET /v1/memory/stats` also has
`links` and `links_by_type` (semantic, temporal, entity, causal), `GET
/v1/memory/timeseries?period=7d&time_field=created_at` gives the memories saved per hour or day
by type (`period` is one of 1h, 12h, 1d, 7d, 30d, 90d; `time_field` is `created_at`,
`mentioned_at` or `occurred_start`; anything else answers 400), and `GET
/v1/memory/documents?limit=4` lists the documents memories were last made from, with the
session's title when the document is one of this Gary's sessions (Gary saves a session's turns
into one document named after it). All three only read.

### The web UI

`gary serve` also hands out a web UI on the same port: open `http://<address>:7317/` in any
browser. It is the desktop app in a browser: Home, Chat (new chats, turns streamed live,
approvals, questions, files picked, dropped or pasted, Stop, the agent, model and effort
pickers, and the memory flow), Jobs, Skills, Memory in 3D (with editing and deleting) and
Settings. Only what a browser cannot do differs: no self-updater (the page is updated with
`gary serve`), and the sign-in below instead of a saved token. It works on a phone, where the
icon rail folds into a bar at the bottom, the chat shows only the conversation (its session list
opens from the top bar), and the 3D memory takes one finger to turn, two to zoom and move, and a
tap to open a memory. The files are part of the Python package (`gary/web/static`),
so nothing else needs to be installed; `web = false` under `[serve]` turns the page and its
sign-in off.

Signing in: the page asks for the token from `serve.token` once and trades it at
`POST /v1/web/login` for a session cookie (`HttpOnly`, `SameSite=Strict`, and `Secure` when a
proxy in front says the page came over https with `X-Forwarded-Proto: https`). The token is
never stored in the browser. The page keeps a CSRF value in memory and sends it in
`X-Gary-CSRF` with every request that changes something, and such a request with an `Origin`
that is not the page's own is refused. Wrong tokens are limited to 5 per address and 30 in all
per minute (`429` with `Retry-After`). Sessions last 30 days and are kept as hashes in
`web-sessions.json` in Gary's home, so they survive a restart of the daemon; **Sign out**
(`POST /v1/web/logout`) ends one, and a new `serve.token` ends them all.
`GET /v1/web/session` says whether the browser is signed in. Bearer tokens work as before, so
the terminal and the desktop app are not affected. Like the API, the page is plain HTTP: keep it
on a trusted network or a VPN, or put a proxy with https in front. The event streams a turn
sends are marked `Cache-Control: no-cache, no-store, no-transform` and `X-Accel-Buffering: no`,
so a proxy or tunnel in front (Cloudflare, nginx) passes each event on at once instead of
buffering or compressing the stream.

Reaching a daemon on another machine: set `host` under `[serve]` on that machine to an address
the desktop can reach (the LAN or VPN address, or `0.0.0.0` behind a firewall), restart
`gary serve`, and give the app `http://<address>:7317` and the token from `serve.token` there.
The token is the only lock, and the traffic is plain HTTP, so keep it on a trusted network, a VPN
such as NetBird or WireGuard, or an SSH tunnel (`ssh -L 7317:127.0.0.1:7317 server`).

The daemon writes two files in `~/.gary/`: `serve.token`, the bearer token every request needs
(created on first start, readable only by you), and `serve.json`, which says where it listens and
exists only while it runs. The API is listed at the top of `gary/server/app.py`. A turn belongs to
the daemon, not to the connection that started it: if a client drops out, the turn goes on and
any client can attach to it again. Stopping a turn is always an explicit interrupt, which is what
Ctrl+C in the terminal sends.

## Jobs

A job is a prompt on a cron schedule. Every run is a session of its own, so the whole transcript
can be read with `gary sessions show`, and the answer is stored on the run.

```bash
gary jobs add "Morgenrapport" --schedule "0 7 * * 1-5" --prompt "Lag en rapport om ..."
gary jobs                  # list
gary jobs run morgenrapport
gary jobs runs             # the latest runs
gary jobs show 12          # what run 12 answered
gary jobs disable morgenrapport
gary jobs remove morgenrapport          # its chats stay; --chats deletes them too
gary jobs chats           # chats of deleted jobs that are in no other list
```

Schedules are the five cron fields in local time, or `@hourly`, `@daily`, `@weekly`, `@monthly`.
Jobs fire on schedule only while `gary serve` runs; runs that were missed while it was down are
skipped, not caught up. Nobody is there to approve anything during a job, so actions that need
approval are refused.

**Deleting a job** keeps the chats its runs made unless you choose to delete them with it (Jobs on
every app, `gary jobs remove ID --chats`, `DELETE /v1/jobs/{id}?chats=1`, API level 46). Those that
were delivered stay in the Inbox. The others, of a silent job say, are in no list of chats: Jobs shows
them under Chats without a job (`GET /v1/job-chats`), with those of runs too old for their job to
list. Nothing there is deleted by itself.

**Deleting a chat** takes its words out of the database's files too: the messages at once, the search
index and the write-ahead log within seconds, in short steps beside everything else (a restart in
between goes on where it was). What the trust check, the computer and a job's run logged of it stays
as a row without the words. Memories made from the chat stay, and so do lessons, artifacts, a job's
answers in `jobs/output/` (unless the job is deleted with its chats) and backups you took before.

A job's answer goes to its own chat in the Inbox, to an [orchestrator](#orchestrators) (`gary jobs add
--to NAME`, or `--main` for the one used last; or tell Gary), to a session (`--session ID`), whose agent
can act on it, or stays on the job (`--silent`). Choose it in the apps under **Send the answer to**; the
list of jobs says where each one goes. If the session is deleted, the answer goes to the orchestrator
that made it, or the Inbox, and says so.

To follow something without noise, fill in **Tell only if** (`--only-if "the page has changed"`): the job
runs every time, and you hear of it only when that is true. A run that fails is always told.

### From a chat: the `jobs` tool

Gary can see and change the jobs himself with the `jobs` tool ("remove all the cron jobs",
"remind me at 15:00"). Its terminal can't: the sandbox keeps `gary.db` out of its reach.

- `list`, `runs` (the latest runs, of one job or all) and `show` (what a run delivered) only read
  and never ask. What a run delivered reaches the model as data.
- `add`, `pause`, `resume`, `remove` and `run` (start it now) change the jobs. When you asked for it
  yourself he just does it: the trust check looks for it in what you wrote. What you did not ask for
  shows an approval card first, **even in `[approval] mode = "allow"`** (mode `deny` blocks it), and so
  does everything when `[trust]` is off. The card for `add` shows the whole job: name, schedule or time,
  kind, agent, the other fields and the whole prompt. A request that can't work (an unknown id, a bad
  schedule) is refused before any card.
- `deliver` changes where a job's results go: an [orchestrator](#orchestrators), a session, the Inbox or
  nowhere. `add` takes the same (`to`), and `only_if`.
- In a job, a dream, `gary -p` or a subagent of one, nobody can answer, so changes are blocked.
- `add` takes the fields of `gary jobs add` except `--trusted` and `--env-file`: a job Gary adds
  never runs its script outside the sandbox and never gets an env file. A prompt is at most 3,000
  characters (it must fit on the card, in a Telegram message too). `once_at` is an ISO date-time,
  read on the job's `timezone` or the top-level `timezone` when it has no offset; with `push` (the
  default) that is a reminder.
- A job Gary adds is **Gary's** (`created_by = "agent"`), even after your yes: its prompt is not
  your words, so when it runs, every action that needs approval is blocked
  (docs/design/security.md §3). For a job that may act for you, add it yourself (`gary jobs add`,
  the app).
- `run` starts the job in `gary serve`, like `POST /v1/jobs/{id}/run`; in a chat without the
  daemon it says so. Changes reach the running scheduler at once (it reads the jobs from the
  database on every tick).
- Gary has the tool. An agent with its own `tools` list has it only when the list names `jobs`.

## Orchestrators

An orchestrator is one standing chat for one project. Make as many as you like. It does no work itself:
it starts sessions with the agents in `[agents]`, follows them up and reports. You can open any of those
sessions and talk to the agent there. They are listed beside the orchestrator that made them, not among
your chats; a search finds them. It writes by itself when a session answers or a job that delivers there
has run, and it judges it worth telling. Approvals stay in the session that asks. Say in words which jobs
report there ("put the backup check here"), or ask for a reminder. How it works is in
[docs/design/orchestrator.md](design/orchestrator.md).

Each has its own settings, in the apps (not in this file):

- **Name**, unique.
- **Instructions**, up to 16,000 characters: for it and for every new session it starts. Ask it to
  remember something for the project and it writes it there. They never count as your permission.
- **Folder**, where its sessions start.
- **Model and effort for its sessions.** Auto lets it pick for each piece of work.
- **Model and effort** for the orchestrator itself.

A change reaches new sessions, not those that exist. In the terminal:

```bash
gary sessions new-orchestrator "Lamp app" --folder ~/code/lamp --instructions "Use tabs."
gary -r "Lamp app"                       # talk to it (in a chat: /orchestrator lamp app)
gary sessions orchestrators              # all of them; with a name, its sessions
```

What is common to all of them is in the config:

```toml
[orchestrator]
enabled = true             # false hides them and their sessions: in no list or search, no pushes
                           # from them, and their jobs deliver to the Inbox. Nothing is deleted.
compact_at = 200000        # tokens in use at which one is compacted while idle; 0 is never, else at
                           # least 20000
idle_minutes = 10          # how long nobody has used that one before that (1 to 1440)
```

All three are in Settings > General too and apply at once. Compaction inside a turn, at
`[compression] threshold`, comes on top.

What one may use is fixed: its sessions, jobs, the task list, memory recall, questions to you, and
sending you files. `[agents.gary] tools` can only make that shorter.

## Memory

Long-term memory is Gary's own engine, `gary-memory` in `memory/` of the repo: a fork of
[Hindsight](https://github.com/vectorize-io/hindsight) (MIT, see `memory/NOTICE.md`) that ships
inside Gary. It runs its embedding and reranking models on ONNX Runtime (no torch) and keeps its
own Postgres, and it takes over a gigabyte of RAM, so it runs as its own process. Gary owns that
process: `gary memory install` builds it from the source Gary ships with into its own environment
under `~/.gary/memory/`, Gary starts it when memory is needed, and it exits by itself after it has
been idle. A bank made by Hindsight 1.2.3 opens as it is: the database is the same.

```bash
gary memory install        # once, and again after updating Gary. Under a gigabyte.
gary memory                # installed? running? how many memories?
gary memory recall "hva vet du om backup"
gary memory import eksport.zip    # a document-transfer archive (also Hindsight's); counts before and after
```

```toml
[memory]
enabled = true             # no effect until it is installed
bank = "gary"
port = 7318
idle_timeout = 900         # seconds without requests before the engine exits
recall_timeout_ms = 4000   # the longest a later message waits for memories. 0 turns automatic recall off.
first_recall_timeout_ms = 30000   # the first message of a session waits this long
recall_budget = "mid"      # low, mid or high
auto_retain = true         # save every finished turn to memory
view_graphics = "auto"     # /memory-view as a picture: auto (when the terminal has sixel), sixel or text
llm_provider = "claude-code"
llm_model = "claude-haiku-5-5"
# package = ""             # empty: the engine Gary ships with; else a pip requirement to install
# url = "http://127.0.0.1:9177"   # use an engine (or a Hindsight) that already runs elsewhere

[memory.env]               # extra environment for the engine, for anything not covered above
# GARY_MEMORY_LOG_LEVEL = "warning"   # HINDSIGHT_API_* names are translated
```

Before every answer Gary asks the memory for what is relevant. That request starts when the turn
starts and runs beside everything else. The first message of a session (or the first since the
daemon started) waits for it up to `first_recall_timeout_ms`. Later messages wait at most
`recall_timeout_ms`; when their search is late they get the session's previous search instead
(the way Hermes prefetches), and the late search keeps running so the next message has it. A
spoken message waits about a second at most, the first one too (see Voice).
Memories already put into the session are not added again, and the model can always search
further with `memory_recall`. `gary usage` shows how long recall took.

After every finished turn Gary saves the turn to memory, the way Hermes does: the user's
message and the answer, appended to one Hindsight document per session, and Hindsight extracts
the facts itself. It happens in the background and never holds a turn back. Turns that ended in
an error or a refusal are not saved. Set `auto_retain = false` to save only what the model
chooses to save. The model can also use the memory itself with `memory_retain`,
`memory_recall` and `memory_reflect`.

Each saved turn is tagged `session:<id>`, which is what `s` (this session) in `/memory-view` and
the count in the status line filter on, with `tags_match=all_strict`: Hindsight's default `any`
also returns every memory without tags. What the model saves with `memory_retain` has no session
tag, so it shows in the whole bank and not in the session count.

## Skills

Skills live in `~/.gary/skills/`, in the layout Hermes Agent uses, so existing skills can be
copied straight in: one directory per skill with a `SKILL.md`, directly under `skills/` or one
category directory down. The front matter needs `name` and `description`; other keys are
ignored, except `platforms`, which hides a skill on systems it does not list. Directories whose
name starts with a dot, such as `.archive`, are skipped.

The system prompt lists each skill as its name and one line of description. The model loads the
instructions with `skill_view(name)` when a task calls for them, and reads the files that come
with a skill with `skill_view(name, file_path)`.

You can load a skill yourself: start a message with `/` and the skill's name, as in
`/weekly-review the last sprint`. Its SKILL.md goes before the message, and the chat says which
skill was used. This works the same in the terminal, the web UI, the desktop app, the iPhone app
and `gary -p`. A `/word` alone that is no command and no skill is an error, and nothing is sent to
the model; with more words after it, as in `/tmp is full`, it is an ordinary message. In the apps,
typing `/` opens a menu of their commands and the skills that narrows as you type.

A session keeps the list of skills and MCP tools it started with. A skill added later can still
be loaded by name, and new sessions see it in their list.

## Compaction of long sessions

When a session passes `threshold` of the model's context window, Gary compacts it before the
next request. The first `protect_first_n` and the last `protect_last_n` messages are left as
they are, apart from large tool results among them, which are shortened. A helper model
summarizes everything in between, and the next compaction updates that summary instead of
starting over. The session keeps its id, and the original messages stay in the database: `gary
sessions search` and `gary sessions show` still see all of them. `/compress` in the chat does it
at once.

A compaction always writes a summary, down towards `target_ratio`, even when shortening the old
tool results alone would get under the threshold. Shortening alone gets under it for a few turns
only, and every time it changes turns that were already sent, so the provider's prompt cache has
to be written again from that point. After a summary, nothing sent before changes until the next
compaction, and every request in between can be read from the cache. Shortening alone is only the
fallback: when the helper model fails `max_attempts` times, when its summary would not make the
session smaller, or when there is too little between head and tail to be worth a summary. Such a
compaction is recorded as `summary_failed`, `no_gain` or `prune` (a spoken turn's, below, as
`trim`). An older Gary also recorded
`prune` when shortening was enough; those records are still read as they are.

```toml
[compression]
enabled = true
threshold = 0.5            # share of the context window that triggers compaction
protect_first_n = 3
protect_last_n = 20        # at most; fewer when they would take more than target_ratio of the trigger
target_ratio = 0.2         # share of the window to aim for after summarizing
max_attempts = 3           # failed summaries before the turn goes on with pruning alone
# model = "anthropic/claude-haiku-5-5"   # helper model. Default is the session's own model.
# context_window = 200000  # tokens. Set this for models Gary does not know.
```

Gary knows the window of the Claude models (1M for the current ones, 200K for older ones). For
providers whose `base_url` is OpenRouter it uses the window OpenRouter states for the model
(asked once a day, kept in `~/.gary/context_windows.json`). Everything else counts as 128K, so
give such a provider its own window:

```toml
[providers.lokal]
type = "openai"
base_url = "http://localhost:8080/v1"
context_window = 32000     # tokens, for every model of this provider
```

A provider's own `context_window` wins over the one in `[compression]`, which applies to all
models.

**Setting the threshold from the apps.** In the desktop app, the web UI and the iPhone app the
context meter has a mark where compaction starts. Press or drag on the meter to move it (the
arrow keys do the same, 1 point at a time, Shift or Page Up/Down 10); the percentage shows while
you drag and the new level is saved at once to `[compression] threshold`, for every chat (it is
the setting, not a per-chat value) and without a restart. The apps hold it between 20 and 90
percent (`GET /v1/config` says so in `compression.min` and `compression.max`, and `PATCH
/v1/config {"compression": {"threshold": 0.35}}` refuses a value outside them). Below a fifth
the system prompt, the tool list and the protected messages leave too little room for a summary
to bring the session under the mark, so it would be compacted again and again; above nine tenths
one tool round (up to 30,000 characters a result, several in one round) can fill what is left
of the window before the next check. The file itself may hold any value above 0 and up to 1.
Setting the mark below what a chat already uses compacts nothing at once: that chat is compacted
with its next message, and the meter says so.

**Which chats are being compacted.** A compaction takes as long as the summary does, and the
daemon says which sessions are in one: `compacting` on a session (`GET /v1/sessions/{id}`), the
list `compacting` in `GET /v1/status`, and `compaction_started` / `compaction_ended` on
`/v1/sessions/{id}/watch` (its `hello` says it too). That holds for a compaction the owner asked
for, one a turn starts before its next request and one the agent starts in the middle of a turn.
A chat is compacted once at a time: Compact pressed again, or a message sent, while it is
compacting waits for that compaction and gets its result.

**Inside a long turn.** One job can take a hundred tool calls or more in a single turn, and the
threshold is then reached in the middle of it. The turn is compacted like any other part of the
conversation, between two tool rounds, and goes on:

- The user's message that started the turn is kept word for word, with its attachments, just
  before the summary. The summary covers the earlier turns and the work of this turn so far:
  what was done and found, and what Gary was in the middle of. The task list is added to it
  as it is.
- The newest tool rounds stay as they are, each call with its result, so Gary goes on from the
  last result it saw.
- Inside a turn the tail is smaller when the system prompt and the tools take most of the
  `target_ratio` aim: down to the last two rounds, the most room a compaction can make.

A compaction has made enough room when it leaves at least a quarter of the trigger free below
it. When the system prompt and the tools are so large that it cannot, the chat says so, and
the next compaction waits until the session has grown by a quarter of the trigger again (never
past 90% of the window) instead of coming back a few tool calls later. Raise `threshold`, or give
the agent fewer tools, to get more room.

A spoken turn never waits for a summary. When a compaction is due, it is left to the next typed
turn. Only when the session is past 90% of the window does a spoken turn compact, and then it
shortens old tool output, which needs no model call. The next typed turn then compacts with a
summary as soon as the chat is over the threshold, however much the trim left.

How full the context is comes from the chat's own model requests. The trust check and the
summaries are counted in what the chat cost, not in its context size.

Compaction is what changes earlier context. It removes thinking blocks from the messages it
keeps, because the Anthropic API only accepts a thinking block in the exact conversation that
produced it. Three other things change it between compactions: a screenshot in a tool result
becomes the line "[an earlier screenshot]" once three newer ones follow it; thinking blocks are
removed from the whole session when the API rejects them; and after a spoken turn on another
model than the chat's, its thinking is removed from that turn's messages.

## Review after build

Off by default. When a top-level turn changed code in a git repo, a separate reviewer with a
fresh context checks the diff, and Gary fixes what it finds before the turn ends: build, review,
fix.

```toml
[review]
enabled = false   # Settings > Features: "Review after build"
max_rounds = 2    # reviews per turn, 1 to 5; a fix turn follows every review but the last
model = ""        # provider/model for the reviewer; empty is the session's own model
```

Gary notes each repo the turn touches (the repo of a file `write_file` or `patch_file` writes,
and the working directory's repo when `terminal` runs) the first time: HEAD, `git status` and a
hash of the diff. At the end of the turn a repo whose HEAD moved or whose tree differs has
changed, and `git diff <start HEAD>` plus new untracked files is what the reviewer gets, with the
request, Gary's answer and the file list (the diff is cut at about 60,000 characters, and the
reviewer is told so). No repo changed: no review and no cost.

The reviewer is a subagent with `read_file`, `search_files` and `terminal` (to run the tests;
it must not edit) and answers in JSON: a verdict and findings, each `blocker`, `should` or `nit`
with file, line, problem and fix. Blocker and should findings start an automatic fix turn in the
same session, stored as Gary's own message (marked `review`, never the owner's words), then a new
review, up to `max_rounds` reviews. Nits never start a fix. An answer that is not the JSON asked
for counts as one should finding. A failed review shows its error on the review card and the
turn ends as usual. Stop stops the review and the fix turn too. Subagents, scheduled jobs,
background notes and spoken turns (voice mode) are never reviewed. Each review is extra model calls on every turn that changes
code.

## Going in circles

On by default. A model can keep calling tools without learning anything: reading the same log
again and again through `head`, `tr`, `od` and `md5sum`, each command a little different from
the last. Gary watches what the calls *return*, not the calls themselves
(`gary/agent/progress.py`): each result is normalized (timestamps, PIDs, durations, memory
addresses and spacing taken out) and fingerprinted, and a result the turn has already seen
brought nothing new.

```toml
[progress]
enabled = true
nudge_after = 3   # 1 to 100: tell the model at this score
stop_after = 8    # 0 to 500, above nudge_after: end the turn at this score; 0 never ends it
```

The score: a tool call that brought nothing new adds one, a call that brought something new
takes one off, and it never goes below zero. So a turn that mixes a little news into a lot of
repeating is still noticed, and one that repeats now and then between real work is not. At
`nudge_after` the model gets a note with that round's results: its last calls returned nothing
new, so do something different or report. The score then starts again from `nudge_after`, so
the turn ends only after `stop_after - nudge_after` more calls that bring nothing new (five by
default), and never in the step that was told: a burst of repeats in one step costs a note, not
the turn. Compaction forgets what the turn has seen, since the model may need to read it again.
When the turn ends, Gary asks once more, with no tool run after it, for what the model found, and
then the turn ends with `Stopped: no progress` in the chat, the way the step limit (`max_steps`)
ends one: the same error in the terminal, the apps and a push, and the same notice kept in the
history. Say "continue" to go on; the next turn starts with a clean slate.

Never counted against a turn: waiting on purpose (the `process` tool's `wait`, `read` and
`list`, and a command with a `sleep` in it, like `sleep 30; tail -n 3 build.log`), which is
progress when the output changed and neutral when it did not; `todo`, `suggest` and `clarify`;
the same result for a different path, URL or query (two files that happen to be alike); and a
short terminal output (`[no output]`, a hash, `SAME`) from a different command. A long terminal
output is a repeat whatever the command was, because that is the loop this catches. Subagents,
review turns, jobs and dreams get the same check: a subagent that is stopped hands its parent
what it found, with the reason, and the parent decides. The notes to the model are stored with
the tool results (marked `progress`), so the apps show the results but not the notes.

## Session titles

Off by default. A new chat is named after the first line of its first message: the line
itself when it fits in 60 characters, else its first words in quotes with an ellipsis
(`“Can you look at why the backup job…”`), so a cut line never looks like a title. With
a model set, that model writes a short title (two to six words, in the language of the message)
in the background, and the apps show it at once. A small, cheap model is enough.

```toml
[titles]
model = ""        # provider/model, like anthropic/claude-haiku-5-5; empty: the first line
```

Settings > General ("Session titles") and `gary setup` set it. The call never holds up the turn.
The model reads the start and the end of the first message (a question after a pasted log is
seen) and the names of its files. A message that says too little to name (only files, only a
slash command, a word or two) is named once the first answer is there, from both; so is a chat
whose first try failed.

When the model cannot be asked (an API account out of credits, a model that is gone), the same
model on a subscription you have set up is asked, then the chat's own model; never another service
that bills by the token. A chat nobody could name is tried again when you write in it. A request that fails for a passing reason (a timeout of 30 seconds, a
rate limit, an overloaded server, a dropped connection) is tried again, three times in all. When
no title can be had the first-line title stays, and the daemon's log (the journal) gets one
line with the reason in the provider's words, never the message; it also gets one when another
model had to step in. A title is set once: a chat you renamed keeps your
name, and a model title is not changed later. Scheduled jobs, subagents and dreams are never
named this way. Its tokens count in the month's usage, not in the chat's own.

`gary sessions retitle` counts the chats that still have their first words as title, and changes
nothing. With `--apply` they are named from their first message and answer (`-n 5` for the five
newest, `--model` to ask one model and no other, `--pause 5` to go slowly, `--quiet` to print
numbers only). A chat with any other title, yours or a model's, is not touched. The old titles go to a
file in `retitled/` in Gary's home, and `--undo FILE` puts them back.

## Next steps as buttons

On by default. Gary can end a task with up to three next steps, shown as buttons under the last
answer (in the terminal as `1 Label  2 Label`; typing just the number sends that step). A tap
sends the step's prompt; the chat shows its label as your message. The main case is the quality
gate: after building or fixing something headed for production, the step with `action =
"quality_gate"` makes Gary run the tests and linters, get an independent review through
`delegate`, build, smoke test the real thing, and report one line per gate. It never deploys
unless every gate passed. The gate's wording is fixed in `gary/agent/gate.py`.

```toml
[suggestions]
enabled = true    # off removes the suggest tool and its line in the system prompt
```

A spoken turn (voice mode) shows no buttons and ends with its answer (see Voice).

## Approval

A rule is a regular expression, matched without regard to case against the one-line summary of a
tool call. For the terminal that is the command. The built-in rules cover recursive and forced
deletes, force pushes and discarded git changes, destructive SQL, Docker volumes, Kubernetes and
Terraform changes, production deploys, package publishing, disk and power commands, scripts
piped from the web into a shell, and payment APIs. They live in `gary/agent/approval.py`.

In the chat Gary asks and waits. With `-p`, or when input is piped, nobody can answer, so
anything that needs approval is refused and the model is told so.

A few calls always ask, whatever the mode: payments, and every change through the `jobs` tool
(see Jobs).

## Anthropic credentials

With no key in the config or `.env`, the Anthropic SDK looks for credentials itself:
`ANTHROPIC_API_KEY`, then `ANTHROPIC_AUTH_TOKEN`, then a profile from `ant auth login`.

On models that support it, Gary turns on the server-side refusal fallback, so a request that the
safety classifiers decline is retried on a fallback model inside the same call. Turn it off with
`fallbacks = false` under `[providers.anthropic]`.

## The Claude subscription

An `anthropic` provider with `subscription = true` runs on the Claude subscription instead of a
Console API key. The token comes from Claude Code: `CLAUDE_CODE_OAUTH_TOKEN` (a token from
`claude setup-token`) when that is set, otherwise the login Claude Code already has in
`~/.claude/.credentials.json`. An expired token is refreshed with its refresh token, and the
rotated pair is written back to that same file, which is where Claude Code reads it too.

```toml
[providers.claude]
type = "anthropic"
subscription = true
```

```bash
gary -m claude/claude-sonnet-5-5
```

Anthropic routes OAuth traffic by identity, so a request on this path is sent as Claude Code: the
user agent, the `x-app: cli` header, the two OAuth betas, a "You are Claude Code" system prefix,
and `mcp_describe`, `mcp_call` and the `memory_*` tools renamed on the wire, since their names are
fingerprints the classifier looks for. The session and the loop keep Gary's own names; only the
request is rewritten. Gary says so once on stderr the first time it is used.

**Anthropic does not permit this.** Their terms say OAuth authentication "is intended exclusively
for purchasers of ... subscription plans and is designed to support ordinary use of Claude Code
and other native Anthropic applications", and that they "do not permit third-party developers to
offer Claude.ai login into their own applications". Turning this on makes Gary such an
application, on your account. An API key is the supported way, and running your own unmodified
Claude Code (`claude -p`) is the way to use the subscription without relaying the token.
