# End-to-end tests

`app.spec.ts` drives the built UI in headless Chromium against a real `gary serve`, takes a
screenshot of every screen, and runs one real chat turn: a harmless `ls`, then an `rm -rf` of a
folder the test makes, which waits for the approval (a click must not approve it, a hold does). The page is reloaded while the
approval waits, to prove that the app attaches to the running turn again.

```bash
npm run build
npx playwright install chromium            # once
GARY_E2E_URL=http://127.0.0.1:7517 \
GARY_E2E_HOME=/path/to/a/throwaway/gary/home \
GARY_E2E_SCRATCH=/path/to/a/scratch/dir \
GARY_E2E_SHOTS=/where/the/pngs/go \
npx playwright test
```

- Use a throwaway Gary home (its `serve.token` is read from `GARY_E2E_HOME`) whose default
  model is cheap, such as `claude/claude-haiku-5-5`. One run costs one short turn.
- The UI is served by `vite preview` on port 1420, which `gary serve` allows by default.
- The tests skip themselves when no token is given, so `npx playwright test` is safe in CI.

`phase-b.spec.ts` covers Jobs (add with a bad and a good schedule, run now on the model, read the
output, edit, pause, delete), Skills, Memory and Settings. The Memory test on `GARY_E2E_URL` only
reads, and fails if the page sends a PATCH or DELETE. Editing and deleting runs only against a
second daemon whose bank may be written:

```bash
GARY_E2E_MEM_URL=http://127.0.0.1:7519 \
GARY_E2E_MEM_HOME=/path/to/a/home/whose/bank/is/a/test/bank \
GARY_E2E_MEM_BANK=gary-desk-test \
npx playwright test e2e/phase-b.spec.ts
```

The test refuses to run unless that daemon's bank is the one named in `GARY_E2E_MEM_BANK`, and
never on banks `gary` or `hermes`.

## The 3D memory view

`memory3d.spec.ts` (same config and variables as above) reads the desk daemon's memory and
fails on any write: the view turning by itself, a drag that turns it and stops the turning, the
wheel, hover and click (the detail opens and the camera flies to the memory), a link in the
panel, search, a type filter, the keyboard, the reset button, the flat map on request (and
remembered), reduced motion (the loop goes to sleep), the loop stopping while the page is
hidden, the flat map with a note when WebGL is blocked, a made-up graph of 500 and 2000
memories (fps and open time go to `memory-3d-fps.json`), and a short video
(`memory-3d.webm`). Headless Chromium draws WebGL with SwiftShader on the CPU
(`--use-angle=swiftshader --enable-unsafe-swiftshader`, set in both configs), so its fps say
how the view scales, not what a GPU does.

## Home's Memory band

