# AGENTS.md

Instructions for coding agents working in this repo (Claude Code, Codex, and similar).

## Read first

1. `README.md`: what Gary is and what it does.
2. `docs/config.md`: every setting, and how the parts fit together.
3. `docs/design/STYLE.md`: required reading before any UI work.

## Layout

- `gary/`: the core. `agent/` the loop and the approval policy, `providers/` the model adapters,
  `tools/` the built-in tools, `cli/` the terminal, `server/` the daemon, `store.py` SQLite.
- `memory/`: the memory engine (`gary-memory`, a fork of Hindsight, MIT).
- `apps/desktop/`: the desktop app (Tauri + React), also served as the web UI.
- `apps/ios/`: the iPhone app (SwiftUI).

## Hard rules

- **No secrets or personal data in the repo.** That covers keys, tokens, IPs, hostnames,
  memory dumps and personal skills. Runtime config lives in `~/.gary/`.
- **Stay small.** Gary is one process. Measure idle RAM, and make sure it does not grow over a
  day of running.
- **Measure, don't guess.** Report first-token latency, recall latency and RAM as measured
  numbers.
- **Tests come with the code.** Every module gets tests, and CI must be green.
- **Dangerous actions need approval.** This applies inside Gary's own tools and also to you: no
  force pushes and no deleting branches you didn't create.
- **Credit borrowed code.** If you copy code from Hermes Agent or Hindsight, keep the copyright
  notice.
- **Small commits** with clear messages. Commit only your own files.

## UI text

English. Everything the user sees (messages, slash commands, prompts like `y/N`) is English and
lives in `gary/strings.py`. No em dashes and no emoji in UI copy.

## Reporting back

Keep it short. Say what works now, what was verified and how, and what is still open. Don't call
something done without real tool output that shows it.
