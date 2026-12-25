# The README demo

The screenshots in the top-level README come from a Gary with made-up data: a scripted
OpenAI-compatible model (`fake_model.py`), a fake memory engine seeded with invented memories of an
invented person (`demo_memory.py`, `seed_memory.py`), three MCP servers that only list tools
(`demo_mcp.py`), and a month of invented token usage (`seed_usage.py`). Nothing in it is real.

It expects to live in `/tmp/gary-demo` with a home in `/tmp/gary-demo/home` (see `serve.sh` for the
config it was run with: provider `claude` pointed at the fake model, memory at the fake engine,
agents Merlin and Percival, the three MCP servers). `run.sh` does the whole shoot: a fresh
database, the filler sessions and jobs (`fill.sh`), the live chats in the app, `stage.py` (moves
everything to one Monday evening), then the staged pages. The terminal picture is
`scripts/readme_terminal.py`, the mascots `scripts/readme_quiffs.py`, the banner
`apps/desktop/e2e/shoot-readme-art.mjs`.
Copy the folder to `/tmp/gary-demo` and set `GARY_REPO` to this checkout before running the scripts.

## The website's "Try Gary"

gary-agent.space/demo/ is the web UI built with `npm run build:demo` (apps/desktop, `--mode demo`):
no server at all, `src/demo/mock.ts` answers every /v1 request in the page from
`apps/desktop/demo/public/demo-data.json`. To make that file again, with the demo daemon running:

1. `python3 seed_learning.py <repo>` once (lessons and dreams for the Learning screen)
2. record a few turns: POST /v1/sessions/{id}/turns with the Lisbon, backup, running-page and
   weekly-review prompts, each answer saved as `turns/<name>.sse` (`lisbon`, `backup`, `running`,
   `weekly`, `hello`), then delete those sessions
3. `GARY_E2E_HOME=/tmp/gary-demo/home/.gary node e2e/record-web-demo.mjs fixtures.json` (apps/desktop)
4. `python3 build_web_demo_data.py fixtures.json turns apps/desktop/demo/public/demo-data.json`
5. `npm run build:demo`, check it with `DEMO_URL=... node e2e/check-demo.mjs`, and copy
   `dist-demo/` to `static/demo/` in the gary-site repo.

The demo moves every recorded time by whole days so the newest chat is from the last day.
Never record the clean-up prompt against a daemon: its script runs `docker system prune` for real.
