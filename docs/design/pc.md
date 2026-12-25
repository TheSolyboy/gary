# PC control: commands and files on the owner's own PCs

Gary runs on one machine. This lets him run commands and read, write and list files on the
owner's other machines, through the desktop app there. This is the first step: commands and files.
Seeing the screen, the mouse and the keyboard are not in it.

## Who decides

The PC does. The mode and the rules are a file on that PC, the app there checks every call against
them, and the person at it answers what they do not cover. The daemon passes calls and answers along; it
cannot change a rule, see the rules, or say yes on its own. A daemon that is taken over, a stolen
Gary token or a model that was talked into something can therefore ask, and no more than ask, for
anything that the mode chosen on the PC does not let through. In Ask that is all that is not on its
lists. In Auto it is a few things, and with permissions skipped nothing: see *The three modes*.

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
   **Its name** is the computer's own. The app sends it when it pairs and each time it connects
   (`X-Gary-PC-Name`), and the daemon takes it unless the owner typed another name when he paired. A PC
   that was paired as "Windows PC" by an older app so gets its real name by itself; its id, its key, the
   default and everything on the PC stay as they were. Two with the same name get a number. A former
   name is kept (`node-names.json`): it still means that PC in an old chat or job, and no other PC can
   have it while that one is paired. The name is what a PC says about itself and the model reads it, so
   only letters, digits, spaces and `-_.'` are kept, 32 at most, and it stands in quotes as a name.
3. **A call** comes down the stream (`GET /v1/nodes/{id}/calls`). The PC says `taken` within ten
   seconds or the call is dropped. If it has to ask: `asking`. Right before anything is done:
   `running`, and only a 200 lets it go on. So a yes given after the chat was stopped does nothing,
   and no call is ever kept for later. Then `done` with the result.
4. A lost connection, *Stop everything*, turning PC control off and quitting the app all end what
   runs, the whole process tree with it.

## The three modes

Chosen in the `pc` window, kept in `pc/pc.json`, decided in `rules.rs` and `auto.rs`. Every pairing
starts in Ask, a file without a mode (from an older app) or with one this app does not know is Ask,
and unpairing goes back to Ask.

| | Runs | Asks |
|---|---|---|
| **Ask** | what is on the lists | everything else |
| **Auto** | everything else | a) keys and passwords, b) a disk, the home folder or the system wiped, c) Gary's own settings here |
| **Dangerously skip permissions** | everything, a, b and c too | nothing |

**Auto** looks for:

- a) `.ssh`, `.env`, `.aws`, `*.pem`, browser profiles, password vaults and the like (`paths.rs`, `NAMES`
  and `SPOTS` in `auto.rs`), variables named as keys (`$GITHUB_TOKEN`, `%AWS_SECRET_ACCESS_KEY%`), the
  whole environment at once (`env`, `set`), and programs that hand keys out (`cmdkey /list`,
  `gh auth token`);
- b) formatting or partitioning a disk, and deleting a whole disk, the home folder or a system folder
  (`ruins`). Deleting anything else, installing and the network are not asked about;
- c) the app's own folder, with the settings, the pairing key and Gary's token (`own`).

The file tools are judged on the real path: links, junctions, short names (`SSH~1`) and letters of
another case all lead to the same place. A command is read as text: quotes, `^`, backticks, `%NAME%`,
`$env:NAME`, `~`, `cd` before it, and base64 after `-EncodedCommand` are seen through, and a word that
names something that is there is followed to its real path.

**This reading is not a wall, and cannot be one.** It misses a script that is written first and run
after, a name put together from pieces, a program that reads the whole home folder (`grep -r x ~`, a
backup, a build), a key under a name nobody would guess, and whatever comes next. It stops accidents
and a plain request. It does not stop someone who means harm and has the model's ear. In Auto, that
person can get what the user's account can get. Ask is the mode that holds.

**Dangerously skip permissions** takes a warning and a hold to turn on. While it is on, the `pc` window
has a red banner and says so in its title, the tray icon has a red dot, and Settings, PCs says so.
Whoever controls the daemon then controls the PC.

**Who can change the mode.** Only `pc_set_mode`, which only the `pc` window has (the capability and the
label are both checked). What was closed, with a test for each:

- No event from the daemon carries a mode, and the PC sends its mode to nobody. The main window can
  read it, to show it, and not set it.
- A yes from another app never counts for c), in Ask either, even with *Answers from your other apps* on.
- The file is read when the app starts and never again. After every call, and when the app quits, the app
  writes back what it has if the file says something else, also after a write that was allowed.
- The tray menu can go down to Ask, not up.

What is left open: a command that already gets past Auto runs as the user, so it can end the app,
write the file and start the app again, or press the window's buttons. Nothing kept under the same
account can prevent that.

Gary's own checks come before the PC's. With `[approval] mode = "ask"` on the daemon, his rules (a
force push, `rm -rf`) and the trust check still ask in the chat, in every mode here. With `"allow"`
only payments do. A job, with nobody there, is refused what would have been asked about.

## The rules

What the lists let through in Ask is not asked about in Auto either. Kept in `pc/pc.json` in the app's config folder. Empty at first, so in Ask everything is asked about. What follows is Ask.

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
chat (on the phone, in a browser) counts too, and whoever holds Gary's token can say yes. Not about
the app's own settings: see above.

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

- **Auto and skipping permissions** give up most of this on purpose: see *The three modes*.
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
