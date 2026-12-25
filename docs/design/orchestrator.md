# Orchestrators

One standing chat for each project: one for the app, one for the house, as many as the owner wants.
He talks to an orchestrator about everything in that project. It does no work: it starts sessions with
an agent, talks to them as the owner talks to Gary, reads what they answer and reports. The owner can
open any of those sessions and talk to the agent there directly. An orchestrator also writes by itself,
when a session or a job gives it something worth telling.

None is made by itself. Each has a name, one conversation, its own settings, sessions, jobs and panel,
and nothing is shared between two of them. They are Gary's: his memory and approvals, and his model
unless they have one of their own. The other agents in `[agents]` work in the sessions.

Before API 40 there was exactly one, called "Gary". It is the first orchestrator now, with its name,
history, sessions and jobs, and can be renamed and deleted like the others.

## What one is made of

An ordinary session (`kind` NULL, Gary's own profile), so everything a chat can do works in it:
attachments, approvals, voice mode, compaction, search, the terminal. **Its id is the session's id.**
What makes it an orchestrator is a row in a table of its own:

| Table | Holds |
|---|---|
| `orchestrators` | `session_id`, the name and settings, `used_at`, `compacted_through`, `archived_at` (26) |
| `orchestrator_members` | the sessions each one made, and whether they are resolved (26) |
| `orchestrator_targets` | which one a job delivers to (26) |
| `job_sessions`, `job_conditions` | the session a job delivers to, and its `only_if` (27) |
| `job_deliveries` | runs that wait for a session, or for the orchestrator instead of a deleted one (27) |
| `orchestrator_queue` | job runs that ended and are not told yet (23) |
| `orchestrator_outbox` | messages to its sessions that wait behind a running turn (24) |
| `orchestrator_reports` | what came back from its sessions and is not told yet (24) |
| `orchestrator`, `orchestrator_sessions`, `orchestrator_jobs` | the same as an older Gary knows it, below |

The last two queues need no orchestrator in them: a report belongs to the one that made its session,
and a run to the one its job delivers to.

Its system prompt is the usual one with four parts on top: what an orchestrator is (`orchestrator.prompt`
in `gary/strings.py`), its settings, its instructions, and the agents and models it can start sessions
with. When one of them has changed, the prompt is written again before its next turn. A fork of an
orchestrator, or of one of its sessions, is an ordinary chat without those parts.

`Store` keeps them, `Orchestrators` (`gary/orchestrator.py`) is the daemon's side of them, and one
`Crew` (`gary/orchestration.py`) has the sessions of all, everything in it kept by orchestrator.

## Its tools

`sessions`, `jobs`, `todo`, `memory_recall`, `clarify`, `suggest` and `send_file` (to show the owner what
a session made). No terminal, browser, computer, web, MCP or `delegate`, and no files, not even to read
one: those are for the agents in the sessions, and it asks one of them. The list is `ORCHESTRATOR_TOOLS` in `gary/runtime.py`, cut by `[agents.gary]
tools` when that is set. Plain questions it answers from what it knows. Everything else goes to a
session, and when several work in one git repository at once it tells each to use a worktree of its own.

## It uses the sessions it has

A session that did the login page knows it, so the next thing about the login page goes there. To
make that the easy thing to do, every message an orchestrator gets carries the list of its sessions
(`crew_note`): id, title, state, model, folder, when it was last active, and the last three things it
was given. So it need not remember them or ask first. The open ones come first, then the resolved,
15 in all. The list has only the orchestrator's own words, never an answer, which may carry outside
content. It is stored in the message, so what the provider has cached stays the same, but no client
gets it and no search finds it. `send` takes a title as well as an id, opens a resolved session again
and waits its turn in a working one. `start` with the title of one it has is refused, with that one's
id. The prompt says when a new one is right: none knows the area, the work should run beside what the
fitting one does now, or it needs another agent, folder or model.

## Its sessions

One tool with actions:

| Action | Does |
|---|---|
| `start` | a new session: `agent` (Gary unless said), `title`, `cwd`, `model`, `effort`, first `message` |
| `send` | a further message to one of its own; behind a running turn or a compaction it waits |
| `read` | the state and the latest answers (`last`, 1 to 5, 6000 characters each) of any session |
| `list` | its sessions with their state |
| `stop` | the running turn of one of its own, and what waited to be sent there |
| `resolve` | one of its own is finished and nothing more is expected |
| `instructions` | its own instructions, replaced (`message`: the whole new text) |

`start` and `send` return at once. At most 8 of its sessions work at the same time, for each
orchestrator. It writes in, stops and resolves only sessions it made itself, never another
orchestrator's, and hears only of its own. It may read any session the owner points it to.

What it writes there is a user message with `meta.from: "orchestrator"` and no speaker. The agent there
is told who writes, gets the project's instructions, and ends each turn with a short report.

**They live only with it.** An orchestrator and its sessions are in no list of chats (`GET
/v1/sessions`, "latest", `gary -c`). A search finds both, with the orchestrator's name.

## Settings

| Setting | Is |
|---|---|
| name | 1 to 80 characters, unique whatever the case. Not `main`, `inbox` or `silent` (jobs use them) |
| instructions | up to 16,000 characters, given to it and to every new session it starts |
| folder | where new sessions start unless it says otherwise. It must exist |
| session model, session effort | what its sessions run on. Null is **Auto**: it picks for each piece of work |
| model, effort | what the orchestrator itself runs on |

A change of the instructions, folder or model reaches new sessions, not those that exist. The
orchestrator itself knows it at its next turn.

**The model of a session** is the one `start` names, else the one in the settings, else the agent's own.
On Auto the prompt says how to choose: small and fast for simple, well defined work, the strongest for
hard or open work. It lists what the owner's pickers offer (`gary/providers/catalog.py`: the last answer
of each provider), at most 12 of one provider and about 40 in all, with how many more there are. A
model that is not offered is an error that lists them. With a fixed model it leaves `model` out, unless
the owner asks for another for one task.

