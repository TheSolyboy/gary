# Auto: a fast model that answers, and hands the hard messages to a smart one

Status: design, written before the code (kept true while building; changes are marked
"Changed while building"). The numbers that decide what Settings may promise are in
`docs/evals.md`, "Auto". The last section is the handoff for the worker who builds the apps.

## What it is

Auto is a choice wherever a model is chosen: a chat's model, an agent's model, and the default
for new chats. In an Auto chat each message is first given to the **fast model**
(`[auto] fast`). It answers it itself, with every tool and the approval rules any turn has, or
it decides the message is one for the **smart model** (`[auto] smart`; empty is the default
model) and hands it over. The smart model then gets the conversation, not a summary, works with
the full tools, and its answer is the answer, marked with the model that wrote it. Fixed models
stay as they are. Auto is off until the owner picks it.

Auto is about speed and quota, not safety: the fast model is not held to reading (that is
voice's rule, and voice keeps it).

## How a chat is in Auto

- A session has a new flag, `auto` (a column, default false). Its `model` is always a real
  model: in an Auto chat it is the smart model. Everything that reads `session.model` (a
  subagent's model, the review's model, the trust check, compaction's window and summary, an
  older app's top bar) therefore sees the smart model, which is the right answer for each.
- The smart model is resolved at the start of every Auto turn (`[auto] smart`, else the agent's
  model, else the top-level `model`), and the session's `model` is set to it when it differs, so
  a change in Settings applies to Auto chats that already exist.
- The fast model: `[auto] fast` (provider/model), else automatic: the smart model's provider's
  fast model by the rule voice uses (`gary.agent.voice.fast_models`: the first model named
  haiku, flash, mini, nano, lite or small). No fast model to be found: picking Auto is refused
  with a line that says to set `[auto] fast`, and a turn in a chat that was already in Auto ends
  with that error.
- Efforts: `[auto] fast_effort` (empty: `low`) and `[auto] smart_effort` (empty: the chat's
  effort, as a fixed chat has it: the session's, else the agent's, else the config's).
- Picking a model: `"auto"` where a model is given (`POST /v1/sessions`, `POST
  /v1/sessions/{id}/model`, `gary -m auto`, `/model auto`) puts the chat in Auto; picking any
  real model takes it out. A new chat with no model given is in Auto when its agent is:
  `[agents.<id>] auto`, else `[auto] default` (false unless the owner sets it: his "always on").
  A new chat with a model given has that model. Jobs, subagents, reviewers and dreams are never
  in Auto: they have their own model.

## The decision, and the hand-over

- The fast model's requests in an Auto chat carry one more tool, `hand_over` (input: `reason`,
  a few words). Its description is the whole instruction: what goes to the smart model, to call
  it first and alone without writing anything when the message is one for the smart model, and
  that it may still call it later in the turn when it finds out it is out of its depth. Nothing
  is added to the system prompt. (Changed while building: with the rule only in the tool's
  description Haiku handed over 1 of 12 messages meant for the smart model, so in the fast
  model's requests every message that opened a turn now ends with a short note asking it to
  decide first: 10 of 15 then. The note is only in the request, never stored and never sent to
  the smart model; it is on every earlier turn's message too, the same each time, so the fast
  model's prompt cache prefix stays the same from turn to turn. A first version put it on the
  turn's own message only, and Haiku then read nothing from its cache: the API caches at the end
  of a request. A "stay fast" message has no note.)
- **Before the fast model has done anything**: its first step is the `hand_over` call. The call
  is stored (with its result) as any tool call, a `handed_over` event goes out, and the next
  step of the same turn runs on the smart model.
- **In the middle of a turn**: the same, after its tool rounds. The calls it already made stay:
  their effects are real (a file it wrote is written), and their results are in the
  conversation the smart model gets, so the smart model does not do the same reads again and
  knows what was changed. Other calls in the step that called `hand_over` are not run; each gets
  the result "Not run: the turn was handed to the smart model".
- **What the smart model is sent**: the conversation as stored, with the fast model's hand-over
  steps left out (the assistant message with the `hand_over` call and the message with its
  result). It does not get the `hand_over` tool. So for a hand-over before anything, the smart
  model's request is exactly the request a fixed chat on the smart model would have sent; in the
  middle of a turn it continues after the fast model's last tool round, as a fallback model
  does.
- **Thinking blocks** are signed by the model that wrote them. In an Auto chat every request
  carries only the thinking blocks of the model it goes to (by `meta.model` on each stored
  message; a message from before API 30 counts as the smart model's). The originals stay
  stored. The old "thinking rejected: drop it and retry once" stays as the safety net.
- **Fallbacks**: a fast step that keeps failing (overloaded, rate limited) goes to the smart
  model first, then to the agent's `fallback` list; a smart step to the fallback list. Both are
  shown as today's `model_fallback`.
- **The turn starts on the smart model** without asking the fast one when: the owner overruled
  for this message (`/smart`, the composer's switch), he asked the smart model instead after a
  fast answer, the conversation no longer fits the fast model's window (the fast model's
  context window, 90 %), or the message has an image or a PDF the fast model cannot read.
- **The owner overrules it "stay fast"** (`/fast`, the composer's switch): the fast model runs
  with the same tool list (so its cache holds) and no note on this message; a `hand_over` call
  is answered "The person asked that you answer this message yourself" and the turn goes on, on
  the fast model. A `hand_over` call by any model that does not hand over (the smart model has no
  such tool, but may call it) is answered the same way, so the turn never loops.
- **"Ask the smart model instead"** after an answer: a new turn on the smart model whose
  message is Gary's own words for "answer my last message again yourself; the answer above came
  from the fast model and may be wrong or thin", stored with the label the owner tapped ("Ask the
  smart model instead") the way a tapped next step is, so an older app shows that label as his
  message. The fast answer stays in the conversation (it was said; the smart model is told it
  may be wrong).

## A subagent, a job, a review, next steps and a spoken turn in an Auto chat

- **A subagent** (`delegate`) runs on the chat's model, which in an Auto chat is the smart
  model, unless the task names a model (a typed turn's rule, unchanged). A subagent is never in
  Auto.
- **A job** runs on its own model; its chat is never in Auto. A job that continues an Auto chat
  (`continue`) runs that chat's turns on the job's model, as today.
- **A review** (review after build) reviews with `[review] model`, else the chat's model (the
  smart one); its fix turns run on the smart model, never through the fast one.
- **Next-step buttons** are offered by whichever model answered; a tapped step is a new message
  and is decided like any other.
- **A spoken turn** follows voice's rules, not Auto's: it runs on the voice model, may only read
  when `[voice] read_only` is on, and hands harder jobs to `delegate`, whose child runs on the
  chat's model (the smart one). It does not get `hand_over`. Its usage is not counted as Auto's.
- **Compaction** works on the session as always; its window is the smart model's (the session's
  model). When the conversation is larger than the fast model's window, turns start on the smart
  model (above) instead of failing.
- **The progress watch** does not count the `hand_over` call, and it forgets what it saw when the
  smart model takes over: the smart model reading again what the fast one read is not going in
  circles.

## What it costs in the prompt cache

Each model has its own cache, and each sees a prefix that only grows: the fast model's requests
always have the tool list with `hand_over` and only its own thinking; the smart model's always
without `hand_over`, without the fast model's hand-over steps, and with only its own thinking.
So a switch costs one cache write, for the switching model, of the messages written since it
last ran; nothing already cached is lost. Measured on real models (Haiku 5.5 and Opus 5.5,
`docs/evals.md`, "Auto"): Opus back in a chat after two Haiku turns read its 5618 cached tokens
and wrote 167; Haiku after the hand-over read 6749 and wrote 478. The first time a model runs in
a chat it writes its whole prefix (about 5.6k tokens for Opus, 6.1k for Haiku with `hand_over`),
as the first message of a chat fixed on it does.

## Usage: what Auto answered, and what it saved

- Each request's usage row is kept under the model that ran (as today), and an Auto turn also
  leaves one row in a new table `auto_turns`: the route (`fast`: the fast model answered;
  `handed`: it handed over; `smart`: the turn started on the smart model), why (`auto`, `owner`,
  `again`, `long`, `media`), the fast and the smart model's tokens and requests, and the turn's
  time.
- `GET /v1/usage` gains `auto` for the week and the month: messages per route, tokens per model
  role, the hand-over's own cost (the fast model's tokens in turns that went to the smart model
  anyway) and the median time of a turn per route. What Auto "saved" is shown as what it is:
  the share of messages, and their tokens, that the fast model answered and the smart model
  never saw. Nothing is converted to money: the plans are quota, not prices.

## What the person sees while it happens

- **The daemon** sends, at the start of every Auto turn, `auto {route, reason, fast, smart}`;
  on a hand-over, after the `hand_over` call's own `tool_started` and `tool_finished`,
  `handed_over {fast, smart, reason}` (changed while building: `from` cannot be a field name in
  the code that makes it); then `step_started {model}` names the smart model as it does
  for any step. Every stored answer keeps `meta.model`. The opening message of a turn the owner
  overruled has `meta.route` (`smart` or `fast`); an "ask the smart model instead" message has
  `meta.again: true` and its `label`.
- **The terminal**: the status line says `auto` and the smart model; when the fast model hands
  over, a line "Handed to <smart>: <reason>"; the line after the answer names the model that
  wrote it in an Auto chat, and after a fast answer says that `/smart` asks the smart model
  instead. `/smart <message>` and `/fast <message>` overrule for one message; `/smart` alone
  asks the smart model instead about the last message; `/model auto` picks Auto. `/usage` shows
  the Auto lines of the week.
- **The apps** (built by the next worker, from the handoff below): "Auto" in every model picker
  (chat, new chat, the default model in Settings), a Settings > Auto page, a per-message switch
  in the composer, the hand-over as a line in the transcript, "Ask the smart model instead" under
  a fast answer, and the Auto split in Usage.

## Older apps and older daemons

- **An older app against this daemon**: an Auto chat shows the smart model in the top bar (the
  session's `model`), and each answer is headed with the model that wrote it (API 30 apps), so a
  fast answer says "Haiku 5.5". The hand-over shows as an ordinary tool row `hand_over` with the
  reason. The `auto` and `handed_over` events are unknown types and are ignored. An "ask the
  smart model instead" message shows its label as the owner's message. Picking a model in an
  older app takes the chat out of Auto. An older app sends a model when it makes a chat, so its
  new chats are not in Auto. `/smart` and `/fast` typed in an older app's composer work in an
  Auto chat (the daemon reads them).
- **A new app against an older daemon** (API below 34): there is no Auto; the app hides every
  Auto control (an older daemon refuses `"auto"` as a model with 400).
- **Older config files**: no `[auto]` table means Auto is off and never the default; nothing
  changes.

## Decided, and why

- **A tool, not a classifier call first.** The brief has the fast model decide; a tool lets it
  decide before anything and also after it found out, costs no extra request when it answers
  itself, and keeps both caches. Whether its judgement is good enough is measured before
  Settings may say anything (and if it is not, a rule on top or a classifier is built and
  measured, as the brief says).
- **The session's model is the smart model** rather than a new `"auto"` model name, so nothing
  that needs a real model (subagents, reviews, the trust check, compaction, older apps) has to
  learn a new value.
- **The hand-over is a model switch inside one turn**, not a subagent: the smart model's answer
  is the answer, in the chat, with its tools and approvals, and nothing retells it.
- **A turn that starts on the smart model is not counted as a hand-over** in the usage (route
  `smart`), so the hand-over rate in `auto_turns` is the fast model's own judgement.
- **What Settings may promise** is decided by the measurement (`docs/evals.md`, "Auto",
  Verdict): not that every hard message gets the smart model's quality.

## Handoff: what the apps need (API 34)

Everything below is on the daemon now, tested (`tests/test_auto.py`) and shown in real shapes
(captured from the daemon with the fake model; real model ids are `claude/claude-haiku-5-5` and
the like). Nothing else is needed from the daemon. A daemon below API 34 (`GET /v1/health`
`api`) has none of it: hide every Auto control there (it answers `"auto"` as a model with 400).

### Settings and the pickers

`GET /v1/models` has `auto`: what "Auto" in a picker runs on for Gary's new chats. `fast` is ""
when there is no fast model (show Auto disabled, with the line from the 400 below). `smart_effort`
"" means the chat's own effort.

```json
"auto": {"fast": "claude/claude-haiku-5-5", "fast_effort": "low",
         "smart": "claude/claude-opus-5-5", "smart_effort": "", "default": false}
```

`GET /v1/config` has `auto`: the settings as written ("" = automatic) and `resolved` (as above).
Each entry of `agents` has `auto`: `true`, `false`, or `null` (follows `default`); read only, set
in config.toml. `GET /v1/agents` has `auto` as a plain bool (its new chats start in Auto).

```json
"auto": {"fast": "", "fast_effort": "", "smart": "", "smart_effort": "", "default": false,
         "resolved": {"fast": "claude/claude-haiku-5-5", "fast_effort": "low",
                      "smart": "claude/claude-opus-5-5", "smart_effort": "", "default": false}}
```

`PATCH /v1/config {"auto": {...}}` takes any of `fast`, `smart` (provider/model; `null` or ""
for automatic / the default model), `fast_effort`, `smart_effort` (an effort; `null` or "" for
automatic: low, and the chat's), `default` (bool). It answers the whole config; a bad value is a
400 with a plain `error`, e.g. `{"error": "the auto fast model must be written provider/model"}`,
`"auto fast_effort must be one of low, medium, high, xhigh, max, or null"`, `"auto default must
be true or false"`, `"auto takes any of default, fast, fast_effort, smart, smart_effort"`.

What the apps should build from it:
- **"Auto" first in every model picker**: a chat's, a new chat's (Home and the composer), and the
  default model in Settings. Its line: "<fast> answers, hands hard messages to <smart>" from
  `GET /v1/models` `auto`. Picking it for the default is `PATCH {"auto": {"default": true}}`;
  picking a fixed default model is `PATCH {"model": "...", "auto": {"default": false}}`.
- **Settings > Auto**: the fast model ("Automatic" first, then the models, as Settings > Voice
  does it), its effort ("Automatic (low)" first), the smart model ("Default model" first), its
  effort ("Same as the chat" first), and "New chats start in Auto". The line under it may say
  only what was measured (docs/evals.md, "Auto", Verdict), for example: "The fast model answers,
  and hands what it judges hard to the smart model. In Gary's tests it handed over 2 of 3 hard
  messages and none of the easy ones, and Auto's answers were right as often as the smart
  model's. Use /smart, or the switch, when one matters." Not: "the smart model's quality on every
  hard message".

### A chat in Auto

- `POST /v1/sessions {"model": "auto", "cwd": ...}` makes one (201). Without `model` a new chat is
  in Auto when its agent's are (`[agents.x] auto`, else `[auto] default`); with a real model it is
  not. 400 when there is no fast model: `{"error": "Auto has no fast model to go with
  claude/claude-opus-5-5. Choose one in Settings > Auto ([auto] fast in config.toml)."}`.
- `POST /v1/sessions/{id}/model {"model": "auto"}` puts a chat in Auto; any real model takes it
  out. Both answer the session.
- A session (in lists, `GET /v1/sessions/{id}`, and every answer that returns one) has `auto`
  (bool). Its `model` is then the smart model: the top bar should say "Auto" (and may name both
  models), the picker marks Auto as chosen, not the model. `GET /v1/sessions/{id}` also has
  `auto_usage` (shape as in Usage below, for that chat; zeros for a chat never in Auto).

```json
{"id": "20261216-090149-5ef8", "model": "claude/claude-opus-5-5", "auto": true, "effort": null, ...}
```

- The effort picker in an Auto chat sets the chat's effort, which is the smart model's (unless
  `[auto] smart_effort` is set); the fast model keeps its own.

### Overruling it for one message

`POST /v1/sessions/{id}/turns` takes `auto`:
- `"smart"`: the smart model answers this message (the fast model is not asked);
- `"fast"`: the fast model answers it itself (a hand-over is refused);
- `"again"`: "Ask the smart model instead": the smart model answers the last message again;
  `text` may be "" (the daemon writes the message, stored with the label below).

400 for any other value (`"auto must be smart, fast or again"`) and in a chat not in Auto
(`"auto works in a chat in Auto; this chat is on claude/claude-opus-5-5."`). In an empty chat
`again` ends the turn with `turn_error` "There is no message to ask the smart model about yet.".
`/smart <message>`, `/fast <message>` and `/smart` alone typed as the message do the same (an
older app gets them for free); `/fast` alone ends with `turn_error` "Write the message after /fast,
and the fast model answers it.". In a chat not in Auto, `/smart` or `/fast` ends with
`turn_error` "/smart is for a chat in Auto. Pick Auto with /model auto, or as the chat's model."
(unless a skill has that name).

What to build: a per-message switch in the composer of an Auto chat (Auto / Smart / Fast, back to
Auto after sending), and under the last answer of an Auto chat that the fast model wrote, a
button "Ask the smart model instead" (`{"text": "", "auto": "again"}`). A fast answer is one whose
`meta.model` (or live `step_started.model`) is not the chat's `model`.

### The events of an Auto turn

At the start of every Auto turn, before the first `step_started`:

```json
{"type": "auto", "route": "fast", "reason": "auto",
 "fast": "claude/claude-haiku-5-5", "smart": "claude/claude-opus-5-5"}
```

`route`: `fast` (the fast model answers or hands over) or `smart` (straight on the smart model).
`reason`: `auto` (the fast model decides), `owner` (the switch or a slash command), `again`,
`long` (the chat no longer fits the fast model), `media` (a picture or PDF the fast model cannot
read), `review` (a review's fix turn). A spoken turn has no `auto` event (voice's rules).

A hand-over, in order:

```json
{"type": "step_started", "model": "claude/claude-haiku-5-5"}
{"type": "step_usage", ...}
{"type": "tool_started", "id": "toolu_1", "name": "hand_over", "summary": "a proof with a catch"}
{"type": "tool_finished", "id": "toolu_1", "name": "hand_over", "is_error": false,
 "seconds": 0.0, "preview": "Handed over. The smart model answers this message now."}
{"type": "handed_over", "fast": "claude/claude-haiku-5-5", "smart": "claude/claude-opus-5-5",
 "reason": "a proof with a catch"}
{"type": "step_started", "model": "claude/claude-opus-5-5"}
{"type": "text_delta", "text": "..."}
```

Draw it as one line in the transcript, not a tool row: "Handed to Opus 5.5: <reason>" (the
terminal prints "Handed to claude-opus-5-5: <reason>"). In the middle of a turn the fast model's
tool rows come first, and a call it made in the same step as `hand_over` finishes with
`is_error: true` and the preview "Not run: the turn was handed to the smart model.". The answer
header names the model of each step as it does since API 30, so the answer after a hand-over is
headed with the smart model. Fallbacks are today's `model_fallback`; a fast model that keeps
failing falls back to the smart one first.

### History

Stored messages (`GET /v1/sessions/{id}?messages=1`) of an Auto chat:

```json
{"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_1", "name": "hand_over",
  "input": {"reason": "a proof with a catch"}, "summary": "a proof with a catch"}],
 "meta": {"model": "claude/claude-haiku-5-5"}}
{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
  "content": "Handed over. The smart model answers this message now."}]}
{"role": "assistant", "content": [{"type": "text", "text": "Proven."}],
 "meta": {"model": "claude/claude-opus-5-5"}}
{"role": "user", "content": [{"type": "text", "text": "Answer my last message again, yourself. ..."}],
 "meta": {"label": "Ask the smart model instead", "route": "smart", "again": true}}
```

- A `hand_over` call and its result: draw the same line as live (the reason is in `summary`).
- `meta.route` (`smart` or `fast`) on the message that opened a turn the owner overruled: a small
  mark on his message ("to Opus 5.5", "kept fast").
- `meta.again`: the "Ask the smart model instead" message; show its `label` as a small row, not as
  his words (an older app shows the label as his message, which reads fine too).

### Usage

`GET /v1/usage` has `auto` with `week` and `month`, each:

```json
{"turns": 3, "routes": {"fast": 1, "handed": 1, "smart": 1},
 "reasons": {"auto": 2, "again": 1},
 "fast": {"input_tokens": 30, "output_tokens": 13, "cache_read_tokens": 0,
          "cache_write_tokens": 0, "requests": 2},
 "smart": {"input_tokens": 20, "output_tokens": 10, "cache_read_tokens": 0,
           "cache_write_tokens": 0, "requests": 2},
 "handover_cost": {"input_tokens": 20, "output_tokens": 8, "cache_read_tokens": 0,
                   "cache_write_tokens": 0, "requests": 1},
 "median_ms": {"fast": 0, "handed": 1, "smart": 0}}
```

`routes.fast`: messages the fast model answered (the smart model never saw them: what Auto
saved). `handed`: it handed over. `smart`: started on the smart model (`reasons` says why).
`fast` and `smart`: each model role's tokens in Auto turns. `handover_cost`: the fast model's
tokens in turns that went to the smart model anyway (what deciding cost). `median_ms`: a turn's
median time per route (null when none). Spoken turns are not counted. The Usage screen should
show the split (messages and tokens, fast and smart) next to `by_model`; no prices.

### Older apps against this daemon, and the iPhone's fake daemon

- What an older app shows is in "Older apps and older daemons" above; nothing in it breaks.
- `apps/ios/ci/fake_daemon.py` is at API 34 with the shapes above, and
  `tests/test_ios_fake_daemon.py` holds its level equal to the daemon's.

### Built in the apps (desktop app and web UI)

Added while building them: `PATCH /v1/config {"agents": {"<id>": {"auto": true | false | null}}}`
(an agent's Auto was read-only before; the agent form needs it). Decided there:

- A hand-over is drawn as one line whether it came live or from history; a refused one ("Not
  handed over: the person asked ...", `is_error`) is no line, since the "kept fast" mark on the
  message says it. The fast model's tool rows from before a hand-over stay above the line.
- An answer the fast model handed over is headed with the model that wrote its words (the smart
  one), not "fast, answered by smart", so the header and the `fast`/`smart` chip never disagree.
- `/smart` and `/fast` typed in an Auto chat are turned into the switch by the app before
  sending, so the live message reads as the daemon stores it (no command in it, a mark instead).
  Outside an Auto chat the app sends them as typed and the daemon answers.
- Home's usage card for Auto shows only once there has been an Auto message this month; a
  daemon below API 34 has no Auto field, no Auto page in Settings and no Auto choice anywhere.
- `reasons` in `auto_usage` also counts messages the owner kept on the fast model, so the card
  says "overruled by you", not "went to the smart model".
- The session card of an Auto chat says "Model: Auto" with the smart model on the row under it
  (the session's `model`); the fast model shows under "Also used" once it has answered. An
  agent's tile on Home says "Auto" when its new chats start there.
- The switch's chosen segment is styled by `aria-checked` alone. With the white segment's class
  as well, the pointer over it (or a finger that had just tapped it) gave it a dark label on the
  orange ground. At 760 px and narrower the switch is as tall as the chips beside it.
- A model menu never runs past the window's edge: its width is held to the window, and Auto's
  line under its name wraps (at 390 px it ran to the edge).
- The usage card's dots are the dot chart's cells (6px, 3px apart) at any width; on Settings >
  Auto's wide page they had grown to 20px circles.
