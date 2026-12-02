# iPhone app: native paste, videos, a save icon on pictures

The owner tested build 12 on his iPhone. Four things are wrong. Fix all four in `apps/ios`.

## Prohibitions (read first)

- Never write the owner's name, servers, bundle id, team id or other projects into the repo.
  `python3 scripts/check_private.py` must print "no private words" before every commit.
- Touch only `apps/ios/**`. Not `apps/desktop`, not `gary/` (Python: the server side of videos
  is done by someone else, see 2), not `codemagic.yaml`, not bundle ids or signing in
  `project.yml`.
- There is no Swift compiler on this server. Keep to APIs available on the deployment target
  in `apps/ios/project.yml`, match the patterns already in the files, re-read every changed file
  once for syntax, missing imports and Swift 6 concurrency (`@MainActor`, `Sendable`). The build
  machine compiles it.
- Commit and push straight to `main` (`git pull --rebase origin main` first; another agent
  pushes to other folders at the same time), small commits per point.

## 1. Paste in the text field, like every other app

Today, with a picture on the clipboard, a long press in the chat composer (and Home's composer)
shows no "Paste" at all: SwiftUI's `TextField` only offers Paste for text. He wants the normal
iOS edit menu: long press (or tap the caret) shows **Paste** when the clipboard has a picture,
and choosing it adds the picture as a pending attachment, exactly like the existing paste path
(`UIPasteboard.general.images`, over 5 MB made smaller as JPEG). Text paste keeps working as
before. Keep the existing Paste button in the attach menu as well.

How: replace the composer's `TextField(axis: .vertical)` in `Screens/ChatView.swift` (~line 633)
and `Screens/HomeView.swift` (~line 296) with one shared `UIViewRepresentable` around a
`UITextView` subclass that overrides `canPerformAction(_:withSender:)` to allow `paste(_:)` when
`UIPasteboard.general.hasImages || hasStrings`, and `paste(_:)` to hand images to a callback (and
fall back to `super.paste` for text). It must keep everything the TextField did: placeholder,
binding to the text, growing from 1 line up to the same max height and then scrolling, font and
colours from `Theme`, return/submit behaviour as today, focus handling the screens use
(`@FocusState` or whatever is there: replace with an equivalent), and the keyboard dismissing the
same way. Size it with `sizeThatFits` (iOS 16+) so SwiftUI lays it out correctly.

## 2. Videos from the photo library

`Components/Attachments.swift:51` uses `.photosPicker(... matching: .images)`, so videos can't be
picked. Allow `.any(of: [.images, .videos])`. A video is loaded as a movie file
(`Transferable` with a `FileRepresentation` for `.movie`, copied to a temp file), uploaded as-is
(no re-encoding) with its media type (`video/quicktime` for .mov, `video/mp4` for .mp4/.m4v),
and shown in the pending tray and in sent messages as a file chip with a video icon and its size
(SF Symbol `film`). The server now accepts kind `video` up to **95 MB** per video; refuse a bigger
one in the app before uploading with the message "<name> is <size>; videos can be at most
95 MB." Pictures keep their current path. If the attachment model has a `kind` enum, add `video`
and make unknown kinds still decode (fall back to file).

## 3. No Share button on pictures

Pictures Gary sends show a Share button (`ShareLink`, `Attachments.swift` ~522 and ~550). He
never asked for it: remove every `ShareLink` on pictures in the transcript and in the picture
viewer sheet, and the Share entry in their context menu. Leave the Artifacts sheet alone.

## 4. Save as an icon on the picture

The "Save" button row under a picture looks bad. Replace it with a small round icon button in the
picture's top-right corner, on every picture in the transcript (sent by Gary or by him) and in the
full-screen viewer: SF Symbol `arrow.down.to.line` (or `square.and.arrow.down`), ~30 pt circle,
dark translucent background (`.ultraThinMaterial` or black at 45 %), white glyph, 8 pt inset.
Tap: save to Photos (the existing add-only save), then the glyph turns into `checkmark` for ~1.5 s
with a light haptic; on failure a short error the screen already uses for problems. No text
label, no row under the picture. Keep a context menu on the picture with only "Save to Photos".

## Testing

Add Swift Testing tests for pure parts (video size rule and media type by extension, the paste
decision "has image → attach"). You cannot run them here.

## Report

Append a "Handoff" section at the bottom of this file: per point done / not done, files changed,
lines you are unsure compile (file:line). Commit it. Final message: commit hashes and that list.