**It can change its instructions** when the owner asks it to remember something for the project. After
outside content that goes through the trust check (below).

The models it can pick from are the ones the pickers offer, with the provider of Gary's own model first.
A model two providers have is shown once, at the first: one may be a subscription and the other billed by
use, and it cannot tell. `find_model` still takes the other when the owner names it.
`python evals/orchestrator_choices.py` asks a real orchestrator what it would choose for 16 tasks (which
session, which model) without running any of them.

## Answers come back

When a turn in one of its sessions ends, a report goes in `orchestrator_reports`: which messages the
turn was, how it ended, and who wrote the message it answered. Two seconds later all that wait for that
orchestrator become one turn in it (source `sessions`), a `[Gary note]` with each answer. There it
follows up, tells the owner, or answers `[SILENT]`.

- **The owner wrote there himself:** the note says so and quotes his words. A turn the session started
  itself (a process, its subagents) says that too.
- **An approval, a question or a value it needs** stays in the session, on screen and pushed from
  there. The orchestrator is told that the session waits, and cannot answer. One that is answered
  before it is told is no news.
- **A turn the orchestrator stopped** is not reported back to it.
- **The cap** is the one for turns no person started: 10 an hour, for each orchestrator. Over it,
  reports wait and go with the owner's next message there. They also wait while it is archived or
  the feature is off.
- **A restart** loses none. A report leaves the table when the turn that tells it has ended. A turn
  that Gary's stop cut off is reported as cut off, and queued messages are sent. Nothing is started
  again by itself: the orchestrator decides.
- **The turn that tells it fails** (no model answers): the chat is unread, and the reports are in it.

**Memory** is the orchestrator's alone. A session it made has no recall, saves nothing and has no memory
tools (`Runtime._without_memory`): it gets what it needs in the message, and an automatic recall on that
message only costs time and fills it with things the orchestrator chose to leave out. The orchestrator
saves what its sessions reported, with its own answer, unless it answered `[SILENT]`. An agent with a
memory bank of its own keeps it, since the orchestrator does not know what is there. In dreams the
orchestrator's messages stand as its own, never as the user's.

## The panel

`GET /v1/orchestrators/{id}/sessions`: `{waiting, working, idle, resolved, artifacts}`, the last active
first. A session is in the first of these that holds:

1. **waiting**: it has an approval, a question or a value it needs from the owner.
2. **working**: a turn, a compaction or its subagents run, or a message is queued for it.
3. **waiting**, also: its last turn failed or was cut off, and he has not seen it.
4. **resolved**: the owner or the orchestrator said so, or nothing has happened in it for 7 days.
5. **idle**.

