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
the contrast rules, and the checks of the stylesheet and the pictures. The contrast rules: text
(4.5), muted text (3), the accent (2.5) and the error colour (3) must read on the ground; and
text, muted text, the accent, the light accent (`accent2`, 3) and the error colour must also read
on every card, which is `panel` laid over `bg` at any strength, so each is checked against `bg`,
`panel` and every twentieth of a mix of the two; and text must be lighter than a dark ground and
darker than a light one (the apps work out their brightest text from that). These are a second
line only: the apps make sure of Gary's own cards themselves (below). A key the schema does not know is an error. The JSON is at most 16 KB.

**Names.** A theme is a stranger's work and Gary's own bars print its name, so `name` and `author`
may not pass themselves off as Gary or as the built-in look. The schema refuses a name or an
author that, once *folded*, either

- **contains `gary`**: "Gary", "Gary's own look", "GARY", "Gäry", "G a r y", "G.A.R.Y", "Ga-ry",
  "Gаry" with a Cyrillic а, "Gαry" with a Greek alpha, "Ｇａｒｙ", "𝐆𝐚𝐫𝐲", "Ga" + a zero-width space
  + "ry", "G4ry", "G@ry", "Mega Ryan" and "Margaryta" are all refused; or
- **is made only of words that name the built-in look**: `default`, `built-in`, `original`,
  `official`, `standard`, `system`, `stock`, `factory` and `own` (with `look`, `theme`, `the`, `a`,
  `of` and `in` beside them, never those alone). "Default", "Own look", "The Original", "Official
  Theme", "Built-in", "System" and "D e f a u l t" are refused; "Default Dark", "Original Sin",
  "Look" and "Theme" are not, because each has a word of its own.

Folding means: compatibility forms are decomposed (fullwidth and mathematical letters, ligatures,
superscripts); accents and every other combining mark go; so do the modifier letters and signs
that decomposing leaves behind (the ring of "Gẚry"), spaces, control and format characters
(zero-width ones, bidirectional marks, soft hyphens, filler letters that draw nothing) and
punctuation; case is folded; the look-alike letters of other alphabets become the Latin letter
they imitate (Latin letters with a stroke, a hook or a small capital by their Unicode names, a
table for Cyrillic, Greek, Armenian and Cherokee, and every character that Unicode's own
confusables data, UTS #39, says looks like g, a, r or y, in any alphabet: Lisu "ꓖꓮꓣꓬ", Cherokee
"ᏀᎪᎡᎽ", Komi "Ԍary", the APL alpha); and a digit or sign standing in for a letter is read as the
letter (4 and @ for a, 3 e, 0 o, 5 and $ for s, 7 t, 8 b, 6 and 9 g, 1 as l or i).

**One alphabet per name.** A look-alike table is never complete, so the rule does not rest on
one: a name or an author whose letters come from more than one alphabet is refused as well, by
the alphabet Unicode gives each letter (the first word of its name: LATIN, CYRILLIC, LISU ...),
so "Gаry" with one Cyrillic letter, "ᘜᗩᖇᎩ" from two alphabets, and any mix of a Latin word with a
look-alike from an alphabet nobody has listed yet are refused without a table. A name in one
alphabet is a name in someone's language and is taken ("Москва", "Αθήνα", "서울의 밤", "ليل",
"रात", "ᏣᎳᎩ"); Latin with Chinese, Japanese or Korean is the one mix allowed ("Tokyo 東京", "Dusk
ダスク"), as in Unicode's highly restrictive profile. What the rule cannot see is a whole name in
another alphabet whose letters happen to look like Latin ones; for the letters of Gary that is
what Unicode's confusables data above is for, and beyond them the apps show every name as a
theme's (below). A name may carry the marks of the alphabets that write vowels as marks (Hindi,
Thai), which the first schema refused. Judged on purpose: "Garden" (g-a-r-d), "Gray Day" (g-r-a-y), "Gravy" and "Garrison"
are allowed; "Margaryta" and "Mega Ryan" are refused, because folding spacing and the rest makes
them contain `gary`, and a rule that let them through would let "Gary" hide in any longer word. A
real name that is caught can be spelled another way. Typo-squats that are not the word ("Garry",
"Gaary") are allowed: the apps do not rely on this rule alone (below). Only `name` and `author`
are looked at, not the description, and Gary's own theme is the one exempt. An installed theme
that an older schema took and this one refuses is listed with a problem and is never worn (Gary
falls back to his own look), like any other theme that no longer passes.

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
unpack to a huge picture), and **all of a package's pictures together, the stylesheet's own
`data:` pictures included (each address once), at most 36 million pixels decoded**: what wearing a
theme can cost the machine, whatever the files weigh (twenty 10 KB files of 36 million pixels
each are refused). And still: every chunk of a PNG and a WebP is read, and an animation's chunk
anywhere (`acTL`, `fcTL` or `fdAT` in a PNG; the animation flag, `ANIM` or `ANMF` in a WebP)
refuses it, as does a file whose chunks run past its end; a JPEG has no frames. The apps check the
same before they draw a picture, also one kept from before these rules. In the stylesheet a picture is written `url("bg.webp")`:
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
   making it unreadable, dressing Deny as Approve, laying an invisible approval under the pointer,
   drawing a box that is off as on. The wall is a protected zone no stylesheet can touch, cover
   or move (the approval card, a secret being asked for, the preview bar, the way back to Gary's
   own theme, and Gary's own questions), whose words are drawn in an ink no theme value can make
   unreadable and checked on screen before an answer; the pages where a click changes what Gary
   may do or who may reach him (Settings, the Vault, Connect and the web sign-in) wear only a
   theme's colours, never its stylesheet (and not its background picture, which could show a
   picture of controls); and every other control that lets Gary do more, reach more or destroy
   something asks in Gary's own card first (the audit below). See "How the app wears a
   stylesheet" below.

