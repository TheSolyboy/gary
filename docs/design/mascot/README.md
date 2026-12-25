# Gary, the mascot

File names and code call him `quiff`.

A five-arm seen from the side, its big mantle swept back like a pompadour, with a tail curl behind, three legs and one arm out front. The lean is a shelf: it walks around balancing a laptop on its head, holds another on its tail and reads a third on its arm.

The lopsided leaning bulb with a tail hook and a reaching arm is asymmetric, so it cannot read as an invader or Octocat, and it is just a stepped blob with five thick stubs.

Designed 24.11.2026 (with Claude Fable 5.2). Pixel data is the source of truth: `quiff.json`.

## Style rules
- Pixel creature of solid squares. Two square black eyes, no outline, no shading, no mouth.
- Body is one connected shape (prints as one solid). Tentacles at least 2 px wide.
- Not a real octopus, not Octocat, not a Space Invader.

## Palette
| char | colour | use |
|---|---|---|
| `.` | transparent | |
| `O` | `#E8743B` | body |
| `L` | `#F5A66B` | glow dot (from the dot-matrix G logo), laptop screens |
| `K` | `#111111` | eyes |
| `G` | `#8C8680` | laptop props |

Background in Gary's UI: `#0d0a08`.

## Idle (3 frames, ~450 ms each)
Frame 0:
```
...OOOOOOO......
..OOOOOOOOOO....
..OOLOOOOOOOO...
..OOOOOOOOOOOO..
...OOOOOOOOOOO..
....OOOKKOOKKO..
OO..OOOKKOOKKO..
OO..OOOOOOOOOO..
OOOOOOOOOOOOOO..
.OOOOOOOOOOOOO..
....OO.OO.OO.OOO
....OO.OO.OO..OO
...OOO.OO.OOO...
```

Frame 1:
```
...OOOOOOO......
..OOOOOOOOOO....
..OOLOOOOOOOO...
..OOOOOOOOOOOO..
...OOOOOOOOOOO..
OO..OOOKKOOKKO..
OO..OOOKKOOKKO..
OO..OOOOOOOOOO..
OOOOOOOOOOOOOO..
.OOOOOOOOOOOOOOO
....OO.OO.OO.OOO
....OO.OO.OO....
...OOO.OO.OOO...
```

Frame 2:
```
...OOOOOOO......
..OOOOOOOOOO....
..OOLOOOOOOOO...
..OOOOOOOOOOOO..
...OOOOOOOOOOO..
....OOOOOOOOOO..
OO..OOOKKOOKKO..
OO..OOOOOOOOOO..
OOOOOOOOOOOOOO..
.OOOOOOOOOOOOO..
....OO.OO.OO.OOO
....OO.OO.OO..OO
....OO.OO.OOO...
```

## Working: balancing laptops (4 frames, ~300 ms each)
Frame 0:
```
............................
.........GGGGG..............
.........GLLLG..............
.........GLLLG..............
........GGGGGGG.............
.GGGGG...OOOOOOO............
.GLLLG..OOOOOOOOOO..........
.GLLLG..OOLOOOOOOOO.........
GGGGGGG.OOOOOOOOOOOO........
...OO....OOOOOOOOOOO........
...OO.....OOOKKOOKKO......LG
...OO.....OOOKKOOKKO......LG
...OO.....OOOOOOOOOO......LG
...OOOOOOOOOOOOOOOOO......LG
...OOOOOOOOOOOOOOOOO.GGGGGGG
..........OO.OO.OO.OOOOOOOO.
..........OO.OO.OO.OOOOOOOO.
.........OOO.OO.OOO.........
```

