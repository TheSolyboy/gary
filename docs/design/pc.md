# PC control: commands and files on the owner's own PCs

Gary runs on one machine. This lets him run commands and read, write and list files on the
owner's other machines, through the desktop app there. This is the first step: commands and files.
Seeing the screen, the mouse and the keyboard are not in it.

## Who decides

The PC does. The rules are a file on that PC, the app there checks every call against them, and
the person at it answers what the rules do not cover. The daemon passes calls and answers along; it
cannot change a rule, see the rules, or say yes on its own. A daemon that is taken over, a stolen
Gary token or a model that was talked into something can therefore ask, and no more than ask, for
anything that is not on the PC's lists.

| Part | Where | Does |
|---|---|---|
| `gary/nodes.py` | daemon | pairing, which PCs are online, calls in flight |
| `gary/tools/pc.py` | daemon | the tools `pc_run`, `pc_read`, `pc_write`, `pc_list`; the model has them only while a PC is online |
| `apps/desktop/src-tauri/pc` | PC | the crate `gary-pc`: connection, rules, running, files, log |
| `apps/desktop/src-tauri/src/pc.rs`, `src/pc` | PC | the window and the tray icon |

## The connection

The PC connects to Gary, never the other way, so no port is opened on it.

1. **Pairing.** The person clicks *Pair this PC*. The app makes a random key (32 bytes), sends its
   SHA-256 with `POST /v1/nodes`, and shows six digits. The owner types them in Gary under
   Settings, PCs. Five wrong tries, or ten minutes, end it.
2. The PC then uses its own key, which opens its own stream and its own calls and nothing else in
   Gary. The daemon keeps only the key's hash (`nodes.json`). The app sends the key to the address
   it was paired with and follows no redirect.
3. **A call** comes down the stream (`GET /v1/nodes/{id}/calls`). The PC says `taken` within ten
   seconds or the call is dropped. If it has to ask: `asking`. Right before anything is done:
   `running`, and only a 200 lets it go on. So a yes given after the chat was stopped does nothing,
   and no call is ever kept for later. Then `done` with the result.
4. A lost connection, *Stop everything*, turning PC control off and quitting the app all end what
   runs, the whole process tree with it.

## The rules

Kept in `pc/pc.json` in the app's config folder. Empty at first, so everything is asked about.

**Folders.** Reading, writing or listing goes through without a question when the file's real path
(links followed, `..` gone) is in a listed folder, and the folder allows writing when he writes.
Asked about all the same:

- files that look like keys or passwords (`.env`, `.ssh`, `*.pem`, browser logins and so on);
- writes to files something runs by itself later (`.git`, shell start files, autostart folders);
- anything on a network share or a device. It is not even looked at before the yes, since looking
  makes Windows sign in to that server.

The app's own folders are refused, listed or not.

**Commands.** Runs without a question when all of this holds:

- it is a *plain* command: one program and its words. Pipes, `&&`, variables, redirects, wildcards,
  line breaks and characters that cannot be seen make it not plain;
- it is on the list, word for word or through a `*` (`git log *`);
- it runs in the home folder or a listed folder;
- it is not one of the commands that lose data or reach production (`danger.txt`, the same patterns
  as `gary/agent/approval.py`), unless it is on the list word for word;
- if it came in through a `*`: every word that names a file stays inside the listed folders.

On macOS and Linux a listed command is started directly, without a shell. On Windows it goes
through `cmd.exe`, which `dir` and `npm` need, so everything `cmd.exe` acts on makes it not plain,
and a program is never taken from the folder it runs in.

**Answers from other apps.** Off. When the person at the PC turns it on, the approval card in the
chat (on the phone, in a browser) counts too, and whoever holds Gary's token can say yes.

Gary's own checks come first and still apply: his approval rules treat `pc_run` like `terminal`.

## The window

Questions and rules are in a window of their own (`pc`), with its own page. The main window shows
what Gary writes, themes and artifacts included, so it may open the `pc` window and ask which PC
this is, and nothing else. The capabilities say so (`capabilities/`), and every command checks the
window's label again. In the `pc` window everything Gary wrote is plain text, characters that hide
or turn text are written out, allowing takes a hold, and a question that just came up takes no
answer for the first 0.8 seconds. It comes up without taking the keyboard.

With PC control on, closing the main window leaves the app running with a tray icon. On a Linux
desktop without a tray library the app has to stay open.

`pc/pc-log.jsonl` has what he did: when, from which chat, what, and who let it through. Not the
content of files or the output of commands.

## What this does not stop

- **An approved command is code that runs as you.** The window shows it exactly; it cannot tell
  what a script does. There is no sandbox on the PC.
- **A listed program can do whatever it can do.** `npm *`, `make *`, `python *` or `git *` run
  what a project says. With such an entry and a folder he may write in, he can run anything
  without a question. List exact commands, and keep writing off where you can.
- The check on words of a `*` command knows paths, not each program's options.
- Programs running as the same user can read the key and the rules. That is the user's account, not
  a boundary this can make.
- Over plain `http://` the key and all content can be read on the way, as with the Gary token. Use
  a VPN, a tunnel or https.
- The person at the PC can be tired of questions. That is what the lists are for.

## Trying it

`cargo test -p gary-pc` tests the crate. `tests/test_pc.py` tests the daemon with a made-up PC, and
`tests/test_pc_app.py` runs the crate's real client against the real daemon. The workflow
*Desktop check* does all of it on Linux, Windows and macOS and keeps the installers as artifacts.
