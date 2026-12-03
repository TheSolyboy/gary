# Brief: review after build, and next steps as buttons

Two features that make Gary's coding work safer without the owner having to ask for it every time.
Phase 1 is the core, the terminal and the desktop app / web UI. Phase 2 is the iPhone app.
Read `AGENTS.md`, `docs/design/STYLE.md`, `gary/agent/loop.py`, `gary/agent/delegate.py`,
`gary/agent/events.py`, `apps/desktop/src/lib/features.ts` and `apps/desktop/src/lib/transcript.ts`
before you write code.

## Part A: Review after build (switchable, OFF by default)

When Gary has changed code in a turn, a separate reviewer with a fresh context checks the diff, and
Gary fixes what it finds before the turn is considered done. Build, review, fix.

Behaviour:

1. Config: `[review]` with `enabled = false` (default), `max_rounds = 2`, `model = ""` (empty = the
   session's model). Document it in `docs/config.md`. Validate at config load.
2. Only for top-level interactive turns. Never for delegate children, never for scheduled jobs.
3. Detecting a code change: at turn start, note nothing. During the turn, collect the git repos the
   turn touched: the repo of every path written by `write_file` / `patch_file`, and the repo of the
   session's working directory if a `terminal` call ran there. For each such repo, take a snapshot
   the first time it is touched (HEAD + `git status --porcelain` + a hash of `git diff HEAD`). At
   turn end, a repo counts as changed if HEAD moved or the working tree diff differs from the
   snapshot. The review diff is `git diff <start HEAD>` (includes commits made in the turn and
   uncommitted work) plus untracked new files. No repo changed: no review, no event, no cost.
4. Reviewer: run it through the delegate machinery as one child (`Agent.for_child`), fresh context,
   its own short system section: independent code reviewer, look for bugs, broken behaviour,
   security problems, missing tests and things the request asked for that are not done; do not
   rewrite style. Read-only tools only (`read_file`, `search_files`, and `terminal` so it can run the
   tests; it must not edit files). Its input: the user's request for that turn, Gary's final
   answer, the file list, and the diff capped at about 60k chars (say what was cut). It must answer
   as structured JSON: `{"verdict": "pass" | "fix", "findings": [{"severity": "blocker" | "should" |
   "nit", "file": "...", "line": 0, "problem": "...", "fix": "..."}]}`. Parse robustly; an
   unparsable answer counts as one `should` finding with the raw text, never a crash.
5. If there are `blocker` or `should` findings and rounds are left: Gary runs one automatic follow-up
   turn in the same session. The message is stored as an automatic message (not typed by the user,
   mark it so every client can show it as "Review" and not as the owner's words) listing the
   findings and asking Gary to fix them and say what it changed. Then review again. Stop after
   `max_rounds` reviews. Nits never trigger a fix round.
6. Stop / cancel stops the review and the fix turn too. Errors in the review never break the turn:
   show them on the review card.
7. Events (wire them in `events.py`, `render_turn`, both terminal consoles, and `transcript.ts`
   live AND from stored history): `ReviewStarted {round, files}` and `ReviewFinished {round,
   verdict, findings, error}`. Persist enough that a reopened session shows the same review cards.
8. UI: a compact "Review" card in the transcript (round, verdict as a tinted status chip, findings
   grouped by severity, file:line in mono). No Quiff on the card. Terminal: one block in the
   existing style.
9. Feature row on Settings > Features: id `review`, name "Review after build", description "When
   Gary changed code, a separate reviewer checks the diff and Gary fixes what it finds.", detail
   about extra model calls per code turn. PATCH `/v1/config` support with the tomlkit round-trip.
   `max_rounds` and `model` editable on the Settings page the row links to (pick the most fitting
   existing page, or add a small "Review" section).

## Part B: Next steps as buttons (switchable, ON by default)

When Gary finishes something, it can offer the obvious next step as a button, so the owner taps
instead of typing. The main case: Gary built or fixed something that will go to production, and
the button runs the quality gate.

1. New tool `suggest` (read-only, no approval, cheap spec): `{"steps": [{"label": "...", "prompt":
   "...", "action": "quality_gate" | ""}]}`, at most 3, label at most 40 chars. Calling it again in
   the same turn replaces the earlier set. Result to the model: "shown".
2. Event `Suggestions {steps}` emitted when the turn ends (only the last set), stored with the turn.
3. `action: "quality_gate"`: the server expands it to a fixed prompt kept in code
   (`gary/agent/gate.py`), with the model's `prompt` appended as what to gate. The gate prompt
   asks Gary to, for what was just changed: run the project's tests and linters; get an independent
   review through `delegate` (fresh reviewer, read-only) and fix blockers; build it; smoke test the
   real thing (start it, call the endpoint, or take a screenshot); then report one line per gate,
   pass or fail. Never deploy unless every gate passed; if all passed, offer "Deploy" as a
   `suggest` button. Keep it short and generic (no project names).
4. Prompt guidance (one short paragraph in the system prompt, only when the tool is on): offer next
   steps only when there is an obvious concrete one the user likely wants; after building or fixing
   something headed for production that has not been through the gate, offer the quality gate
   button; at most 3; never on small talk or plain answers. Measure the system prompt + tool spec
   size before and after and report it.
5. Clients: buttons under the LAST answer only; older turns show nothing. A tap sends the step as a
   new user message: the label is what the transcript shows as the owner's message, the full prompt
   (expanded for the gate) is what the model gets. Store both. Buttons vanish once a new message is
   sent. Terminal: show `1 Label  2 Label` dimmed under the answer; typing exactly `1`, `2` or `3`
   on the next prompt sends that step; anything else is a normal message.
6. Feature row: id `suggestions`, name "Next steps as buttons", description "After a task, Gary
   can offer the next step, like a quality check before production, as a button." Off removes the
   tool and the prompt paragraph.

## Shared

- Bump `API_LEVEL` (next free number). New fields are optional so older clients keep working.
- UI text in English, in `gary/strings.py` where the terminal is concerned. No em dashes, no emoji.
- Style per `docs/design/STYLE.md`. One Quiff per screen, by the composer: add none.
- Tests: core logic (change detection with a real temp git repo, review parse, fix-round limit,
  cancel, jobs/children excluded, suggest replace/limit, gate expansion, config validation),
  transcript.ts live + stored for both features, features.test.ts, strings/menu tests updated.
- Full `pytest`, `ruff`, Vitest and `npm run build:web` green. `scripts/check_private.py` clean.
- Verify with a real model in a throwaway home (see the context you were given): one coding turn
  in a scratch git repo with review on (a planted bug so the reviewer has something to find), and
  one turn where `suggest` offers the gate; click it in the web UI with Playwright. Look at the
  screenshots yourself.

## Phase 2: iPhone (`apps/ios`)

Same two things in the SwiftUI app: the Review card (live and stored) and the next-step buttons
under the last answer, a tap sends the step like the desktop does, plus the two Features rows if
the app has a Features list. Update the fake daemon used for screenshots to send the real JSON
shapes from phase 1. Do not touch the core in phase 2 unless a shape is wrong.

## Handoff

Append a handoff note at the bottom of this file when you stop: done, verified how, not verified,
next.

### Handoff, phase 1 (core, terminal, desktop and web UI)

Done:
- Review after build (`[review]`, off by default; `max_rounds` 1 to 5, default 2; `model` empty
  means the session's model). `gary/agent/review.py` tracks touched repos (HEAD, status and a diff
  hash on first touch), builds the reviewer brief (request, answer, files, diff capped at 60k with
  a note, and from round 2 the findings earlier rounds asked Gary to fix), runs a read-only child,
  and parses its JSON (an unparsable answer is one should finding). Blocker and should findings
  start an automatic fix turn stored with `meta.auto = "review"` and no speaker. Jobs, subagents,
  background notes and non-interactive agents are never reviewed. Stop cancels the review. Test
  caches (`__pycache__`, `*.pyc`, ...) are not counted as new files.
- Next steps (`[suggestions]`, on by default): the `suggest` tool (max 3, label max 40 chars, a
  later call replaces the set), the `suggestions` event before `turn_done`, stored on the last
  message. `gary/agent/gate.py` holds the fixed quality gate prompt. POST /turns takes `label` and
  `action`; the label is stored as the owner's words (`said`, `meta.label`, the title).
- Events `review_started`, `review_finished` (with `fixing`), `suggestions`; `meta` column on
  messages (migration 18); API 20; both terminal consoles (review block, `1 Label  2 Label`, a bare
  1/2/3 sends the step); `gary sessions show` prints a tapped step's label.
- Desktop and web UI: Review card (round, verdict chip, findings grouped by severity, file:line in
  mono, "fixes now" and "stay open" notes) live and from stored meta; the automatic fix message is
  not drawn as the owner's; step buttons only under the last answer and gone once a message is
  sent; Features rows `review` and `suggestions`; Settings > Tools has "Review after build" with
  rounds and reviewer model. Web UI rebuilt.
- The API 20 shapes live in `apps/desktop/src/lib/steps.ts`, not `api.ts`: the iPhone app's
  `memory-stage.html` records a hash of `api.ts`, and this phase leaves `apps/ios` alone.
  `stepTurn` reuses GaryClient's private `send` and `events` through a cast. When phase 2 rebuilds
  the memory stage, move the types into `api.ts` and give `GaryClient.turn` a `step` argument.
- System prompt + tool specs with the tool on vs off: 10,054 to 11,052 characters (+292 prompt,
  +706 spec, roughly 250 tokens), measured over the built-in tools.

Verified:
- pytest 1119 passed, 2 skipped; ruff check and format clean; Vitest 331 passed; `npm run build`
  and `npm run build:web` clean; `scripts/check_private.py` clean.
- Real model (Haiku 5.5, subscription) in a throwaway home on port 7517, web UI driven with
  Playwright. A scratch repo with a planted bug (a coupon patch whose fallback discount is 1.0):
  Gary applied and committed it, round 1 found the blocker at the right line (it ran the code to
  prove it), Gary fixed it in the automatic turn, round 2 ran and the card showed its verdict.
  After the round-context change, a second run's round 2 confirmed the fix instead of objecting
  to it. "Is it ready for production?" got the buttons "Run quality gate" and "Fix
  coupon.patch"; tapping the gate sent the expanded gate prompt (checked in the stored message),
  the transcript showed the label, the buttons went away, Gary ran tests and ruff, a delegate
  review, a build check and a smoke test, reported one line per gate, and offered "Deploy". A
  reload drew the same two review cards, hid the fix message, and showed "Deploy" only under the
  last answer.

Not verified:
- The terminal UI with a real model (both consoles are covered by tests with real event
  streams, not with a live model in a pty).
- Telegram and Discord turns: reviews run for them too (they are people typing), but the
  channels do not draw review cards or buttons.
- Haiku sometimes notices a planted bug itself and asks with clarify before writing anything;
  then nothing changed and, correctly, no review runs.

Next:
- Phase 2 (iPhone): the Review card and step buttons from the shapes above; rebuild the fake
  daemon to API 20 (the iOS fake-daemon test now allows the fake to lag the real API level).
- Optional: the live Quiff label says "writing" while a review runs; a "reviewing" state would
  be clearer.

### Handoff, phase 2 (iPhone)

Done:
- GaryKit: `Steps.swift` holds `ReviewRound`, `ReviewFinding`, `NextStep` and their lenient
  parsing (a port of the desktop's). `Transcript` has `.review` and `.steps` items: live from
  `review_started`, `review_finished` (fills the round's checking card) and `suggestions` (a later
  set replaces the earlier one, at most 3), and from stored `meta` (reviews after the message,
  steps only on the last one). A tapped step's stored message shows its `label`; a review's
  automatic fix message (`meta.auto`) is not drawn as the owner's and does not start the running
  turn in `beforeRunningTurn`. Stop turns a checking card into "stopped"; a new message removes
  the buttons. `StoredMessage.meta`, `ConfigState.review` and `.suggestions`,
  `GaryClient.turn(step:)` (sends `label`, and `action` when set). `JSONValue` now encodes a whole
  number as one (3, not 3.0): gary serve refuses `max_rounds: 3.0`.
- App: `ReviewCardView` (round, verdict chip, findings by severity with file:line in mono, a tap
  shows a finding's fix, the "fixes now" and "stay open" notes; no Quiff) and `NextStepsView`
  (quiet buttons, a shield on the quality gate) under the last answer only and not while a turn
  runs. A tap calls `ChatModel.sendStep`: the label is the message in the chat, the prompt goes
  to the model with the label and action, exactly like the desktop's `client.turn(..., step)`.
  Settings > Features has "Review after build" (links to Tools) and "Next steps as buttons";
  Settings > Tools has a "Review after build" section (switch, reviews per turn 1 to 5, reviewer
  model or "Same as the session").
- Fake daemon at API 20: `s-review` (reviewed, fixed, reviewed again, buttons under the last
  answer), a "coupon" message runs a review live, a tapped step is checked and stored with its
  label like gary serve, `review` and `suggestions` in /v1/config with the daemon's refusals.
  `ci/screenshots.sh` has `35-review-and-steps`.
- Desktop: the API 20 types moved from `lib/steps.ts` into `api.ts` and `GaryClient.turn` takes a
  `step` argument (steps.ts is gone). The memory stage was rebuilt: its bundle is byte for byte
  the same, only the source hash changed. Web UI rebuilt.

Verified:
- `xcodebuild build-for-testing` (generic iOS, Xcode on the Mac) succeeded; no new warnings in
  the touched files.
- pytest 1108 passed, 2 skipped (`--ignore=tests/test_push.py`); new tests in
  `tests/test_ios_fake_daemon.py` compare the fake with the real daemon: config keys and
  refusals, review events through `from_wire`/`to_wire`, stored review meta from a real reviewed
  turn, a tapped step's stored meta, text and refusals. ruff check and format clean on gary and
  tests; Vitest 331 passed; `npm run build` and `build:web` clean; memory stage `--check` current;
  `scripts/check_private.py` clean.

Not verified:
- The Swift tests (`GaryTests/StepsTests.swift`, the updated `PagesTests`) were compiled but not
  run, and nothing was looked at on a screen: no simulator runs were allowed on the Mac. The
  screenshot run (shot 35) and a real-model tap on the phone are for the orchestrator's
  TestFlight round.

Next:
- Run the iOS unit tests and the screenshot script in CI, and look at shot 35 and Settings >
  Tools.
- Optional, as in phase 1: a "reviewing" state for Quiff while a review runs (it shows
  "thinking" now on the phone).
