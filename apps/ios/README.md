# Gary for iPhone

The SwiftUI app in `apps/ios` supports iOS 18 and later. It talks to `gary serve` over HTTP and SSE
with the serve token, the same routes the desktop app uses.

Build with Xcode 26. On iOS 18, tinted material replaces Liquid Glass, the chat uses a
material navigation bar, and dictation uses the older Apple recogniser described below, which
sends what you say to Apple's servers. On iOS 26 nothing differs from an app built for iOS 26 only:
every fallback is behind an availability check. CI runs on iOS 26; `gh workflow run ios.yml -f
ios=18` runs the same tests and screenshots on iOS 18.

| path | what |
|---|---|
| `project.yml` | XcodeGen project: the app, the share extension, the unit tests. `Gary.xcodeproj` is generated, never committed |
| `GaryKit/` | everything that is not a screen: API client, SSE parser, following a turn, transcript reducer, the mascot states, markdown blocks, Keychain |
| `Gary/` | the app: screens, components, the look (`App/Theme.swift`, `App/Look.swift`), push |
| `GaryShare/` | the share extension: share a photo, a PDF or text from another app into a new chat |
| `GaryTests/` | unit tests (Swift Testing), hosted in the app on a simulator |
| `ci/` | the fake gary serve (with `fake_themes.json`, a real daemon's theme answers, and `fake_theme_files/`, Blueprint's stylesheet and picture) and the screenshot script the iOS workflow runs |
| `scripts/fonts.py` | makes the bundled TTFs from the desktop app's @fontsource packages |
| `memory-stage/`, `scripts/build-memory-stage.sh` | the Memory picture: the desktop's 3D Stage bundled into `Gary/Resources/memory-stage.html` |

## Layout

One chat screen, no tab bar. The app opens on a new chat. Top left: the side bar (search, Home,
Orchestrators, Jobs and the other pages, the chats by Pinned / Today / Yesterday / Earlier with
swipe to pin or delete, and Settings, the connection and the Claude plan at the bottom; a drag from
the left edge opens it too). Top middle: the agent, model and effort; a tap opens the picker. Top right: new chat and Memory.

Orchestrators (`docs/design/orchestrator.md`, API 40; `Screens/OrchestratorsView.swift`,
`Components/CrewViews.swift`, GaryKit `Orchestrators.swift` and `Crew.swift`): one for each project,
as many as the owner wants. The side bar's row says how many of their sessions wait and opens the
list (new, and by swipe or long press archive, delete and settings). One opens as the chat screen
without a chat's title: its name, the live mascot and a gear for its settings at the top, cards for
what it sends to its sessions and what comes back, and over the message field a strip ("2 wait on
you") that opens them in a sheet: the artifacts they made, then Waiting on you, Working, Idle and
Resolved (closed until it is tapped; swipe or long press a session for Resolve or Reopen). A session
it made says so, its messages there are outlined ("from Website"), and it leads back to the page.
They and their sessions are in no list of chats, only in what a search finds. Home's composer says
where the message goes, a new chat or one of them, and remembers it on this phone.

A Gary at API 37 to 39 has one orchestrator, "Gary": it is a row of its own under Home, its sessions
are a group in the side bar, and Home writes to it.

Every chat's row has one mark (GaryKit `chatMark`, API 39): waits on you (accent), works (light
accent), ended with an error and not seen (red), finished and not seen (green, the title in a
stronger weight). The app says a chat was seen only while it shows: not behind the side bar or a
page, and not in the background (`Unseen`, `ChatModel.seeIfShown`).

The mascot waits in a new chat's composer (where the agent is picked). With the first message it jumps
into the transcript (crouch, arc, land; a fade under Reduced motion) and from then on works under
the newest content with the state and the seconds; later messages make it hop down. There is one
live mascot on screen at a time (`Components/QuiffFlight.swift`, maths in GaryKit `QuiffJump`).

Artifacts (API 15): an `artifact` call is a card in the chat; a tap opens it in a sheet (html and
svg in a `WKWebView` on the daemon's signed `/raw` link with a non-persistent store, links leave to
Safari; markdown and code as text) with the version picker, Copy and Share. The side bar's
Artifacts page lists them all (search, kind filter, pinned first, swipe to pin or delete).

## The transcript's scrolling

