# Gary desktop

The desktop app for Gary: Tauri 2 with React and TypeScript (Vite). It is only a frontend.
Everything it shows and does goes through `gary serve`'s HTTP + SSE API with the bearer token,
so the app holds no agent logic of its own.

## Screens

There is no sidebar. The icon rail on the left is the navigation: the Gary logo (Home), Home,
Chat, Jobs, Skills, Memory, and Settings at the bottom (its dot is green while Gary answers),
each with a tooltip and the selected one in orange. `Ctrl K` (`⌘K` on a Mac), or the search
button in the top bar, opens a palette that jumps to a screen or a session by typing. In a
window narrower than 760 px the rail becomes a bar at the bottom; that goes by the width of
the window, not by the device.

- **Connection**: server address and token, a test button, and clear errors for a daemon that
  is down, a wrong token or a Gary that is too old. The desktop app can read the token of a Gary
  on the same machine (`$GARY_HOME` or `~/.gary/serve.token`).
- **Home**: the mockup's home screen with real data: status, running turns, jobs, recent
  sessions, usage per day as the orange dot chart, MCP servers and the memory count.
- **Chat**: its own list of sessions beside the conversation, with search and **New chat**;
  open one to resume it. Turns stream over SSE with one row per
  tool call, markdown and highlighted code, approvals as buttons, interrupt (Stop or Esc),
  compact, model and effort pickers, a context meter, memory recall rows and "saving to
  memory…/saved". If the stream drops, the app attaches to the turn again with
  `/events?after=N`.
- **Jobs**: every job with its schedule in words, next run and last result; a job's runs with
  their output (markdown) and a link to the run's session; run now, pause and resume, and add,
  edit or delete a job. The server checks a schedule the same way `gary jobs add` does.
- **Skills**: the installed skills grouped by category, with a filter, and each `SKILL.md`
  rendered with its front matter and files. Read only.
