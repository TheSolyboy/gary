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
`scripts/readme_terminal.py`, the Quiffs `scripts/readme_quiffs.py`, the banner
`apps/desktop/e2e/shoot-readme-art.mjs`.
Copy the folder to `/tmp/gary-demo` and set `GARY_REPO` to this checkout before running the scripts.
