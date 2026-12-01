# Gary's look

The desktop app, the web UI, the iPhone app and the terminal share one look: a warm dark ground
with soft orange light behind frosted panels, a light large heading, and dot-matrix charts. Build
from these tokens; don't invent new colours or shapes.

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

**Background:** large blurred shapes (`blur(70px)`) in `#c2621c`, `#ff9a3d` and `#5a2a10` behind
the content, with faint noise on top. Without something behind it glass looks flat, so the
background is always there.

**Type:** Plus Jakarta Sans (400/500/600/700) for everything, Geist Mono for numbers, times,
commands and status chips. Home's heading is 44px, weight 400, `letter-spacing -0.025em`.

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

## Don't

- No purple gradients, glass with nothing behind it, emoji as icons, fake numbers in the
  finished product, or em dashes in UI text.
- No terminal pastiche in the apps.
