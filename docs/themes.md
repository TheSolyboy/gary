# Themes

A theme changes how Gary's apps look: the desktop app, the web UI and the iPhone app. The terminal
keeps its own look.

## What a theme is

One JSON file called `gary-theme.json`. It holds named colours, a few numbers and font choices
from a fixed list. It does not hold CSS, code, urls or fonts to download.

```json
{
  "gary_theme": 1,
  "name": "Dusk",
  "author": "someone",
  "description": "Calm teal on blue-black.",
  "version": "1.0",
  "colors": { "bg": "#101820", "accent": "#4fd1c5", "text": "#e8f0f2" },
  "fonts": { "sans": "system" },
  "glass": { "opacity": 0.5, "blur": 18 },
  "radius": { "control": 8, "card": 12 },
  "pixels": { "glow": 0.8 }
}
```

Only `gary_theme`, `name`, `author` and the three colours `bg`, `accent` and `text` are needed.
The other colours (`accent2`, `muted`, `dim`, `ok`, `wait`, `err`, `link`, `panel`, `glow`) follow
from those three when they are left out, and so does everything else. `gary/themes/schema.py` is
the whole contract: the keys, the ranges, the fonts and the contrast rules (text, muted text,
the accent and the error colour must stay readable on the ground, so a theme cannot hide a
question or an approval). A key the schema does not know is an error. The file is at most 16 KB.

## Why data and not CSS

CSS can fetch urls, and so leak what is on the screen, and it can restyle an approval so that Deny
looks like Approve. Gary approves shell commands, so a theme must not be able to do either.
Because a theme is only values that Gary checks and then places itself, a theme cannot carry
anything an app would run, load or fetch.

## Where themes live

- The marketplace is a list on Gary's website. It does not hold the themes: an author puts
  `gary-theme.json` in a public GitHub repo (at the root, or in a folder) and pastes the link.
- Installed themes live on the daemon, in `~/.gary/themes/market/`, each as the theme plus where
  it came from (repo, folder, commit, time). The active theme is `[appearance] theme` in
  `config.toml`, so the desktop app, the web UI and the phone follow one choice.
- A file you write yourself goes in `~/.gary/themes/<name>.json`, and its id is `file/<name>`.
  Use it to try a theme before you publish it. A file that does not pass the checks is listed
  with the first problem it has and cannot be made active.

## How install works

`POST /v1/themes/install {"id": "owner/repo"}` (or `owner/repo/folder`, and optionally a `sha`):

1. With no `sha`, the daemon asks GitHub for the repo's head commit and pins that.
2. It downloads `gary-theme.json` from `raw.githubusercontent.com` at that commit.
3. It checks the file with `schema.validate`. It never trusts the website's copy.
4. It stores the theme, and the first time it tells the website once (`POST
   {market}/api/themes/installed`, best effort) so the website can count installs.

Installing a theme again updates it to the new commit. The list on the Marketplace marks a theme
as an update when its commit is not the one that is installed. Every theme the website lists is
checked again by the daemon, and one that fails is left out.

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
