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