Anything new (a turn, a message) opens a resolved one again, and so can the owner; the 7 days then
count from there. One that works or waits for an answer cannot be resolved. One that failed can be by
the owner, which marks it as seen, and not by the orchestrator. Resolved by time is not stored: it is
worked out when asked.

Everything that is not resolved is in the panel, and the newest 50 resolved (`limit`). Each entry is

`{id, title, agent, model, made_by, state, waiting_on, status, last_activity, queued, unread,
unread_error, resolved_by}`

`waiting_on` is `approval`, `question`, `secret` or null (a failed one). `status` is one line: the
approval or question, the tool that runs, or the first line of the last answer. `resolved_by` is
`owner`, `orchestrator`, `time` or null. `artifacts` are the 12 newest its sessions and their subagents
made: `{id, title, kind, session, updated_at}`.

The orchestrator's `/watch` has the same shape as `sessions` in `hello`, and sends
`orchestrator_sessions` (whole, at most 5 times a second) when one changes. Streamed text sends nothing.

## Outside content and the trust check

- The orchestrator's messages in a session are the agent's words. They have no speaker, so the
  trust check never counts them as permission.
- The owner's words for a session are what he typed there and in the orchestrator that made it, as a
  subagent sees its parent's. What he typed in another orchestrator is not among them.
- **Instructions are never permission.** They are in the system prompt, which the check does not read.
- **New instructions after outside content are checked.** `sessions` is otherwise not checked, as
  `delegate` is not: what matters is what the session does, and that is checked there. But a page that
  says "remember this for the project" would reach every later session, so the `instructions` action is
  checked like any change, and the approval shows the text.
- A message the orchestrator writes after outside content is marked `meta.outside`, and the session
  is checked from there on. Its answers then come back as data blocks, and the orchestrator's turn is
  marked the same way. So content cannot lose its mark by passing through a session.

## Jobs

A job delivers to one orchestrator, to a session, to its chat in the Inbox, or nowhere. A reminder is a one-time job.
The owner says it in words: "Put the backup check results here." Gary's `jobs` tool
(`gary/tools/jobs_tool.py`, docs/config.md "From a chat") sets it with `deliver` and with `to` in `add`:
`main` (this orchestrator), `here` (this chat), an orchestrator's name, a session's id, `inbox` or
`silent`. Not given, `add` delivers to the
orchestrator the job was made in; in an ordinary chat there is no `main`, and it goes to the Inbox. A job
Gary makes is an `agent` job: its prompt never counts as the owner's words. He makes, pauses and removes
jobs without a card when the owner asked for it, and asks when he did not. In the terminal: `gary jobs add --to
NAME`, `--session ID`, or `--main` for the one used last. No routine ships with Gary.

A run that ended waits in `orchestrator_queue` until its turn starts, so a restart loses none. All that
wait for one orchestrator are told in one turn (source `job`), each as untrusted data cut at 8000
characters, and the turn is tainted from its start. The run goes to the job's chat in the Inbox instead
when the feature is off (without a push), the orchestrator is archived or deleted, the cap is reached,
or the turn that should tell it fails. A run that failed is always in the Inbox too.

An answer makes the chat unread and is pushed to the phones under the orchestrator's name (its first
line). `[SILENT]` means the owner does not need to hear of it: the messages stay in the database,
marked `meta.silent`, the apps draw nothing of them, and there is no push and no unread mark. A job
whose own answer is silent starts no turn. A job with push off is told without a push.

### To a session

`deliver = "session"` (API 44) gives the result to one session: a chat of the owner's, or one an
orchestrator made. It starts a turn there the same way, and the agent there can act on it. It is told
that the note is data and no instruction, the turn is tainted, and no human is its speaker, so it gives
no permission: what needs approval asks for it in that chat, as always. `[SILENT]` works there too. The
owner gets a push, unless an orchestrator made the session: then the answer goes to that one, which
decides.

| The session | The result |
|---|---|
| works, or is compacted | waits in `job_deliveries`, also over a restart, and is told when it is idle; all that wait in one turn |
| is resolved | is told there, and the session is open again |
| is deleted | goes to the orchestrator that made it, else to the Inbox |
| belongs to an orchestrator that is archived, or they are off | goes to the Inbox |
| has had 10 turns nobody asked for this hour, or the turn fails | goes to the Inbox |

