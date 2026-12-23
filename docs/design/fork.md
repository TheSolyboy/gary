# Forking a chat

A fork takes an existing chat from a chosen answer and goes on in a new, independent chat with
the same history. The original is left as it was.

## What Claude Code does, and what Gary takes from it

Read in December 2026 from Claude Code's docs (checkpointing, sessions, commands, CLI
reference):

- `/branch [name]` (it was called `/fork` before) makes a copy of the conversation up to now and
  switches to it; the original stays on disk and in the session picker. Today's `/fork` is
  something else: a copy that runs in the background while you keep working in the original.
- `claude --continue --fork-session` (or `--resume <id> --fork-session`) resumes into a new
  session id instead of the original.
- The rewind menu (`/rewind`, Esc Esc) lists your own prompts. In the terminal it restores or
  summarizes; only the VS Code extension offers "Fork session from here" on a prompt.
- What is copied: the conversation history up to that point. A branch has its own id and its own
  row in the picker, and is named after the first prompt unless given a name. Files on disk are
  not copied or restored by a branch.

Gary takes: a fork is a new chat with its own id and row; the original is untouched; the
terminal command is `/fork` (Gary's own word; Claude Code's later rename to `/branch` is noted,
and `/branch` is accepted as the same command); a fork can be made from any answer, not only the
last; the working directory's files are not copied (they are not the chat's).

Gary leaves: Claude Code's background `/fork` (a running copy beside the original) and code
checkpoints (Gary has none); forking from the person's own prompt (see the next section).

## Where a fork is made

- The apps (desktop, web UI, iPhone): **Fork** in a chat's menu in the list of chats, beside Pin
  (desktop and web: the row's ... button or a right-click; iPhone: a long press on the row; a
  swipe to the right also shows it, only while it can be pressed). It forks the whole chat, from its last answer, and opens the new
  chat, which stands under the original in the list (below). The item is not there for a session that cannot be forked (a
  subagent's or a dream's; the lists hold none of those today) nor against a daemon older than
  API 34. It is there but disabled, with the reason under it (and as the tooltip on the desktop),
  while a turn runs in that chat ("A turn is running. Fork when it ends.", the 409 below) and
  while the chat has no answer of Gary's yet ("No answer to fork from yet."). The lists say the
  second with `answered` on each session (API 35); against a daemon of API 34, which does not
  say it, the item is offered and the daemon's refusal is shown.
- The terminal: `/fork` (from the last answer), `/fork N` (N answers further back) and `/branch`
  (the same as `/fork`).

Until December 2026 the apps had "Fork from here" under each of Gary's answers (and on the phone
a long press on the answer's name row). The owner asked for Fork where a chat is pinned instead:
one place, beside the chat's other actions, and no control under every answer. Forking from an
earlier answer stays in the terminal and in the API.

## In the list of chats

A chat's forks stand right under it, set in, the oldest first (API 42), and a chevron on the
original folds them away, on that device. A fork of a fork stands under the same first chat. The
family stands where the newest of it would: working in a fork brings its original along. Pinning
the original takes the forks with it; a fork pinned by itself stands alone in Pinned. Folded, the
open one still shows, and so does one that works, waits or has something new. When the original is
deleted its forks are ordinary chats, or a family under the oldest fork they came from. A search
shows no families.

`GET /v1/sessions` says `fork_of` on each chat: the first chat of its family, when that one is in
the same list, else null. `?families=1` adds the rest of each listed family, so an old original is
there although the list has a limit.

## From which message

From an answer: a message of Gary's that ends a step of the conversation (an assistant message
with no tool call in it). The fork holds every message up to and including that answer, so its
history is whole (no tool call without its result) and the next message in the fork starts a new
turn, exactly as the next message in the original would have. Forking at a person's message
would leave a question without its answer, which the fork's first turn would answer again; to
"try a message again differently", fork from the answer before it and send the new message.
Without a chosen message (the apps' Fork, the terminal's `/fork`) the fork goes up to the last
answer.

## What is copied