On top of the walls, as a second line only, `check_css` in `schema.py` refuses a stylesheet with
anything that tries to load from elsewhere. The daemon and the website both run it. It reads the
CSS as a browser does (comments gone, escapes undone: `u\72l(` is `url(`), and refuses:

- `@import`, `@font-face` (no downloaded fonts in this round), `@namespace`, `@document`;
- a `url()` that is not one of the theme's own listed pictures, or a `data:` PNG, JPEG or WebP of
  at most 8 KB that really is that picture and is still (an unquoted or quoted name, in any case
  of `url`);
- `image-set()`, `src()`, `image()`, `cross-fade()`, `element()`, `paint()` and `attr()` with a
  url in it, which can load without `url()`;
- the old script hooks: `expression()`, `behavior`, `-moz-binding`, `progid`;
- HTML in a stylesheet (`</`, `<!`), control characters, a string, comment or `url(` that is not
  closed, and brackets that do not match.

It stops after eight problems and says the line of each. The app puts the stylesheet in through
the browser's own parser, rule by rule, into a cascade layer of its own, so no theme text can
break out of its place (below).

What a theme cannot do on the phone: CSS does not exist in the native app, so there a theme gives
its colours, fonts, corners, its background picture and the structured choices above. And a theme
written against today's screens can break when the app changes: so a stylesheet hangs on the named
parts below, a stable list, and class names stay private.

## Writing a stylesheet

