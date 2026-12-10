# Themes

A theme changes how Gary's apps look: the desktop app, the web UI and the iPhone app. The terminal
keeps its own look.

## What a theme is

A theme is a small package, in one folder of a GitHub repo (or of `~/.gary/themes/`):

```
gary-theme.json     the theme: colours, numbers, choices, and the names of the other files
theme.css           optional, one stylesheet (free CSS, for the desktop app and the web UI)
bg.webp, mark.png   optional, up to 20 pictures
```

```json
{
  "gary_theme": 2,
  "name": "Dusk",
  "author": "someone",
  "description": "Calm teal on blue-black.",
  "version": "1.0",
  "colors": { "bg": "#101820", "accent": "#4fd1c5", "text": "#e8f0f2" },
  "fonts": { "sans": "system" },
  "glass": { "opacity": 0.5, "blur": 18 },
  "radius": { "control": 8, "card": 12 },
  "pixels": { "glow": 0.8 },
  "background": { "image": "bg.webp", "fit": "cover", "dim": 0.35, "blur": 0 },
  "layout": { "messages": "bubbles", "density": "roomy" },
  "buttons": { "style": "solid", "shape": "pill" },
  "css": "theme.css",
  "assets": ["bg.webp", "mark.png"]
}
```

Only `gary_theme`, `name`, `author` and the three colours `bg`, `accent` and `text` are needed.
The other colours (`accent2`, `muted`, `dim`, `ok`, `wait`, `err`, `link`, `panel`, `glow`) follow
from those three when they are left out, and so does everything else. `gary/themes/schema.py` is
the whole contract (the website carries a byte-for-byte copy): the keys, the ranges, the lists,
the contrast rules (text, muted text, the accent and the error colour must stay readable on the
ground, so a theme cannot hide a question or an approval), and the checks of the stylesheet and
the pictures. A key the schema does not know is an error. The JSON is at most 16 KB.

`"gary_theme": 1` (the first round: JSON only, none of the keys below) is still valid, and the
daemon hands it on in its round-one shape. A schema 1 theme may not carry the new keys.

**The structured choices** work everywhere, the phone included, without any CSS. Left out, each
is Gary's own look:

