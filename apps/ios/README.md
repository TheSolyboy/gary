# Gary for iPhone

The SwiftUI app in `apps/ios`. It talks to `gary serve` over HTTP and SSE
with the serve token, the same routes the desktop app uses.

| path | what |
|---|---|
| `project.yml` | XcodeGen project: the app, the share extension, the unit tests. `Gary.xcodeproj` is generated, never committed |
| `GaryKit/` | everything that is not a screen: API client, SSE parser, following a turn, transcript reducer, Quiff states, markdown blocks, Keychain |
| `Gary/` | the app: screens, components, the look (`App/Theme.swift`, `App/Look.swift`), push |
| `GaryShare/` | the share extension: share a photo, a PDF or text from another app into a new chat |
| `GaryTests/` | unit tests (Swift Testing), hosted in the app on a simulator |
| `ci/` | the fake gary serve (with `fake_themes.json`, a real daemon's theme answers) and the screenshot script the iOS workflow runs |
| `scripts/fonts.py` | makes the bundled TTFs from the desktop app's @fontsource packages |
| `memory-stage/`, `scripts/build-memory-stage.sh` | the Memory picture: the desktop's 3D Stage bundled into `Gary/Resources/memory-stage.html` |

## Layout

One chat screen, no tab bar. The app opens on a new chat. Top left: the side bar (search, Jobs,
the chats by Pinned / Today / Yesterday / Earlier with swipe to pin or delete, and Settings, the
connection and the Claude plan at the bottom; a drag from the left edge opens it too). Top middle:
the agent, model and effort; a tap opens the picker. Top right: new chat and Memory.

Quiff waits in a new chat's composer (where the agent is picked). With the first message it jumps
into the transcript (crouch, arc, land; a fade under Reduced motion) and from then on works under
the newest content with the state and the seconds; later messages make it hop down. There is one
live Quiff on screen at a time (`Components/QuiffFlight.swift`, maths in GaryKit `QuiffJump`).

Artifacts (API 15): an `artifact` call is a card in the chat; a tap opens it in a sheet (html and
svg in a `WKWebView` on the daemon's signed `/raw` link with a non-persistent store, links leave to
Safari; markdown and code as text) with the version picker, Copy and Share. The side bar's
Artifacts page lists them all (search, kind filter, pinned first, swipe to pin or delete).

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

CI (`.github/workflows/ios.yml`) generates the project on `macos-15` with Xcode 26, runs the tests
on one simulator, then starts `ci/fake_daemon.py` and screenshots every screen.

## Launch arguments

The app reads these from the launch arguments (UserDefaults), so CI opens a screen without typing.
A connection given this way is never saved.

| argument | what |
|---|---|
| `-garyURL http://127.0.0.1:7517 -garyToken t` | connect to this daemon |
| `-garyPage memory` | open over the chat: `sidebar`, `home`, `jobs`, `skills`, `learning`, `memory`, `memory-list`, `settings`, `artifacts`, `artifact-<id>`, `themes`, `settings-<page>` (`settings-features`, `settings-voice`, `settings-appearance`, ...) |
| `-garySpeech nb-NO` | start with this speech language for voice input |
| `-garySession s-live` | open this session instead of a new chat |
| `-garyDemo tools-open` | a state for a screenshot: `tools-open`, `attachments`, `voice`, `picker`, `artifact-sheet` (the chat's first artifact opens), `hold` (the approval's hold bar part filled), and on Themes `theme-preview` (the first marketplace theme not installed is previewed), `theme-remove` (Remove asked on the first removable theme), `theme-install` (the first one not installed is installed; the fake's Low Ink fails the checks) |
| `-garyMotion reduced` | full, system, reduced |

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
- Fixed in every theme, as on the desktop: Quiff's colours, an agent's colour, the memory types'
  hues, pictures and video on black, the camera on black.

## Fonts

Plus Jakarta Sans, Geist Mono and Doto, the dot-matrix face for counts and stats (SIL Open Font
License 1.1, licences next to the files in `Gary/Resources/Fonts`), Latin subset, converted from
WOFF by `scripts/fonts.py`. A theme may choose the system face, a serif (New York) or the mono
for the words, the system's mono for times, and the mono or the sans for counts; nothing is
downloaded. The bundled faces scale with Dynamic Type; a system face is sized for the text size
the phone had when the view was drawn.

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

Settings > Appearance > Big animations switches Quiff's jump and the text flight off on their
own (`garyBigMotion` in the environment); everything small still moves.

## Voice

The mic turns speech into text in the composer; nothing is sent until Send. Recognition is
Apple's: the speech model of iOS 26 (`SpeechAnalyzer` with a `SpeechTranscriber`, on the iPhone
itself) wherever the iPhone has it for the language, which downloads the language the first
time; otherwise the older `SFSpeechRecognizer` by Apple's servers. Settings > Voice says which
one a language gets. Automatic is the phone's first language (Settings > General > Language),
not the app's own, which is English only.