- **Memory**: the bank in 3D (three.js, loaded only when Memory opens): a force layout of the
  memories and their links as a cloud on a dark warm ground with depth. From afar it is light;
  closer the memories are crisp dots in their type's colour with links between them, and the
  nearest have their first words beside them (docs/design/STYLE.md, "The memory picture"). Each
  memory floats a little, sparks of light run along links now and then (more along the open
  memory's), and the cloud turns slowly until you touch it. Drag (one finger) turns it, the wheel
  or a pinch zooms towards what is under it, a right-drag or two fingers move it; the arrows turn
  it, `+`/`-` zoom, `0` or the reset button brings back the whole cloud, and `F` shows how many
  frames a second it
  draws. With "reduce motion" set in the system there
  is no floating, no sparks and no turning, and nothing is drawn while the picture is still.
  Drawing stops while the window or tab is hidden. One draw call per layer (all memories are one
  buffer drawn by a shader), so 2000 memories stay usable, and when it draws under 30 frames a
  second (a slow GPU, or WebGL on the CPU) it draws fewer pixels, then fewer links, until it is
  smooth again. `npm run build:demo && npm run e2e:memory` tries it with made-up data. Where WebGL is missing (some
  WebKitGTK setups turn it off) the screen shows the flat map instead (the canvas constellation
  in the look of the terminal's `/memory-view`), with a note; the **2D**/**3D** button switches
  by choice and is remembered. Hovering shows a tooltip and a click on a dot or its words opens the memory, and the
  camera flies to it, in a panel with its text, type, date, entities, tags and
  links by type (click a link to go there). Search lights up the matches across the whole bank
  and lists them; filters by type and by session (the chat opened last, or **Show in Memory**
  from a chat). Stats: counts by type, documents, consolidation queue, top entities. A world or
  experience fact can be **edited** (text, type, entities) and **deleted** after a confirm.
  Hindsight has no way to delete one memory, so Gary invalidates it: it is gone from recall,
  lists and the graph, and Hindsight keeps it in its archive. Observations are made by Hindsight
  from the facts and cannot be changed by hand.
- **Settings**: the connection, how the app reaches Gary (transport and API level), updates
  (see Updates below), the look,
  the keys, and versions.

## The web UI

The same code also builds a web UI that `gary serve` hands out under `/` on its own port: the
desktop app in a browser, chat included, with the same screens (`src/Screens.tsx` is shared).
It differs only where a browser must:

- No self-updater: the page is updated with `gary serve` (`Updates` is left out of the build).
- Sign-in (`src/lib/web.ts`, `src/web/Login.tsx`) instead of the Connect screen: the token goes
  once to `POST /v1/web/login` and comes back as an `HttpOnly` session cookie; the page keeps
  only the CSRF value, in memory, and sends it with every request that changes something.
  When the server no longer knows the session, the page goes back to the sign-in. Settings has
  **Sign out** instead of the connection form and the iPhone pairing code.
- Requests are same-origin `fetch` with the cookie, not the Tauri HTTP plugin.
- Files are picked, dropped and pasted with the browser's own APIs (as in the app's webview).

`src/lib/target.ts` says which build this is (`vite build --mode web` sets it), and the code only
one build uses is left out of the other; keep every branch on `WEB` to the list above.
`src/main.tsx` starts `App` (desktop) or `WebApp` (`src/web/`). An old link to the web UI's
former read-only view (`#/sessions/<id>`) opens that session's chat.

On a phone (or any window under 760 px; the app's window stops at 960 px) the rail folds into a
bar at the bottom, every screen is one column, the chat shows only the conversation (its session
list opens over it from the top bar, next to **New chat**), the composer's pickers wrap so Send
stays on screen, the bottom bar gives way while the keyboard is up (`useKeyboard` in
`components/Shell.tsx`), a memory opens as a sheet from below, and the 3D memory turns with one
finger, pinches to zoom, moves with two fingers and opens a memory on a tap.

`npm run build:web` writes the build to `gary/web/static/` in the Python package (committed, so a
plain install of Gary has it) and fails if the updater or the pairing code got into it, or the
chat is missing. CI rebuilds it and fails if the committed files differ, so run it after changing
anything under `src/`. Restart `gary serve` to serve a new build (it serves the files from disk,
so a rebuild shows on the next reload while you test).

## How the app talks to Gary

In the built app every request goes through Tauri's HTTP plugin (`src/lib/transport.ts`): the
request is made by the app, not by the webview, so no webview rule gets in the way. That matters
on macOS, where WKWebView can refuse a plain `http://` daemon on another machine as mixed content
from the app's `tauri://localhost` page. The plugin streams the response body, so server-sent
events arrive as they are sent. The capability (`src-tauri/capabilities/default.json`) allows
any `http`/`https` address, because which server to use is the user's choice.

In a plain browser (the dev server and the end-to-end tests) the page's own `fetch` is used, and
`gary serve` answers CORS for the app's origins: `tauri://localhost` (macOS, Linux),
`http://tauri.localhost` and `https://tauri.localhost` (Windows), and the dev server on port 1420;
more with `[serve] cors_origins`.

The address and token are kept with the Tauri store plugin in the app's data directory, not in
the webview's localStorage. In a plain browser (dev server, tests) the token lives only for the
tab, in sessionStorage.

## Connecting to Gary on another machine

The app talks to one `gary serve`. On the same machine the defaults work
(`http://127.0.0.1:7317`, and **Use this machine's Gary** fills in the address and token). For
a daemon on a server:

1. On the server, make `gary serve` listen where the desktop can reach it, in
   `~/.gary/config.toml`:

   ```toml
   [serve]
   host = "100.64.0.5"   # the server's LAN or VPN address; "0.0.0.0" listens everywhere
   port = 7317
   ```

   Restart `gary serve`. Only expose it on a trusted network or a VPN (NetBird, Tailscale,
   WireGuard): the token is the only lock, and the traffic is plain HTTP. Without changing
   `host`, an SSH tunnel works too: `ssh -N -L 7317:127.0.0.1:7317 you@server`, then use
   `http://127.0.0.1:7317` in the app.
2. Copy the token from the server: `cat ~/.gary/serve.token`.
3. In the app, enter `http://<address>:7317` and the token, press **Test**, then **Connect**.
   The app keeps both in its own data directory and checks them on every start; change them
   under **Settings**.

## Develop

```bash
npm install
npm run dev          # the UI alone on http://127.0.0.1:1420, against any gary serve
npm test             # Vitest: client, transport, SSE, reconnect, approvals, transcript, stores,
                     # cron in words, the constellation's layout, camera and links, the 3D
                     # layout, looks, search states, picking and the WebGL fallback
npm run build        # type-check and build the UI
npm run build:web    # the web UI into gary/web/static (commit the result)
npm run tauri dev    # the real app (needs Rust and, on Linux, webkit2gtk 4.1)
npm run tauri build  # installers in src-tauri/target/release/bundle/
```

End-to-end screenshots against a real daemon: see `e2e/README.md`.

Rust: `src-tauri/Cargo.lock` is committed, so CI builds the same crates every time. Update it
with `cargo update` (in Docker if there is no Rust on the machine) when Tauri needs a bump.

## Installers

Download the newest build from the [latest release](https://github.com/TheSolyboy/gary/releases/latest):
the installer per platform, and `SHA256SUMS`.

`.github/workflows/desktop.yml` builds a release when it is run by hand (Actions > Desktop >
Run workflow): AppImage and deb on Linux (built on Ubuntu 22.04), msi and NSIS exe on Windows,
and a universal dmg on macOS (Apple silicon and Intel). Every build gets its own version,
`0.1.<run number>` (`scripts/set-version.mjs` stamps it into `tauri.conf.json`, `Cargo.toml` and
`package.json`; the repo itself says 0.1.0), and its own release `desktop-v0.1.<n>`. The release
starts as a draft, the three platform jobs upload into it, and only when all three are done does
`publish` add `latest.json` and `SHA256SUMS` and make it the latest release. A failed or
cancelled build never reaches anyone, and its draft is removed by the next build.

The installers are **not signed** by Microsoft or Apple. To open them anyway:

- **Windows**: SmartScreen says "Windows protected your PC". Click **More info**, then
  **Run anyway**. The msi and the exe install the same app. If the browser blocks the download
  itself, choose **Keep** in its download list. The app needs WebView2, which Windows 10 and 11
  have; the installer fetches it if it is missing.
- **macOS**: Gatekeeper says the app "cannot be opened because the developer cannot be
  verified" (or that it is damaged). Drag Gary to Applications, then either right-click it,
  choose **Open** and confirm, or run `xattr -dr com.apple.quarantine /Applications/Gary.app`
  once in Terminal. On recent macOS you may have to allow it under **System Settings > Privacy
  & Security > Open Anyway**.
- **Linux**: `chmod +x Gary_*.AppImage` and run it, or `sudo apt install ./Gary_*.deb`.

## Updates

The app updates itself with Tauri's updater plugin. A few seconds after it starts, and then
every six hours, it reads `latest.json` from the latest GitHub release
(`https://github.com/TheSolyboy/gary/releases/latest/download/latest.json`). When that names a
newer version, a card at the bottom right says "Gary 0.1.42 is available" with the first line of
the release notes, **Update now** and **Later**. **Update now** downloads it with a progress bar,
checks its signature, installs it and restarts Gary. **Later** hides the card until a newer
version shows up or the app starts again. **Settings > Updates** shows this version, how this
copy was installed, when it last checked and what it found, with **Check for updates**.

- **Signed.** CI signs every installer with the updater key (Actions secrets
  `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`). The public key is in
  `src-tauri/tauri.conf.json`; the app refuses an update whose signature doesn't match it. A fork
  that publishes its own builds needs its own key pair (`npx tauri signer generate`) and its own
  endpoint in `tauri.conf.json`.
- **Which copies update themselves:** the AppImage (it replaces its own file), Windows (the NSIS
  or msi installer runs in passive mode: a small progress window, no questions) and macOS (the
  `.app` is replaced). A **.deb** install is owned by the system's package manager, so Gary
  doesn't touch it: the card and Settings say so and open the download page instead.
- The web UI has no updater: it is whatever the `gary serve` that hands it out was built with.

To try an update by hand: run an older AppImage, run the Desktop workflow, then **Check for
updates**.

## Licences

The fonts are bundled from Fontsource: Plus Jakarta Sans, Geist Mono and Doto (the dot-matrix
numbers), all under the SIL Open Font License 1.1. The 3D memory view bundles three.js (MIT). The licence texts are in
`licenses/`.

## PC control

The app can let Gary run commands and reach files on the machine it runs on
([docs/design/pc.md](../../docs/design/pc.md)). It is off until the PC is paired. The part that
decides is the Rust crate `src-tauri/pc`; `src-tauri/src/pc.rs` has its window and tray icon, and
`src/pc` the page in that window. `.github/workflows/desktop-check.yml` compiles and tests it on
Linux, Windows and macOS for every branch that changes `src-tauri`, without publishing anything.
