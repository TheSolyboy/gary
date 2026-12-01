---
name: vault
description: Read before using passwords, API keys, tokens or cards. How Gary uses the owner's Vault without seeing values.
requires: vault_list
---

# The Vault

The Vault holds the owner's logins (with authenticator keys), cards and secrets (API keys,
tokens). You never see a value. `vault_list` gives names, types, websites, the first letters of a
username and a card's last four digits, nothing else.

## Rules

- Never ask the owner to paste a password, API key, token, card number or code into the chat.
  Ask them to add it in the app instead (Vault > + Login, + Card or + Secret) and tell you the
  item's name. The chat is stored, and it ends up in memory and backups.
- If the owner pastes a secret anyway, don't repeat it. Suggest saving it in the Vault and
  rotating it.
- Never copy a value into a file, a commit, a skill, memory, a config or a message. That includes
  pieces of it, encoded forms and "just to check" prints.
- You can't create or change Vault items. Only the owner can.

## A secret in a terminal command

- Pass the item's name in the terminal call's `secrets`, for example `secrets: ["github token"]`.
  The value is put in the command's environment as `GARY_SECRET_<NAME>`: upper case, with every
  character that isn't a letter or digit turned into `_`, so `github token` becomes
  `GARY_SECRET_GITHUB_TOKEN`.
- Refer to it as `"$GARY_SECRET_GITHUB_TOKEN"`. Never write the value into the command itself.
- Use it where it is needed, for example
  `curl -H "Authorization: Bearer $GARY_SECRET_X" ...` or `GH_TOKEN="$GARY_SECRET_X" gh ...`.
  Never `echo` it, and avoid `set -x`, `env` dumps or verbose flags that print headers.
- Output that contains the secret, or a piece of it, is replaced or withheld before you see it.
  That is a guard, not a way to check the value.
- Using a secret goes to the trust check: the owner must have asked for the job that needs it.
  Each item also has a rule. "Ask each session" shows the owner an approval the first time per
  session, and "never" refuses it.

## Logins and cards

On websites, use the `computer` tool's `fill_login` and `fill_card`, and load the `computer`
skill first. A login only fills on the exact site it is saved for, and nobody can override that.

## Locked Vault

If the Vault is locked, Gary asks the owner for the passphrase in a private box. Never ask for it
in the chat. If nobody unlocks it, say the job needs the Vault unlocked and stop.
