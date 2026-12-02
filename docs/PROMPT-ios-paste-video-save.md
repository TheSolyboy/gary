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

## Handoff

Nothing here was compiled or run: there is no Swift compiler on this server. Each changed file
was re-read once for syntax, imports and Swift 6 isolation. `python3 scripts/check_private.py`
printed "no private words" before every commit.

**1. Paste in the text field: done (needs a device check).** New `Gary/Components/ComposerField.swift`:
a `UIViewRepresentable` around `PasteTextView` (a `UITextView`). `canPerformAction` allows
`paste(_:)` when the clipboard has a picture or text. `paste(_:)` passes pictures to
`FileTray.addPasted` (the paperclip's path: PNG within 5 MB, else smaller as JPEG) and uses
`super.paste` for text. It has a placeholder label, a text binding, Plus Jakarta Sans 16 with Dynamic
Type (`Typeface.bodyUI`), `Palette.text`, an orange caret and a dim placeholder. It grows from 1
to 6 lines, then scrolls (`sizeThatFits`). Return makes a new line, as before. `@FocusState` is
now an `@State` Bool binding: the delegate sets it, and `updateUIView` resigns or becomes first
responder. While a turn runs, a pasted picture is refused with a problem line, as the disabled
paperclip is. The decision is `pasteAction(hasImages:hasStrings:)` in GaryKit `Format.swift`. Used
in `ChatView.swift` (Composer) and `HomeView.swift` (HomeComposerBox). The accessibility ids
`composer` and `home-composer` are now on the UITextView.

**2. Videos: done.** The picker matches `.any(of: [.images, .videos])`. An item with a movie
type and no image type loads as `PickedVideo` (`Transferable`, `FileRepresentation(.movie)`,
copied to its own temp folder). It is checked by file size before it is read. It is read
memory-mapped and uploaded as it is, with `videoMediaType(forName:)` (.mov is video/quicktime,
.mp4 and .m4v are video/mp4). `AttachKind.video` is new and shows the `film` icon in the tray
and in sent messages. Unknown kinds still fall back to `.file`. `refuseFile` gives videos the
95 MB limit with "<name> is <size>; videos can be at most 95 MB." This matches the server
(d58f066: `MAX_VIDEO_BYTES` 95 MB, 120 MB per message). One gap: the server counts every
`video/*` type and common video extension as a video, but the app only counts
.mov/.mp4/.m4v (and their three media types). A .webm picked in Files still gets the app's 20 MB
file limit.

**3. No Share on pictures: done.** Removed both `ShareLink`s (the context menu and the row) in
`Attachments.swift`. Artifacts were not touched.

**4. Save icon: done.** `PictureActions` is now one modifier with no row and no badge. It puts a
30 pt circle, 8 pt inset, in the top-right corner: black at 45 %, a white `arrow.down.to.line`
glyph, a `checkmark` for 1.5 s and a light impact haptic after a save. The context menu has only
"Save to Photos". A failure goes to `\.pictureProblem` (new environment value). The chat sets it
to `chat.problem`. The viewer (`ImageSheet`) sets it to its own red problem line at the bottom.
The icon is on every transcript picture (72 pt thumbnails in the user's bubble too) and on the
fitted image in the viewer.

**Tests** (`GaryTests/AttachTests.swift`): `PasteTests` and `VideoTests` (media type by extension,
the video kind and unknown-kind fallback, the 95 MB rule and its message). Not run.

**Files changed:** `Gary/Components/ComposerField.swift` (new), `Gary/Components/Attachments.swift`,
`Gary/App/ChatModel.swift` (`FileTray.refuse`), `Gary/App/Theme.swift` (`Typeface.bodyUI`),
`Gary/Screens/ChatView.swift`, `Gary/Screens/HomeView.swift`, `GaryKit/Sources/GaryKit/Format.swift`,
`GaryTests/AttachTests.swift`.

**Lines I am least sure compile** (all under `apps/ios/`):
- `Gary/Components/Attachments.swift:164-182`: `PickedVideo: Transferable, Sendable` and the
  `FileRepresentation` importing closure (Sendable closure using `FileManager.default`).
- `Gary/Components/Attachments.swift:589`: `EnvironmentKey` with a non-Sendable closure `Value`
  as a computed `defaultValue`. If the SDK wants Sendable, make it `(@MainActor (String) -> Void)?`.
- `Gary/Components/Attachments.swift:657`: `Task { }` in `PictureActions.save()` capturing
  `self`, which now holds that closure through `@Environment`. The old code had the same shape.
- `Gary/Components/Attachments.swift:347` and `Gary/Screens/ChatView.swift:109`:
  `.environment(\.pictureProblem, { ... })` with a closure literal for an optional function type.
- `Gary/Components/ComposerField.swift:54`: the `sizeThatFits(_:uiView:context:)` signature, and
  flipping `isScrollEnabled` in it.
- `Gary/Components/ComposerField.swift:134,141`: `#selector(UIResponderStandardEditActions.paste(_:))`
  and `override func paste(_:)` on a `UITextView` subclass.
- `GaryKit/Sources/GaryKit/Format.swift:107-111`: a `switch` expression that returns `String?` with
  a `nil` branch.

**Still to check on the phone:** the composer's height and line spacing next to the old
TextField, interactive keyboard dismissal in the chat, KeyboardTests (the id is now on a text
view), and how the 30 pt icon looks on the 72 pt thumbnails.
