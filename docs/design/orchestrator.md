# The orchestrator

Gary's main thread: one standing chat with a page of its own, first on Home and in `gary sessions`. The owner talks to Gary
there. Gary does no work in it: he starts ordinary sessions with an agent, talks to them as the
owner talks to him, reads what they answer and reports. The owner can open any of those sessions
and talk to the agent there directly. It is also the one chat Gary writes in by himself.

It is shown under the agent's own name ("Gary", or `[agents.gary] name`), never renamed by the
titles model, and its title cannot be changed by hand. "Orchestrator" is the word in code and docs.

There is one for each Gary. The other agents in `[agents]` have none.

## What it is made of

An ordinary session (`kind` NULL, Gary's own profile), so everything a chat can do works in it: attachments, approvals, voice mode, compaction, search, the terminal. Which
session it is stands in a table of its own, with when a person last used it and how far it was
compacted while idle. Migrations 23 and 24 add tables and no column:

| Table | Holds |
|---|---|
| `orchestrator` | the one row: `session_id`, `used_at`, `compacted_through` |
| `orchestrator_jobs` | the jobs that deliver into it |
| `orchestrator_queue` | job runs that ended and are not told there yet |
| `orchestrator_sessions` | the sessions it made (24) |
| `orchestrator_outbox` | its messages that wait behind a running turn (24) |
| `orchestrator_reports` | what came back from its sessions and is not told there yet (24) |

No new column on `sessions` or `jobs`, because an older Gary reads those with `SELECT *`. Rolled
back, the chat and the sessions it made are ordinary ones. A job that delivers there is stored with `deliver = 'inbox'`
beside its row in `orchestrator_jobs`, so an older Gary puts its results in the Inbox.

It is made the first time it is needed: when the sessions are listed, when Home writes, or when a
job delivers. Deleting it by hand asks, as for any chat, and a new, empty one takes its place. The
pruning of empty chats leaves it alone.

Its system prompt is the usual one with a part on top of the rest (`orchestrator.prompt` in
`gary/strings.py`): plan, hand each piece to a session, keep the overview, report short, and make up
no routines. The agents it can start follow. A prompt from before that part or the agents changed is
written again at the next start. A fork of it is an ordinary chat without that part.

## Its tools

`sessions`, `jobs`, `todo`, `memory_recall`, `clarify`, `suggest`, `send_file` and `read_file` (what a
session made). No terminal, file writing, browser, computer, web, MCP or `delegate`: those are for the
agents in the sessions. `delegate` stays as it is in every other chat. The list is `ORCHESTRATOR_TOOLS`
in `gary/runtime.py`, cut by `[agents.gary] tools` when that is set.

## Its sessions

One tool with actions, like `jobs`: one schema in each request instead of five, and one place that
checks whose session it is.

| Action | Does |
|---|---|
| `start` | a new session: `agent` (Gary unless said), `title`, `cwd`, first `message` |
| `send` | a further message to one of its own; behind a running turn or a compaction it waits |
| `read` | the state and the latest answers (`last`, 1 to 5, 6000 characters each) of any session |
| `list` | its sessions with their state |
| `stop` | the running turn of one of its own, and what waited to be sent there |

`start` and `send` return at once, as background delegation does. At most 8 of its sessions work at
the same time. It writes in and stops only sessions it made. It may read any the owner points it to.

A session it made is listed as usual, with `made_by: "orchestrator"`. What it writes there is a user
message with `meta.from: "orchestrator"` and no speaker. The agent there is told who writes, and to end
each turn with a short report. A spoken turn may use the tool too: with "Voice may only read" it is
the hand-over, as `delegate` is in other chats.

## Answers come back

When a turn in one of its sessions ends, a report goes in `orchestrator_reports`: which messages the
turn was, how it ended, and who wrote the message it answered. Two seconds later all that wait there
become one turn in the orchestrator (source `sessions`), a `[Gary note]` with each answer. There Gary
follows up, tells the owner, or answers `[SILENT]`.

- **The owner wrote there himself:** the note says so and quotes his words, so the orchestrator does
  not take them for its agent's. A turn the session started itself (a process, its subagents) says
  that too.
- **An approval, a question or a value it needs** stays in the session, on screen and pushed from
  there. The orchestrator is told that the session waits, and cannot answer. One that is answered
  before it is told is no news.
- **A turn the orchestrator stopped** is not reported back to it.
- **The cap** is the one for turns no person started: 10 an hour. Over it, reports wait and go with
  the owner's next message there. They also wait while it is hidden.
- **A restart** loses none. A report leaves the table when the turn that tells it has ended. A turn
  in a session that Gary's stop cut off is reported as cut off, and queued messages are sent. Nothing
  is started again by itself: the orchestrator decides.
- **The turn that tells it fails** (no model answers): the chat is unread, and the reports are in it.

In long-term memory and in dreams the orchestrator's messages stand as its own, never as the user's.
A turn that tells reports is not saved: the sessions saved those answers themselves.

## The right panel

`GET /v1/orchestrator/sessions` gives its sessions, the last active first (`limit`, 50), as
`{waiting, working, idle}`: waiting on the owner, a turn or something queued runs, done. Each is

`{id, title, agent, made_by, state, waiting_on, status, last_activity, queued, unread, unread_error}`

`waiting_on` is `approval`, `question`, `secret` or null. `status` is one line: the approval or
question, the tool that runs, or the first line of the last answer. The orchestrator's `/watch` has the
same shape as `sessions` in `hello`, and sends `orchestrator_sessions` (whole, at most 5 times a second)
when one changes. Streamed text sends nothing.

## His page and the lists

In the desktop app and the web UI (API 38; an older Gary has the chat first in the list instead):

- **"Gary" in the side bar**, under Home, with the number of sessions that wait on the owner. With none,
  the mark of his own chat (below). `#/gary`; an old link to the chat goes there.
- **The page** is the chat without the list of chats: his name at the top with what his sessions need, and
  the panel on the right, as Waiting on you, Working and Idle. "Context" is its second tab. Under 1000
  pixels the panel is a drawer behind a button in the top bar.
- **Cards** instead of tool rows for `start` and `send`, and for what comes back (`sessions_reported`).
  Each opens its session. `read`, `list` and `stop` are tool rows, and so is a call that was refused.
- **A session opened from the page** (`#/gary/<id>`) keeps the panel. Opened from the list of chats it is
  an ordinary chat. Both have a line that says Gary made it, and each message says who wrote it.
- **In the list of chats** his sessions are a group of their own, after Jobs: how many are new, the first
  five, then "N more". A pinned one is in Pinned.

## Outside content and the trust check

- The orchestrator's messages in a session are the agent's words. They have no speaker, so the
  trust check never counts them as permission.
- The owner's words for a session it made are what he typed there and in the orchestrator, as a
  subagent sees its parent's.
- A message the orchestrator writes after outside content is marked `meta.outside`, and the session
  is checked from there on. Its answers then come back as data blocks, and the orchestrator's turn is
  marked the same way. So content cannot lose its mark by passing through a session.
- `sessions` itself is not checked, as `delegate` is not: what matters is what the session does, and
  that is checked there.

## Home

Home's composer sends into it. New chats are started with "New chat" and from the list as before.

- Another agent picked on Home: a new chat with that agent, since the orchestrator is Gary's.
- A model picked on Home (desktop and web): the orchestrator goes on with that model.
- A turn runs there: the message waits in the chat and is sent when the turn ends.
- "Check server" goes there too. "Continue" opens the latest ordinary chat.
- Hidden, or a Gary older than API 37: a new chat, as before.

## When Gary writes first

Two things start a turn there that no person started: news from its sessions (above), and a job that
delivers there has run. A reminder is a one-time job. The second is a turn with source `job`, whose
message is a `[Gary note]` with each result. All runs that wait are told in one turn. The
result is wrapped as untrusted data and the turn is tainted from its start, so nothing a job
printed can act without the trust check (docs/design/security.md). One result is cut at 8000
characters; the whole is on the Jobs page.

In each of them Gary decides. An answer makes the chat unread and is pushed to the phones (its
first line). `[SILENT]`, the marker jobs already use, means the owner does not need to hear of it:
the messages stay in the database for Gary, marked `meta.silent`, the apps draw nothing of them,
and there is no push and no unread mark. A job whose own answer is silent starts no turn at all.
A job with push off is told there without a push.

There are no quiet hours, and no routine ships with Gary. The only cap is the one background
processes have: 10 turns an hour that no person started, for each chat. Over it, a result goes to
the job's chat in the Inbox. It also goes there when the turn that should tell it fails, and a run
that failed is always in the Inbox too.

A result waits in `orchestrator_queue` until its turn starts, so a restart loses none.

## Which jobs deliver there

The owner says it in words: "Put the backup check results in the main thread." Gary changes it
with the `jobs` tool, and says so:

| Action | Does |
|---|---|
| `list` | every job with its id, schedule, delivery and last run |
| `deliver` | sets one job's delivery: `main`, `inbox` or `silent` |
| `add` | makes a prompt job, on a schedule or once (`at`), which is how he makes a reminder |

`add` is there because Gary has no other way: a command he runs cannot open the database in the
sandbox, so `gary jobs add` fails for him. A job he makes is an `agent` job. Its prompt never
counts as the owner's words, so its side effects are refused when nobody is there.

The tool is Gary's own, in a chat. A job's run, a subagent and the other agents cannot use it, and
it is gone while the orchestrator is hidden. In the desktop app and the web UI the Jobs page can
set it too, and `gary jobs add --main` in the terminal. The iPhone shows where a job delivers.
Jobs made before keep their delivery.

## Hidden

`[orchestrator] enabled = false`, or the switch in Settings (General, and Features). It is in no
list and not on Home, whose composer starts a new chat. Nothing is pushed from it, approvals
included. Its jobs deliver to the Inbox, without a push. Nothing is deleted, and turned on again
it is back as it was, jobs included.

## Compacted while idle

It never ends, so it grows. Every 30 seconds the daemon looks, and compacts it in the background
with the ordinary summary compaction when all of this holds:

- its context is at or over `compact_at` (200,000 tokens; 0 is never)
- nobody has used it for `idle_minutes` (10): a message, or opening it in an app
- nothing runs or waits in it: a turn, a compaction, a report, a job's result
- something was said since it was last compacted this way

The last is stored (`compacted_through`), also after a compaction that failed or could not make it
smaller: the same messages would give the same answer. One that a restart cut off is not stored,
and is due again after the start. A message sent while it compacts waits for it, as with Compact
in the apps, and they show the same notice. The compaction inside a turn, at `[compression]
threshold`, is as in any chat.

After it, the next turn writes the system prompt again, with today's date, tools, skills and
lessons. In other chats the prompt is frozen for the provider's cache; here the summary has broken
the cache already, and the chat would otherwise keep its first day's prompt for good.

## Finished, not seen yet

Every chat in the lists says when something in it waits to be seen, the orchestrator and its
sessions too:

- **Unread:** a turn there ended, with an answer or an error, after the owner last had the chat on
  screen, on any device. An app says so with `POST /v1/sessions/{id}/seen`, and only while the chat
  is open in a window or app that is in front. Writing in the chat, and a turn followed to its end in
  the terminal, count too.
- **Not unread:** a turn someone stopped, `[SILENT]`, and the sessions of subagents and dreams.
- **An error:** the unseen turn failed, a job's run failed, or a restart cut the turn off.
- A message through Telegram or Discord leaves the chat unread: Gary cannot know who read it there.

It is in `session_ends` (migration 25: `session_id`, `ended_at`, `error`, `stopped_at`), beside
`sessions.seen_at`, which every Gary has. The table starts empty, so no chat from before an upgrade is
unread. An older Gary leaves it alone.

The mark at the left of a row shows the first of these that holds, each with a label for a screen
reader: waits on the owner (accent), works (the running mark), finished with an error (red), finished
(green, the title in a stronger weight). A job's chat has the same marks.

## For the apps

API 39:

- `unread`, `unread_error` (booleans) and `waiting_on` (`"approval"`, `"question"` or null) on every
  session, in the list, a search and by itself. A value it needs is a `question` here
- `unread` and `unread_error` in the panel's entries; it is sent again when one is seen. The panel's
  own `waiting_on` keeps `secret`
- `text` on each of `sessions_reported.sessions`: the answer as one line of plain text, at most 200
  characters. For one that waits: what it waits for. For a failed turn without an answer: the error.
  It can be empty
- the stored user message of that turn has the same list in `meta`, so the cards are drawn again:

```json
{"role": "user",
 "content": [{"type": "text", "text": "[Gary note] Your sessions reported: ..."}],
 "meta": {"sessions_reported": [
   {"session": "20261222-101500-a1b2c3", "title": "Fix the nightly backup", "agent": "Gary",
    "kind": "ended", "state": "done", "by": "orchestrator",
    "text": "Works again. The full run went through: 14 folders in 6 minutes."}]}}
```

  `meta` may also have `silent` and `outside`. `kind`: `ended`, `waits`, `restarted`. `state`: `done`,
  `failed`, `stopped`, or `waits`. `agent` is the agent's name. Turns stored before API 39 have none
- `inbox_unread` counts job chats only, as before. No new push

API 38:

- `made_by` on every session: `orchestrator`, `owner`, `job` or `subagent`
- `meta.from: "orchestrator"` on its messages in a session
- the panel and its live events, above
- a turn it starts in a session has source `orchestrator` and the first event `from_orchestrator`
  {`name`, `text`}
- a turn its sessions start in it has source `sessions` and the first event `sessions_reported`
  {`sessions`: [{`session`, `title`, `agent`, `kind`, `state`, `by`, `text`}]}; `kind` is `ended`, `waits` or
  `restarted`, `by` is `orchestrator`, `owner` or `gary`
- `POST .../title` on it answers 409

An older app shows its messages as the owner's and its sessions as ordinary chats.

API 37:


- `orchestrator: true` on that session, first in `GET /v1/sessions`
- `POST /v1/orchestrator`: the session, made when needed; 409 while hidden
- `orchestrator` {`enabled`, `compact_at`, `idle_minutes`} in `GET` and `PATCH /v1/config`
- `deliver: "main"` on a job
- the event `jobs_reported` {`jobs`: [{`job`, `run`, `status`, `text`}]} first in a job's turn
- the event `turn_silent` before `stream_end`, and `meta.silent` on that turn's stored messages
- `unread` on it until `POST /v1/sessions/{id}/seen`

To an older app it is an ordinary chat. A silent turn shows there as "[SILENT]".

In the terminal, `gary chat` shows its calls with the session's id, which sessions reported, and "Gary
(main thread) >" over what it wrote in a session. `gary sessions` marks its sessions "[by Gary]".

Code: `gary/orchestrator.py`, `gary/orchestration.py`, `gary/tools/sessions.py`, `gary/tools/jobs.py`,
and in `apps/desktop/src` `screens/Gary.tsx`, `components/Made.tsx`, `lib/made.ts` and `lib/marks.ts`.
Tests: `tests/test_orchestrator.py`, `tests/test_orchestration.py`, `tests/test_unread.py`,
`apps/desktop/e2e/orchestrator.spec.ts`, `apps/desktop/e2e/gary.spec.ts`, `apps/ios/GaryTests/OrchestratorTests.swift`.