Frame 1:
```
............................
..........GGGGG.............
..........GLLLG.............
..........GLLLG.............
.........GGGGGGG............
.GGGGG...OOOOOOO............
.GLLLG..OOOOOOOOOO..........
.GLLLG..OOLOOOOOOOO.........
GGGGGGG.OOOOOOOOOOOO........
...OO....OOOOOOOOOOO........
...OO.....OOOKKOOKKO......LG
...OO.....OOOKKOOKKO......LG
...OO.....OOOOOOOOOO......LG
...OOOOOOOOOOOOOOOOO......LG
...OOOOOOOOOOOOOOOOO.GGGGGGG
..........OO.OO.OO.OOOOOOOO.
..........OO.OO.OO.OOOOOOOO.
.........OOO....OOO.........
```

Frame 2:
```
............................
.........GGGGG..............
.........GLLLG..............
.........GLLLG..............
........GGGGGGG.............
.GGGGG...OOOOOOO............
.GLKLG..OOOOOOOOOO..........
.GLLLG..OOLOOOOOOOO.........
GGGGGGG.OOOOOOOOOOOO........
...OO....OOOOOOOOOOO........
...OO.....OOKKOOKKOO......LG
...OO.....OOKKOOKKOO......LG
...OO.....OOOOOOOOOO......LG
...OOOOOOOOOOOOOOOOO......LG
...OOOOOOOOOOOOOOOOO.GGGGGGG
..........OO.OO.OO.OOOOOOOO.
..........OO.OO.OO.OOOOOOOO.
.........OOO.OO.OOO.........
```

Frame 3:
```
............................
.........GGGGG..............
.........GLKLG..............
.........GLLLG..............
........GGGGGGG.............
.GGGGG...OOOOOOO............
.GLLLG..OOOOOOOOOO..........
.GLLLG..OOLOOOOOOOO.........
GGGGGGG.OOOOOOOOOOOO........
...OO....OOOOOOOOOOO........
...OO.....OOOOOOOOOO.....LLG
...OO.....OOOKKOOKKO.....LLG
...OO.....OOOOOOOOOO......LG
...OOOOOOOOOOOOOOOOO......LG
...OOOOOOOOOOOOOOOOO.GGGGGGG
..........OO.OO.OO.OOOOOOOO.
..........OO.OO.OO.OOOOOOOO.
.........OOO.OO.OOO.........
```

## States (`states` and `compact` in quiff.json)
`idle` and `working` above are the originals and stay as they are. `states` adds the full-size
states and `compact` has every state again in a smaller body (15 x 10, eyes still 2 x 2) for the
terminal's status line. Each state has `ms` per frame, `loop`, `next` for a one-shot, `anchor`
(where the idle body's top left corner sits in the state's frames, so the body stays put when the
state changes) and `frames` (the full-size idle and working take theirs from the top level).

| state | when | what Gary does |
|---|---|---|
| idle | nothing runs | breathes, blinks |
| thinking | the model reasons before output | eyes up, glow pulses, a dot-matrix `...` grows |
| writing | text streams | types on a laptop held up on its tail, lines fill the screen |
| working | other tools | balances laptops (the original loop) |
| command | terminal tools | a dark screen with a `>` prompt and a blinking cursor |
| reading | files, web, skills | a page scrolls, the eyes go down it |
| memory | recall and saving | the glow dot travels and sends sparks up |
| waiting | an approval waits | looks at you, arm up, waving |
| done | a turn ended (once) | a little hop |
| error | a turn failed (once) | squints, the mantle droops, the arm hangs |
| sleeping | idle long, or the daemon is offline | eyes closed, slumped, a z drifts up |

`uv run python scripts/mascot.py` checks every frame against the rules above (palette, one body,
limbs at least 2 px, two eyes that are squares or closed lines, not on the body's edge, frame sizes
per state) and writes the exports: `gary/quiff_data.py`, `apps/desktop/src/lib/quiffData.ts`,
`assets/mascot/` (sprite sheet + JSON for the phone app, PNG frames, GIFs), the contact sheet
`quiff-states.png`, `quiff.html`, the app icons and the favicon. `--check` only checks.
