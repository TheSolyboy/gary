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
- Work only in this worktree (`/home/solve/drive2/claude-workspace/gary-themes-voice`) and in
  your scratch dir under `/home/solve/drive2/claude-workspace/gary-work/themes-voice/`. Commit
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

(Detailed by the owner's agent after phase 1 is verified.) Outline: every colour in
`apps/desktop/src/styles.css` and the canvas code (dither, sweeps, Quiff, charts, the memory
stage) comes from theme tokens, with the default theme rendering exactly as today (proved by
before/after screenshot diffs); the active theme is applied from `GET /v1/themes`, cached so
the first paint is already themed; a **Themes** screen in the rail (Installed + Marketplace,
live preview cards, install / update / remove / use, search and sort); Settings > Appearance
shows the active theme and links there; light themes are legible on every screen.

## Phase 3: voice mode in the desktop app and web UI

(Detailed after phase 2.) Outline: a mic button by the composer opens voice mode: a
pixel-style visualizer (ordered dither, Gary's pixel layer, the theme's colours) that reacts to
the microphone while listening and to the playing audio while Gary speaks, with a distinct
thinking state; hands-free turns (end of speech detected, the answer spoken sentence by
sentence as it streams, speak or tap to interrupt); the turn is an ordinary message in the
open chat; approvals stay on screen as hold-to-approve, never by voice; Settings > Voice (key,
voice picker with preview, language) and a row on Settings > Features; microphone permission in
the Tauri app on all three systems.

## Handoff notes

(Each phase appends here.)