`home-memory.spec.ts` (same config and variables) checks Home's Memory band against the desk
daemon and fails on any request that is not a read: the numbers match `/v1/memory/stats`, the
small 3D picture turns on screen and sleeps when scrolled away or with reduced motion, the
range switch (one column per bucket, at most 30), the latest documents and where a click on one
leads, the flat picture without WebGL, and one plain line when memory is off or down (the
daemon's answers are changed in the page for those).

## Gary's own page and the marks in the lists

`gary.spec.ts` (`npm run e2e:gary`, its own config, a throwaway daemon and `tests/fake_compaction_model.py`,
no real model): a chat that finishes while another is open is green until it is opened, one that failed
is red, one in a window behind another waits for that window, and the page with its cards, its panel and
a session opened beside it. What its daemon needs is at the top of the file.

## The web UI

`web.spec.ts` drives the web UI as `gary serve` hands it out (no Vite server: build it with
`npm run build:web`; the daemon serves the files from disk), at desktop size and as a Pixel 7,
with its own config. It runs real chat turns, so the daemon's memory must be a throwaway bank,
and its config needs a second agent (`GARY_E2E_AGENT`, default `seneca`):

```bash
GARY_E2E_URL=http://127.0.0.1:7517 GARY_E2E_HOME=/path/to/a/throwaway/home \
GARY_E2E_MEM_URL=http://127.0.0.1:7517 GARY_E2E_MEM_HOME=/path/to/a/throwaway/home \
GARY_E2E_MEM_BANK=gary-webchat-test GARY_E2E_SHOTS=/where/the/pngs/go \
npx playwright test -c playwright.web.config.ts
```

It signs in with a wrong and then the right token, checks the cookie (`HttpOnly`,
`SameSite=Strict`) and that no token is stored in the page, and that Home is the app's Home.
Chat, all through the cookie (every write is checked for the CSRF header and no token): a turn
started from Home's prompt (desktop) or New chat in the top bar (phone), streamed, with the memory
flow's hits and dots; the session list beside the chat (over it on the phone); an old
`#/sessions/<id>` link opening the chat; one `rm -rf` approved and one denied (the folders are
checked); a file picked, one dropped and one pasted, read by the model; Stop on a running
command; Ctrl K's New chat, another agent and an effort, stored on the session. Then a job
paused and deleted (the cookie and CSRF path), Skills, the memory read only (fails on any write;
on the phone it pinches and taps the constellation through Chromium touch events), editing and
deleting a memory only on the test bank, Settings and sign-out (the old cookie is dead), and
last, on the phone only, the rate limit on wrong tokens. That locks signing in from 127.0.0.1 for
a minute, so wait before running it again. The chat tests cost about seven short turns.

## Compaction

`compaction.spec.ts` (its own config, `npm run e2e:compaction`, desktop and a 390 px phone with
touch) runs against a throwaway daemon whose model is `tests/fake_compaction_model.py`, a fake that
answers at once, reports the context size a test sets, and holds back the compaction's summary
call until the test lets it go (so a compaction can be looked at while it runs). It proves that
the spinner shows only in the chat being compacted, also after a reload and on a second device,
that a second request for the same chat starts no second compaction, that a compaction the agent
starts between two steps of its own turn shows too, and that the mark on the context meter moves
with a mouse, a finger and the keys, is held between 20 and 90 percent, is saved at once as the
config's `compression.threshold`, compacts nothing by itself when set below what a chat uses (it
says so, and the next message compacts), and goes back with the reason when a save fails.

```bash
python -m tests.fake_compaction_model --port 7712
# a throwaway home: model = "lokal/compact-test", [providers.lokal] type = "openai", base_url =
# "http://127.0.0.1:7712/v1", [compression] context_window = 100000, [memory] enabled = false,
# [security] sandbox = false
GARY_HOME=<home> gary serve --port 7711
GARY_E2E_COMPACT_HOME=<home> GARY_E2E_SHOTS=<dir> npm run e2e:compaction
GARY_E2E_THEME=file/paper ...   # again in a light theme the spec writes into the home
```

## Orchestrators

`orchestrators.spec.ts` runs against a throwaway daemon at API 40 or newer and the fake model of the
compaction test, at 1440 px and on a 390 px phone: two orchestrators made in the dialog, work given to
each, each panel with its own sessions only, those sessions in no list of chats, settings over a
reload, Home's choice, a job that delivers to one, old links, archive and delete. The head of the
file has the rig. Every picture it takes is also looked over by `look.ts` (words cut or on top of
each other, tails of letters cut, raw Markdown, a space before a comma), and fails on what it finds.
`gary.spec.ts` and `orchestrator.spec.ts` test the page of a Gary with one orchestrator (API 37 to 39)
and skip those tests on a newer one.

```bash
python -m tests.fake_compaction_model --port 7772
GARY_HOME=<throwaway> gary serve --port 7771
GARY_E2E_GARY_HOME=<throwaway> npm run e2e:orchestrators
```

## A long chat

`chat-window.spec.ts` (`npm run e2e:chat-window`) runs against a throwaway daemon and the fake model:
long chats written into its home by `seed_long_chat.py`, opened at the end, scrolled up, streamed
into and searched. The head of the file has the rig.

## The README pictures

`shoot-readme.mjs` takes the README's screenshots against a demo daemon with made-up data
(`scripts/readme_demo/`), and `shoot-readme-art.mjs` draws the banner and the hero picture from
`docs/readme/src/`.

## Themes

