"""The PC's side as it ships (apps/desktop/src-tauri/pc, its `try` example) against the real
daemon. It needs the compiled example, so it runs where Rust does (desktop-check.yml):

    cargo build -p gary-pc --example try
    GARY_PC_TRY=.../target/debug/examples/try pytest tests/test_pc_app.py

With GARY_APP naming the built desktop app, that is started too and has to do the same. It opens
windows, and on Windows it uses the account's real config folder, so there only in CI.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from gary.nodes import Node, NodeStore, sha
from tests.conftest import text_turn, tool_turn
from tests.test_serve import api, daemon, new_session, provider, run_turn  # noqa: F401

TRY = os.environ.get("GARY_PC_TRY", "")

APP = os.environ.get("GARY_APP", "")
SHOTS = os.environ.get("GARY_APP_SHOTS", "")
IDENTIFIER = "app.garyagent.desktop"


def online(api: Any, seconds: float) -> None:  # noqa: F811
    end = time.monotonic() + seconds
    while not any(n["online"] for n in api.get("/v1/nodes").json()["nodes"]):
        assert time.monotonic() < end, "the PC never came online"
        time.sleep(0.05)


@pytest.fixture
def pc(api, daemon, tmp_path):  # noqa: F811
    home = tmp_path / "pc-home"
    (home / "code").mkdir(parents=True)
    (home / "code" / "a.txt").write_text("hello\n", encoding="utf-8")
    (home / "please.txt").write_text("asked for\n", encoding="utf-8")
    (home / "secret.txt").write_text("not for him\n", encoding="utf-8")
    token = api.headers["authorization"].split()[1]
    program = TRY + (".exe" if sys.platform == "win32" and not TRY.endswith(".exe") else "")
    process = subprocess.Popen(
        [program, f"http://127.0.0.1:{daemon.port}", token, str(tmp_path / "own"), str(home)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        code = process.stdout.readline().strip()
        waiting = api.get("/v1/nodes").json()["pairing"]
        assert [p["name"] for p in waiting] == ["try"]
        done = api.post(f"/v1/nodes/{waiting[0]['id']}/confirm", json={"code": code})
        assert done.status_code == 200
        online(api, 10)
        yield home
    finally:
        process.kill()
        process.wait()


def call(api: Any, provider: Any, name: str, args: dict[str, Any]) -> tuple[str, bool, list[str]]:  # noqa: F811
    provider.turns += [tool_turn(("call_1", name, args)), text_turn("ok")]
    stream = run_turn(api, new_session(api), "go")
    done = next(e for e in stream if e["type"] == "tool_finished")
    return done["preview"], done["is_error"], [e["type"] for e in stream]


@pytest.mark.skipif(not TRY, reason="GARY_PC_TRY names no compiled example")
def test_the_shipped_client_against_the_daemon(api, provider, pc: Path):  # noqa: F811
    output, failed, seen = call(api, provider, "pc_run", {"command": "echo blåbær"})
    assert not failed and "blåbær" in output, output
    assert "tool_waiting" not in seen

    output, failed, _ = call(api, provider, "pc_read", {"path": "~/code/a.txt"})
    assert not failed and "hello" in output

    path = "~/code/new/b.txt"
    output, failed, _ = call(api, provider, "pc_write", {"path": path, "content": "æøå\n"})
    assert not failed, output
    assert (pc / "code" / "new" / "b.txt").read_text(encoding="utf-8") == "æøå\n"

    output, failed, _ = call(api, provider, "pc_list", {"path": "~/code"})
    assert not failed and "new/" in output

    # asked about at the PC: yes, then no
    output, failed, seen = call(api, provider, "pc_read", {"path": "~/please.txt"})
    assert not failed and "asked for" in output
    assert "tool_waiting" in seen and "approval_needed" not in seen
    output, failed, _ = call(api, provider, "pc_read", {"path": "~/secret.txt"})
    assert failed and "said no" in output and "not for him" not in output
    output, failed, _ = call(api, provider, "pc_run", {"command": "echo a && echo b > x.txt"})
    assert failed and "said no" in output
    assert not (pc / "x.txt").exists()


@pytest.mark.skipif(not APP, reason="GARY_APP names no built app")
@pytest.mark.skipif(
    sys.platform == "win32" and not os.environ.get("CI"), reason="it uses the real config folder"
)
def test_the_app_itself(api, daemon, provider, home, tmp_path):  # noqa: F811
    """The built app, paired already and on: it starts with its tray icon, connects, runs what is
    on the list, and asks about the rest in its window."""
    user = tmp_path / "user"
    env = {**os.environ, "HOME": str(user), "XDG_CONFIG_HOME": str(user / "config")}
    env["XDG_DATA_HOME"] = str(user / "data")
    config = {
        "win32": Path(os.environ.get("APPDATA", "")),
        "darwin": user / "Library" / "Application Support",
    }.get(sys.platform, user / "config")
    folder = config / IDENTIFIER / "pc"
    folder.mkdir(parents=True)
    rules = {"folders": [], "commands": ["echo *"], "remote_answers": False}
    saved = {"on": True, "server": f"http://127.0.0.1:{daemon.port}", "node": "abc", "name": "app"}
    (folder / "pc.json").write_text(json.dumps({**saved, "rules": rules}), encoding="utf-8")
    (folder / "pc.key").write_text("the-key", encoding="utf-8")
    NodeStore(home).write([Node("abc", "app", "linux", sha("the-key"), 1.0)])
    process = subprocess.Popen([APP], env=env)
    try:
        online(api, 60)
        output, failed, _ = call(api, provider, "pc_run", {"command": "echo from the app"})
        assert not failed and "from the app" in output

        got: list[tuple[str, bool, list[str]]] = []
        args = {"command": "echo one && echo two"}
        asking = threading.Thread(target=lambda: got.append(call(api, provider, "pc_run", args)))
        asking.start()
        time.sleep(8)  # the window, drawn
        assert process.poll() is None
        if SHOTS and sys.platform == "linux" and shutil.which("import"):
            subprocess.run(["import", "-window", "root", f"{SHOTS}/asking.png"], check=True)
        elif SHOTS and sys.platform == "darwin":
            subprocess.run(["screencapture", "-x", f"{SHOTS}/asking.png"], check=False)
    finally:
        process.kill()
        process.wait()
    asking.join(30)
    output, failed, seen = got[0]
    assert failed and "tool_waiting" in seen, output