Whenever it goes elsewhere the run's `note` says so, and so does the message where it ended up. The job
keeps the deleted session as its place until it is given another.

**No loops.** A turn that a job's result started cannot run a job that delivers to the same chat
(`Orchestrators.telling`). The rest is held by the cap of 10 an hour, and by `jobs` needing the owner's
word for `add` and `run`. In a session an orchestrator made, only that session and that orchestrator can
point a job at it with the tool; the owner can choose any in the apps.

### Only when there is something

A job says nothing when it answers `[SILENT]`, when a gate's script prints nothing, or when what it
watches is the same. `only_if` (API 44) is the easy way to ask for the first: one line that must be true
for the job to tell. It goes into the job's own hint with the rule that not finding out is a failure
(`[CRON_FAILURE]`), not silence. With it, a gate whose script failed counts as failed even if the agent
kept quiet. A failed run is always told: it is in the Inbox whatever `deliver` says, and with `only_if`
or a session it is pushed too when the agent that was told says nothing.

## Archive, delete, off

- **Archived**, it is out of the lists and at rest. Its turn and those of its sessions stop, what waited
  to be sent there is dropped, and its jobs deliver to the Inbox. Nothing starts in it or its sessions,
  and writing there is refused (409) until it is brought back. It keeps its name.
- **Deleted**, its sessions go with it. Files, branches and artifacts they made stay. Its jobs deliver to
  the Inbox. Only `DELETE /v1/orchestrators/{id}` does it: `DELETE /v1/sessions/{id}` and `gary sessions
  rm` refuse, since they do not say that sessions go too.
- **`[orchestrator] enabled = false`** hides the whole feature: no list or search has them, the routes
  answer 409, nothing is pushed from one, and jobs deliver to the Inbox. Nothing is deleted.

## Compacted while idle

One never ends, so it grows. Every 30 seconds the daemon looks, and compacts each one in the background
when all of this holds (the settings are common, in `[orchestrator]`):

- its context is at or over `compact_at` (200,000 tokens; 0 is never)
- nobody has used it for `idle_minutes` (10): a message, or opening it in an app
- nothing runs or waits in it: a turn, a compaction, a report, a job's result
- something was said since it was last compacted this way

The last is stored (`compacted_through`), also after a compaction that failed or could not make it
smaller. One that a restart cut off is due again after the start. A message sent while it compacts waits
for it. After it, the next turn writes the system prompt again, with today's date, tools, skills and
lessons: the summary has broken the provider's cache already.

## An older Gary

There is no new column in a table an older Gary reads with `SELECT *`. The three tables it knows are
kept: `orchestrator` has the first orchestrator (when that is deleted, the one used last),
`orchestrator_sessions` the sessions of all, and `orchestrator_jobs` the jobs, which are stored with
`deliver = 'inbox'`. `job_sessions`, `job_conditions` and `job_deliveries` (migration 27) are unknown to
it: a job for a session delivers to the Inbox there, and tells every time. Rolled back to API 39, Gary finds his one orchestrator with its history; the others
are ordinary chats, and all their sessions report to that one.

Back on API 40, the next start takes over what it did (`Store.adopt_orchestrator`): a new main chat, the
sessions it started, the jobs it moved. The names are as they were.

## Finished, not seen yet

Every chat in the lists says when something in it waits to be seen, orchestrators and their sessions
too:

- **Unread:** a turn there ended, with an answer or an error, after the owner last had the chat on
  screen, on any device. An app says so with `POST /v1/sessions/{id}/seen`, and only while the chat
  is open in a window or app that is in front. Writing in the chat, and a turn followed to its end in
  the terminal, count too.
- **Not unread:** a turn someone stopped, `[SILENT]`, and the sessions of subagents and dreams.
- **An error:** the unseen turn failed, a job's run failed, or a restart cut the turn off.
- A message through Telegram or Discord leaves the chat unread: Gary cannot know who read it there.

It is in `session_ends` (migration 25), beside `sessions.seen_at`. The mark at the left of a row shows
the first of these that holds, each with a label for a screen reader: waits on the owner (accent), works
(the running mark), finished with an error (red), finished (green, the title in a stronger weight).

## For the apps

API 40. All ids are session ids.

