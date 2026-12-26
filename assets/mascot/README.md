# Gary, the mascot, for the phone app

Everything here is written by `scripts/mascot.py` from `docs/design/mascot/quiff.json`, except this
file. Change the pixels in the JSON, run `uv run python scripts/mascot.py`, and commit what it writes.

| file | what |
|---|---|
| `quiff-sprites.png` | every frame of every state, one sheet pixel per pixel of his, transparent |
| `quiff-sprites.json` | where each frame is on the sheet, and how the states play |
| `png/<size>-<state>-<n>.png` | single frames at 8x, for looking at |
| `gif/<size>-<state>.gif` | each state as a loop at 8x on Gary's background, for looking at |

## The states

`idle`, `thinking`, `writing`, `working`, `command`, `reading`, `memory`, `waiting`, `done`,
`error`, `sleeping`, each in two sizes: `full` (the idle body is 16 x 13) and `compact` (15 x 10,
for tight places). `done` and `error` play once and then become `next` (`idle`); the rest loop.

How a turn's events pick the state is the same everywhere: see `gary/quiff.py` (`Mood`,
`tool_state`) and `apps/desktop/src/lib/quiff.ts` (`turnState`). A state shows at least 600 ms, so
a tool that takes a few milliseconds is still seen; `waiting` never waits.

## The JSON

```json
{
  "palette": {"O": "#E8743B", "L": "#F5A66B", "K": "#111111", "G": "#8C8680"},
  "full": {
    "box": [left, top, width, height],
    "states": {
      "thinking": {"ms": 380, "loop": true, "next": null, "anchor": [0, 4],
                   "size": [19, 17], "frames": [[x, y], ...]}
    }
  },
  "compact": { ... }
}
```

- `frames` are the top left corners of the frames on the sheet; each is `size` big.
- `anchor` is where the idle body's top left corner sits inside this state's frames. Draw every
  state in the size's `box` (relative to that corner) and the body never jumps when the state
  changes: put a frame at `(-box.left - anchor.x, -box.top - anchor.y)` inside the box.
- `ms` is the time per frame.

## SwiftUI

Scale by whole numbers and never smooth:

```swift
struct QuiffView: View {
    let sheet: CGImage          // quiff-sprites.png
    let anim: QuiffAnim         // one state from quiff-sprites.json
    let box: CGRect             // the size's box
    var scale: CGFloat = 3
    var start = Date()

    var body: some View {
        TimelineView(.periodic(from: start, by: Double(anim.ms) / 1000)) { context in
            let step = Int(context.date.timeIntervalSince(start) * 1000) / anim.ms
            let index = anim.loop ? step % anim.frames.count : min(step, anim.frames.count - 1)
            let origin = anim.frames[index]
            let frame = sheet.cropping(to: CGRect(x: origin.x, y: origin.y,
                                                  width: anim.size.w, height: anim.size.h))!
            Image(decorative: frame, scale: 1)
                .interpolation(.none)
                .resizable()
                .frame(width: CGFloat(anim.size.w) * scale, height: CGFloat(anim.size.h) * scale)
                .offset(x: (-box.minX - CGFloat(anim.anchor.x)) * scale,
                        y: (-box.minY - CGFloat(anim.anchor.y)) * scale)
        }
        .frame(width: box.width * scale, height: box.height * scale, alignment: .topLeading)
    }
}
```

Show the first frame without a timeline when Reduce Motion is on
(`@Environment(\.accessibilityReduceMotion)`), and stop the timeline when the view is off screen.
