# iPhone app: the phone fixes the web UI got (round "phone fixes")

The owner uses the **iPhone app** (`apps/ios`, SwiftUI) every day. He reported these problems on the
phone. The web UI (`apps/desktop`, same screens in a browser) already got fixes for them on
2 Dec 2026 (commits 9dd692a, e564ec3, 2344920, 40eb1ed); the iPhone app got none. Port them.

## Prohibitions (read first)

- Never write the owner's name, servers, bundle id, team id or other projects into the repo.
  `python3 scripts/check_private.py` must print "no private words" before every commit.
- Do not touch `apps/desktop`, `gary/` (Python), `codemagic.yaml`, `project.yml` bundle ids or
  signing settings. Only `apps/ios/**` (plus `project.yml` Info.plist keys if you need a usage
  description, see 1).
- There is no Swift compiler on this server. Write carefully, keep to APIs available on the
  deployment target in `apps/ios/project.yml`, match the patterns already in the files, and
  re-read every changed file once for syntax and missing imports. The build machine compiles it.
- Commit and push straight to `main` (`git push origin HEAD:main`), small commits per point.

## What to build

1. **Save pictures.** Pictures Gary sends in a chat (send_file) and pictures in messages cannot be
   saved. Add, for every picture in the transcript and in the full-screen picture sheet: a visible
   **Save** button (puts it in Photos with `UIImageWriteToSavedPhotosAlbum` or `PHPhotoLibrary`
   add-only; add `NSPhotoLibraryAddUsageDescription` to the app's Info in `project.yml`) and a
   `ShareLink`, plus a `.contextMenu` on the picture with Save to Photos / Share. Show a short
   "Saved" confirmation. See `Components/Attachments.swift` (the `.sheet(item: $shown)` viewers).
2. **Paste pictures** into the chat composer and Home's composer: a SwiftUI `PasteButton`
   (supportedContentTypes image) or a Paste entry in the attach menu that reads
   `UIPasteboard.general.images`, added as pending attachments like picked photos. Pictures over
   5 MB are made smaller as JPEG (max side 2560, then 2048, 1600) before upload, like the web.
3. **Drafts survive leaving a chat.** Unsent composer text is kept per chat (session id, or
   `new.<agent>` for a new chat) in `UserDefaults`, restored when the chat opens again, cleared
   when sent. Home's composer keeps its own draft.
4. **Home's composer takes files** (attach photos/files, paste) like the chat composer; the files
   go with the first message of the new chat.
5. **Home: remove the "Running now" section** (`Screens/HomeView.swift`), and replace the
   month usage card with **this half of the year** as a GitHub-style grid: January-June or
   July-December (by today), a column per week, Monday on top, a square per day, days outside the
   half left out, days after today as faint outlines, five colour levels from the quartiles of the
   used days (the busiest day always level 4), month names over the week of their 1st, Mon/Wed/Fri
   at the left, squares filling the card width (max ~14 pt). Under it: tapped day's tokens,
   Busiest (day + tokens), Days used, Streak "current / longest". Title "Usage Jul – Dec 2026".
   Fetch `/v1/usage?days=184` (field `daily`: `[{day: "YYYY-MM-DD", total_tokens}]`). Port the
   logic of `apps/desktop/src/lib/usageHalf.ts` to GaryKit as a pure function with Swift Testing
   tests mirroring `usageHalf.test.ts` (same dates, same expectations).
6. **Coming back to the app reloads the open chat.** Switching to the PC and back left the phone
   showing a stale chat / "Gary does not answer" until another chat was opened. On `scenePhase`
   becoming `.active` after being in the background: refresh status, reload the open session
   (messages), and attach again to its turn if one is running (the same path as opening it).
7. **A chat sometimes opens empty until a scroll.** Make sure the transcript is scrolled to the
   newest message after the messages load, after pictures finish loading, and after a reload from
   6 (ScrollViewReader `scrollTo` the last id on change, or `defaultScrollAnchor(.bottom)` where
   the deployment target allows).

## Testing

You cannot run Swift here. Add unit tests for the pure parts (5's grid, 2's size rule if pure,
3's draft keying) in `apps/ios/GaryTests`, using the same framework the existing tests use.

## Report

Append a "Handoff" section at the bottom of this file: per point done / not done, files changed,
anything you were unsure would compile (with file:line), then commit it. Final message: commit
hashes and that list.

## Handoff

Not compiled: there is no Swift compiler on this server. Every changed file was re-read once for
syntax and imports. The build machine and `GaryTests` are the first real check.

| Point | State | Commit |
| --- | --- | --- |
| 1. Save pictures | done | c7aeb86 |
| 2. Paste pictures, 5 MB rule | done | 537f506 |
| 3. Drafts per chat | done (Home's draft is in 4) | 404e787, ae73af3 |
| 4. Home composer takes files | done | ae73af3 |
| 5. No Running now; half-year grid | done | 6562576 |
| 6. Coming back reloads the chat | done | 1e261f3 |
| 7. Scroll to the newest | done | accda57 |

What each one does:

1. Every picture Gary sends (`SentFilesView`) has a **Save** and a **Share** button under it.
   Thumbnails in a message have a small save badge. The picture sheet has the same row. All of
   them also have a long-press menu with Save to Photos and Share. Save uses `PHPhotoLibrary`
   add-only and stores the original bytes. Share uses `ShareLink` on the original file, which
   is written once to the temp folder (`PictureFiles`). "Saved" (or the reason it failed) shows
   for a moment. `NSPhotoLibraryAddUsageDescription` was already in `project.yml`, so that file
   is unchanged.
2. The attach menu has **Paste picture**, which reads `UIPasteboard.general.images`. A pasted
   picture is sent as PNG when it fits in 5 MB. Otherwise it is sent as JPEG at 2560, then
   2048, then 1600 px (`shrinkSides`, `shrinkSizes`, `ImagePrep.pasted` / `shrunk`). Picked
   photos and files keep their old rule: always scaled to 2048 px as JPEG, which is under 5 MB.
3. `Drafts` (GaryKit) stores drafts in UserDefaults under `gary.draft.<key>`. The key is the
   session id, or `new.<agent>` for a new chat, or `home` for Home. The draft is saved on every
   change, restored when the chat opens, and cleared when the message is sent. A quick start
   from Home takes precedence over a stored draft.
4. Home has a composer at the top: files, attach and paste (shared with the chat through the
   `FileTray` protocol), text and Send. Send opens a new chat with Gary that sends the text and
   the uploaded files as its first message (`AppModel.startChat` / `takeStart`). The composer
   lives in `AppModel`, so its files survive leaving Home.
5. The Running now card, the month card and the jobs fetch are gone. `halfGrid` and `cellDate`
   in `Pages.swift` port `usageHalf.ts`. `HalfCard` / `HalfGridView` draw the grid:
   - month names over the week of their 1st, Mon/Wed/Fri at the left
   - square size fits the card width, at most 14 pt
   - today has an orange outline; days to come are faint outlines
   - tapping a day shows its tokens; Busiest, Days used and Streak "current / longest" sit
     underneath
   - Home now fetches `/v1/usage?days=184`.
6. After the app has been in the background, `.active` refreshes the status and calls
   `chat.reload()`, which is `open()`: it reads the messages again and attaches to the turn if
   one is running. `open()` now also drops a stale stream and sets the link back to ok when no
   turn is running. Going from `.inactive` to `.active` alone still only calls `resume()`.
7. `ChatModel.loads` goes up after each full read (open or reload). `AppModel.picturesLoaded`
   goes up when a `SentImage` finishes loading. On a load the chat scrolls to the bottom, then
   again 0.3 s later. On a picture load it does the same, unless the user had scrolled up to
   read (`stick`, set by `onScrollPhaseChange`).

Tests added (Swift Testing, in `apps/ios/GaryTests`):
- `UsageHalfTests.swift`: the four cases from `usageHalf.test.ts` with the same dates, plus
  `cellDate`.
- `DraftsTests.swift`: the cases from `drafts.test.ts`, plus Home's key.
- `AttachTests.swift`: `shrinkSizes`, `pastedName`, `ImagePrep.pasted` and `shrunk`.

Files changed:
- `apps/ios/Gary/App/AppModel.swift`
- `apps/ios/Gary/App/ChatModel.swift`
- `apps/ios/Gary/Components/Attachments.swift`
- `apps/ios/Gary/Screens/ChatView.swift`
- `apps/ios/Gary/Screens/HomeView.swift`
- `apps/ios/GaryKit/Sources/GaryKit/Drafts.swift` (new)
- `apps/ios/GaryKit/Sources/GaryKit/Format.swift`
- `apps/ios/GaryKit/Sources/GaryKit/ImagePrep.swift`
- `apps/ios/GaryKit/Sources/GaryKit/Pages.swift`
- `apps/ios/GaryTests/AttachTests.swift`
- `apps/ios/GaryTests/DraftsTests.swift` (new)
- `apps/ios/GaryTests/UsageHalfTests.swift` (new)

Places I am not sure compile, or behave, as written:
- `apps/ios/Gary/Components/Attachments.swift:469`: the `performChanges` closure in the
  `async throws` variant. It is written in a nonisolated function so it does not inherit the
  main actor (it runs on Photos' queue). If the SDK wants `@Sendable`, the only capture is
  `data`.
- `apps/ios/Gary/Components/Attachments.swift:532`: `sensoryFeedback(_:trigger:condition:)`
  with a trailing closure.
- `apps/ios/Gary/App/ChatModel.swift:26` and `:54`: `FileTray` is a `@MainActor` protocol
  (`AnyObject, Sendable`). Its extension starts `Task { [weak self] in ... }` with a generic
  `Self`.
- `apps/ios/Gary/App/AppModel.swift:90`: `homeComposer.app = self` at the end of `init`.
- `apps/ios/Gary/Screens/ChatView.swift:117-119`: `onScrollPhaseChange` and
  `context.geometry`, both iOS 18 API. The `ChatScreen.body` modifier chain is now longer, so
  watch for "unable to type-check in reasonable time".
- `apps/ios/Gary/Screens/HomeView.swift:461`: `onGeometryChange(for:of:action:)` with two
  trailing closures.
- `apps/ios/GaryKit/Sources/GaryKit/Pages.swift:219`: the nested
  `Array(repeating: nil, count: 7)` relies on type inference.
- Behaviour: the system asks for permission when Paste picture reads the clipboard. Pasting an
  image straight into the text field does nothing; only the menu entry handles pictures.

Still open: nothing has been built or run on a phone. CI screenshots of Home will look
different (no Running now, a new composer, the grid).
