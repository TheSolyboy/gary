# Contributing

Gary is in beta and changes every day. Trying it and reporting what breaks helps the most.

## Report a bug

[Open an issue](https://github.com/TheSolyboy/gary/issues) with:

- where: terminal, desktop app (which OS), iPhone app or web UI
- `gary --version`, and the API level from Settings or `curl <your gary>/v1/health`
- what you did, what you expected, what happened
- the end of the log if there is one (`~/.gary/serve.log`, `~/.gary/memory/daemon.log`). Check it for
  keys and personal data first.

Security problems: see [SECURITY.md](SECURITY.md), not a public issue.

## Send a change

Open an issue first for anything bigger than a small fix, so we can agree on the shape before
you build it. Then a pull request against `main`:

```bash
uv sync
uv run ruff check gary tests && uv run ruff format --check gary tests
uv run python -m pytest -q
uv run python scripts/check_private.py
```

For `apps/desktop` (Node 24): `npm ci`, `npx tsc --noEmit`, `npx vitest run`, and
`npm run build:web`, committing the rebuilt `gary/web/static` with your change (CI rebuilds it and
fails on a difference). The iPhone app (`apps/ios`) is built by the iOS workflow.

Rules that keep the project sane, in short (the long version is [AGENTS.md](AGENTS.md)):

- Tests come with the code, and CI is green.
- No keys, tokens, hostnames, IPs or personal data in the repo.
- User-facing text is English and lives in `gary/strings.py`; no emoji in UI copy.
- Small commits with clear messages.

By contributing you agree that your work is released under the [MIT license](LICENSE).
