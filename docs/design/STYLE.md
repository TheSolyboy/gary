# Gary's look

The desktop app, the web UI, the iPhone app, the terminal and the website (gary-agent.space)
share one look: a warm dark ground with orange light behind frosted panels, a light large
heading, and dot-matrix charts. On top of that clean UI sits a thin layer of pixel art (see
[The pixel layer](#the-pixel-layer)): it is the accent, never the base. Build from these tokens;
don't invent new colours or shapes.

## Tokens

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

**Glass:** `linear-gradient(180deg, rgba(40,30,24,.55), rgba(24,18,14,.5))` with
`backdrop-filter: blur(22px) saturate(140%)`, `inset 0 1px 0 rgba(255,240,225,.07)` and a 1px
edge in `--line`.

**Background:** warm light behind the content, drawn as ordered-dither pixels that drift slowly
(see the pixel layer), with faint noise on top. Without something behind it glass looks flat, so
the background is always there. Glass blurs it; between the panels the pixels show.

**Type:** Plus Jakarta Sans (400/500/600/700) for everything, Geist Mono for times, commands and
status chips, Doto (900, the dot-matrix face) for counts and stats. Home's heading is 44px,
weight 400, `letter-spacing -0.025em`.

**Radius:** cards 13 to 16px, the window 16px. Controls (buttons, inputs, the composer, code
blocks) have stepped pixel corners instead of a radius. No pills by default.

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
pixels are an accent. The same six pieces are used on the website (`static/dither.js` and the
pixel sections of `static/site.css` in the gary-site repo), in the desktop app and web UI
(`apps/desktop/src/lib/pixel.ts`, `lib/sweep.ts`, `components/Dither.tsx`,
`components/HoldButton.tsx`, the last section of `styles.css`) and in the iPhone app (GaryKit
`Pixel.swift`, `Components/Pixel.swift`).

1. **Dithered glows.** The warm light behind cards and panels is an ordered dither, not a smooth
   gradient: Bayer 4 x 4 (`0 8 2 10 / 12 4 14 6 / 3 11 1 9 / 15 7 13 5`), 4px cells with the dot
   filling 4/5 of the cell, a slow wave through the light and a little flicker. In the apps the
   ramp stays in the browns (`rgba(120,52,14,.4)`, `rgba(160,76,20,.5)`, `rgba(194,98,28,.6)`,
   `#c9701f`) because text sits straight on the ground; a contained picture (the website's
   plates) may go up to `#e2801f` and `#ffb35c`. A cell fades in above its threshold instead of popping on,
   and takes its colour from along the ramp, so the light moves smoothly; it is drawn about
   thirty times a second, never
   while the window is hidden or the surface is off screen, and stands still with motion
   reduced. It keeps out of the chat's transcript (anything marked `data-calm`): around it the
   pixels thin out, so nobody reads on top of them.
2. **Dot-matrix numbers.** Counts, step numbers, clocks, versions and stats are set in Doto 900.
   Running text, names and anything under about 13px stay in the sans or the mono.
3. **Pixel corners and edges.** Buttons, inputs, the composer and code blocks have stepped
   corners on a pixel grid (two steps of 2px in the apps, 3px on the website and on a phone's
   44pt controls; three steps for the composer), with the 1px edge following the steps. Rules
   inside such a block are dashed (2px on, 2px off). The light primary button stands on a strip
   of dithered pixels, not a blurred shadow. Keyboard focus lights the edge itself, because an
   outline would be cut off by the corners. Cards, panels and sheets keep their radius.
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

## Don't

- No retro game UI: no pixel fonts for text, no chunky borders, no scanlines. One pixel accent
  too many is worse than one too few.
- No pixels behind the chat's text, and no decoration that makes a tap target smaller.
- No purple gradients, glass with nothing behind it, emoji as icons, fake numbers in the
  finished product, or em dashes in UI text.
- No terminal pastiche in the apps.