The chat is not a lazy list. A `LazyVStack` guesses the height of the rows it has not drawn, and in
a long chat with short messages, long answers and pictures the guess was off by a hundred thousand
points: "to the bottom" went far below the last message, and the chat was black. So the newest 20
blocks are laid out with their real heights (GaryKit `TranscriptWindow`), and 20 more come in as he
scrolls up, over what he reads and without moving it (`Components/ScrollHold.swift`). `follow` in
`ChatScreen` is the one state for "keep the newest in view": only his finger ends it; the arrow,
his own message or coming back to the bottom starts it. `GaryUITests/ScrollTests.swift` measures
it with `-garyDemo scroll-probe` (`App/ScrollProbe.swift`): how much of the chat is covered by
messages, twenty times a second.

A chat is read in parts (API 45, GaryKit `StoredChat`): its newest 60 messages when it is opened, long
tool results cut, and the 60 before them when he scrolls up and fewer than 20 blocks are left over
what is laid out. Read again (a turn elsewhere, back from the background), its end is put to what is
here. An older Gary sends the whole chat, as before. `ScrollTests` prints the times of both.

## CarPlay

Talk with Gary in the car: the phone's own voice mode in an ordinary chat, shown with Apple's voice
control template (iOS 26.4). It is off unless the project is generated with it:

```sh
cd apps/ios && GARY_CARPLAY=YES xcodegen generate    # Xcode 26.4 or later
```

