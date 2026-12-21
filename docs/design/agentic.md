# Agentic round: design (harness round 2)

Four new tools (background processes with `process`, `delegate`, `clarify`, `skill_manage`),
the events and routes they need, and how each shows in the terminal, the desktop app and the
web UI. Written before the code; where building proved a part wrong, the part was changed here
in the same commit as the fix.

Pitfalls taken from reading Hermes (function, not code): a stop must reach children that start
after it; a child must never fall back to `input()` for an approval; a stuck child needs a clock
of its own; processes a child leaves behind must be named and cleaned up; output buffers must be
rolling; completion notices must be delivered once, to the session that owns the process, and
rate-limited.

## Shared plumbing

**Tools can emit events while they run.** `ToolContext.emit(event)` puts an event on a queue that
`Agent._run_call` drains while the tool's `run` is awaited, so a tool that waits (clarify,
delegate) still streams events to the turn. Everything that waits for a person is an event with a
future (`ApprovalNeeded`, `ClarifyNeeded`), resolved by whoever answers first.

**`ToolContext` grows:** `emit`, `interactive` (someone can answer), `processes` (the registry),
`agent` (the running `Agent`, for delegate), `sink` (where a child's own events go, see below).

**Notes for the model.** Things the model must learn about between requests (a background
process ended) are kept per session in the process registry. The loop takes them (a) at the
start of a turn, into the new user message, and (b) after each tool round, as a text block after
the tool results. A note that nobody took becomes a *notify turn* when the session is idle. Each
note is delivered once. Text starts with `[Gary note]` so the UIs can draw it as a note row and
not as something the user said.

**Data model** (migration 8, all on `sessions`): `parent_id`, `parent_call` (the delegate call
that made a child), `run_state` (a child's `running`, `done`, `failed`, `stopped`), and
`skill_changes` (JSON list of `{name, action, file, at}`). Children are left out of
`list_sessions`, `latest_session` (so `gary -c` never resumes a child) and search. Processes are
not stored: they live and die with the process that runs them.

**API level 8.** New turn events (wire names): `clarify_needed`, `subagent_started`,
`subagent_update`, `subagent_finished`, `skill_changed`, `process_note`. `approval_needed` gets
optional `child` and `child_id` fields. New routes:

    GET  /v1/sessions/{id}/processes                     the session's processes
    GET  /v1/sessions/{id}/processes/{pid}?tail=N        one process with the last N bytes
    POST /v1/sessions/{id}/processes/{pid}/kill
    POST /v1/sessions/{id}/questions/{qid}               {answer}: answers a clarify
    GET  /v1/sessions/{id}/watch                         session events (SSE): hello,
                                                         turn_started {source}, turn_ended,
                                                         processes {items}

`GET /v1/sessions/{id}` adds `parent_id`, `parent_call`, `run_state`, `children`, `processes`,
`skill_changes`. `POST .../turns` and `.../events` are unchanged.

## 1. Background processes

**Model side.** `terminal` gets `background: true` (and `notify: true`). The command starts in its
own process group with a stdin pipe; the call waits up to 2 s (or until it exits) and returns the
process id (`p1`, `p2`, ... per daemon run) and the first output. `process` has actions `list`,
`read` (new output since the last read, at most 8 kB, the newest kept when more came), `wait`
(until exit or `timeout`, at most 300 s), `write` (stdin, optional `eof`), and `kill` (TERM, then
KILL after 3 s, the whole group). `read` and `list` are read-only (parallel-safe).

**Registry.** `gary/processes.py: ProcessRegistry`, one per `Runtime`. Each process: session id,
command, cwd, pid, started/ended, exit code, notify flag, a 256 kB rolling output buffer with a
total byte count, the model's read cursor. At most 8 running per session; exited ones are kept
(last 20 per session) so `list` and the UIs can show how they ended.

**Lifecycle and failures.**

- *Daemon (or terminal) stops:* `Runtime.aclose` kills every process group. On Linux the child
  also gets `PR_SET_PDEATHSIG`, so a daemon killed with SIGKILL takes direct children with it
  (grandchildren of a shell that forks may survive; said in the tool description).
- *Daemon restart mid-run:* processes are gone; `process` on an old id says Gary restarted.
- *Flooding output:* the pump reads 64 kB chunks into the rolling buffer; memory stays at 256 kB
  per process. Nothing is streamed per chunk to the UIs: they get a `processes` snapshot only when
  a process starts or ends, and read the tail on demand. The model only gets what it asks for.
- *A delegate child or a job leaves processes running:* they are killed when the child or job
  ends, and the child's result names them.
- *Notify:* when a `notify` process ends, a note (id, command, exit code, last 20 lines up to 2 kB)
  is queued for its session. If a turn is running, the loop picks it up after the next tool round.
  If not, the daemon starts a notify turn whose first event is `process_note`. At most 10 notify
  turns per session per hour; beyond that notes wait for the next user turn.
- *A notify turn while the user types:* desktop and web keep the draft (it is local state) and
  follow the notify turn through `/watch`; Send waits until it ends. The terminal (client of the
  daemon) watches the session while the prompt is open: with an empty prompt it closes the prompt,
  draws the notify turn, and opens the prompt again; with text typed it only says so in the status
  line, and when the user sends, the turn that is running is drawn first and the message is sent
  after it (a 409 from the daemon is handled the same way). Standalone (no daemon), the terminal
  runs the note itself between prompts, by the same rules.
- *A notify turn while a turn runs:* never happens; the note joins the running turn instead.
- *Two frontends on one session:* both watch it, both see `turn_started` and attach to the same
  turn; approvals and questions go to whoever answers first (the other gets "no longer waiting").

**UIs.** Terminal: tool rows as today, `/processes` (alias `/ps`) lists the session's processes and
`/ps stop p2` stops one; the status line shows `2 running` while any run; a process note is a
quiet row. Desktop and web: a Processes card in the right column (id, command, running time or
exit code, Stop, and the output tail on click), a note row in the transcript. Stopping a process
is allowed from the web UI (it can only end work, never start it).

## 2. Subagents (`delegate`)

**Model side.** `delegate {tasks: [{goal, context?, name?, model?}]}`, at most 6 tasks per call;
they run at the same time, at most `[delegate] max_children` (default 3) at once, the rest queued.

*In a chat* (the daemon, a turn someone is in) the call returns at once (December 2026, API 35):
"Started 2 subagent(s) in the background: ...; their reports come to this chat as a message". The
turn goes on and ends; the owner can talk to Gary while the children work, by text or by voice.
When the last child of the call is done, a *delegate turn* starts in the chat with their reports
(each child's final answer only, 8 kB each, its state and time) as a note from Gary, and Gary
reports them. One delegate turn per call, never one per child. The owner's complaint that led
here: the chat was stuck while subagents worked, a prompt rule to delegate less did not help, and
in voice mode the conversation stopped.

*Where nobody is talking* (scheduled jobs, `gary -p`, any turn whose agent is not interactive)
and in the standalone terminal (no daemon to run children after the call or to start a turn
later) the call waits for the children and returns their reports, as before. A job's turn is
the only place its answer can go: it is delivered as one message when the run ends, and a
report that came later would land in a chat nobody reads. Children of a non-interactive parent
have their approvals refused by policy, so waiting cannot hang on a person.

**A child** is an `Agent` built from the parent: the same tools minus `delegate` and `clarify`, the
same approval policy, no memory recall or saving, the parent's model unless the task names one,
the parent's working directory, `[delegate] max_steps` (default 100) and `timeout` (default 600 s
of active time). Its session has `parent_id` and `parent_call`, a title `Subagent: <name>`, and a
system prompt with a short "You are a subagent" section (nobody can answer you; finish with a
short report: what you did, what you found, files changed).

**Background runs** (`gary/agent/delegations.py`, one `Delegations` per daemon). A call that
runs in the background is a `Run`: the chat, the call id, its children, the task that runs them
and the approvals its children wait for. The call is noted in `delegate_runs` (migration 22, a
table of its own: no column was added to a table an older Gary reads with `SELECT *`) until its
report is handed over. The report waits while a turn runs in the chat, like a process note, and
starts the moment the chat is idle (`TurnHub.after_turn`: reports first, then a held approval,
then process notes). The turn's first event is `subagents_reported {call_id, children: [{child_id,
name, state}], interrupted}`; its stored message starts with `[Gary note] The subagents you
delegated to are done: alpha (done), beta (stopped).`, so the apps draw it as a note row.

**Where a background child's events go.** While a turn runs in the chat (the owner's, a notify
turn, another delegate turn) they are put into it, so the apps that follow it update the cards
as before. With no turn running, progress and ends go to the chat's `/watch` (`subagent_update`,
`subagent_finished`): an app that watches the chat keeps the cards live; one that does not sees
the states when it loads the chat (`children[].run_state`, which may now be `queued`).

**Approvals of a background child.** The child waits for them as before and its clock stops.
How the owner sees one, with the approval flow as it is: while a turn runs in the chat, the
approval goes into that turn (it is not kept in that turn's own list, so the end of the turn
does not refuse it); while the chat is idle, the daemon starts a *hold* turn (source `delegate`)
whose only events are the approvals the chat's children wait for. Every app already follows a
turn that Gary starts (through `/watch`), draws an approval with `child_id` under its child's
row wherever that row is in the chat, sends a push for it, and answers it with `POST
.../approvals/{id}`; that route now also finds the approvals of the chat's background children.
The hold turn ends when none is waiting (answered, or its child ended). An approval still waiting
when the owner's turn ends is held the same way. Never by voice: a hold turn is not spoken, and a
spoken turn's own read-only rules are unchanged. While a hold turn runs the chat is busy, as with
a notify turn: the owner answers first (or stops it). Stopping a hold turn stops the chat's
children.

**Stopping.** `POST /v1/sessions/{child}/interrupt` (Stop on a child's card) stops that child; the
others go on. `POST /v1/sessions/{chat}/interrupt` stops the running turn as before, and with no
turn running stops every child the chat has working (`{"interrupted": true, "stopped": n}`). A
stopped child still counts: the call's delegate turn comes when the rest are done, and its report
says which were stopped and what each was doing. A chat with children working cannot be deleted
(409), as a chat with a running turn.

**Events.** The delegate tool emits `subagent_started {call_id, child_id, name, goal, model}`,
`subagent_update {child_id, doing}` (the child's current tool call, or "writing"; throttled to
changes) and `subagent_finished {child_id, state, seconds, steps, error}`. A child's
`approval_needed` is forwarded into the parent's stream with `child` (its name) and `child_id`;
the daemon registers it like any approval, so answering it in any UI resolves the child's future.
In the daemon each child's own events also go to an `ActiveTurn` for the child session, so opening
a child while it runs follows it live.

**Lifecycle and failures.**

- *Stop the parent:* in a chat the turn that delegated has ended; the chat's Stop (with no turn
  running) or a child's own Stop stop them (above). Where the call waits, cancelling the parent
  turn cancels the delegate tool, which cancels every child (also queued ones that had not
  started) and waits for them before re-raising; children end as `stopped`, their pending
  approvals are refused.
- *A child that hangs:* a watchdog stops a child when its active time passes the budget (time
  spent waiting for an approval does not count); its result says it timed out and keeps the text
  it had. A child that hits `max_steps` ends `failed` with its partial answer.
- *Approval in one child while another runs:* the other keeps running; the waiting child shows the
  approval under its row. In the standalone terminal the question is `input()`, which pauses the
  whole process, so the other children pause too until it is answered; with the daemon (the normal
  setup) they do not. Known limit, said here rather than hidden.
- *Daemon restart mid-run:* children left `running` are marked `stopped` when the daemon starts.
  A background call still open in `delegate_runs` gets a delegate turn in its chat at start,
  with `interrupted: true` and the note "Gary restarted while subagents you delegated to were
  working: ...", with whatever each had written; the row is closed, so it is told once. Where
  the call waited, the parent's open delegate call is answered as interrupted on its next turn
  (existing open-call repair).
- *Non-interactive parent* (`-p`, jobs): child approvals are refused by policy like the parent's.

**UIs.** Terminal: under the `delegate` row, one live row per child (name, what it does now,
seconds), turned into done or failed with its time; a child's approval box names the child. A
delegate turn is drawn like a notify turn (it starts by itself between prompts), with a note row
for its `subagents_reported`. Desktop and web: the delegate tool row holds a child list (name,
doing, state, time, Open, and Stop while it works), and a child's approval card sits under its
child (buttons in the desktop only, as for every approval). The chat's Stop button shows while
children work with no turn running, and stops them. The cards follow `/watch` while the chat is
idle. Open goes to the child's session, which shows "Subagent of <parent>" with a link back.
iPhone: the same card states, Stop on a working child, the note row of a delegate turn.

## 3. Asking the user (`clarify`)

**Model side.** `clarify {question, choices?: [up to 4]}`; the user picks a choice or types an
answer. Where nobody can answer (`gary -p`, jobs, children, any turn where the client said it is
not interactive) it returns at once: "Nobody can answer now; decide yourself and say what you
assumed."

**Event.** `clarify_needed {id, question, choices}` (id = the tool call id), with a future like an
approval; the tool waits for it. The daemon keeps it in `turn.questions`; `POST .../questions/{id}`
answers it. A `-p` client that meets one answers with "nobody" so the model decides. The tool row is
not drawn; the question card is, and its `tool_finished` marks it answered.

**Failures.** Interrupting the turn cancels the wait. Two frontends: the first answer wins. A
daemon restart loses the question with the turn (the open call is repaired as interrupted).
Telegram and Discord: the question and numbered choices are sent to the chat, and the next message
in that chat is the answer.

**UIs.** Terminal: a question block with numbered choices; type a number or an answer, Enter alone
means "decide yourself". Desktop and web: an inline card with a button per choice, a text field and
Send. The web UI may answer (an answer can steer a turn, never start one or run a command), which is
a deliberate exception to its read-only rule; approvals stay out of the web UI.

## 4. Writing skills (`skill_manage`)

**Model side.** Actions `create {name, content}` (a whole SKILL.md, always in `skills/<name>`: an early `category` argument was dropped after Haiku filed a skill under `skills/files/`), `patch {name,
old, new, file?}` (one exact, unique match), `write_file {name, file, content}` (a file in the
skill's folder, not SKILL.md). The root is `$GARY_HOME/skills` (the runtime's `SkillSet.root`),
nothing else: names are `[a-z0-9][a-z0-9._-]*`, paths are relative, resolved and checked to stay
inside the skill folder (symlinks too), 100 kB per file. SKILL.md must have front matter with
`name` equal to the folder name and a `description` (at most 1024 characters), checked on create
and after every patch; a failing patch is not written.

**Events.** `skill_changed {name, action, file}`; the session keeps the list (`skill_changes`) until
round 3's learning log takes over. A new skill is found by `skill_view` at once; it enters the
skill index of new sessions only (the system prompt never changes mid-session).

**UIs.** Terminal: a quiet row "Saved skill x (created)". Desktop and web: a note row in the
transcript and a "Skills changed" row on the session card.

## 5. System prompt

Four short lines in `BASE`: background processes, delegate, clarify, skill_manage. Children get
the subagent section instead of being told about tools they do not have.