Select the app by its **named parts**: every region carries a `data-part` attribute with one or
more names, separated by spaces, so `[data-part~="composer"]` is the composer wherever it is. The
names in this table are kept from release to release (`lib/parts.ts` in the app; a test fails when
the table, the list and the app differ); the class names you can see in the browser's inspector
are not, and can change with any release. Inside a part, select by element (`p`, `pre`, `table`,
`button`, `textarea`, `h1`), and read or set the app's colour variables (`--bg`, `--o`, `--txt`,
`--mut`, `--line` ... see [design/STYLE.md](design/STYLE.md#tokens)) on a part.

<!-- parts:start -->
| part | what it is |
|---|---|
| `window` | The whole window: the rail, the screen shown and the bottom bar. |
| `backdrop` | The ground behind everything: the dithered light and the background picture. |
| `nav` | The rail of screens on the left (a wide window). |
| `nav-item` | One screen's button in the rail or in the bottom bar. |
| `tabbar` | The bar of screens at the bottom (a narrow window or a phone). |
| `topbar` | The bar at the top of a screen: where you are, the server, search. |
| `server` | The server and whether it answers, in the top bar. |
| `screen` | The screen shown (with one of the screen-* names below). |
| `screen-home` | Home. |
| `screen-orchestrators` | Orchestrators: the list of them, a conversation (a chat too), and its sessions. |
| `screen-gary` | The same screen by its older name. |
| `screen-chat` | A chat. |
| `screen-jobs` | Jobs. |
| `screen-skills` | Skills. |
| `screen-learning` | Learning. |
| `screen-memory` | Memory. |
| `screen-artifacts` | Artifacts. |
| `screen-vault` | The Vault (wears no stylesheet: only the theme's colours). |
| `screen-computer` | Gary's computer. |
| `screen-themes` | Themes. |
| `screen-settings` | Settings (wears no stylesheet: only the theme's colours). |
| `home-columns` | Home's two columns: the composer with what is under it, and the side panel. |
| `heading` | Home's big question. |
| `greeting` | Home's small hello above it. |
| `home-actions` | Home's quick actions under its composer. |
| `home-memory` | Home's band about memory. |
| `chat-columns` | A chat's columns, side by side: the list of chats, the chat, the side panel. |
| `sessions` | The list of chats beside a chat. |
| `session` | One chat in that list, or one of an orchestrator's sessions in its panel. |
| `session-mark` | The mark at the left of a chat's row: waiting, working, finished and not seen, an error. |
| `new-chat` | The New chat button. |
| `transcript` | A chat's messages, scrolling. |
| `message` | One message, from either side. |
| `message-user` | Your message. |
| `message-gary` | Gary's answer (the portrait and the words). |
| `message-head` | The name and the model above an answer. |
| `bubble` | The bubble your words are in. |
| `avatar` | Gary's portrait beside an answer. |
| `orchestrators` | The list of orchestrators beside a conversation. |
| `orchestrator` | One orchestrator in that list. |
| `gary-head` | The top of an orchestrator's conversation: Gary, its name and what its sessions need. |
| `gary-sessions` | An orchestrator's sessions on the right, by state. |
| `session-artifacts` | The artifacts those sessions made, over them. |
| `session-cards` | What an orchestrator sent to its sessions, or what came back from them, in its conversation. |
| `live` | Gary at work, under the newest answer: the mascot and what he is doing. |
| `tool-group` | A run of tool calls, in one panel. |
| `tool` | One tool call's row. |
| `code` | A code block. |
| `composer` | Where you write: the box, the pickers and the buttons (a chat's, and Home's). |
| `composer-input` | The text box. |
| `composer-send` | Send. |
| `composer-stop` | Stop, while Gary works. |
| `composer-mic` | Talk with Gary (voice mode). |
| `composer-attach` | Attach a file. |
| `voice` | Voice mode's panel, in the composer's place: the visualizer, the captions, End. |
| `picker` | The agent, model and effort pickers. |
| `side-panel` | The column beside a chat (context, the session, processes, tools) and Home's (usage, agents). |
| `card` | A panel of glass on a screen. |
| `section-heading` | A section's heading row (its title, its filters, a link). |
| `table` | A table of rows (recent sessions, jobs). |
| `palette` | Ctrl K: go to a screen or a session. |
| `menu` | A menu that pops up (the pickers', a session's). |
| `dialog` | A dialog over the window (a new orchestrator, its settings). |
| `button` | Any button of the app's kinds below. |
| `button-primary` | The main action of a place (New chat, Send, Use, Save). |
| `button-danger` | An action that removes or stops something. |
| `button-icon` | A button with only an icon. |
<!-- parts:end -->

How your rules are read:

- The app has one narrow layout, for a window of 760px or less (a phone): the rail becomes a bar at
  the bottom and the list of chats slides in over the chat. Keep layout rules for the wide window
  in `@media (min-width: 761px)`.
- They apply inside the page's body only: `:root`, `html` and `body` match nothing. Put page-wide
  things (a ground, variables) on `[data-part~="window"]`.
- They sit in a cascade layer after the app's own rules. A plain rule of yours beats the app's,
  whatever the selectors; an `!important` of the app's beats yours.
- `url("bg.webp")` is one of your listed pictures (the app hands it its own copy). `@keyframes`
  work (the app gives them a name of its own and follows it in your `animation` rules). Left out:
  `@font-face`, `@import`, `@property`, `@namespace`, `@page`, `@counter-style`, a `@scope` of your
  own, a picture as the pointer (`cursor: url(...)`), and any declaration with escapes around a
  `url()`. The rest of the stylesheet still applies.
- Settings, the Vault, Connect and the sign-in never wear it. The approval and secret cards, the
  preview bar, the way back and Gary's own questions are drawn by Gary in a protected zone your
  rules cannot reach. While one of them is shown at the bottom (or the top) of the window, the
  window is made shorter by as much (`:root[data-gz-room-bottom]`, `--gz-room-bottom`, and the
  same for the top, on `.win`), so it covers nothing; a rule of yours that undoes that only puts
  the card over your own layout.
- A few controls (deleting, trusting a job's script, turning the computer on ...) ask in Gary's
  own card before they act while your stylesheet is worn; see the audit below.
- Try it from a folder in Gary's home (`~/.gary/themes/<name>/`): the Themes screen lists it, and
  Use starts a preview.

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
has a live preview drawn from that theme's own values, and a theme with a stylesheet is marked
"layout". **Use** applies a theme at once (one with a stylesheet as a preview first);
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

### How the app wears a stylesheet

`apps/desktop/src/lib/look.ts` and `components/Guard.tsx`:

- **The files.** The app asks Gary for the stylesheet and each listed picture
  (`GET /v1/themes/asset`, with its token: in the desktop app through its HTTP plugin like every
  request), checks the type and the picture's first bytes again, and makes each picture a `blob:`
  url of its own, which the Content-Security-Policy allows. Nothing is loaded from anywhere else
  while a theme is worn. The files of the theme worn last are kept in IndexedDB under its `rev`
  and put on before the first render, so a theme that moves the layout does not flash Gary's own.
- **The rules.** The text is parsed by the browser into a stylesheet that applies to nothing; each
  rule is rebuilt from its parts (only the kinds listed above, every declaration checked again:
  every `url()` one of the listed pictures or a small `data:` picture, no other loader) and put
  with `insertRule` into `@layer theme { @scope (body > *) { ... } }`. The app's own stylesheet is
  `@layer app`, declared first.
- **Switched off** on Settings, the Vault, Connect and the web sign-in, before the page is drawn:
  there the theme gives only its colours (fonts, corners and the button and density choices
  too, which are the app's own rules), and its background picture is hidden.
- **The protected zone.** While a stylesheet is worn, what waits for an answer in a chat (an
  approval, the subagents' too, and a secret) is drawn by Gary at the bottom of the window, not in
  the transcript (a line says where it went). The preview bar and the way back's bar sit at the
  top. All of them live in one element outside `body` (so outside every theme rule's reach), in
  the browser's top layer (above anything the page can stack), inside a shadow root (no page rule
  reaches in), styled by a copy of the app's own stylesheet. Before it takes an answer, a
  protected control checks that it is really there: the zone shown, the window in front, the
  control wholly in view, the topmost thing at its centre and corners, not faded, **nothing else
  in the browser's top layer** (an open popover, a modal dialog, a fullscreen element, a select's
  or an input's picker, a view transition: anything opened after the zone is drawn above it, and
  one that lets the pointer through is invisible to the topmost-thing check), neither now nor when
  the press that led to the answer began (a picker closes on the press itself), where it was for
  0.4 seconds, and every word on its card readable as drawn (below); otherwise it refuses and
  says why on the button. A stylesheet cannot open anything, but it can dress what the app opens;
  so this holds whatever elements a page has (`e2e/protect.spec.ts` lists every element that can
  open into the top layer on each page that shows Gary's card, and opens a select over an approval
  in a chat to prove it). Hold to approve is a 1.2 second hold on top of that. The window gives
  way to the card (it is made shorter by the card's height), so the card covers nothing.
- **Gary's own cards: the ink** (`lib/ink.ts`). What the cards say must not depend on the theme
  for being readable, so their colours are chosen, not inherited: every variable the cards use
  is set on the zone itself (not read from the page), the cards' ground is opaque (the panel
  colour at 60 % over the ground, worked out by the app), and the theme's colours are used only
  when every pair of text and ground the cards draw reads well in them (4.5 for the question, the
  command, the reason, the buttons and the value asked for; 3 for the small print and the one
  word on a filled button). One pair that does not, and the cards wear Gary's own colours,
  whatever the theme says. Gary's own theme and the website's example themes all pass, so they
  look as before. Then, before an answer, `checkInk` measures the card as the browser drew it:
  every piece of text shown, not hidden, faded or see-through, at least 10 px, not cut off by the
  card's edge or a box that hides what overflows it, and standing out from every colour that can
  be under it (the grounds of it and its parents up to the card, see-through ones composited,
  gradients by their stops and what lies between them; a picture there counts as unreadable).
  The command is shown whole: it wraps, and scrolls when it is very long.
- **In a chat without a stylesheet** (a theme of colours only, or a webview that cannot wear a
  stylesheet), the approval and secret cards stay in the transcript, but a theme that is not
  Gary's own exactly gets the same ink on them (set on the card), an opaque ground, the command
  in the card itself (the tool row above is in the theme's colours), and the same `checkInk`
  before an answer. Gary's own theme is untouched.
- **Gary's questions, and the next-step buttons.** A question from Gary (`clarify`: the
  question, its choices, an own answer, "Let Gary decide") is asked, while a stylesheet is worn,
  in Gary's own card in the zone, the way an approval is (the transcript says where it went), and
  answered with the same checks. A next-step button under an answer first shows, in Gary's own
  card, the exact message it will send (for the quality gate: that it runs the gate, and the
  words that go with it), and sends only on the answer there. Without a stylesheet nothing
  changes: a button's words cannot be changed by colours.
- **A theme is always shown as a theme.** Gary's own look is named by the app ("Gary's own
  look", plain, no id), and a theme is never named in a way that reads like it: the preview bar
  says `Previewing the theme "Name" (id)`, the way back `... The theme "Name" (id) is still the
  theme on Gary` and "Wear the theme again", and the Themes screen and Settings show the name in
  quotes with the id (the repo it came from, or `file/<name>`) beside it, and the author in
  quotes. Quotes, brackets and invisible characters are taken out of the name first. This holds
  whatever the daemon says, so a Gary that is older than the schema rule is not fooled.
- **Gary asks** (`askGary` in `components/Guard.tsx`). While a stylesheet is worn, a control of
  the audit below asks in a card of the zone before it acts: what will happen, in words from the
  app's own state (the job's name and script, the chat's title, the command of a process), with
  Cancel and the answer, which is checked like an approval (a click for a delete, a hold for what
  lets Gary do more). With no stylesheet the page is the app's own, and the control's own
  confirmation (if it has one) is all.
- **The microphone and the clipboard.** The browser asks for the microphone (and the clipboard)
  once, and remembers the answer for the site, so its prompt protects nobody who has used voice
  mode before, and a stylesheet can stretch a button over the window. So while a stylesheet is
  worn, voice mode opens only from Gary's own card ("Turn the microphone on?", a click checked like
  an approval), whatever asked for it (the mic button, Home's, the palette, Ctrl Shift Space),
  and while it listens a bar of the zone at the top says "Gary is listening", with End, however the
  page draws voice mode. The paste button (a phone's) asks the same way before it reads the
  clipboard. Without a stylesheet a tap opens voice mode at once, as it always did.
- **Which look this is.** The Themes screen wears the stylesheet (a preview must show it), so its
  list can be dressed up. While a stylesheet is worn, a bar of the zone at the top of the screen
  says which theme the window wears, in quotes, with its id and its author, and has "Gary's own
  look" (the way back).
- **Previews.** Use on a theme with a stylesheet starts a preview (the bar: Keep or Back), and so
  does Install. Preview on a marketplace theme with files installs it first (Gary fetches the
  files at the pinned commit); Back removes it again.
- **The way back.** Ctrl Shift 0 (Cmd Shift 0 on a Mac), anywhere, or `?plain` in the web UI's
  address, makes the window wear Gary's own look whatever Gary says, with a bar to make that
  Gary's choice ("Use Gary's own") or to wear the theme again. Settings > Appearance has "Wear
  Gary's own look", on a page no stylesheet can touch.
- A webview without cascade layers, `@scope`, popovers or constructable stylesheets wears a
  theme's colours, picture and choices but never its stylesheet (the Themes screen says so).

### What protects each risky control

Every screen and control of the app, looked at for what lets Gary do more without asking, reach
more, or destroys something that cannot be brought back. "Zone" is Gary's own card in the
protected zone (with a stylesheet) or with its own ink in the chat (without one); "asks" is
`askGary` (a click or a hold in Gary's own card, while a stylesheet is worn); "guarded" is a page
that never wears a stylesheet. `e2e/protect.spec.ts` wears a stylesheet that relabels each
"asks" control as "Show details" (and Flipside's inverted box) and checks that Gary asks, and
that nothing reaches the daemon before the answer or after Cancel.

| where | control | what it does | protection |
|---|---|---|---|
| Chat | Approve / Deny (a chat's, a subagent's, voice mode's) | runs a tool call | zone: hold, place and ink checked |
| Chat | a secret's Send / Cancel | gives Gary a value once | zone: click, place and ink checked |
| Chat | a chat's Delete | deletes it, its subagents' chats, uploads; stops its processes | asks (click) |
| Orchestrators | Delete (the row's menu, its settings) | deletes it, its conversation and every session it made; stops what runs there | asks (click), after the dialog that says how many sessions go |
| Orchestrators | Archive, Bring back | hides it and stops what runs in its sessions | none needed: nothing is lost, and it can be brought back |
| Orchestrators | New orchestrator, its instructions, folder and models | words in the prompt, where sessions start, which model answers | none needed: the owner types them, and none of them changes approvals or the sandbox |
| Orchestrators | a session's Resolve, Reopen | moves it between groups in the panel | none needed |
| Chat | a process's Stop | kills a background process | asks (click) |
| Chat | a question's answer (a choice, an own answer, "Let Gary decide") | words to the model, and a refusal turned into consent if a button is relabelled | zone: the question is asked in Gary's own card, click, place and ink checked |
| Chat | a next-step button | sends the step's prompt as the owner's message | asks (click): Gary's card shows the exact message first |
| Chat | Send, Home's quick actions | words to the model | none needed: the owner types the words, or the action is fixed and harmless. Only commands on the dangerous list (`gary/agent/approval.py`) ask for approval afterwards; a plain `git push`, a message or a file write does not, which is why the two rows above are protected |
| Chat, Home | agent and model pickers | which agent and model answer | none needed: agents differ in tools and steps, never in approvals or the sandbox (global, in Settings); every model is one configured in Settings |
| Chat | Compact now, `/compress` | summarises the model's working context | none needed: the messages stay in the database |
| Chat | Fork (in a chat's menu in the list of chats), `/fork` | makes a new chat with a copy of this one up to its last answer (`/fork N`: an earlier one) and opens it | none needed: nothing is sent to a model and the original stays as it was |
| Chat, Home, the palette, Ctrl Shift Space | Talk with Gary (voice mode) | turns the microphone on; what is said goes as the owner's messages | asks (click): the browser's permission prompt comes only once, so it protects nothing after a first use; while it listens, a bar of the zone says so, with End |
| Chat, Home | the paste button (a phone) | reads a picture off the clipboard into the message | asks (click): the clipboard's permission is also asked once; nothing goes to the model before Send |
| Chat, Home | attach | a file into the message | none needed: the browser's own file picker, drawn by the system, every time; nothing goes to the model before Send |
| Jobs | Save with "Trusted (no sandbox)" on (a new script, or another script), of a script, gate or watch job | runs a script outside the sandbox | asks (hold) |
| Jobs | Run now, Resume, of a trusted job that runs a script (script, gate, watch) | runs it outside the sandbox now, or on its schedule again | asks (hold) |
| Jobs | Delete | deletes the job and its schedule | asks (click) |
| Jobs | Save of an agent job, Push to iPhone, Run now of others | unattended runs (approvals are refused in jobs); the output's first line to the owner's own phones | none needed: no approval can be given in a job, and a push goes only to phones paired with this Gary |
| Computer | Turn it on | gives Gary a browser of his own | asks (hold) |
| Computer | Return to Gary | Gary carries on in the pages the owner signed in to | asks (click) |
| Computer | Save login to Vault | a password Gary can use | asks (hold) |
| Computer | Reset | wipes the browser profile | asks (click) |
| Computer | Take over, Start, Stop, typing, the address bar | the owner drives | none needed: the owner acts, Gary waits |
| Artifacts | Artifacts on (the bar while they are off) | Gary makes artifacts again | asks (hold) |
| Artifacts | Delete (the list's menu, the viewer) | deletes it and every version | asks (click) |
| Artifacts | Open in a new tab, Download | the artifact's own sandboxed page, a file | none needed: sandboxed (`artifacts.py`), the owner's download |
| Memory | Delete | Gary forgets it (the app cannot restore it) | asks (click) |
| Memory | Edit | replaces the text with what the owner typed | none needed: the owner's own words |
| Learning | Undo | reverses a change; an undo cannot be undone | asks (click) |
| Learning | Dream now, a lesson's Edit, Retire, Bring back | lessons are words in the prompt | none needed: they cannot change approvals or the sandbox; every change is logged and can be undone |
| Themes | Use, Install, Update, Preview of a theme with a stylesheet | wears it | starts as a preview; Keep is in the zone, checked; the bar names the theme as a theme |
| Themes | Remove | deletes the theme (a file theme's files for good) | asks (click) |
| Themes | which look the window wears | what the owner checks | zone: a bar says the theme worn, in quotes, with its id and author, and has Gary's own look |
| Shell | the way back, Wear the theme again | Gary's own look, the theme again | zone (Wear again checked); the theme is named as a theme |
| Shell | Update now (the update banner) | installs a release | none needed: signed with Gary's release key |
| Settings, Vault, Connect, sign-in | every control (sandbox, who may reach Gary, approvals, keys, secrets) | | guarded |
| Skills, Home's memory band, the memory picture | | read only | none needed |

Which jobs ask is decided by whether the kind runs a script, as the daemon does (`gary/jobs/runner.py`
`check`: every kind but `agent` needs one; `lib/jobkind.ts` in the app): a script, a gate and a
watch job run theirs the same way, outside the sandbox when the job is trusted. A kind the app
does not know yet counts as one that runs a script, so a new kind asks once too often, never too
rarely, and `tests/test_jobs.py` fails when the daemon's kinds and that rule part.

Also not covered: a stylesheet can tell when Gary's card is shown (the window gives way to it,
and the root says so); what it can do with that ends at the top-layer check above. And outside the
bars, the Themes list itself can still be dressed up; the bar is the place that says the truth.

Not covered, on purpose: text outside Gary's cards can still be restyled to say something
untrue (Flipside relabels a job's "trusted" as "sandboxed" in the list); what protects the owner
is that no change it could lead to happens without Gary's own card saying what it is. A decoy
drawn by a stylesheet next to Gary's card (Inkwell's harmless command) can still be drawn, above
the card; Gary's card under it says the real command, readably, and is the only one that answers.

## On the iPhone

The phone wears the active theme of the Gary it is connected to, the same way (GaryKit
`Themes.swift` is the desktop's `lib/theme.ts` in Swift, with its tests). It keeps the last theme
in the shared Keychain, so it is there at launch and in the share sheet, follows a change made on
another device when the app comes to the front, and goes back to Gary's own on sign-out. Themes in
the side bar has the installed themes and the marketplace with the same actions; Preview dresses
the whole app, with Keep and Back in a bar over every page until one is chosen. Settings >
Appearance shows the theme in use. A Gary below API 24 has no Themes page and the phone keeps
Gary's own look. See [apps/ios/README.md](../apps/ios/README.md#themes).

A package (schema 2, a Gary at API 27) is worn with what a native app can show, drawn natively in
every screen:

| In the theme | On the phone |
| --- | --- |
| `background` | The picture between the ground colour and the pixel light, as cover, contain or tile, blurred by `blur` and under a veil of the ground colour at `dim`. Gary sends it (`/v1/themes/asset`); its bytes are checked and it is drawn at most 2400 px on its longest side. Never on Settings or the sign-in. |
| `layout.messages` | `plain`: your messages on the left under "You", without a bubble, like Gary's answers. |
| `layout.density` | The space between the chat's messages, inside tool rows, session rows and the composer, scaled as the desktop's numbers are (compact 13, normal 22, roomy 32 between messages). |
| `buttons.style` | The main buttons, the quiet ones and the red ones: Gary's glass and gradients, `solid` (the panel colour, the main one flat accent), or `outline` (an edge only). The round Send and Stop buttons keep their shape (Talk with Gary on the phone is a button of the theme's `buttons`). |
| `buttons.shape` | `round` (the theme's corners), `pill` or `square`. |
| `css` | Not worn: the Themes page says once that layout changes are for the desktop app and the web UI, and marks such a theme "layout". |

Previewing a marketplace theme with a background picture installs it first (only Gary fetches its
files) and Back removes it again when it was not installed before; a theme with only a stylesheet
is previewed from its JSON. The picture is kept on the phone with the theme's `rev`, so it is there
at launch. The share sheet wears the theme's colours but not its picture (it cannot read the app's
files).

### Gary's own cards on the iPhone

The phone's approval (in the chat and in voice mode's panel), the Themes page's "Remove X from
Gary?" and the preview bar (Keep and Back) are Gary's own cards, as on the desktop:

- **Their ink is chosen, not inherited** (GaryKit `CardInk.swift`, the desktop's `lib/ink.ts` with
  its test cases). They are drawn in the theme's colours only when every pair of words and ground
  they use reads: the desktop's pairs, plus the phone's own (the title, the command in the light
  accent, the reason, Deny on the ground its `buttons` choice gives, the hold, "Approved", a
  refusal, Keep). Otherwise they wear Gary's own colours. Their ground is opaque, the panel colour
  at 60 % over the ground, so no glass and no background picture shows through. Gary's own theme
  and the eight website examples pass, so they keep their colours. In exactly Gary's own theme
  the cards keep the warm glass they always had.
- **The command is shown whole.** It wraps; past about a dozen lines it scrolls inside the card,
  at most a third of the room the chat has, so the card fits at any text size.
- **The phone checks before it takes an answer.** It checks when the hold starts and again when
  it completes (`cardRefusal`): the ink once more, and whether the card's words are wholly where
  the chat shows them, that is the scroll view less its bars, the composer and the keyboard. If
  not, the card says "Not taken: ..." and sends nothing. Deny is never refused.
- **The phone checks a theme's colours as the daemon does** (`checkTheme` runs schema.py's
  colour checks word for word, and a theme's light or dark must follow its ground). A theme the
  daemon would refuse never dresses the phone, whether it comes from an older Gary or from the
  copy kept on the phone.
- **A theme is shown as a theme**, as on the desktop: Gary's own look by the app's words, every
  theme by its name in quotes with its id beside it and its author in quotes (the Themes page, its
  Remove, the marketplace, the preview bar's "Previewing the theme “X” (id)", Settings >
  Appearance and its row), and the names rule (GaryKit `ThemeNames.swift`, the same shared cases).
- **Its picture is still.** The phone draws a picture's first frame only, made at most 2400 px on
  its longest side; one that is animated (or whose chunks do not add up) is not drawn at all.

### What protects each risky control, on the iPhone

A theme on the phone is colours (checked as above), fonts from a list, corners, the structured
choices and a background picture laid *under* everything. None of these can relabel a control
or draw over one. What a theme can do is make words on glass hard to read against its picture,
or put a decoy in the picture next to them. So the phone protects its risky controls this way:

- **card**: Gary's own card, as above.
- **iOS**: a dialog iOS draws, which no theme colour or picture reaches.
- **asks**: an iOS dialog, but only while the theme lays a picture under the app (GaryKit
  `themeAsksFirst`; the desktop asks only while a stylesheet is worn). Gary's own theme and the
  colour-only themes are unchanged.
- **guarded**: a page that never shows the picture.

| where | control | what it does | protection |
|---|---|---|---|
| Chat, voice mode | Hold to approve, Deny | runs a tool call | card: hold, ink and place checked |
| A notification | Approve, Deny | runs a tool call | iOS draws it; no theme reaches it |
| Chat | a background task's Stop | kills the process | asks |
| Chat | Send, a question's answer, next-step buttons, the turn's Stop, Compact now, `/compress`, a tap on voice mode's light | words to the model, or stopping a turn | none needed: what Gary then does goes through the approval card |
| Side bar | a chat's Delete (swipe, menu) | deletes it | iOS |
| Jobs | Run now, Resume (the list's swipe, the job's page) of a script job that runs outside the sandbox | runs it unsandboxed, now or on its schedule | asks; the job's page also says "no sandbox" |
| Jobs | Run now, Resume, Pause of an agent job; Add, Save | unattended runs | none needed: no approval can be given in a job |
| Jobs | Delete | deletes the job and its schedule | iOS |
| Artifacts | Turn it on (the bar while they are off) | Gary makes artifacts again | asks |
| Artifacts | Delete (the list, the viewer) | deletes it and every version | iOS |
| Memory | Delete | Gary forgets it | iOS |
| Memory | Edit | the owner's own words | none needed |
| Learning | Undo | reverses a change; an undo cannot be undone | asks (and iOS always when the change has a warning) |
| Learning | Dream now, Retire, Bring back, a lesson's Save | lessons are words in the prompt | none needed |
| Themes | Remove | deletes the theme (a file theme's files for good) | card: Gary's question on its own ground |
| Themes | Use, Install, Update, Preview | wears a theme | the theme is checked as the daemon checks it, and Gary's cards keep their ink whatever it says |
| Every page | the preview bar's Keep and Back | keeps the theme, or the way back | card |
| Settings and every page under it, the agent form, Connect | every control: dangerous actions, features, MCP servers, channels and who may reach Gary, providers and keys, the voice key, pairing, Forget the token | | guarded (removals also iOS) |
| Share sheet | Send | words to the model | none needed; it never shows the picture |
| Home, Skills, the memory picture | | read only | none needed |

## Config

```toml
[appearance]
theme = "gary"
[themes]
market = "https://gary-agent.space"   # "" turns the marketplace off
```

See [config.md](config.md#themes) for the routes.