- The messages up to the answer, as stored: what was said and typed (`speaker`, `said`), what a
  client shows (`meta`, spoken messages included) and what the model is sent instead (`context`,
  set by compaction). They get new ids in the fork, in the same order, and are searchable there.
- Compaction state: every compaction the original had made by the time its next message was
  stored (one made between tool rounds of the chosen answer's turn, and one made at the start of
  the next turn, before its message), with its summary and the message it kept, its ids mapped to
  the fork's. A compaction made later in the original also changed what earlier messages send
  (shortened tool results, thinking taken out); what it replaced is kept (`compaction_undo`,
  migration 21), and the copy gets the messages as they were sent at the answer. The fork also
  knows how full the original's context was then (`session_forks.context_tokens`), so it
  compacts at its next message exactly when the original would have. So the fork's next request
  sends the provider exactly the history the original's next request sent, the new message
  aside, and but for one thing: an attached file is read from the fork's own copy, so its path
  in the message names the fork's folder. (A compaction made by a Gary before migration 21 kept
  no such record; a fork from before it gets the messages as they are sent now.)
- The chat's model, effort, agent (profile), working directory, system prompt (word for word: the
  prompt cache and thinking blocks depend on it), the project files read into it and the lessons
  in its prompt.
- The task list as it stood at the answer: the list of the last `todo` call in the copied
  messages (none when there was none), not the original's list of today.
- Attachments: the files sent in the copied messages are copied into the fork's own uploads
  folder (hard links where the file system allows, else a copy). Deleting either chat deletes
  only its own folder; the other keeps working.
- A title that says it is a fork: the original's title with ` (fork)` after it. The titles model
  does not rename a fork (it names a chat only at its first message).

Where the fork came from is kept in a table of its own (`session_forks`, migration 21): the
fork's id, the original's id, the original message's id, when, and the context size. No column is added to any
table an older Gary reads with `SELECT *` (sessions, messages, compactions): a rollback to an
older Gary opens every chat, forks included (it simply does not know they are forks). The
original's id stays in the row when the original is deleted.

## What is not copied, and why

- Memory: the bank already holds what was learned from these messages; saving them again would
  make every fact twice. What the fork says from now on is saved as from any chat.
- Lessons (learning): the same; they are the agent's, not the chat's, and the copied prompt
  already names those it used.
- Usage: no tokens were spent by forking; copying the rows would count them twice in the month.
  The fork's context meter reads its own first request.
- Background processes, subagents' sessions, pending approvals and questions: they belong to the
  original's running work. A subagent's result is in the copied messages as its tool result.
- Pinned, unread and job delivery state: a fork is a plain new chat.
- Artifacts: shared by reference (an artifact outlives its chat and has no owner chat to copy).

## Special cases

- A running turn: a fork may be made from any answer that is already stored; the turn goes on in
  the original only. The "up to the last answer" fork (`/fork` without a message) is refused
  while a turn runs (409), because the last answer may be seconds from being superseded.
- A subagent's or a dream's session: refused (400); fork the chat it belongs to. A job's chat:
  allowed, and the fork is a normal chat (it leaves the Jobs list and the Inbox).
- A spoken turn: copied like any other (its messages keep `meta.voice`); the fork does not start
  in voice mode, which is the app's state, not the chat's.

## The API

`POST /v1/sessions/{id}/fork {message?}` (API 34): `message` is the index of the answer in the
session's `messages` list (as `GET /v1/sessions/{id}?messages=1` returns it). It answers 201 with
the new session (as `GET /v1/sessions/{id}`), which also says `forked_from` {id, title, message}.
The fork appears in the session lists and has its own `/watch` like any new chat. An app older
than 34 never sends it; an app on 34 or later shows no fork control against an older daemon.

`answered` (API 35) on each session of `GET /v1/sessions` (the list and its search) and on
`GET /v1/sessions/{id}`: whether the chat holds an answer of Gary's, by the same rule as above,
so whether a fork without `message` can be made. An older app ignores it.
