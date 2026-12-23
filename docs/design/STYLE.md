# Gary's look

The desktop app, the web UI, the iPhone app, the terminal and the website (gary-agent.space)
share one look: a warm dark ground with orange light behind frosted panels, a light large
heading, and dot-matrix charts. On top of that clean UI sits a thin layer of pixel art (see
[The pixel layer](#the-pixel-layer)): it is the accent, never the base. Build from these tokens;
don't invent new colours or shapes.

## Tokens

These are Gary's own theme, the default (`gary` in `gary/themes/schema.py`). In the apps every
colour is a token: `apps/desktop/src/styles.css` declares them on `:root` and `lib/theme.ts`
sets them for another theme (see [Themes](#themes) below). Each colour token has a hex form
(`--o`) and an `r, g, b` form for alpha (`rgba(var(--o-rgb), 0.3)`). Use a token, never a
literal: `lib/theme.test.ts` fails on a colour literal in `styles.css`.

| Token | Value | Use |
|---|---|---|
| `--bg` | `#0d0a08` | window ground |
| `--o` | `#f2902b` | accent: active state, glow, dots |
| `--o2` | `#ffb35c` | light accent: numbers in focus, selected icons |
| orange button | `linear-gradient(180deg,#ffb35c,#ef8a24)` | "New chat", the main action in the sidebar |
| white button | `linear-gradient(180deg,#fff,#d9d3cd)` | Send |
| `--txt` | `#efe9e3` | text |
| `--mut` | `#9a9089` | secondary text |
| `--dim` | `#6d655f` | labels, third level |
| `--line` | `rgba(255,236,220,.08)` | edges |
| `--line2` | `rgba(255,236,220,.13)` | edges of controls |
| ok | `#5bd68a` | done, online |
| waiting | `#8f78f0` | scheduled |
| `--link` | `#6cb1ff` | a web address typed or pasted in the message box, nothing else |
| `--panel` | `#281e18` | the tint of the glass |
| `--glow` | `#c9701f` | the brightest step of the dithered light |
| `--hi` / `--lo` | `#fff` / `#000` | overlays "towards the text" and "towards the ground" (`rgba(var(--hi-rgb), .05)` for a hover). In a light theme `--hi` is its text colour and `--lo` white |
| `--shade` | `#000` | shadows (softer in a light theme) |

**Glass:** `linear-gradient(180deg, rgba(40,30,24,.55), rgba(24,18,14,.5))` with
`backdrop-filter: blur(22px) saturate(140%)`, `inset 0 1px 0 rgba(255,240,225,.07)` and a 1px
edge in `--line`.

**Background:** warm light behind the content, drawn as ordered-dither pixels that drift slowly
(see the pixel layer), with faint noise on top. Without something behind it glass looks flat, so
the background is always there. Glass blurs it; between the panels the pixels show.

**Type:** Plus Jakarta Sans (400/500/600/700) for everything, Geist Mono for times, commands and
status chips, Doto (900, the dot-matrix face) for counts and stats. Home's heading is 44px,
weight 400, `letter-spacing -0.025em`.

**Radius:** controls 9 to 10px, cards 13 to 16px, the window 16px. No pills by default.

**Icons:** line icons, stroke 1.7, round caps. No emoji.

## Elements

- **Logo:** a G of dots (5 x 7), dark on an orange tile, matching the dot charts.
- **Selected menu item:** an orange gradient (`.28` to `.12`) with a faint orange edge.
- **Dot chart:** cells 6px high with 3px gaps. Empty cells `rgba(255,255,255,.06)`, filled
  `#b9671f`, today's column `--o2` with a glow.
- **Tool calls in the chat:** one row per call with a status icon, the tool name in mono, a short
  description and the time on the right. The running row has an orange gradient fading right.
- **Status chips:** mono, 11.5px, a tinted background (running orange, done green, scheduled
  purple).
- **Quiff**, the mascot: see [mascot/README.md](mascot/README.md).

## The pixel layer

Gary's look is clean app UI mixed with pixel art. Text, spacing and surfaces stay modern; the
pixels are an accent. The same pieces are used on the website (`static/dither.js` and the
pixel sections of `static/site.css` in the gary-site repo), in the desktop app and web UI
(`apps/desktop/src/lib/pixel.ts`, `lib/sweep.ts`, `lib/wave.ts`, `lib/textFlight.ts`,
`components/Dither.tsx`, `components/HoldButton.tsx`, the last section of `styles.css`) and in
the iPhone app (GaryKit `Pixel.swift`, `TextFlight.swift` and `VoiceWave.swift`;
`Components/Pixel.swift`, `TextFlight.swift` and `Voice.swift`).

1. **Dithered glows.** The warm light behind cards and panels is an ordered dither, not a smooth
   gradient: Bayer 4 x 4 (`0 8 2 10 / 12 4 14 6 / 3 11 1 9 / 15 7 13 5`), 4px cells with the dot
   filling 4/5 of the cell, a slow wave through the light and a little flicker. In the apps the
   ramp stays in the browns (`rgba(120,52,14,.4)`, `rgba(160,76,20,.5)`, `rgba(194,98,28,.6)`,
   `#c9701f`) because text sits straight on the ground; a contained picture (the website's
   plates) may go up to `#e2801f` and `#ffb35c`. A cell fades in above its threshold instead of popping on,
   and takes its colour from along the ramp, so the light moves smoothly; it is drawn about
   thirty times a second, never
   while the window is hidden or the surface is off screen, and stands still with motion
   reduced. It keeps out of the chat's transcript (anything marked `data-calm`; `garyCalm()` on
   the phone): around it the pixels thin out, so nobody reads on top of them.
2. **Dot-matrix numbers.** Counts, step numbers, clocks, versions and stats are set in Doto 900.
   Running text, names and anything under about 13px stay in the sans or the mono.
3. **Controls stay ordinary.** In the apps, buttons, inputs, the composer, code blocks and every
   outline keep their round corners, a plain 1px ring and the usual focus outline: no stepped
   corners, no pixel edges, no dithered strip under a button. The pixel accent inside a
   block is the rule: a divider under a code block's header or over an approval is dashed, 2px
   on and 2px off. The website's own controls are the exception and keep their stepped corners.
4. **Hold to approve.** An approval is a hold, not a click: a segmented pixel bar fills in 1.2
   seconds while the button is held (pointer, Space or Enter; a finger on the phone, with a
   light haptic tick as it fills and a success haptic at the end), each segment passing through a
   coarse dither, a fine dither and solid orange. Let go early and it empties in about 0.4
   seconds. Full, it says Approved, a pixel sweep runs and the answer is sent. A screen reader's
   activation approves at once (a timed hold cannot be done that way). Deny stays a plain click.
5. **Pixel sweeps.** A short band of dithered pixels runs across the primary button under a
   mouse (never on touch), and across Copy and the approval on success. Not with motion reduced.
6. **Pixel transitions.** Where one surface meets another it may dissolve in pixels: the orange
   footer on the website, the glow thinning out around the chat, the side bar's edge on the
   phone. Use it sparingly, at most one or two places on a screen. The one big one is the page
   wave (`lib/wave.ts`): Send on Home sets off one wave of dithered pixels from the button, and
   the wave is the line between the two pages. Ahead of it is still Home, behind it is already
   the new chat; it is dithered at both edges and solid at its crest, and crosses the window
   in about 0.9 seconds. Not with motion reduced.
7. **The text flight.** Send in a chat turns what was typed into pixels where it stands (2px
   cells, read from the text itself), and they fly up to the new message and settle as its
   words: in reading order, so a word lands as that word, warm orange in the air and the text's
   own colour at both ends, about 0.7 seconds in all. The message's own text is held back until
   they have landed. Not with motion reduced, and not for a very long message.
8. **The voice wave** (the phone, while the mic is on). A row of pixel columns over the composer
   rises with the voice: what is said shows in the middle first and travels to the edges, the
   top of each column fades in over the dither thresholds, light orange in the middle row and
   deeper outward. Silent, it breathes as a low ripple. With motion reduced it is a still row of
   dots.
9. **The voice visualizer** (voice mode in the desktop app, the web UI and the iPhone,
   `lib/visualizers.ts`, `components/VoiceVisualizer.tsx`). The hero of voice mode, where the
   composer was: one canvas of 4px cells, each a dot filling 4/5 of its cell, lit through the Bayer
   thresholds so every soft edge dithers away. It is driven by the sound only: the microphone's
   level and spectrum while he talks, the playing answer's while Gary talks. The colour says who:
   his voice in the text colour (`dim` to `txt`), Gary's in the accent (`glow` to `o2`), thinking in
   the deep glow (`ramp1` to `glow`), so a light theme and `terminal` work as they are. Three to
   choose from in Settings > Voice, each with its own shape for listening, thinking and speaking:
   **Ember** (the default; a ring for his voice, a full orb for Gary's, a few embers drifting while
   he thinks), **Columns** (the spectrum as mirrored pixel bars, low notes in the middle) and
   **Trace** (a strip of the conversation: his voice comes in from the right, Gary's from the left,
   each moment as tall as it was loud). Nothing pulses on a timer: a quiet room is a still, thin
   shape with a slow drift; with motion reduced the time stands still and only the level moves it.
   About thirty frames a second at most, nothing while the window is hidden. The captions (his last
   words, the sentence Gary says) sit under it, never on it. Over it a thin line says who talks
   (the voice model, "Haiku 5.5, low effort is talking", or the chat's own) with a quiet chip,
   "Reads only", when a spoken turn may only read; while a subagent works for the voice model a
   strip under that line says so, on which model and what it does, with a button to the
   transcript's own row, and the subagent's approval is the one card over the visualizer, with its
   name. The iPhone draws the same three
   pictures cell for cell (GaryKit `Visualizers.swift`, `Components/VoicePanel.swift`), 4 pt cells,
   in the same tokens.

The large set pieces have a switch of their own, Settings > Appearance > Big animations: the page
wave, the text flight, Quiff's jump to a new message and the dots that fly between the memory
cloud and Quiff. Off, they are left out and everything small still moves (the glow, Quiff, the
hold bar, sweeps). They never play while Motion is still. A new animation of that size goes
behind the same switch (`bigMotionOn()` in the apps' `lib/motion.ts`, `garyBigMotion` on the
phone).

## The memory picture

Memory's cloud (`components/memory3d/`, the flat map in `Constellation.tsx`, and the same engine on
the iPhone) has one rule: **from afar it is light, close in it is something to read.**

- A memory is a small light until it has a size on the screen; then it is a crisp disc in its
  type's colour. It never swells into a blurred ball: past a few pixels it grows with the square
  root of the zoom (`coreRadius` in `lib/graph3d.ts`), so what a closer look buys is room.
- Depth follows the zoom (`depthOf`): only what is about as near as the thing looked at is bright.
  What steps back goes towards the ground behind it, never to black.
- Words come beside the nearest memories (`lib/memoryLabels.ts`): the interface font, two lines, a
  touch of the dot's own colour, an outline of the ground. No box, no overlap, clear of dots, lit
  links and controls; one that does not fit is left out. The whole of a large bank has none.
- Links have a width (about a CSS pixel), take the colours of the memories at their ends, and are
  faint in the middle when long. The open memory's leave it in orange.
- The open memory has one thin light ring. It and its neighbours stand in the part of the picture
  no panel or sheet covers.
- The light behind it is one smooth, faint glow with a fine grain, not dithered pixels: the dots
  are memories, and a pixel beside them would pass for one.
- The zoom goes to the memory under the pointer and glides; the way out ends at the whole cloud.

## Themes

A theme ([docs/themes.md](../themes.md)) is data: twelve colours, fonts from a fixed list, the
glass's opacity and blur, two radii and how strong the dithered light is. The apps build the
rest of the look from it. A schema 2 theme is a package that can also carry a background picture,
a few structured choices (message style, density, button style and shape) and, in the desktop app
and the web UI, a stylesheet that can restyle the layout through the named parts
(`lib/parts.ts`). The choices are the app's own rules, keyed on attributes of the root element
(`data-messages`, `data-density`, `data-buttons`, `data-shape`, `data-bgfit`, `data-bgpic`), set
only when a choice is not Gary's, so his own look has none of them.

- **What a theme changes:** the twelve colours (`--bg`, `--o`, `--o2`, `--txt`, `--mut`, `--dim`,
  `--ok`, `--wait`, `--err`, `--link`, `--panel`, `--glow`); everything derived from them (about
  ninety tokens in `lib/theme.ts` DERIVED: the soft text tones, the glass tints, the light error
  and success text, text on the accent, the glow's ramp, the usage cells, the memory pictures'
  haze and links). In Gary's theme a derived token is exactly the colour in its table; in
  another it is a mix of two anchors whose share was fitted to Gary's own colours. The fonts
  (`--sans`, `--mono`, `--dot`), the glass (`--glass-a`, `--blur`), the radii (`--rk` for
  controls, `--rk-card` for cards, multiplying every radius of 4px and more), `color-scheme`
  and the theme-color, and the dithered light (`pixels.glow` scales the ramp, 0 draws none).
- **What stays fixed:** Quiff keeps his own colours; an agent keeps the colour its owner gave it;
  the memory types (experience orange, world sand, observation teal) and the code highlighting
  keep their hues (`KEPT`), only made darker on a light ground until they read. The 3D memory
  picture adds light, so it keeps a dark ground of its own in a light theme (`night` in
  `lib/theme.ts`). A few
  things are fixed on purpose and marked `/* fixed: ... */` in `styles.css`: an artifact's page
  is white like a page in a browser, video and pictures sit on black, a white highlight on a
  button's top edge.
- **What a stylesheet cannot touch:** the protected zone (`components/Guard.tsx`): an approval
  or a secret waiting in a chat, the preview bar, the way back and Gary's own questions, drawn
  by Gary over everything in his own design, on an opaque ground, in the theme's colours only
  when every word reads in them (`lib/ink.ts`), else in Gary's own. Settings, the Vault, Connect
  and the sign-in never wear a stylesheet. Gary's own theme has no stylesheet, so there the
  approval stays in the transcript as always.
- **New risky control:** a control outside Settings and the Vault whose effect lets Gary do more
  without asking, reach more, or destroys what cannot be brought back calls `askGary` (from
  `components/Guard.tsx`) before it acts, with what will really happen in its words, and gets a
  row in the audit in docs/themes.md and a case in `e2e/protect.spec.ts`.
- **New UI:** give a region a theme author would want a named part (`part()` from `lib/parts.ts`,
  and a row in the table of docs/themes.md; a test holds them together). Never rename one. A new
  `.ab`, `.gen` or `.tb` button gets `button` and its kind.
- **New UI:** write it with tokens and look at it in a light theme too (`e2e/shoot-themes.mjs`
  with `GARY_SHOOT_THEME`). A canvas reads colours with `colour()` / `rgba()` from `lib/theme.ts`
  and draws again when `useThemeStamp()` (`lib/hooks.ts`) changes.
- **The iPhone** builds the same palette from the same table (GaryKit `Themes.swift`), plus a few
  tokens only the phone had (its error red, the text on its buttons, the brightest glow step, the
  voice wave's deepest step, the text flight's warm steps), each exact in Gary's theme. Views use
  `Palette`, `Typeface`, `Corners.of()` and `garyGlass` (a theme without blur gets a flat panel),
  read in `body` so they redraw; see apps/ios/README.md, "Themes".

## Don't

- No retro game UI: no pixel fonts for text, no chunky borders, no scanlines. One pixel accent
  too many is worse than one too few.
- No pixels behind the chat's text, and no decoration that makes a tap target smaller.
- No pixel shapes on controls in the apps: a button, an input or an outline is never stepped or
  dithered.
- No purple gradients, glass with nothing behind it, emoji as icons, fake numbers in the
  finished product, or em dashes in UI text.
- No terminal pastiche in the apps.
