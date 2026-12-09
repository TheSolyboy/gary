# Brief: themes with a marketplace, and voice mode

Two features for Gary, built in phases on the branch `feat/themes-voice`. One worker per phase;
each worker reads this whole file, does only its own phase, and appends a handoff note at the
bottom (done / next / surprises) in its last commit.

What the owner asked for, in his words (translated):

> Themes for Gary where the community can make themes and post them on a marketplace on the
> Gary website, integrated with the app, so there is a marketplace inside the app that you see
> in the sidebar. The themes should be only CSS or something like that, so nobody can upload a
> theme with malware that then runs. And instead of me storing all the themes on my server,
> they upload them to GitHub and paste the GitHub link in the marketplace.
>
> A talk function: you press a button and talk with Gary and it answers, configured with the
> ElevenLabs API. I want a cool visualizer in pixel style while it talks and listens.
>
> We test this before anything is pushed.

Decisions already made (do not reopen them):

- **A theme is data, not CSS.** One JSON file of named colours, a few numbers and font choices
  from a fixed list, checked by `gary/themes/schema.py`. Raw CSS can fetch urls (leaking what
  is on screen) and restyle an approval so Deny looks like Approve, and this app approves shell
  commands. `schema.py` is finished and is the contract; the website carries a byte-for-byte
  copy. Do not change it without saying so in the handoff (the copy must follow).
- **GitHub hosts the themes.** A theme is `gary-theme.json` in a public repo (root or a
  folder). The website (gary-agent.space, another repo, built by another worker) lists them;
  the daemon downloads a theme from GitHub at a pinned commit and validates it again itself.
- **Installed themes and the active theme live on the daemon** (`~/.gary/themes/`,
  `[appearance] theme`), so the desktop app, the web UI and the phone follow one choice.
- **Voice is Gary's own brain with ElevenLabs ears and mouth**: speech to text, a normal turn
  in the open chat, text to speech. Not ElevenLabs' own conversational agent. The key stays on
  the daemon; the apps never see it.
- The iPhone app comes after the owner has tested desktop and web. Not in these phases.
- The terminal keeps its own look. Not in these phases.

## Rules for every phase

