# Learning: design (harness round 3)

Gary learns in two ways: **live**, when the user corrects it or it finds out it was wrong, and by
**dreaming**, an unattended pass over the day's sessions at night that tidies lessons, skills and
memory. The rule: no report, no notification, no push, no chat or channel message and
no banner about learning, ever. Every change lands in a **learning log** he opens when he wants,
where he can correct it. Written before the code; where building proved a part wrong, the part
was changed here in the same commit as the fix.

Where things go, by how they are used:

- **Rules** (short "do it this way" lines) go to a capped list that is always in the prompt of
  new sessions. Similarity recall would miss a rule at the moment it applies.
- **Procedures** go to skills (`skill_manage`, round 2).
- **Facts** about the user and his systems go to the memory bank.

## Guards against learning nonsense

- Every lesson carries its evidence: the session and the message that taught it. Merged lessons
  keep the evidence of all of them.
- The `learn` tool refuses one-off wishes by its description, refuses text over 300 characters,
  takes at most 3 new lessons per session, and a rule that is already there (same words after
  normalising, or a close match) is counted as used instead of added again.
- A lesson knows how often it was in a prompt (`times_shown`) and how often it was seen to apply
  (`times_used`, counted by dreaming and by a repeated `learn`). Dreaming retires lessons that
  were shown in many sessions and never used, and lessons that later sessions contradict.
- The prompt holds at most `max_rules` (12) rules and `max_chars` (2000) characters; over that,
  the oldest unused rules are left out first.
- What the owner decided wins: a lesson they edited, retired or brought back is **locked**. Dreaming
  cannot change, merge or retire it (the tools refuse, in code, not only in the prompt), and it
  is told about lessons he retired so it does not add them again.

## Data model (migration 9)

`lessons`:

| column | |
|---|---|
| id | integer, shown as `#12` |
| agent | the agent id (`gary`, `merlin`): a lesson belongs to one agent |
| text | the rule, at most 300 characters |
| kind | `rule` (the only kind for now) |
| source | `live` or `dreaming` |
| session_id, message_id | the evidence: the session and the user message that taught it |
| evidence | JSON list of more `{session_id, message_id}` (from merges) |
| created_at, updated_at | |
| times_shown, times_used, last_used_at | see the guards |
| status | `active`, `retired`, or `edited` (active, with text the owner wrote) |
| locked | 1 when the owner edited, retired or brought it back |

`learning_log`, one row per change:

| column | |
|---|---|
| id, at | |
| agent | whose lesson, bank or session it was |
| source | `live`, `dreaming` or `you` (The owner's own edits are logged too, so they can be undone) |
| action | `lesson_added`, `lesson_changed`, `lesson_merged`, `lesson_retired`, `lesson_restored`, `skill_created`, `skill_patched`, `skill_file`, `memory_changed`, `memory_merged`, `memory_deleted`, `undo` |
| target | lesson ids, a skill name, or memory ids, as text for the list |
| before, after | JSON snapshots: lessons `[{id, text, status}]`, a skill file `{name, file, content}`, memories `{bank, items: [{id, text, state}]}` |
| session_id | the evidence session |
| dream_id | the dream that made it |
| note | why, in the agent's words (one line) |
| undo | `yes`, `partial` (memory: see below) or `no` |
| undone_at, undone_by | set when undone; `undone_by` is the `undo` entry |

`dreams`: id, agent, started_at, finished_at, status (`running`, `done`, `partial`, `skipped`,
`failed`, `busy`), since and until (the window of messages read), sessions read, requests,
tokens, the dream's own session id (its transcript), summary (its last answer), error.

`sessions` gets `kind` (NULL for chats, `dream` for a dream's own session, which is left out of
every list, search and `-c`, like subagents) and `lessons` (JSON ids of the lessons in its
prompt). `skill_changes` on the session stays (the chat UIs show it); the log is the full record.

## Prompt placement and cap

At session start, after the skill, memory and MCP indexes and the agent's persona, before project
instructions:

    ## Lessons learned
    Rules from earlier corrections. Follow them unless the user says otherwise now.
    - [#3] Dates in notes are written DD.MM.YYYY.

Chosen by: locked and edited first, then most used, then most recently used or added; stopped at
12 rules or 2000 characters; printed in id order. The ids of what went in are stored on the
session (`sessions.lessons`) and `times_shown` goes up for top-level sessions. The system prompt
never changes mid-session, so a lesson learned now holds from the next session on; in the
session where the correction happened, the correction itself is in the context anyway.

One line in `BASE` says when to call `learn`. The tool description says the rest: rules only,
procedures in skills, facts in memory, no one-off wishes. Subagents do not get `learn` (nobody
corrects them); they do get the lessons in their prompt.

## Live capture (`learn`)

`learn {rule, why?}`. Evidence: the session and its latest user message (the correction). The
lesson belongs to the session's agent. Result: "Saved lesson #4" or "Already known as #3
(counted as used)". It writes one log entry (`live`, `lesson_added`). Off with
`[learning] live = false` (the tool is then not offered, and the `BASE` line about it is left
out). No event of its own: the tool row in the transcript says what was saved, like any other
tool row (desktop and web group it as "saved 1 lesson").

Prompt cost (measured on the eval config, memory off): the system prompt went from 1364 to 1513
characters (the `learn` line) and the tool list from 13 tools and 8710 characters to 14 tools and
9442 characters, about 220 tokens more per request. The lessons themselves add the 98-character
header plus at most `max_chars` (2000) when there are any.

`skill_manage` calls (live, from any session) also write a log entry with the file before and
after.

## Dreaming

**When.** `[learning] dream = true` and `dream_at = "03:30"` (local time) by default; a switch
and the time in Settings > Learning. The daemon checks once a minute; after a restart it plans
the next 03:30 from now (a missed night is skipped, like jobs). `gary dream [--agent X]` and the
"Dream now" button run it at once. One agent after another, each over its own sessions.

**Window.** Messages after the last finished dream's `until` (the first dream reads at most the
last 7 days) up to now minus 10 minutes. Only top-level chat and job sessions of that agent,
never subagents or dreams. A session with a turn running in the daemon is left for next time.
No such messages: the dream is recorded as `skipped` and stops before any model request.

**The agent.** An unattended `Agent` with its own system prompt (set on its hidden session before
the first turn, so the normal prompt is never built) and only the dream tools below. One turn:
the user message is a digest of the sessions (per session: title, date, the lessons that were in
its prompt, then the user's words, the agent's words and one line per tool call with its error if
it failed; 6k characters per session, 40k in all; sessions over that are listed and read with
`read_session`). Its last answer is the dream's summary, kept on the dream row, shown in the log
screen and nowhere else.

**Tools** (all scoped to the dreaming agent; an id of another agent's lesson is "not found"):

- `read_session {id, offset?}`: more of a session in the window (read only).
- `lesson_add {text, session_id, message_id?, why}`: evidence must be a session of this agent.
  Same dedupe as `learn`. At most 5 per dream.
- `lesson_change {id, text, why}`, `lesson_merge {ids, text, why}` (the first id keeps the new
  text and all evidence, the rest are retired), `lesson_retire {id, why}`: refused on locked
  lessons.
- `lesson_used {ids, session_id}`: these lessons applied in that session (`times_used`).
- `skill_view` and `skill_manage` (create, patch, write_file, logged like live ones; the
  evidence link of a dream's skill change is the dream's own session, whose transcript says
  why). At most 3 skill changes per dream.
- Only when the agent's memory bank is up: `memory_list {query?, session_id?}` (facts with ids,
  newest first; `session_id` gives the facts saved from that session), `memory_merge {keep,
  drop, text?, why}` (the kept fact gets the merged text, the others are invalidated),
  `memory_delete {id, why}` (invalidated). Only world and experience facts (observations are the
  engine's own). At most 20 memory changes per dream. The client is the agent's own bank and no
  other: `Runtime.agent_for(agent).memory`.

**Budget and model.** `dream_model` (unset: the agent's own model), `dream_requests = 30` (the
step limit of the turn) and `dream_tokens = 300000` (input plus output, counted from each step's
usage; past it the turn is stopped and the dream is `partial`). The window still moves on after
a `partial` dream, so a backlog cannot make every night hit the limit on the same sessions.

**Locks.** A file lock per agent (`$GARY_HOME/learning/dream-<agent>.lock`, `flock`), so the
daemon's nightly dream and a `gary dream` in a terminal never run for the same agent at once; the
second says "busy" and does nothing.

## The learning log and undo

`GET /v1/learning?agent=` gives the lessons (active first, then retired), which ids the next
session's prompt would hold, the cap, the last 50 log entries, the last dreams and the next
dream time. Undo works on one entry:

| entry | undo |
|---|---|
| lesson added | retires it (locked, so dreaming does not add it back) |
| lesson changed, merged, retired, restored | puts the lessons back as `before` |
| skill created | moves the folder to `$GARY_HOME/learning/undone/` (not deleted) |
| skill patched, file written | writes the file as it was (removes a file that was new) |
| memory changed | writes the old text back (the engine embeds it and remakes observations) |
| memory deleted or merged | `partial`: the facts are made valid again if the engine still has them in its archive, the old text is written back; observations made from them are made again by the engine, and links pruned when it was invalidated may not all come back. The entry says so. |
| undo | no (undo the original entry's effect by editing) |

An entry can be undone only while what it changed still looks as it left it (the lesson text and
status equal `after`, the skill file equals `after`): otherwise a later change would be lost, and
the answer says which entry to undo first or to edit by hand. Undoing writes an `undo` entry and
marks the original as undone. An undo by the owner locks the lessons it touched.

The owner's own edits (`source = you`): edit text (status `edited`, locked), retire (locked), bring
back (status `active`, or `edited` if he had edited it, locked). Each is a log entry he can undo.

## Surfaces

- **API level 9.** `GET /v1/learning?agent=`, `GET /v1/learning/log?agent=&before=&limit=`,
  `PATCH /v1/learning/lessons/{id}` `{text}` or `{status: active|retired}`,
  `POST /v1/learning/log/{id}/undo`, `POST /v1/learning/dream` `{agent}` (202, or 409 when one
  runs). `GET/PATCH /v1/config` gets `learning: {live, dream, dream_at, dream_model}`.
- **Desktop and web:** a Learning screen in the rail (agent picker; "Rules in the prompt" with
  edit, retire and bring back; a "Retired" group; the log newest first with before and after,
  the evidence session as a link, Undo or why it cannot be undone; last and next dream and a
  "Dream now" button). The web UI may edit and undo here: these change only what Gary learned,
  never start a turn or run a command (the same exception as answering a question). Settings >
  Learning has the two switches, the time and the dream model. The phone tab bar has seven
  places now.
- **Terminal:** `gary lessons` (active rules), `gary lessons all`, `gary lessons log [-n N]`,
  `gary lessons show ID`, `gary lessons edit ID TEXT`, `gary lessons retire ID`,
  `gary lessons restore ID`, `gary lessons undo ENTRY`, `--agent X` on each; `gary dream
  [--agent X]`. They work on the database directly, like `gary sessions` and `gary jobs`.
- **Nothing else.** No event in a chat, no channel message, no status line, no Home card about
  learning.

## Failure cases

- **A dream crashes halfway.** Each change is its own committed write plus log entry, so what it
  did is in the log and can be undone one by one. Its row stays `running`; the next dream (or the
  daemon start) marks it `failed`. The window only moves on from a `done` or `partial` dream, so
  the next dream reads the same sessions again; its dedupe and the lessons it now sees keep it
  from adding the same lesson twice.
- **A dream runs while the owner chats.** It reads only messages older than 10 minutes and skips
  sessions with a running turn; SQLite in WAL mode lets both write. New lessons reach new
  sessions only: a running session's system prompt never changes. If he edits a lesson in the
  app while the dream holds an old copy, the dream's change is refused (the write checks
  `locked` in the same `UPDATE`).
- **Two agents.** Lessons, the log, dreams and memory tools are filtered by agent; a dream runs
  per agent with that agent's bank client, and a lesson id of another agent is "not found".
  Skills live in one folder per Gary home, shared by its agents; a skill change is logged under
  the agent whose session or dream made it.
- **The owner edits a lesson that dreaming would rewrite.** Locked: the dream's tools refuse with
  "set by the user; leave it", and the prompt lists those lessons apart. Only the owner (or an undo)
  changes a locked lesson again.
- **The memory engine is off or down.** Off: the dream gets no memory tools and does lessons and
  skills only; its digest tells the model that memory is off, and the Learning screen leaves
  memory out of its description of the dream. Down mid-dream: the memory tools return an
  error, the dream goes on without them. Undo of a memory entry with the engine off answers that
  the memory engine must be on.
- **Budget hit.** The turn is stopped, the dream is `partial`, changes made so far stay.
- **Daemon stops mid-dream.** Like a crash: the row is marked `failed` at the next start.

## Testing

Unit tests for the store (cap, selection, locking, dedupe, every undo), the `learn` tool, the
dream runner with a scripted fake model (skip when nothing is new, budget stop, crash recovery,
locked lessons refused, two agents kept apart, the file lock), memory tidying against
`tests/fake_hindsight.py` only (no real engine or bank), the API routes, `gary lessons`, and the
desktop screen. With a real model (Haiku) in a throwaway home: a correction that becomes a
lesson, a new session that follows it, `gary dream` over seeded sessions, the Learning screen in
the desktop app and the web UI. Evals: `notes-learned` and a new dream task.