| key | values | default |
|---|---|---|
| `background.image` | one of `assets` | none |
| `background.fit` | `cover`, `contain`, `tile` | `cover` |
| `background.dim` | 0 to 0.9 (a veil of the ground colour, so text stays readable) | 0 |
| `background.blur` | 0 to 40 | 0 |
| `layout.messages` | `plain`, `bubbles` (your messages in bubbles, as Gary does) | `bubbles` |
| `layout.density` | `compact`, `normal`, `roomy` | `normal` |
| `buttons.style` | `glass`, `solid`, `outline` | `glass` |
| `buttons.shape` | `round` (the theme's corner radius), `pill`, `square` | `round` |

**The files.** Names are lower case `a-z`, `0-9`, `.`, `_`, `-`, at most 64 characters, no
folders, nothing hidden. `css` ends in `.css`, is at most 256 KB, UTF-8. `assets` is a list of
at most 20 pictures: PNG, JPEG or WebP (`.png`, `.jpg`, `.jpeg`, `.webp`), decided by their first
bytes, not their name (so a JPEG called `.png` is refused, and SVG is not allowed), each at most
2 MB, 8 MB together, at most 8192 pixels on a side and 36 million pixels (a small file can
unpack to a huge picture), not animated. In the stylesheet a picture is written `url("bg.webp")`:
a listed name and nothing else.

## What the stylesheet may not do, and why

CSS cannot run code. The danger is two narrower things.

1. **Sending out what is on screen.** A stylesheet can ask for a url that encodes what it
   matched. The wall that does not depend on reading the CSS correctly is the apps'
   Content-Security-Policy, which lets a stylesheet load nothing from anywhere but the app itself
   (`img-src 'self' data: blob:`, `font-src 'self' data:`, `style-src 'self' 'unsafe-inline'`).
   `tests/test_theme_csp.py` fails if that policy is loosened, in the web UI's headers and in
   `tauri.conf.json`. A theme's pictures are downloaded once, by the daemon, at the pinned
   commit, and handed to the app as its own data: nothing is fetched from the internet while a
   theme is worn.
2. **Lying about what is on screen** in an app that approves shell commands: hiding the command,
   dressing Deny as Approve, laying an invisible approval under the pointer. The wall is a
   protected zone no stylesheet can touch, cover or move (the approval card, a secret being
   asked for, the preview bar and the way back to Gary's own theme), and the pages where a click
   changes what Gary may do or who may reach him (Settings, the Vault, Connect and the web
   sign-in) wear only a theme's colours, never its stylesheet. That part is the apps' to build
   (the next phase); until then the apps wear a theme's JSON and do not load its stylesheet.

On top of the walls, as a second line only, `check_css` in `schema.py` refuses a stylesheet with
anything that tries to load from elsewhere. The daemon and the website both run it. It reads the
CSS as a browser does (comments gone, escapes undone: `u\72l(` is `url(`), and refuses:

- `@import`, `@font-face` (no downloaded fonts in this round), `@namespace`, `@document`;
- a `url()` that is not one of the theme's own listed pictures, or a `data:` PNG, JPEG or WebP of
  at most 8 KB that really is that picture (an unquoted or quoted name, in any case of `url`);
- `image-set()`, `src()`, `image()`, `cross-fade()`, `element()`, `paint()` and `attr()` with a
  url in it, which can load without `url()`;
- the old script hooks: `expression()`, `behavior`, `-moz-binding`, `progid`;
- HTML in a stylesheet (`</`, `<!`), control characters, a string, comment or `url(` that is not
  closed, and brackets that do not match.

It stops after eight problems and says the line of each. The app puts the stylesheet in through
the browser's own parser, rule by rule, into a cascade layer of its own, so no theme text can
break out of its place (the next phase).

What a theme cannot do on the phone: CSS does not exist in the native app, so there a theme gives
its colours, fonts, corners, its background picture and the structured choices above. And a theme
written against today's screens can break when the app changes: themes get named parts to hang on
(a stable list, in the next phase), and class names stay private.

## Where themes live

- The marketplace is a list on Gary's website. It does not hold the themes: an author puts the
  package in a public GitHub repo (at the root, or in a folder) and pastes the link.
- Installed themes live on the daemon, in `~/.gary/themes/market/`: each as a record (the JSON
  plus where it came from: repo, folder, commit, time) and a folder next to it with its stylesheet
  and pictures. The active theme is `[appearance] theme` in `config.toml`, so the desktop app,
  the web UI and the phone follow one choice.
- A theme you write yourself goes in `~/.gary/themes/`, either as `<name>.json` (JSON only) or as
  a folder `<name>/` with `gary-theme.json` and its files in it. Its id is `file/<name>`. Use it
  to try a theme before you publish it. A theme that does not pass the checks, a stylesheet or a
  picture included, is listed with the first problem it has and cannot be made active. Having
  both `<name>.json` and a folder `<name>` is a problem, not a guess. Links are not followed.
  Deleting a theme removes its record and every file of it (in a folder of your own, the files in
  it; a folder inside it is left alone).

## How install works

`POST /v1/themes/install {"id": "owner/repo"}` (or `owner/repo/folder`, and optionally a `sha`):

1. With no `sha`, the daemon asks GitHub for the repo's head commit and pins that.
2. It downloads `gary-theme.json` from `raw.githubusercontent.com` at that commit and checks it
   with `schema.validate`. It never trusts the website's copy. A theme that fails here costs no
   other download.
3. It downloads the stylesheet and each picture the JSON lists, from the same folder at the same
   commit, one at a time, each only up to its cap, and checks them (`schema.validate_package`).
   Any missing file, file over its cap, stylesheet with a loader or picture that is not what its
   name says is a `422 {error, errors}` with a line for each, and nothing is kept.
4. It stores the package, and the first time it tells the website once (`POST
   {market}/api/themes/installed`, best effort) so the website can count installs.

Installing a theme again updates it to the new commit, replacing its files. The list on the
Marketplace marks a theme as an update when its commit is not the one that is installed, and
`has_css` when it carries a stylesheet. Every theme the website lists is checked again by the
daemon (its JSON; the files are fetched and checked at install), and one that fails is left out.

## What the apps get

`GET /v1/themes` has each theme, and for a schema 2 theme `theme.css` (a file name or `""`) and
`theme.assets`. A theme with files also has `rev`, a short id that changes when its JSON or any
file does, to keep what the app fetched. The files come from `GET /v1/themes/asset?id=<id>&name=
<file name>` (signed in, like everything): `text/css` for the stylesheet, `image/png`, `image/jpeg`
or `image/webp` for a picture, `nosniff`, and `404` for any name the theme's own JSON does not
list (never a path), `409` when the theme or the file no longer passes. Every list and every file
read checks the package again.

## In the desktop app and the web UI

The **Themes** screen (in the rail, the bottom bar on a phone, and Ctrl K) lists the installed
themes, Gary's own first, and the marketplace with search and New / Most installed. Every card
has a live preview drawn from that theme's own values. **Use** applies a theme at once;
**Preview** dresses the whole app in it with a bar to **Keep** or go **Back** (leaving the screen or
reloading goes back too); **Install**, **Update** (when the marketplace has a newer commit) and
**Remove** (asked in the card). Settings > Appearance shows the theme Gary wears, and
Settings > Features has the marketplace switch. A Gary below API 24 has no Themes screen.

How the app wears a theme (`apps/desktop/src/lib/theme.ts`): it reads `GET /v1/themes` through
its cache, checks the active theme's shape again (hex colours, numbers in range, fonts from the
list), and sets CSS variables on the root element with `style.setProperty`, nothing else. A
theme with a `problem` is never worn. The last theme worn is kept in localStorage and put on
before the first paint by `public/theme-boot.js`, so the Connect screen and the web sign-in wear
it too; disconnecting or signing out forgets it. Another window or device choosing a theme shows
up when the app comes back to the front. See [design/STYLE.md](design/STYLE.md#themes) for what a
theme can change and what stays fixed.

## On the iPhone

The phone wears the active theme of the Gary it is connected to, the same way (GaryKit
`Themes.swift` is the desktop's `lib/theme.ts` in Swift, with its tests). It keeps the last theme
in the shared Keychain, so it is there at launch and in the share sheet, follows a change made on
another device when the app comes to the front, and goes back to Gary's own on sign-out. Themes in
the side bar has the installed themes and the marketplace with the same actions; Preview dresses
the whole app, with Keep and Back in a bar over every page until one is chosen. Settings >
Appearance shows the theme in use. A Gary below API 24 has no Themes page and the phone keeps
Gary's own look. See [apps/ios/README.md](../apps/ios/README.md#themes).

## Config

```toml
[appearance]
theme = "gary"
[themes]
market = "https://gary-agent.space"   # "" turns the marketplace off
```

See [config.md](config.md#themes) for the routes.