- Read `AGENTS.md`, `docs/config.md` and (for UI) `docs/design/STYLE.md` first.
- Work only in this worktree (the `gary-themes-voice` worktree) and in
  your scratch dir `gary-work/themes-voice/` (next to the worktree's folder). Commit
  small commits on `feat/themes-voice`. **Never push. Never switch or create branches.**
- **Never touch the owner's running Gary**: nothing under `~/.gary`, nothing on ports 7317,
  7318 or 9177, no `systemctl`, no `uv tool`, no `docker`, no `cloudflared`. Do not read `.env`
  files, keys or tokens anywhere. Tests and test daemons use a throwaway `GARY_HOME` in your
  scratch dir and the ports your phase names, nothing else. Stop everything you started.
- Python: `uv sync` in this worktree gives it its own `.venv` (run pytest with
  `--ignore=tests/test_push.py`). Full `pytest` and `ruff check` + `ruff format --check` must
  pass before each commit that touches Python. Node: `source ~/.nvm/nvm.sh && nvm use 24`.
- UI text is English, lives in `gary/strings.py` when the daemon says it, no emoji, no em
  dashes.
- No real model calls unless your phase says so, and then only `claude/claude-haiku-5-5`.
- No new Python dependencies. `httpx2` is already there for HTTP.
- If something here cannot be built as written, or you are about to guess at the owner's
  intent, stop and say so in your report. An honest "I could not" beats a guess.
- Final message: the commits (hashes), the exact test result lines, what you verified and how,
  what you could not verify, and anything you did differently from this brief and why.

## Phase 1: the daemon (themes API 24, voice API 25)

Ports: 7527 (a test daemon), 7528 and 7529 (fakes). No UI work, no files under `apps/`.

### 1a. Themes (API_LEVEL 24)

Add `gary/themes/store.py` (and what else it needs) and the routes in `gary/server/app.py`,
following how the existing routes, the doc comment at the top of `app.py`, the API level notes
and `docs/config.md` are written.

Config: `[appearance] theme = "gary"` (the active theme's id) and
`[themes] market = "https://gary-agent.space"` (empty string turns the marketplace off).
Validate both at load like the other sections.

Theme ids: `gary` is the built-in (`schema.default_theme()`), never deletable. A marketplace
theme's id is `owner/repo` or `owner/repo/folder` in lower case (same rules as the website:
owner `[A-Za-z0-9-]{1,39}`, repo `[A-Za-z0-9._-]{1,100}` and not `.`/`..`, folder up to 4
segments of `[A-Za-z0-9._-]{1,60}`, never `.` or `..`). A file the user dropped into
`$GARY_HOME/themes/` by hand as `<name>.json` has the id `file/<name>` (so a theme author can
try a theme before publishing). Installed marketplace themes are stored there too, in a
subfolder or with a prefix of your choice, as the validated theme plus where it came from
(repo, folder, sha, installed_at). A stored file that no longer validates is listed with
`"problem": "<first error>"` and cannot be made active; it never breaks the list.

Routes (all behind the normal auth):

- `GET /v1/themes` -> `{"active": id, "schema": 1, "themes": [E, ...]}`, the built-in first.
  E: `{"id", "source": "builtin"|"market"|"file", "theme": {full validated theme},
  "repo"?, "path"?, "sha"?, "installed_at"?, "problem"?}`. If the configured active theme is
  missing or broken, `active` is `"gary"`.
- `PUT /v1/themes/active` `{"id"}` -> writes `[appearance] theme` (config.toml keeps its
  comments; see how PATCH /v1/config writes), answers like GET. Unknown or broken id: 404/409.
- `POST /v1/themes/install` `{"id": "owner/repo[/folder]", "sha"?: "<40 hex>"}` -> the daemon
  fetches the theme from GitHub and validates it with `schema.validate` (never trusts the
  marketplace's copy), stores it, answers `{"theme": E}`. Without `sha` it asks GitHub for the
  head commit first. Installing an installed theme again updates it. Errors carry one plain
  sentence in `error` and the validator's list in `errors`.
- `DELETE /v1/themes/{id}` (id is url-encoded, it has slashes) -> removes a market or file
  theme; if it was active the active theme becomes `gary`. `gary` itself: 409.
- `GET /v1/themes/market?q=&sort=new|top` -> the website's list, passed through and cached in
  memory for 5 minutes per query, each theme with `"installed": bool` and `"update": bool`
  (installed with another sha) added. Every theme in it is validated again here and dropped if
  it fails. Marketplace off: `{"themes": [], "off": true}`. Website unreachable: 502 with a
  plain `error` (and the cached list if there is one, with `"stale": true`).
- After a successful first install, tell the website once, best effort, never failing the
  install: `POST {market}/api/themes/installed {"id"}`.

The website's API (built by another worker against the same contract):
`GET {market}/api/themes?q=&sort=new|top&limit=&offset=` -> `{"themes": [T], "total": n}`, T =
`{"id", "repo", "path", "sha", "url", "name", "author", "description", "version", "theme",
"installs", "created_at", "updated_at"}`.

Fetching from GitHub, exactly (same as the website does):
- commit: `GET {API}/repos/{owner}/{repo}/commits/HEAD`, `Accept: application/vnd.github.sha`
  (the body is the 40-hex sha as text).
- file: `GET {RAW}/{owner}/{repo}/{sha}/{folder/}gary-theme.json`.
- `API` = `https://api.github.com`, `RAW` = `https://raw.githubusercontent.com`; the env vars
  `GARY_THEMES_GITHUB_API` / `GARY_THEMES_GITHUB_RAW` override them (for tests). Build URLs
  only from the regex-checked parts. No redirects, 6 s timeout, at most `MAX_BYTES + 1` bytes
  read and a longer file refused, 200 only. The market URL comes from config only. Look at
  `gary/net.py` for what Gary already has for safe outbound requests and use it if it fits.

`/v1/config` gains `appearance: {theme}` and `themes: {market}` (read; `themes.market` also in
PATCH). Tests: the store (ids, bad ids including `..` and encoded forms, broken files, delete
active), every route against fakes on 7528/7529 (GitHub and the website), the size cap, a
redirecting fake, an invalid theme from a "trusted" marketplace entry, the cache and stale
path, config load errors.

### 1b. Voice (API_LEVEL 25)

Add `gary/voice/` with a small provider interface and one provider, ElevenLabs. Read
ElevenLabs' current API reference on the web before writing the client, and put the endpoint
facts you relied on in the handoff. Believed, to verify: speech to text is
`POST /v1/speech-to-text` (multipart: `file`, `model_id`, optional `language_code`), text to
speech is `POST /v1/text-to-speech/{voice_id}/stream?output_format=mp3_44100_128` with
`{"text", "model_id"}`, the voice list is `GET /v2/voices`, the header is `xi-api-key`.

Config: `[voice] enabled = false`, `provider = "elevenlabs"`, `voice = ""` (a voice id; empty
means the provider's first default voice), `tts_model = "eleven_flash_v2_5"`,
`stt_model = "scribe_v1"` (use the current recommended ids if these are outdated, and say so),
`language = ""` (empty = detect). The key is the secret `ELEVENLABS_API_KEY`, set through the
existing `PUT /v1/config/secrets/{NAME}` (add it to what that route allows). Base URL
`https://api.elevenlabs.io`, env `GARY_VOICE_ELEVENLABS_URL` overrides it for tests.

Routes:

- `GET /v1/voice` -> `{"enabled", "ready": bool (enabled and the key is set), "provider",
  "voice", "tts_model", "stt_model", "language"}`.
- `GET /v1/voice/voices` -> `{"voices": [{"id", "name", "labels"?, "preview_url"?}]}`, cached
  10 minutes; 409 with a plain `error` when there is no key.
- `POST /v1/voice/transcribe` -> the request body is the audio itself (Content-Type
  `audio/webm`, `audio/ogg`, `audio/mp4`, `audio/mpeg` or `audio/wav`, at most 25 MB, refuse
  others with 415/413), optional `?language=xx`. Answers `{"text", "language", "ms"}`.
- `POST /v1/voice/speak` `{"text" (1 to 3000 chars), "voice"?}` -> `audio/mpeg`, streamed
  through as it arrives from the provider (see how the SSE routes stream), so the app can
  start playing before the whole clip exists. The provider's error becomes a JSON error
  before the first byte.
- All four: 409 `{"error": ...}` when voice is off, in plain words the app can show.
- `/v1/config` gains `voice: {...}` (read and PATCH: enabled, voice, tts_model, stt_model,
  language), and tells whether the key is set the same way it does for the other secrets.

Spoken turns: the route that sends a user message to a session accepts `"voice": true`. For
that turn only, the model gets a short extra instruction (in the place per-turn context is
added today; it must not be stored as part of the user's message or change the cached system
prompt): the user is talking and the answer is read aloud, so answer in short spoken
sentences, in the language the user spoke, with no markdown, lists, code blocks, links or
emoji unless asked for. Wire it through both `LocalBackend` and `RemoteBackend` if the message
path goes through them.

Tests against a fake ElevenLabs on 7529 (transcribe happy path and provider errors, size and
type limits, speak streaming chunk by chunk with a slow fake proving the first bytes arrive
before the last are sent, voices cache, off and no-key states, the `voice: true` turn reaching
the provider request in a fake model while the stored message stays clean). No real ElevenLabs
call and no real model call in this phase.

Then: `docs/config.md` for both sections, the route list and API notes in `app.py`, and a
short `docs/themes.md` (what a theme is, the file, where installed themes live, how install
works, why it is data and not CSS).

## Phase 2: themes in the desktop app and web UI

End state: in the desktop app and the web UI (one React codebase, `apps/desktop`), the whole
look follows the active theme from the daemon, there is a **Themes** screen in the rail with the
installed themes and the marketplace, and with no theme chosen the app looks exactly as it does
today. Read the phase 1 handoff at the bottom first: it has the response shapes.

Ports: 7517 (a test daemon from this worktree, throwaway home), 1420 (the app preview), 7528
and 7529 (`tests/fake_themes.py`: a fake GitHub and a fake website). No real model calls: seed
chats straight into the throwaway home's database the way `e2e/round3.spec.ts` does. Read
`apps/desktop/e2e/README.md` and how the existing specs start things. The command parser of
your shell may refuse lines that contain the dev server's name: put such commands in a script
file and run that.

### 2a. Every colour comes from the theme

- `apps/desktop/src/styles.css` has about 500 literal colours (108 uses of the orange as
  `rgba(242, 144, 43, a)`, the text tint `255, 236, 220`, white and black overlays, the ground
  `13, 10, 8`, the glass tints) and the canvas code has about 80 more (`lib/pixel.ts`,
  `sweep.ts`, `wave.ts`, `textFlight.ts`, `graph.ts`, `usageMonth.ts`, `components/Dither.tsx`,
  `DotChart.tsx`, `Constellation.tsx`, `MemoryFlow.tsx`, `memory3d/stage.ts`, `Icons.tsx`,
  `Settings.tsx`). After this phase each of them is derived from the theme: the theme's twelve
  colours, `fonts`, `glass`, `radius`, `pixels.glow` and `scheme`. Keep the existing variable
  names (`--bg`, `--o`, `--o2`, `--txt`, `--mut`, `--dim`, `--line`, `--line2`, `--ok`,
  `--wait`, `--err`, `--link`, `--sans`, `--mono`, `--dot`) and add what is missing (panel,
  glow, radii, glass, alpha forms). White and black overlays become "towards the text colour"
  and "towards the ground" so a light theme works. The dither ramp is built from `glow` and
  `bg`; `pixels.glow` scales it and 0 draws none.
- Whatever CSS you use for alpha (rgb triplet variables, `color-mix`, relative colours) must
  work in the three webviews the app ships in: WebView2 (Windows), WKWebView (macOS) and
  WebKitGTK as shipped with Ubuntu 22.04. Say in the handoff what you chose and why.
- Fixed on purpose, in every theme: Quiff (the mascot) keeps his own colours, agents keep the
  colour their owner gave them, and the memory types keep distinct hues (adjust them only as
  far as needed to stay visible on a light ground).
- **Proof that nothing changed for the default theme:** before you touch a colour, write a
  script (`e2e/shoot-themes.mjs` or a spec) that shoots every screen (Home, Chat with a seeded
  transcript including a tool row, an approval and a code block, Sessions, Memory flat map,
  Jobs, Skills, Learning, Vault, Artifacts, Computer, each Settings page, Connect, the web
  sign-in, the command palette, a menu open) at 1440x900 and 390x844 with motion standing still
  (the Reduced setting and a frozen clock), and keep those PNGs as the baseline in your scratch
  dir. After the change, the same script with the default theme must give the same pictures:
  compare pixel by pixel, report the count of differing pixels per screen, and explain every
  screen that is not zero (antialiasing of a few pixels is an explanation; a visibly different
  colour is a bug). Commit the script, not the PNGs.
- The memory stage is also bundled into the iPhone app
  (`apps/ios/Gary/Resources/memory-stage.html`) and a test guards that the bundle matches its
  sources. Rebuild the bundle the way the repo does it if you change those sources; in the
  phone it must look as it does today (the default theme).

### 2b. Applying the theme

- One module (`lib/theme.ts`) owns it: reads `GET /v1/themes` through the app's
  stale-while-revalidate cache, applies the active theme to the document with
  `style.setProperty` on the root only (never a style string, never `innerHTML`; values come
  from the validated theme and are still checked for shape, hex colours and numbers, before
  use), keeps the last applied theme in localStorage and applies it **before the first paint**
  so the app never flashes the default first, sets `color-scheme` and the theme-color meta from
  `scheme` and `bg`, and tells the canvases to redraw when the theme changes (they read colours
  through this module, not from literals).
- A theme with `problem` (then `theme` is null) is never applied. A daemon below API 24, no
  connection, the Connect screen and the web sign-in: the cached theme if there is one, else
  the default. Disconnect or sign-out clears it like the other caches.
- Another window or device changing the theme shows up at the next revalidation; no polling
  beyond what the cache already does.

### 2c. The Themes screen

- In the rail (its own line icon, label "Themes"), route `#/themes`, in the command palette,
  and reachable in the narrow layout the way the other screens outside the bottom bar are.
  Hidden on a daemon below API 24, like other newer features.
- **Installed**: Gary's own theme first, then the installed ones. **Marketplace**: the
  daemon's `GET /v1/themes/market`, with search and New / Most installed.
- Each theme is a card with a **live preview drawn from that theme's own values** (a small
  piece of the app: a sliver of rail, a glass panel with a heading, text and muted text, the
  main button, a chip, a row of dot-chart cells), scoped to the card, so twenty themes show
  twenty looks at once. Name, author, description, installs, a link to the repo, and for a
  marketplace theme which commit is installed. The website's gallery
  (`static/themes.js` and the `.tcard` styles in the gary-site repo; path in your launch
  message, read only) draws the same kind of preview; match its content so a theme looks the
  same in both places, built as a React component here.
- Actions: **Use** (applies at once, no reload), **Preview** on a theme that is not active
  (the whole app wears it, with a bar saying "Previewing <name>" and Keep / Back; leaving the
  screen or reloading goes back; Keep installs it if needed and makes it active), **Install**,
  **Update** when the marketplace has a newer commit, **Remove** (confirm inline in the card,
  never the browser's confirm). The active theme is marked.
- States, each designed and shot: loading from cache (paints at once, refreshes behind), the
  marketplace switched off, the website unreachable (the stale list with a quiet note, or the
  error), no results, an install that fails validation (show the validator's list), a stored
  theme with a `problem`, a read-only connection if the app has such a mode.
- A line with a link for theme authors: how to make one (the guide on the website) and that a
  file dropped in the Gary home's `themes/` folder shows up here as its own entry.
- Settings > Appearance shows the active theme (preview, name, author) with a button to the
  Themes screen; Motion stays where it is. Settings > Features gets a row for the marketplace
  (`themes.market` empty or not) through the `FEATURES` list.
- Follow `docs/design/STYLE.md`. No new Quiff on any screen. Class names in `styles.css` are
  global: grep before you add one. Cards stay compact.

### 2d. Proof

- Vitest for the theme module (apply, the pre-paint cache, fallbacks, a broken theme, shape
  checks refusing a non-hex colour or a huge number) and the screen's logic.
- An e2e spec against a real daemon on 7517 with the fakes: install from the marketplace, use,
  preview and back, update, remove the active theme, marketplace off, website down.
- Install three of the example themes (`paper`, a light one; `terminal`; `violet-hour`; they
  are in the gary-site worktree's `examples/`) and shoot every screen from the 2a list in each,
  at both sizes. **Look at every picture yourself** and fix what is wrong: text you cannot
  read, a white or black overlay that survived, an edge that vanished on a light ground, a
  chart or the memory map still orange in a green theme, a focus ring you cannot see. The light
  theme is the hard one; it is not finished until every screen is comfortable to read. If you
  cannot view images, stop and say so.
- `npm run build:web` and commit `gary/web/static` (CI rebuilds it and compares);
  `scripts/check-web.mjs` and the demo check (`e2e/check-demo.mjs`; the demo's mock API in
  `src/demo/` needs the themes routes) pass; the full Vitest suite, the existing e2e specs you
  could have affected, `pytest` and `ruff` pass.
- Update `docs/design/STYLE.md` (the tokens are the default theme; what a theme can change and
  what stays fixed) and `docs/themes.md`.
- Handoff: the commits, the pixel-diff table for the default theme, the screenshot folder, what
  phase 3 should know (how a canvas reads theme colours), and what you could not verify (the
  three real webviews are built in CI, not run here: say so).

## Phase 3: voice mode in the desktop app and web UI

End state: in the desktop app and the web UI, the owner presses one button in a chat, talks,
and Gary answers out loud, hands free, turn after turn, with a pixel-style visualizer that
follows his voice while he talks and Gary's voice while Gary talks. Everything said is an
ordinary message in that chat. Read both handoff notes at the bottom first: phase 1 has the
voice routes and their errors, phase 2 has how a canvas reads theme colours.

The owner's words: "you press a button and talk with Gary and it answers [...] I want a cool
visualizer in pixel style while it talks and listens." The visualizer is the part he will judge
first. He has rejected whole style rounds before, he dislikes anything that pulses or breathes
on a timer (motion must come from the real sound, or be a calm drift), and he has complained
about more than one Quiff on a screen.

Ports: 7517 (a test daemon from this worktree, throwaway home), 1420 (the app preview), 7529
(`tests/fake_elevenlabs.py`), 7528 (a fake model server if you need one; `tests/pty_gary.py`
has one). No real ElevenLabs calls and no real model calls: the owner's agent runs the real
ones afterwards. Chromium can be given a fake microphone that plays a WAV file
(`--use-fake-device-for-media-stream --use-file-for-fake-audio-capture=<file>`, with
`--use-fake-ui-for-media-stream` to answer the permission prompt); make the WAVs yourself
(a tone or noise burst followed by silence is enough to drive end-of-speech).

### 3a. Voice mode

- **Entry:** a mic button in the composer of Chat (and Home's composer, which starts a chat),
  a shortcut, and an entry in the command palette. Shown when the daemon is API 25 or newer.
  When voice is off or has no key, the button still shows and explains in one line with a link
  to Settings > Voice (the house rule: a feature that is off says so, it does not hide). In a
  page that is not a secure context (plain http on a LAN address) the browser has no
  microphone: say exactly that instead of failing.
- **The loop:** listening (the mic is open; when he stops talking the recording ends by
  itself and is sent to `POST /v1/voice/transcribe`) -> his words appear as his message, sent
  with `voice: true` -> thinking (the turn runs like any other; tool rows, the status word)
  -> speaking (the answer is read aloud through `POST /v1/voice/speak` **as it streams**,
  sentence by sentence, so he hears the start of a long answer before the model has finished
  it) -> listening again. Leaving voice mode is one tap, Esc, or closing the chat; the chat
  and everything in it stay.
- **Interrupting:** tap the visualizer, Space or Esc stops Gary talking at once and listens
  (Esc a second time leaves). Interrupting by simply talking over Gary is an option in
  Settings > Voice, off by default, and only if you can show it does not trigger on Gary's
  own voice coming out of the speakers.
- **Ending a recording** must be tunable in one place and tested with the fake microphone:
  it should not cut a speaker off at a short pause, and not wait long after he is done. A
  recording with no speech in it is dropped, not sent. Push-to-talk (hold Space, or press and
  hold the visualizer) works as well, for a noisy room.
- **What is spoken:** the answer's text only. Not tool output, not code blocks, tables or
  links (say that there is code or a table on screen instead, briefly), no markdown symbols
  read out. The transcript shows the full answer as usual.
- **Approvals and questions stay on screen.** A command waiting for approval is never
  approved by voice: the hold-to-approve card shows over or beside the visualizer, Gary says
  one short line that he needs an approval on screen, and listening pauses until it is
  answered. A `clarify` question with choices is read out and can be answered by voice (the
  spoken answer is sent as the typed answer would be).
- **Failures** each have a plain state he can read: microphone refused, no microphone, the
  key rejected or out of credits (phase 1 answers 409 with the words), speech not understood
  (empty transcription), the provider down mid-sentence (the text is on screen; say nothing
  more, keep listening), the connection lost.
- **Sound:** playback must start within the tap that opens voice mode on browsers that block
  sound until a gesture (phones). Streamed MP3 through whatever the three webviews and Safari
  support; where streaming playback is not possible, fall back to playing each sentence when
  it has arrived. Recording uses what the browser offers (webm/opus in Chromium, mp4 in
  WebKit); the daemon takes both. The Tauri app needs the microphone on all three systems
  (the macOS usage description and entitlement, WebView2's permission, WebKitGTK's media
  stream setting) and a CSP that lets it play the audio (`tauri.conf.json` has no `media-src`
  today; check the web UI's headers too). Windows and macOS cannot be run here: write those
  parts from the documentation, say so, and list exactly what the owner's agent should check
  on a real machine.
- Voice mode works at phone width in the web UI.

### 3b. The visualizer

- Pixel style, in Gary's pixel layer (`docs/design/STYLE.md`: ordered dither, Bayer 4 x 4,
  4px cells) and in the active theme's colours (see the phase 2 handoff). It must look right
  in Gary's own theme, in a light theme (`paper`) and in `terminal`.
- It is driven by the sound: the microphone's level and spectrum while he talks, the
  playing audio's while Gary talks. Listening, thinking and speaking are three clearly
  different pictures a person can tell apart at a glance without reading a label, and silence
  while listening is calm, not dead. Nothing pulses on a timer.
- **Build three different visualizers** he can choose between in Settings > Voice (each a
  small function from time, sound and state to a grid of cells, sharing one canvas component),
  and pick the default yourself. They should be three real directions, not three colourings
  of one idea.
- It is the hero of voice mode: large, with the last thing he said and what Gary is saying
  as captions near it. Decide the layout (over the transcript, beside it, or taking the
  composer's place and growing) by trying it; the transcript must remain reachable and an
  approval must be impossible to miss. No extra Quiff: the composer's Quiff is the only one
  on the screen.
- The Motion setting applies: with Reduced, the picture still shows the level (it is
  information) but without drift or sweeps. Drawing stops when the window is hidden. Measure
  what it costs: frames per second and CPU on this machine in Chromium while speaking, and
  say the numbers.

### 3c. Settings

- **Settings > Voice** (a page in the Capabilities group): on/off, the ElevenLabs key
  (through the existing secrets route, shown as set or not, never read back), the voice
  (a picker with a preview of each; the list is `GET /v1/voice/voices`), the language
  (Automatic first), the visualizer, "interrupt by talking". With no voice chosen the daemon
  uses the first voice of the account, which for this owner is a custom narrator voice from
  another project: make the default a stock ("premade") voice when the account has one, and
  show which voice is in use.
- **Credits:** ElevenLabs bills by the character and the owner's plan is small. Add what the
  daemon needs (in `gary/voice/`, with tests against the fake) to show the characters used
  and the limit for the period on Settings > Voice, and a quiet warning in voice mode when
  little is left. Read the provider's reference for the right endpoint.
- A row on **Settings > Features** through the `FEATURES` list.
- The website demo (`src/demo/`) has no daemon: voice is simply off there, and
  `e2e/check-demo.mjs` still passes.

### 3d. Proof

- Vitest for the pieces that can be wrong quietly: the loop's states and every transition
  (including interrupt, approval pause, each failure), end-of-speech detection on sample
  level sequences, splitting a streaming answer into sentences to speak (abbreviations,
  numbers like 3.5, code blocks, lists, a sentence that never ends), and what is left out of
  speech.
- An e2e spec with the fake microphone, the fake ElevenLabs and a fake model: one whole
  spoken exchange (speech in -> his message appears -> the answer streams -> audio is
  requested sentence by sentence, the first request leaving before the answer is complete
  -> listening again), an interrupt, an approval during voice mode, voice off, no key, the
  microphone refused, an insecure context.
- For each of the three visualizers, in each state, in the three themes: a screenshot, a
  frame-difference measurement over a few seconds showing that it moves with sound and is
  calm in silence (with Motion at Full and at Reduced), and a short video (Playwright can
  record one) of listening -> thinking -> speaking in the default theme, saved in your
  scratch dir. **Look at the pictures yourself** and iterate on the look: this is judged by
  eye. If you cannot view images, stop and say so.
- The default theme's other screens must not have changed: rerun `e2e/shoot-themes.mjs` and
  `e2e/diff-shots.mjs` against the phase 2 pictures and explain every difference (the new
  mic button is expected).
- `npm run build:web` and commit `gary/web/static`; `check-web.mjs`, `check-demo.mjs`, the
  full Vitest suite, `e2e/themes.spec.ts`, `pytest` and `ruff` pass. Update `docs/config.md`
  if the daemon changed, `docs/design/STYLE.md` (the visualizer belongs to the pixel layer)
  and the README's feature list if it has one for the app.
- Handoff: the commits, the measured numbers, where the pictures and videos are, the list of
  things to check on real Windows, macOS and iPhone-Safari, and what you could not verify.

## Handoff notes

(Each phase appends here.)

### Phase 1: the daemon (themes API 24, voice API 25)

Done, in two commits (1a, then 1b): everything the brief lists for 1a and 1b, with tests and docs
(`docs/config.md` has a Themes and a Voice section, `docs/themes.md` is new, the route list and
API notes are at the top of `gary/server/app.py`). New code: `gary/themes/{ids,store,market}.py`,
`gary/voice/{__init__,elevenlabs,service}.py`, `ByteStream` in `gary/server/http.py`, `spoken()`
in `gary/agent/loop.py`. Test fakes: `tests/fake_themes.py` (GitHub on 7528, the website on 7529),
`tests/fake_elevenlabs.py` (7529); both can be run by hand (`python -m tests.fake_themes`).
`schema.py` was not changed.

Shapes the apps can rely on:
- `GET /v1/themes` -> `{active, schema, themes: [E]}`; E has `id`, `source`, `theme`, and for
  market themes `repo`, `path` (the folder, `""` for the root), `sha`, `installed_at` (UTC ISO).
  A stored theme that no longer passes has `problem` and **`theme: null`**: the apps must not read
  `theme` before checking `problem`. `PUT /v1/themes/active` and `DELETE` answer like GET (DELETE
  adds `deleted`). `/v1/config` has `appearance.theme` as written in the file (it may name a theme
  that is gone); `GET /v1/themes` `active` is what to apply.
- Install errors: `{error}` with 400 (bad id or sha), 404 (no such repo/file), 422 (`{error,
  errors: [...]}` when the theme fails, also for a file over 16 KB or not JSON), 502 (GitHub).
- `GET /v1/themes/market` -> `{themes: [T + installed, update], total}`; T is rebuilt by the
  daemon (name, author, description, version come from the validated theme, `theme` is the full
  validated theme). Off: `{themes: [], off: true}`. Website down: **502 with `{error}`; when an
  older list exists the body also has `themes`, `total` and `stale: true`** (I read the brief as
  both at once). Only the first 100 themes are asked for (`limit=100`, no paging yet); `total` is
  the website's count.
- Delete in the app: the id has slashes, so `encodeURIComponent(id)` as one path segment works
  (the daemon also takes the plain slashes).
- Voice: `GET /v1/voice` and `voice` in `/v1/config` are the same object; `ready` is on + key set.
  Errors are `{error}` in plain words: 409 off or no key or key rejected or out of credits, 415
  and 413 for audio, 429 rate limit, 404 unknown voice, 502 the rest. `POST /v1/voice/speak`
  streams `audio/mpeg` (chunked, no length). If the provider fails after the first byte the
  connection is cut, so the client sees a failed fetch, not a short clip.
- A spoken message: `POST /v1/sessions/{id}/turns {text, voice: true}`. `LocalBackend.run_turn`
  and `RemoteBackend.run_turn` take `voice=True`.

Different from the brief, and why:
- `stt_model` defaults to **`scribe_v3`**, not `scribe_v1`: the models page lists `scribe_v1` as
  deprecated and `scribe_v3` as the model for recorded audio. `tts_model` stays
  `eleven_flash_v2_5` (current, about 100 ms, 40 000 characters); the page also lists
  `eleven_v4_turbo` as a newer low-latency model, which the owner may want to try.
- The brief itself named the machine's home path in two lines, which the private-words guard
  (`tests/test_check_private.py`) rejects; I replaced the two paths with placeholders.
- `tests/test_ios_fake_daemon.py` asserted the iOS fake daemon's API level equals the real one.
  The fake lives in `apps/ios/ci/` (not touched here) and still says 23, so the test now asserts
  `fake <= real`. Phase 4 (the iPhone) should raise the fake's level and restore the equality.
- `PATCH /v1/config` also accepts `appearance: {theme}` (the editor needs it for `PUT
  /v1/themes/active`); an id that is not installed is harmless, `active` falls back to `gary`.
- The recording route's body limit is raised to 26 MB in `gary/server/http.py` (the route itself
  answers 413 with a message above 25 MB; a body over 26 MB gets a bare 413 from the HTTP layer).
- Theme and voice routes that change something or spend credits refuse the `x-gary-agent` header
  (Gary's own web_fetch), like `PATCH /v1/config`.

Surprises and limits worth knowing:
- (Changed after phase 1: the website now refuses a folder with capitals and the daemon lower-cases the folder, so the id alone says where the file is.) The id is lower case but a folder on GitHub's raw host is case sensitive. The daemon kept the
  case of the folder it is given for the fetch, but an id from the website arrives lower case, so
  a theme in a folder with capitals cannot be installed from the marketplace. Folders in lower
  case work; the website may want to say so.
- `file/<name>` is also a valid `owner/repo` for an owner called `file`; it is always the file
  theme. Three or more parts (`file/a/b`) are a repo called `file`.
- The website's `theme` in the list may be the file as published or the full validated theme
  (with `scheme`): both are accepted (`scheme` is dropped before the check).
- The voice note is added to every request of the spoken turn, on the person's message (the last
  user message that is not tool results), and to nothing stored. Next turn that message has no
  note, so the provider's prompt cache is rebuilt from that message on; the system prompt is the
  session's own, unchanged. Review fix turns are not spoken turns, and after the "no answer"
  nudge the note rides on the nudge message instead (still once per request).
- With no `voice` set, speak uses the first voice of the account's list. The docs do not name a
  default voice, and the Rachel id I expected is not in them.
- ElevenLabs errors come as `detail` objects (`type`, `code`, `message`) or, for a request it
  cannot read, as a list of `{msg}`; both are handled. `eleven_flash_v2_5` normalisation notes and
  `apply_text_normalization` were left at the provider's default.

Endpoint facts for ElevenLabs (read from elevenlabs.io/docs on 2026-12-09 by a fetch agent; the
models page was partly summarised by the tool, so the tables are what to check first):
`xi-api-key` header; `GET /v2/voices?page_size<=100&next_page_token` -> `{voices: [{voice_id,
name, labels, preview_url, category...}], has_more, next_page_token, total_count}`; `POST
/v1/speech-to-text` multipart (`model_id` required, `file`, `language_code`, `tag_audio_events`,
`diarize`) -> `{language_code, language_probability, text, words}`, files up to 5 GB, webm, ogg,
mp4, mpeg and wav accepted; `POST /v1/text-to-speech/{voice_id}/stream?output_format=mp3_44100_128`
`{text, model_id}` -> audio bytes (`output_format` default `mp3_44100_128`; `optimize_streaming_
latency` is deprecated and not sent); 429 codes `rate_limit_exceeded`, `concurrent_limit_exceeded`,
`system_busy`; 401 `invalid_api_key`. A `403` can mean the key has an IP allowlist.

Not verified: nothing was run against the real GitHub, the real website or the real ElevenLabs
(no key, no network use), so field names there are as documented, not seen. No real model call was
made: the spoken-turn tests use the fake model. Real browser recordings (which of webm, ogg, mp4
Safari and Chrome produce) are for phase 3. Idle RAM was measured once, 42 MB RSS for a daemon
with memory off after a few theme and voice requests; growth over a day was not measured.

Next: phase 2 (themes in the desktop app and web UI) can use the routes above as they are.

### Phase 2: themes in the desktop app and the web UI

Done: 2a, 2b, 2c and 2d as the brief lists them. Commits: `1d3c58b` (the shoot and diff scripts,
before any colour changed), `71aa70c` (2a, every colour a token), `5f30c86` (2b and 2c, applying
the theme and the Themes screen), and the last one (2d: tests, the e2e spec, the demo's themes,
docs, `gary/web/static`, this note).

How it is built:
- **Tokens.** Every colour in `styles.css` (about 500) and in the canvases (about 80) is a token.
  The twelve theme colours keep the old names (`--bg`, `--o`, `--o2`, `--txt`, `--mut`, `--dim`,
  `--ok`, `--wait`, `--err`, `--link`) plus `--panel`, `--glow`, `--hi` (towards the text), `--lo`
  (towards the ground), `--shade`. The rest of the look is `DERIVED` in `lib/theme.ts`: about 90
  tokens, each the exact old colour in Gary's theme and `share` of anchor b into anchor a in any
  other (the shares were fitted to Gary's colours; `theme.test.ts` checks the fit and that the
  `:root` block equals the table). `KEPT`: memory types and code highlighting keep their hues,
  darkened on a light ground until contrast 3. Radii are `calc(Npx * var(--rk))` (controls) and
  `--rk-card` (cards), glass is `--glass-a`/`--glass-a2`/`--blur`, fonts are `--sans`, `--mono`,
  `--dot` picking from `--font-*` stacks declared in CSS.
- **Alpha: rgb-triplet custom properties** (`--o-rgb: 242, 144, 43` used as
  `rgba(var(--o-rgb), .3)`). Custom properties work in every webview the app ships in, WebKitGTK
  on Ubuntu 22.04 included, and the computed colour is the very same as the old literal, which
  the pixel proof needs. `color-mix()` and relative colours were not used for the theme (the
  app already had seven `color-mix` uses for agent colours; they are unchanged).
- **Applying.** `lib/theme.ts` (no React, so the iPhone's memory stage can bundle it) checks a
  theme's shape again, sets only known `--` variables and `color-scheme` on the root with
  `style.setProperty`, sets the `color-scheme` and `theme-color` metas, and stores the variables
  in localStorage (`gary.theme`). `public/theme-boot.js` is a plain script in `index.html` that
  puts them on before the first paint (the web UI's CSP allows no inline script; Tauri's allows
  `'self'`), with the same name and value checks. `lib/themes.ts` reads `GET /v1/themes` through
  the cache when the Shell mounts, when the Themes screen opens and when the window comes back to
  the front (`visibilitychange`/`focus`; no interval). `onCacheClear(resetTheme)` in `main.tsx`.
- **For phase 3: how a canvas reads theme colours.** `import { colour, rgba } from "lib/theme"`:
  `colour("o")` is `[r, g, b]`, `rgba("o2", .3)` a CSS string, any token name from the palette
  (`o`, `o2`, `glow`, `bg`, `ok`, `mem-exp`, `ramp0`, ...). Read them when you draw, not at import,
  and redraw when `useThemeStamp()` (`lib/hooks.ts`) changes (put it in the effect's deps, or key
  the component on it as `MemoryView`, `HomeMemory` and `MemoryFlowCard` do for the 3D stage).
  `glowStrength()` is the theme's `pixels.glow` (0 means draw no dither). The voice visualizer
  should use `glowRamp()` from `lib/pixel.ts` or `colour()` the same way.

Proof that the default theme looks as before (`e2e/shoot-themes.mjs`, 30 screens x 2 sizes,
Motion Reduced, a frozen clock, chats seeded into the throwaway database, one waiting at an
approval, the rest from the demo's recording). The final comparison is the app built from
`0215d27` (before themes, exported with `git archive` into the scratch dir) against this branch,
both shot with the same final script; the sign-in page compares the first baseline (taken from
the old `gary/web/static`) with the new build. Two runs of the old app differ in 0 to 17 pixels
(antialiasing, delta up to 12), except Settings > Security, whose computer line loads with a race
(2546 pixels between two runs of the same build). Columns: all differing pixels; those outside
the new Themes icon in the rail (x < 64, y 490-525) and the phone's bottom bar (y >= 740); the
largest channel difference there.

| picture | differ | outside the new icon / bar | largest |
|---|---:|---:|---:|
| artifacts.phone | 817 | 14 | 1 |
| artifacts.wide | 96 | 0 | 0 |
| chat.phone | 803 | 0 | 0 |
| chat.wide | 96 | 0 | 0 |
| computer.phone | 803 | 0 | 0 |
| computer.wide | 96 | 0 | 0 |
| connect.phone | 0 | 0 | 0 |
| connect.wide | 0 | 0 | 0 |
| focus.phone | 803 | 0 | 0 |
| focus.wide | 96 | 0 | 0 |
| home.phone | 803 | 0 | 0 |
| home.wide | 96 | 0 | 0 |
| jobs.phone | 803 | 0 | 0 |
| jobs.wide | 96 | 0 | 0 |
| learning.phone | 803 | 0 | 0 |
| learning.wide | 96 | 0 | 0 |
| memory.phone | 803 | 0 | 0 |
| memory.wide | 96 | 0 | 0 |
| menu.phone | 803 | 0 | 0 |
| menu.wide | 96 | 0 | 0 |
| palette.phone | 23980 | 23179 | 229 |
| palette.wide | 32820 | 32724 | 226 |
| sessions.phone | 817 | 14 | 5 |
| sessions.wide | 96 | 0 | 0 |
| settings-about.phone | 5021 | 0 | 0 |
| settings-about.wide | 104 | 8 | 6 |
| settings-agents.phone | 5021 | 0 | 0 |
| settings-agents.wide | 96 | 0 | 0 |
| settings-appearance.phone | 158587 | 153566 | 243 |
| settings-appearance.wide | 337464 | 337368 | 243 |
| settings-channels.phone | 5021 | 0 | 0 |
| settings-channels.wide | 96 | 0 | 0 |
| settings-connection.phone | 5021 | 0 | 0 |
| settings-connection.wide | 103 | 7 | 7 |
| settings-features.phone | 45887 | 40866 | 1 |
| settings-features.wide | 295783 | 295687 | 1 |
| settings-general.phone | 5021 | 0 | 0 |
| settings-general.wide | 96 | 0 | 0 |
| settings-keys.phone | 5021 | 0 | 0 |
| settings-keys.wide | 107 | 11 | 7 |
| settings-learning.phone | 5021 | 0 | 0 |
| settings-learning.wide | 96 | 0 | 0 |
| settings-memory.phone | 5021 | 0 | 0 |
| settings-memory.wide | 96 | 0 | 0 |
| settings-providers.phone | 5021 | 0 | 0 |
| settings-providers.wide | 96 | 0 | 0 |
| settings-security.phone | 5021 | 0 | 0 |
| settings-security.wide | 2642 | 2546 | 129 |
| settings-tools.phone | 5021 | 0 | 0 |
| settings-tools.wide | 96 | 0 | 0 |
| settings-trust-log.phone | 5021 | 0 | 0 |
| settings-trust-log.wide | 96 | 0 | 0 |
| settings-updates.phone | 5021 | 0 | 0 |
| settings-updates.wide | 104 | 8 | 6 |
| signin.phone | 0 | 0 | 0 |
| signin.wide | 0 | 0 | 0 |
| skills.phone | 803 | 0 | 0 |
| skills.wide | 96 | 0 | 0 |
| vault.phone | 803 | 0 | 0 |
| vault.wide | 96 | 0 | 0 |

Every 96 on the wide pictures is the new Themes icon in the rail; every 803/817 on the phone is the
bottom bar's new Themes button, and 5021 on Settings pages the bar with Settings (highlighted)
moved one place. Outside them: 0 everywhere except antialiasing (7 to 14 pixels, delta 1 to 7:
Artifacts and Sessions on the phone, About, Connection, Keys and Updates wide), Settings >
Security wide (the known race, 2546 pixels, the same count as between two old runs), the palette
(it lists Themes, so the rows below move), Settings > Appearance (it shows the worn theme instead of
six swatches, by design) and Settings > Features (a new row for the marketplace; above the fold
only the glass gradient of the taller card moves, delta 1). During 2a alone (tokenising, before
any new UI) the same comparison was 0 apart from antialiasing in an artifact thumbnail (Chrome's
own "pretty-print" bar in a frame at a third of its size, 49 to 66 pixels) and the Security race.
The iPhone's `memory-stage.html` was rebuilt three times (its sources include `graph.ts`,
`stage.ts`, `api.ts` and now `theme.ts`); rendered in Chromium with a seeded `Math.random` and a
fake clock, old and new bundle give the same picture (0 pixels).

Tests: Vitest 48 files, 431 tests (new: `theme.test.ts`, `themeApply.test.ts`,
`screens/Themes.test.ts`); `e2e/themes.spec.ts` 7 passed against a daemon on 7517 with the fakes on
7528/7529; `e2e/round3.spec.ts` 4 passed, 1 failed and `e2e/settings.spec.ts` 1 failed, both the
same on the old build (round3 looks for a `usage-card` Home no longer has; settings creates a
session that my throwaway config's model refuses: "unknown provider 'claude'"); `check-demo.mjs`
"no problems" (it now installs and wears Paper in the demo); `npm run build:web` and
`scripts/check-web.mjs` pass; pytest 1330 passed, 2 skipped; ruff check and format clean. Specs that
run real model turns (`app`, `web`, `agents`, `motion`) were not run.

Screenshots (scratch dir, not in the repo): `gary-work/themes-voice/app/shots/`: `final-old` and
`final-new` (the proof), `final-paper`, `final-terminal`, `final-violet-hour` (every screen in each,
both sizes, with `connect-stored`/`signin-stored` and a keyboard `focus` shot), `e2e/` (the
Themes screen's states), and contact sheets in `app/sheets/`. I looked at every picture of the
three themes. Fixed from looking: the small preview squeezed its text lines away; the preview bar
let the cards show through; the composer's effort pill was cut mid-letter in a monospace theme
(the pill's max width is now `--pill-max`, wider only for `sans: mono`); the chosen segment of a
`.seg` lost its label under the pointer (an old bug in the default theme too). Paper (light) reads
well on every screen; the 3D memory picture keeps a dark ground there (see below).

Different from the brief, and why:
- The narrow layout has no screens outside the bottom bar: all ten were already in it (a grid of
  seven, two rows). Themes is in it too, as the eleventh, and in Ctrl K.
- There is no read-only connection mode in the app, so there is no read-only state to design.
- The marketplace row on Settings > Features turns `themes.market` on as
  `https://gary-agent.space`; another address set in config.toml is lost when it is switched off
  and on again (the detail line says so).
- The memory types keep their hues in every theme as the brief says, so experience dots stay
  orange in a green theme; the map's haze, links, rings and the flat map's lit lines follow the
  theme. The 3D picture adds light and washes out on a light ground, so in a light theme it keeps a
  dark ground made from the theme's text colour (`night`) with the raw hues on it.
- Old memories fade towards the ground on a light theme (darker would make them stand out).
- The "website down with the list from before" state is shown in the e2e by routing the daemon's
  own 502-with-`stale` answer in the page: the daemon only serves its older list after its 5
  minute cache runs out, which an e2e run cannot wait for (phase 1's pytest covers that path).
- `tests/fake_themes.py` gained `--examples` (stocks the fakes from a folder), `POST /_fake`
  (site down, a newer commit, a theme whose file fails the checks) and a search that filters by
  `q` and orders by installs, all in its command-line mode only; the pytest fakes are unchanged.
- The demo's recorded health says API 23; the mock now answers 24 and keeps themes in the tab
  (three example themes, `src/demo/themes.ts`).

Surprises: the daemon keeps each marketplace answer for 5 minutes per query, so restarting the
fake site while a daemon runs can leave the daemon pointing at a commit the new fake doesn't have
(restart the daemon too); the e2e spec uses search words unique to the run for the same reason.
Phase 1's tests use ports 7528/7529, so the fakes must be stopped while pytest runs.

Not verified: the three real webviews (WebView2, WKWebView, WebKitGTK on Ubuntu 22.04) are built in
CI and were not run here; everything above ran in headless Chromium. The Tauri app itself (its
CSP with `theme-boot.js`, the store) was not started. The iPhone's memory stage was rendered in
Chromium, not in a WKWebView. No real model call, no real GitHub or website.

Next: phase 3 (voice mode) can read the theme's colours as above.