A simulator needs nothing more (Simulator > I/O > External Displays > CarPlay). A device or a
TestFlight build needs the entitlement `com.apple.developer.carplay-voice-based-conversation`,
which Apple gives to each app that asks (https://developer.apple.com/carplay), the capability on the
App ID, and a new provisioning profile. Without `GARY_CARPLAY` nothing of CarPlay is in the app:
`carplay.yml` adds the scene, the entitlement and the flag that compiles `Car/CarScene.swift`.

- `Car/CarTalk.swift` is the conversation, `Car/CarScene.swift` the car's screen, GaryKit's
  `CarVoice.swift` the states, words and clocks, and `VoiceManner` how the voice loop differs from a
  phone's. All but the screen are built and tested in every build.
- Two rules of Apple's CarPlay Entitlement Addendum decide how it works. Nobody may have to touch
  the iPhone (3.1): what stops the conversation is said aloud, also without a connection, as
  something for after the drive, and no permission is asked for from the car. And no text or
  imagery in answer to a question (3.11): the screen shows a state and never the conversation.
- **Nothing is approved from the car**, by button or voice. Gary says that it waits until the drive
  is over, the chat is left waiting, and the conversation goes on in a fork of it from the last
  answer. `VoiceManner.car.aside` is the one switch for this.
- One large button turns between Talk and Done (`CarTalk.speak`, `finish`): in noise he says himself
  where he begins and ends, also into Gary's answer. He never has to: a message ends by itself too,
  and a recording that was forgotten goes after a minute. The template's own two buttons are used,
  with the word drawn as their picture, since it does not show a button's title.
- The wave (`Car/CarPictures.swift`) is the phone's Columns, drawn by the same code: light while he is
  heard, a dim orange while Gary thinks, orange while he speaks. CarPlay shows a picture up to 150
  points wide and plays short loops, so a voice has five of them, chosen by how loud it is
  (`CarLoudness`). They share their buttons: with buttons of its own for each a press was lost now and
  then. A template holds five states, so each voice has a template. CarPlay blurs a picture that fills
  the screen (iOS 27), so that one is only Gary's dark ground.
- An answer that came while the sound was away (a call, Maps on the screen, a subagent's report, a
  dead spot) is read out when he is back. What he stopped is not.
- The sound is held only while voice is in use: after 25 seconds without a word it pauses, and
  while Gary thinks for more than 6 seconds the music has it back.
- The sound is taken with a new engine each time, and tried again by itself up to three times when
  the car's sound changes hands. The voice trace (Settings > Voice, `GET /v1/voice/traces`) tells
  what happened on a drive: `car` (the screen), `audio`, `route`, `engine_changed`, `interruption`,
  `rest` and `sound_lost`, with port types and never names or words.
- `.github/workflows/carplay.yml` builds it, runs the tests, and opens and taps it on the
  simulator's CarPlay screen (`ci/carplay.py`); the pictures are in the artifact `carplay-pictures`.
  `-garyDemo car-tour` shows every state after another. The sound's route in a real car, calls and a
  locked phone can only be tried in one.
- An app that dies while the car shows it is sometimes started again by CarPlay at once, while it
  has no screen for it. The app's connection is refused then, and the car shows an empty screen until
  it is connected again, or the app is closed while the car shows its home screen. It happens to an
  app with one template and nothing of Gary too: `setRootTemplate` is never answered, and iOS refuses
  to end such a scene, so an app cannot mend it. `ci/carplay.py` tells it from an empty screen of our
  own by CarPlay's log, and warns. Nothing starts until CarPlay has said that it shows a screen of
  Gary's (`CarTalk.drew`), so behind an empty one no microphone is open and the phone's own voice
  mode is free.

## Memory picture

Memory is the desktop's own engine, not a Swift copy: `memory-stage/page.ts` imports
`apps/desktop/src/components/memory3d/stage.ts` (with `lib/graph.ts`, `graph3d.ts`, `clusters.ts`)
and rolldown bundles it into one HTML file that a `WKWebView` loads. Swift fetches
`/v1/memory/graph?limit=150` with the token and hands the JSON to the page (`window.gary.setGraph`);
the page posts `ready` (with the legend's colours), `select` and `fail` back. After changing any
of those sources, rebuild and commit the HTML:

```sh
apps/ios/scripts/build-memory-stage.sh      # needs apps/desktop/node_modules
```

`tests/test_memory_stage.py` fails when the committed HTML is older than its sources.

## Build

```sh
brew install xcodegen
cd apps/ios && xcodegen generate && open Gary.xcodeproj
```

CI (`.github/workflows/ios.yml`) generates the project on `macos-15` with Xcode 26 in two jobs
that run at the same time, each on its own runner with one simulator: `tests` builds the app and
runs the tests, `screenshots` builds it and screenshots every screen (`ci/screenshots.sh` against
`ci/fake_daemon.py`). The pictures are in the artifact `ios-screenshots`, the ones the UI tests
keep in `ios-ui-test-pictures`.

## Launch arguments

The app reads these from the launch arguments (UserDefaults), so CI opens a screen without typing.
A connection given this way is never saved. Only a debug build reads them: a build that ships
ignores every one, so nothing handed to the process can point the app at a server.

| argument | what |
|---|---|
| `-garyURL http://127.0.0.1:7517 -garyToken t` | connect to this daemon |
| `-garyPage memory` | open over the chat: `sidebar`, `orchestrators`, `gary` (the page of the one named Gary, else the first), `home`, `jobs`, `skills`, `learning`, `memory`, `memory-list`, `settings`, `artifacts`, `artifact-<id>`, `themes`, `settings-<page>` (`settings-features`, `settings-voice`, `settings-appearance`, ...) |
| `-garySpeech nb-NO` | start with this speech language for voice input |
| `-garySession s-live` | open this session instead of a new chat |
| `-garyDemo tools-open` | a state for a screenshot: `tools-open`, `attachments`, `voice` (the mic's dictation wave), `picker`, `artifact-sheet` (the chat's first artifact opens), `crew-sheet` and `crew-sheet-resolved` (on an orchestrator's page: the sheet of its sessions, and with Resolved open), `orchestrator-settings` (there: its settings), `orchestrator-new` (on Orchestrators: the form), `hold` (the approval's hold bar part filled), `scroll-probe` (ScrollTests: what of the chat shows, written to a file), on Themes `theme-preview` (the first marketplace theme not installed is previewed), `theme-remove` (Remove asked on the first removable theme), `theme-install` (the first one not installed is installed; the fake's Low Ink fails the checks), `theme-preview-package` (the first installed theme with a background picture is previewed: Blueprint in the fake), and voice mode still with a pretend voice: `voice-listening`, `voice-hearing`, `voice-thinking`, `voice-speaking`, `voice-waiting`, `voice-failed`, or `voice-open` (Talk tapped: voice mode, or the line saying why not), `voice-handover` (a subagent works for the voice model), `draft` and `home-draft` (a draft typed in the composer, to show Talk over it), and the chat's sheet scrolled to its Context part: `context` (at rest), `context-drag` (a finger on the meter at 35 %, not let go) and `context-save` (the mark moved to 30 % and saved through the daemon) |
| `-gary.voice.visualizer columns` | voice mode's visualizer: `ember`, `columns`, `trace` |
| `-garyMotion reduced` | full, system, reduced |
| `-garyOpen 'gary://connect?url=...&token=...'` | hand the app a link at start, as if the system had opened it (`AppModel.handle`): what a stranger's link does, in every state |

## Connecting from outside

A connection can reach the phone from outside: a `gary://connect?url=...&token=...` link (a web
page, a message, the Camera app scanning a QR code), a code scanned in the app, or text pasted into
it. Anyone can make one, so none of them connects by itself. Each becomes a `PairingOffer`
(`GaryKit/Pairing.swift`), held in memory in a `PairingGate`, and the app asks first with an alert
over whatever is on screen (`App/PairingPrompt.swift`): the server's address in plain words, and
what agreeing does (the token goes to that server, and the connection is kept, replacing the one
saved now, which it names). Nothing is stored and nothing is sent to that server before the
person agrees; a no leaves everything as it was; a yes that does not work (the server does not
answer or the token is wrong) changes nothing either, and says so. An address that is not
encrypted (`http`, outside the person's own network) and one with letters outside ASCII are
flagged. Typing the address and token on the Connect screen is the person's own act and needs no
question. `gary://session/<id>` opens a chat of the Gary the phone is already connected to; the id
is only letters, digits, `-` and `_`. The desktop app only makes the QR code; it handles no
`gary://` link. Tests: `GaryTests/PairingTests.swift` (parsing and the gate),
`GaryTests/PairingAppTests.swift` (the app's states), `GaryUITests/ConnectLinkTests.swift`
(the alert in every state, against the fake daemon), and the `150-154` shots.

## Themes

The app wears the active theme of the Gary it is connected to (API 24, docs/themes.md): every
colour, the glass, the corners, the fonts, the pixel layer and the memory picture. GaryKit's
`Themes.swift` is the desktop's `lib/theme.ts` in Swift (the shape check, the palette with its
DERIVED and KEPT tokens, the phone's own few tokens, applying, previewing); `App/Look.swift`
holds what is worn and the paint made from it, and `Palette`, `Typeface`, `garyGlass`,
`garyCard` and `Corners` read it, so a view redraws when it changes. Gary's own theme gives the
exact colours the app always had (`GaryTests/ThemeTests.swift` checks each one). Write new UI
with `Palette` (never a literal colour, never white or black at an opacity: `Palette.hi` and
`Palette.lo` are towards the text and towards the ground), `Corners.of(n)` and `Typeface`, and
read them in `body`, not into a stored constant.

- No theme may pass for Gary's own look. The daemon's rule (`passes_for_gary` in
  `gary/themes/schema.py`) is in Swift (`GaryKit/ThemeNames.swift`; what Python reads from
  `unicodedata` is in `ThemeNameTables.swift`, written by `scripts/gen_theme_name_tables.py`) and
  applied wherever the phone shows a theme: `checkTheme` refuses such a name or author (only Gary's
  own entry may be named Gary), an installed entry the daemon let through becomes a theme with a
  problem, shown by its id and never worn, a marketplace theme shows as "A theme with a hidden
  name" with the reason and no Install or Preview, and the theme kept for the next launch is judged
  again. A name whose letters mix alphabets is refused too (the alphabet of each letter is the
  generated `SCRIPTS` table). The same cases (`tests/data/theme_names.json`) run through the
  Python, TypeScript and Swift tests.
- A theme is always shown as a theme, as on the desktop: `ownLookName` ("Gary's own look") for
  Gary's own, and `quotedThemeName` / `themeLabel` (its name in quotes, its id beside it) for every
  other, wherever the phone prints a theme's name or author.
- A theme's picture is drawn only when `themePictureIsStill` (no animation chunk in a PNG or a
  WebP), and only its first frame, at most 2400 px on its longest side.
- The last theme worn is kept in the shared Keychain group (`ThemeKeep`), put on at launch before
  Gary answers, followed at connect and whenever the app comes to the front, and forgotten on
  disconnect or when another Gary is connected. The share extension wears it too.
- The theme's light or dark sets `preferredColorScheme`, so the status bar, the keyboard and
  sheets follow it. The launch screen stays dark (it is a static colour).
- The memory picture gets the theme as `window.garyTheme` before the bundled page runs; Gary's own
  theme adds nothing, so his picture is the one it always was.
- Themes (side bar, below Artifacts; not shown below API 24) lists the installed themes and the
  marketplace with live previews. Preview dresses the whole app until Keep or Back, with a bar at
  the bottom of every page. Settings > Appearance shows the theme in use and leads there.
- Fixed in every theme, as on the desktop: the mascot's colours, an agent's colour, the memory types'
  hues, pictures and video on black, the camera on black.
- A theme package (schema 2, API 27; GaryKit `ThemePackage.swift`): the background picture
  (`Look.picture`, fetched from Gary through a client that keeps no answers, checked, made at most
  2400 px, kept in Caches with the theme's id and rev) is drawn by `GaryBackground` between the
  ground and the pixel light, and never on a page that passes `garyScreen(guarded: true)`
  (Settings, Connect). The structured choices: `UserBubble` (plain messages), `spaced(_:_:_:)`
  for density, and `ButtonGround` / `ButtonPart` behind `GaryButtonStyle` and `SmallButtonStyle`
  for the buttons' style and shape. A new button should use one of those styles, or
  `ButtonGround`, so it follows the theme. The stylesheet is not worn on the phone.
- Gary's own cards (the approval, the Themes page's Remove question, the preview bar) draw in
  `Look.card` (`CardPaint`; GaryKit `CardInk.swift`, the desktop's `lib/ink.ts`): the theme's
  colours only when every word on them reads, else Gary's own, on an opaque ground of their own
  (`garyCardGround`), and their buttons with `CardButtonStyle`. A new card that asks the owner
  for something that matters should do the same, and add the pairs it draws to `inkPairs`. A tap
  that lets Gary do more or destroys something asks first in an iOS dialog while
  `Look.shared.asksFirst` (a theme's picture is worn); see docs/themes.md, "What protects each
  risky control, on the iPhone".

## Fonts

Plus Jakarta Sans, Geist Mono and Doto, the dot-matrix face for counts and stats (SIL Open Font
License 1.1, licences next to the files in `Gary/Resources/Fonts`), Latin subset, converted from
WOFF by `scripts/fonts.py`. A theme may choose the system face, a serif (New York) or the mono
for the words, the system's mono for times, and the mono or the sans for counts; nothing is
downloaded. The bundled faces scale with Dynamic Type; a system face is sized for the text size
the phone had when the view was drawn.

## Telling speech from noise

Voice mode asks a small model, on the phone, whether what the microphone hears is speech (GaryKit's
`SpeechSense.swift`): Silero VAD 6.3 (MIT, `Gary/Resources/silero_vad_16k.safetensors`, unchanged,
its licence next to it). `scripts/voice_sense.py` is the same arithmetic in numpy, and
`scripts/voice_noise_bench.py` measures end of speech in a car's noise and writes the sounds and
numbers the tests hold it to (`GaryTests/Sounds`, `VoiceSpeechCases.swift`): a made voice and made
noise, nobody's own recording. See docs/config.md, "Hearing you".

## The pixel layer

Gary's look is clean app UI with pixel art as the accent (`docs/design/STYLE.md`, "The pixel
layer"; the website's version is `static/dither.js` in the gary-site repo). On the phone it is
`Gary/Components/Pixel.swift`, with the maths in GaryKit's `Pixel.swift` (tested in
`GaryTests/PixelTests.swift`):

- `DitherGlow`: the warm light behind every screen, as ordered-dither pixels that drift over a
  grid worked out once per size (`GlowGrid`). In the chat the pixels are out at the edges only:
  the glow keeps out of the transcript (`garyCalm()`, down to the composer's top) and thins out
  around it (`calmFactor`, the desktop's `data-calm`). A frame is one small picture with a
  pixel a cell, thirty a second (ten in Low Power Mode); a cell fades in over its threshold
  instead of popping, so the drift is smooth. A still frame under Reduce Motion, and it stops
  off screen, in the background and under a sheet the screen itself shows
  (`garyScreen(covered:)`).
- `Typeface.dot`: Doto, for counts and stats only.
- Buttons, inputs, the composer and code blocks keep their ordinary round corners and plain
  edges: the pixels never shape a control.
- `HoldToApprove`: the approval card's Approve is a hold of 1.2 s with a segmented pixel bar
  and light ticks under the finger. When the hold completes there is a success tap and a sweep,
  and then the answer is sent. With VoiceOver it is a plain button.
- `pixelSweep`: a band of pixels across Copy when it has copied, and across the approval when
  the hold completes.
- `DitherEdge`: the side bar's edge dissolving into the chat; it fades out as the bar closes.
- `TextFlightOverlay` (`Components/TextFlight.swift`, maths in GaryKit's `TextFlight.swift`):
  Send turns the composer's text into pixels that fly up and settle as the new message's words.
  Not with Motion reduced.
- `VoiceWave` (`Components/Voice.swift`, maths in GaryKit's `VoiceWave.swift`): the row of pixel
  columns over the composer that rises with your voice while the mic is on.

Settings > Appearance > Big animations switches the mascot's jump and the text flight off on their
own (`garyBigMotion` in the environment); everything small still moves.

## Voice mode

Talking with Gary hands free (API 25, as on the desktop: docs/config.md, "Voice"). The daemon
keeps the ElevenLabs key; the phone sends a recording and gets text back, sends text and gets
audio back. Everything said is an ordinary message in the open chat, sent with `voice: true`.

- **The way in:** a small round button with a waveform in an orange ring, beside the mic in the
  composer row, in every chat and on Home (Home's opens a new chat in voice mode). It is always
  drawn: a draft, files, a dictation, a running turn, a Gary below API 25, a Gary that has not
  answered yet, none of them hides it (GaryKit `VoiceWay.swift`: `talkState` has no input from the
  composer). When voice mode cannot start the button is dimmed where that is known, and a tap says
  why in one line over the composer (voice off or no key: with the way to Settings > Voice; a Gary
  below API 25: "Voice mode needs a newer Gary"; a turn
  running; Gary not answering). A tap asks Gary for its health and voice settings again first, so
  an updated Gary or voice switched on elsewhere is seen at once; the app also reads health again
  when it comes to the front. Send is always Send (dimmed when empty). The mic is a different thing
  and stays a bare glyph: it types what you say into the message.
- **The loop** is GaryKit's `VoiceDriver`, the desktop's `lib/voice.ts` behind small protocols
  (microphone, speaker, chat), with the desktop's `voiceLoop.ts`, `voiceEnd.ts` and
  `voiceSpeech.ts` ported case for case (`VoiceLoop.swift`, `VoiceEnd.swift`, `VoiceSpeech.swift`
  and their tests): listening, hearing, sending, thinking, speaking, listening again; an approval
  stops it until it is answered on screen (never by voice); a question is read out and his next
  words answer it; what is spoken is the answer's text only, sentence by sentence as it streams,
  and the text before a tool call (a hand-over) at once. A turn that ends while its last words are
  still being fetched or played goes to speaking, not listening: the microphone opens only after
  the last word is heard. The language his words were heard in goes with his message and each
  clip (API 29), so Gary answers and speaks in it.
- **The sound** (`Components/VoiceMode.swift`): one AVAudioEngine, the session in playAndRecord,
  out of the loudspeaker unless headphones are there. Gary is played in full quality (the
  default mode, no voice processing; Bluetooth headphones in A2DP with the iPhone's microphone
  listening), since nobody is listened to while he speaks. Only "Interrupt by talking" uses the
  call path (Apple's voice processing for echo cancellation, voiceChat, a headset's own microphone
  over HFP), which sounds like a phone call; a change counts the next time voice mode opens. A
  clip ends when it is heard (the output's latency is added), not when it is rendered. His words
  are recorded as AAC
  (audio/mp4). Gary's are played one clip a sentence on a player node as each clip arrives; the
  first sentence goes alone, so it is heard while the answer is still being written. The level
  and spectrum are read with the desktop's numbers (GaryKit `VoiceAudio.swift` writes out the
  browser's AnalyserNode).
- **The phone's rules:** the screen stays awake while voice mode is open; the silent switch does
  not mute it (he started a conversation, like a call); other apps' music stops while it is open.
  A call, Siri or another app taking the sound pauses it, and it goes on by itself when iOS says
  it may. The app going to the background pauses it too (no listening in the background); "Go
  on" listens again. Headphones pulled out stop Gary talking. Leaving the chat (another chat, a
  page pushed over it) ends voice mode; the chat stays.
- **The panel** (`Components/VoicePanel.swift`) takes the composer's place: the visualizer
  (Ember, Columns or Trace, GaryKit's `Visualizers.swift`, the desktop's pictures cell for cell)
  with his last words and the sentence Gary says under it, the state, notes (not understood,
  little credit left) and End. Tap the light to stop Gary; hold it to talk in a noisy room.
  Haptics mark heard, sent, an approval, a failure and his turn again. VoiceOver reads the state
  and both captions; its actions stop Gary, and start and send a recording.
- **Who talks (API 28):** voice mode has its own model and effort (Settings > Voice > Spoken turns,
  "Same as the chat" first) and "Voice may only read", on by default: the daemon refuses every
  call that could change something in a spoken turn, and the voice model hands such jobs to a
  subagent on the chat's own model (`delegate`; you approve what it needs on screen). The panel
  says which model is talking ("Haiku 5.5 · low") and, while a `delegate` call runs, that a
  subagent works and on what. A Gary below API 28 shows one line in place of the settings.
- **Who talks (API 29):** with no model chosen, a fast model of the chat's provider talks
  (Automatic: Haiku for claude, at low effort; the daemon's `fast`), "Same as the chat" is a choice,
  and the model and effort are two small menus right in the panel, saved on Gary as Settings does.
- **The trace (API 29):** voice mode sends what it did to its Gary in small batches (GaryKit
  `VoiceTrace.swift`, as the desktop's `lib/voiceTrace.ts`): every phase change and its reason, the
  microphone's level when it heard or stopped hearing someone, what was asked of the daemon and how
  long it took, the sound's route (port types only), clips and errors. No words and no sound. The
  daemon keeps the last 20 sessions under `cache/voice-traces/`. Settings > Voice > Keep a trace on
  Gary, on by default.
- **The model over an answer (API 30):** the header over each answer names the model that wrote
  it, not the chat's: a spoken answer on the voice model, an answer before the chat changed model,
  a fallback's. GaryKit's `Transcript.models` keeps it by item (live from `step_started`, in
  history from `meta.model`), `answerModels(of:)` says it, and a second writer in one turn adds
  "answered by". A chat with no record (an old one, an older Gary) is headed with the chat's own
  model as before; the chat's model stays in the top bar and the pickers.
- **An approval in voice mode** is drawn once, in the panel; the transcript's row says it waits
  below.
- **Settings > Voice:** voice mode on or off, the ElevenLabs key, who answers (API 29: Automatic,
  Same as the chat or a model; the effort; "Voice may only read"; the trace), the voice (with Hear,
  which speaks one short line through gary serve, in the language set) and the speech model from
  the account (API 29), the language, the visualizer (with a live preview), interrupt by talking
  (off by default; it says what the call path costs), and the credits used this period (API 26).

## Compaction (API 32)

The chat's sheet (the chip over the chat) has a Context part: the meter in the desktop's dot matrix
(24 columns of 6 cells, filled as the chat uses its window, a mark column where compaction
starts), and Compact now. Press or drag the meter to choose where compaction starts: the level
snaps to whole percent, is held to what the daemon allows (`compression.min` and `max` in GET
/v1/config, 20 to 90 percent), is shown big while the finger is down, and is saved when it lifts
(PATCH /v1/config {compression: {threshold}}, a light tick). It is the config's setting, for
every chat, not this chat's. Moving it does not compact anything: a chat that is past the new
mark says "This chat is over the mark. It will be compacted with your next message." (the
daemon's own `compact_due` when it is not a preview). VoiceOver: one adjustable element
("Compaction threshold", "50 percent of the context window"), a step is one percent and is saved a
moment after the last one. An older Gary (no `compression` in its config) shows the meter and its
mark without a way to move it; with compaction off in the config the sheet says so.

Which chat is being compacted is the daemon's word, kept per session in `AppModel.compactions`
(GaryKit `CompactionBoard`), not in a chat's screen: the session's `compacting`, and its `/watch`
stream (`hello`, `compaction_started`, `compaction_ended`) while a chat is open, which also covers
a compaction the agent started in the middle of a turn or another device started. Only that chat
shows the spinner (in the sheet's button and a line over the composer). A second press does not
start another, and the daemon would join it anyway. Logic and tests: GaryKit `Compaction.swift`,
`GaryTests/CompactionTests.swift`; the real app against the fake daemon:
`GaryUITests/CompactionMeterTests.swift`.

## Dictation

The mic turns speech into text in the composer; nothing is sent until Send. Recognition is
Apple's: the speech model of iOS 26 (`SpeechAnalyzer` with a `SpeechTranscriber`, on the iPhone
itself) wherever the iPhone has it for the language, which downloads the language the first
time; otherwise the older `SFSpeechRecognizer` by Apple's servers. Settings > Voice says which
one a language gets. Automatic is the phone's first language (Settings > General > Language),
not the app's own, which is English only.