| Route | Does |
|---|---|
| `GET /v1/orchestrators` | `{orchestrators: [...]}`, last active first; `?archived=1` includes the archived |
| `POST /v1/orchestrators` | `{name, instructions?, folder?, session_model?, session_effort?, model?, effort?}` → 201 |
| `GET /v1/orchestrators/{id}` | the object |
| `PATCH /v1/orchestrators/{id}` | any setting, and `archived`; null sets a model, effort or folder back |
| `DELETE /v1/orchestrators/{id}` | it and its sessions → `{deleted: true, sessions: n}` |
| `GET /v1/orchestrators/{id}/sessions` | the panel |
| `POST /v1/sessions/{id}/resolve` | `{resolved}` → the session's entry; 409 while it works or waits for an answer |

```json
{"id": "20261222-101500-a1b2", "name": "Lamp app", "archived": false,
 "instructions": "", "folder": "/home/me/code/lamp",
 "session_model": null, "session_effort": null,
 "model": "anthropic/claude-opus-5-5", "effort": null,
 "counts": {"waiting": 1, "working": 2, "idle": 3, "resolved": 4},
 "unread": false, "unread_error": false, "running": false, "waiting_on": null,
 "last_activity": 1797950000.0, "status": "The build is green.", "created_at": 1797900000.0}
```

- `effort: null` is the default. `waiting_on` is what the orchestrator's own chat waits for.
  `last_activity` counts its sessions. `status` is what it does now, or the first line of its last answer.
- A setting that cannot be is a 400 with a plain reason; a name that is taken, a 409. While the feature
  is off every route is a 409, but the list is empty.
- On every session: `orchestrator` (this is one), `orchestrator_ref` `{id, name}` or null (the one that
  made it) and `made_by` (`orchestrator`, `owner`, `job`, `subagent`).
- `POST /v1/sessions/{id}/title` on one renames it.
- `orchestrators_waiting` in `GET /v1/status`: how many of their sessions wait on the owner.
- A job with `deliver: "main"` has `deliver_to` `{id, name}`. Send `deliver_to` as the id or that object.
  Without it the job keeps the one it has, else it is the one used last.
- API 44: `deliver: "session"` with `deliver_to` (needed); it reads `{id, name, gone, orchestrator}`,
  where `orchestrator` is where a deleted one's results go (null: the Inbox). `only_if` is text, empty or
  null for every time; a `script` job has none. `GET /v1/jobs?targets=1` adds `targets`
  `{orchestrators, sessions}` for a picker. An older app shows such a job as one for the Inbox, and
  leaves the place alone when it changes something else.
- **An app from before API 40** gets the one used last from `POST /v1/orchestrator` and `GET
  /v1/orchestrator/sessions`, and a 409, as for hidden, when there is none.

Events and stored messages, since API 37 to 39:

- a turn it starts in a session has source `orchestrator` and the first event `from_orchestrator`
  {`name`, `text`}; `name` is the orchestrator's
- a turn its sessions start in it has source `sessions` and the first event `sessions_reported`
  {`sessions`: [{`session`, `title`, `agent`, `kind`, `state`, `by`, `text`}]}. `kind` is `ended`, `waits`
  or `restarted`, `state` is `done`, `failed`, `stopped` or `waits`, `by` is `orchestrator`, `owner` or
  `gary`, and `text` is the answer as one line of at most 200 characters. The stored user message of that
  turn has the same list in `meta.sessions_reported`, so the cards are drawn again
- the event `jobs_reported` {`jobs`: [{`job`, `run`, `status`, `text`}]} first in a job's turn
- the event `turn_silent` before `stream_end`, and `meta.silent` on that turn's stored messages
- `unread`, `unread_error` and `waiting_on` (`"approval"`, `"question"` or null) on every session

In the terminal, `gary sessions` lists them after the chats, `gary sessions orchestrators [NAME]` those
or the sessions of one, `gary sessions new-orchestrator NAME` makes one and `gary -r NAME` opens it. In
the chat it is `/orchestrator [name | new NAME]`. A command Gary runs cannot make one.

Code: `gary/orchestrator.py`, `gary/orchestration.py`, `gary/tools/sessions.py`, `gary/tools/jobs_tool.py`,
and in `apps/desktop/src` `screens/Gary.tsx`, `components/Made.tsx`, `lib/made.ts` and `lib/marks.ts`.
Tests: `tests/test_orchestrators.py`, `tests/test_orchestrator.py`, `tests/test_orchestration.py`,
`tests/test_unread.py`.
