# The orchestrator

Gary's main thread: one standing chat, first in every list and on Home. The owner talks to Gary
there, Gary hands work to subagents from it (docs/design/agentic.md) and keeps the overview of
what runs and what came back. It is also the one chat Gary writes in by himself.

There is one for each Gary. The other agents in `[agents]` have none.

## What it is made of

An ordinary session (`kind` NULL, Gary's own profile, titled "Orchestrator"), so everything a chat
can do works in it: attachments, approvals, voice mode, compaction, search, the terminal. Which
session it is stands in a table of its own, with when a person last used it and how far it was
compacted while idle. Migration 23 adds three tables and no column:

| Table | Holds |
|---|---|
| `orchestrator` | the one row: `session_id`, `used_at`, `compacted_through` |
| `orchestrator_jobs` | the jobs that deliver into it |
| `orchestrator_queue` | job runs that ended and are not told there yet |

No new column on `sessions` or `jobs`, because an older Gary reads those with `SELECT *`. Rolled
back, the chat is an ordinary one. A job that delivers there is stored with `deliver = 'inbox'`
beside its row in `orchestrator_jobs`, so an older Gary puts its results in the Inbox.

It is made the first time it is needed: when the sessions are listed, when Home writes, or when a
job delivers. Deleting it by hand asks, as for any chat, and a new, empty one takes its place. The
pruning of empty chats leaves it alone.

Its system prompt is the usual one with a part on top of the rest (`orchestrator.prompt` in
`gary/strings.py`): hand off what takes more than a few steps, keep track, decide what is worth
the owner's attention, and make up no routines. A fork of it is an ordinary chat without that part.

## Home

Home's composer sends into it. New chats are started with "New chat" and from the list as before.

- Another agent picked on Home: a new chat with that agent, since the orchestrator is Gary's.
- A model picked on Home (desktop and web): the orchestrator goes on with that model.
- A turn runs there: the message waits in the chat and is sent when the turn ends.
- "Check server" goes there too. "Continue" opens the latest ordinary chat.
- Hidden, or a Gary older than API 37: a new chat, as before.

## When Gary writes first

Four things start a turn there that no person started:

1. **A job that delivers there has run.** A reminder is a one-time job.
2. **A background process ended.**
3. **Delegated work ended.**
4. **A subagent waits for an approval.**

2 to 4 are the turns every chat has (`notify` and `delegate`). 1 is new: a turn with source `job`,
whose message is a `[Gary note]` with each result. All runs that wait are told in one turn. The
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

## For the apps (API 37)

- `orchestrator: true` on that session, first in `GET /v1/sessions`
- `POST /v1/orchestrator`: the session, made when needed; 409 while hidden
- `orchestrator` {`enabled`, `compact_at`, `idle_minutes`} in `GET` and `PATCH /v1/config`
- `deliver: "main"` on a job
- the event `jobs_reported` {`jobs`: [{`job`, `run`, `status`, `text`}]} first in a job's turn
- the event `turn_silent` before `stream_end`, and `meta.silent` on that turn's stored messages
- `unread` on it until `POST /v1/sessions/{id}/seen`

To an older app it is an ordinary chat. A silent turn shows there as "[SILENT]".

Code: `gary/orchestrator.py`, `gary/tools/jobs.py`. Tests: `tests/test_orchestrator.py`,
`apps/desktop/e2e/orchestrator.spec.ts`, `apps/ios/GaryTests/OrchestratorTests.swift`.
