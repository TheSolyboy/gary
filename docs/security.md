# Security in Gary

What Gary protects, and what it doesn't. The design is in
[docs/design/security.md](design/security.md).

## What is protected

- **Outside content is data.** Web pages, search results, results from MCP servers (email,
  calendars), files you attach and everything Gary's computer shows reach the model inside a
  block that says it is data, not instructions. Gary is told to leave instructions in it alone
  and tell you where they came from.
- **Actions need your words.** Before Gary sends, posts, deletes, changes or runs something
  that hits an approval rule, a second model with no tools reads only what you typed and the
  action, and must quote you. Gary checks the quote in code. No quote, no run: Gary asks you
  (or, in a scheduled job with nobody there, doesn't do it). Every decision is in Settings >
  Trust log and `gary trust log`.
- **Payments always ask.** Whatever you said before. This can't be turned off.
- **The Vault.** Logins (with authenticator keys), cards and API keys are encrypted with a key
  your passphrase unlocks. The model only ever sees names. Gary's server types a login into a
  website after checking the website's exact address, gives a secret to one command as an
  environment variable, and removes every spelling of a value from what comes back. Showing a
  value always takes your passphrase. A card's security code is never stored: you type it when
  Gary pays, and it is used once.
- **Gary's own files.** On Linux, commands Gary runs can't read its keys, its database or the
  Vault, and can't change its config (Landlock). Gary's file tools refuse the same files
  everywhere.
- **Gary's computer.** Its browser runs in a container that can reach the internet but not
  this machine, your network or NetBird. You can watch it live and take it over at any time;
  Gary doesn't see what you type while you have control. Sign-ins survive a crash of its
  browser: they are in the container's profile volume, and the ones that last only as long as the
  browser are kept in the memory of the process that drives it, never on disk or in a chat.
- **Your PCs.** A PC you pair ([docs/design/pc.md](design/pc.md)) decides itself what Gary may do on
  it. The mode and the lists are kept there and can only be changed there, not by Gary, his token or
  his server. In **Ask**, the default, what the lists don't cover waits for a yes at that PC.

## What is not protected

- **The model can still be persuaded.** The limits are on what it can do, not on what it
  believes.
- **A PC in Auto, or with permissions skipped.** Auto lets commands and files through and asks when
  something plainly touches keys or passwords, wipes a disk or the home folder, or touches Gary's own
  settings there. It reads the command's text, so a script or a command written another way gets past
  it: it guards against accidents, not against someone who has talked the model into something.
  *Dangerously skip permissions* asks about nothing, and whoever controls your Gary server then
  controls that PC.
- **Ordinary commands can still leak your other files.** A command that doesn't hit an approval
  rule, before any outside content is in the turn, runs without a check, and the network is
  open. Gary's own secrets are out of its reach; `~/.ssh`, browser profiles and other projects
  are not, unless you list them in `[security] protect`.
- **Without Landlock** (macOS, Windows, an old kernel, or `[security] sandbox = false`) a command
  can read Gary's keys and change its config. Settings > Security says so.
- **A compromised Telegram or Discord account** on your allow-list is you, as far as Gary can
  tell.
- **An MCP server that lies** about a tool being read-only skips the check.
- **On a paired PC an approved command runs as you**, with no sandbox, and a listed program that
  runs what a project says (`npm *`, `make *`) can do anything you can.
- **The checker is a model.** It can say no when you did ask (Gary asks you then), and it can
  misjudge what your words cover. It can never allow an action without quoting you.
- **A website receives what Gary submits to it**, and a site can hide what a button does behind
  its scripts.