`themes.spec.ts` runs against a throwaway daemon and the fakes of `tests/fake_themes.py` (a fake
GitHub and a fake website, stocked with the website's example themes, steered with `POST
/_fake`): install from the marketplace, use, the theme painted before the first frame after a
reload, preview and back, preview and keep, a newer commit and Update, removing the active
theme, the marketplace off, the website down, the list from before, no results, an install that
fails the checks and a stored file with a problem. It writes a file into the home's `themes/`.

```bash
python -m tests.fake_themes --github 7528 --site 7529 --examples <gary-site>/examples
GARY_THEMES_GITHUB_API=http://127.0.0.1:7528/api GARY_THEMES_GITHUB_RAW=http://127.0.0.1:7528/raw \
  GARY_HOME=<throwaway> gary serve          # with [themes] market = "http://127.0.0.1:7529"
GARY_E2E_URL=... GARY_E2E_HOME=<throwaway> npx playwright test e2e/themes.spec.ts
```

`shoot-themes.mjs` takes every screen standing still (Motion Reduced, a frozen clock) at
1440x900 and 390x844: chats seeded into the daemon's database, one waiting at an approval, and
what needs a model or a memory engine from the demo's recording. Two runs give the same
pictures, so `diff-shots.mjs` proves a change kept the default look (it counts the pixels that
differ per picture), and `GARY_SHOOT_THEME=<id>` shoots every screen in another theme to look at.

```bash
GARY_E2E_URL=... GARY_E2E_HOME=<throwaway> node e2e/shoot-themes.mjs <outdir> [screen ...]
node e2e/diff-shots.mjs <before> <after> [diffdir]
```

`themes.spec.ts` also installs the two example packages (`folio`, `blueprint`): Install starts a
preview, Keep makes it Gary's and its stylesheet is there after a reload; Preview of one not
installed installs it, and Back removes it again.

`protect.spec.ts` (a throwaway daemon, no fakes) wears hostile stylesheets as real packages in the
home's `themes/` on a chat waiting at an approval: hide, move, cover, shrink, fade, scale,
re-layer, reach into the zone, a look-alike, an invisible approval under the pointer and a theme
that hides the way back. Gary's card must stay in place, on top, pixel for pixel inside its
corners, and take a hold; a card covered or faded by a script must refuse it; Settings and the
Vault must wear no stylesheet; Ctrl Shift 0, `?plain` and Settings > Appearance must bring Gary's
own look back; a stylesheet the daemon would refuse (sent in its place) must lose every loader.
Pictures of every attack go to `$GARY_E2E_SHOTS/protect`. `GARY_E2E_APP` serves the app on
another port than 1420 (add it to `[serve] cors_origins`).

## Voice mode

`voice.spec.ts` runs against a throwaway daemon whose model is `tests/fake_voice_model.py` and
whose ElevenLabs is `tests/fake_elevenlabs.py --audio` (real mp3 made with ffmpeg, steered with
`POST /_fake`). Chromium's fake microphone plays WAVs the spec writes (something like speech,
then quiet). It checks end of speech on that microphone, one whole spoken exchange (the first
sentence asked for before the answer is complete), an interrupt, an approval, a question answered
by voice, each failure, voice off, no key, the microphone refused, an insecure page and the phone's
width. With API 28: Settings > Voice (the model and effort pickers with "Same as the chat" first,
"Voice may only read"), the model each kind of turn runs on (the fake model answers to
`voice-test`, the chat's, and `voice-fast`, a voice model, and says which it was asked as), a
refused write, a hand-over to a subagent with its approval answered in the voice panel, and a Gary
that answers as API 27. No real model and no real ElevenLabs. With API 29 (it needs a Gary
at 29 or newer): a short answer is said before the microphone opens (each phase's time against
when the clip was asked for, with the clip streamed slowly, at once, and at once after 0.7 s), next
steps after the answer do not keep voice mode waiting ("offer cheese" makes the fake model offer one
and wait 3 s if asked again), the language heard reaching the model and each clip, the model and
effort picked in the voice panel, and the trace kept under `cache/voice-traces/` without words.

```bash
python -m tests.fake_voice_model --port 7528
python -m tests.fake_elevenlabs --port 7529 --audio
GARY_VOICE_ELEVENLABS_URL=http://127.0.0.1:7529 GARY_HOME=<throwaway> gary serve
    # model = "lokal/voice-test", [providers.lokal] type = "openai",
    # base_url = "http://127.0.0.1:7528/v1", [voice] enabled = true
GARY_E2E_URL=... GARY_E2E_HOME=<throwaway> GARY_E2E_SCRATCH=<a folder> npx playwright test e2e/voice.spec.ts
```

Stop the fakes before `pytest`: `tests/test_voice.py` uses the same ports.
