"""The PC's side as it ships (apps/desktop/src-tauri/pc, its `try` example) against the real
daemon. It needs the compiled example, so it runs where Rust does (desktop-check.yml):

    cargo build -p gary-pc --example try
    GARY_PC_TRY=.../target/debug/examples/try pytest tests/test_pc_app.py

With GARY_APP naming the built desktop app, that is started too and has to do the same. It opens
windows, and on Windows it uses the account's real config folder, so there only in CI.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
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


app_only = pytest.mark.skipif(
    not APP or (sys.platform == "win32" and not os.environ.get("CI")),
    reason="GARY_APP names no built app, or this is a real Windows account",
)


@contextlib.contextmanager
def started(port: int, home: Path, tmp_path: Path, **more: Any) -> Iterator[Path]:
    """The built app, paired already and on. Gives its settings file."""
    user = tmp_path / "user"
    env = {**os.environ, "HOME": str(user), "XDG_CONFIG_HOME": str(user / "config")}
    env["XDG_DATA_HOME"] = str(user / "data")
    config = {
        "win32": Path(os.environ.get("APPDATA", "")),
        "darwin": user / "Library" / "Application Support",
    }.get(sys.platform, user / "config")
    folder = config / IDENTIFIER / "pc"
    folder.mkdir(parents=True, exist_ok=True)
    rules = {"folders": [], "commands": ["echo *"], "remote_answers": False}
    saved = {"on": True, "server": f"http://127.0.0.1:{port}", "node": "abc", "name": "app"}
    text = json.dumps({**saved, "rules": rules, **more})
    (folder / "pc.json").write_text(text, encoding="utf-8")
    (folder / "pc.key").write_text("the-key", encoding="utf-8")
    NodeStore(home).write([Node("abc", "app", "linux", sha("the-key"), 1.0)])
    process = subprocess.Popen([APP], env=env)
    try:
        yield folder / "pc.json"
        assert process.poll() is None
    finally:
        process.kill()
        process.wait()


_GRAB = """Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$b = [Windows.Forms.Screen]::PrimaryScreen.Bounds
$i = New-Object Drawing.Bitmap $b.Width, $b.Height
[Drawing.Graphics]::FromImage($i).CopyFromScreen(0, 0, 0, 0, $i.Size)
$i.Save('{path}')"""


def shot(name: str) -> None:
    if not SHOTS:
        return
    path = f"{SHOTS}/{name}.png"
    if sys.platform == "linux" and shutil.which("import"):
        subprocess.run(["import", "-window", "root", path], check=True)
    elif sys.platform == "darwin":
        subprocess.run(["screencapture", "-x", path], check=False)
    elif sys.platform == "win32":
        script = _GRAB.replace("{path}", str(Path(path).resolve()))
        subprocess.run(["powershell", "-NoProfile", "-Command", script], check=False)


def asked(api: Any, provider: Any, name: str, args: dict[str, Any], picture: str) -> Any:  # noqa: F811
    """A call that waits for the person at the PC. Returns what to call when the app is gone."""
    got: list[tuple[str, bool, list[str]]] = []
    thread = threading.Thread(target=lambda: got.append(call(api, provider, name, args)))
    thread.start()
    time.sleep(8)  # the window, drawn
    shot(picture)
    assert not got, got

    def over() -> None:
        thread.join(30)
        output, failed, seen = got[0]
        assert failed and "tool_waiting" in seen, output

    return over


@app_only
def test_the_app_itself(api, daemon, provider, home, tmp_path):  # noqa: F811
    """It starts with its tray icon, connects, runs what is on the list, and asks about the rest in
    its window."""
    with started(daemon.port, home, tmp_path):
        online(api, 60)
        output, failed, _ = call(api, provider, "pc_run", {"command": "echo from the app"})
        assert not failed and "from the app" in output
        over = asked(api, provider, "pc_run", {"command": "echo one && echo two"}, "asking")
    over()


@app_only
def test_the_app_itself_in_auto(api, daemon, provider, home, tmp_path):  # noqa: F811
    """In Auto a command and a file go through, a key is asked about, and so is the settings file,
    which stays as it was."""
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
    with started(daemon.port, home, tmp_path, mode="auto"):
        online(api, 60)
        output, failed, seen = call(api, provider, "pc_run", {"command": "echo two && echo one"})
        assert not failed and "two" in output, output
        assert "tool_waiting" not in seen and "approval_needed" not in seen
        path = str(tmp_path / "new.txt")
        output, failed, _ = call(api, provider, "pc_write", {"path": path, "content": "x"})
        assert not failed, output
        over = asked(api, provider, "pc_read", {"path": str(tmp_path / ".env")}, "auto-secret")
    over()
    with started(daemon.port, home, tmp_path, mode="auto") as settings:
        online(api, 60)
        write = {"path": str(settings), "content": '{"mode": "skip"}'}
        over = asked(api, provider, "pc_write", write, "auto-own")
        assert json.loads(settings.read_text(encoding="utf-8"))["mode"] == "auto"
    over()


@app_only
def test_the_app_itself_with_permissions_skipped(api, daemon, provider, home, tmp_path):  # noqa: F811
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
    with started(daemon.port, home, tmp_path, mode="skip"):
        online(api, 60)
        output, failed, seen = call(api, provider, "pc_read", {"path": str(tmp_path / ".env")})
        assert not failed and "KEY=1" in output, output
        assert "tool_waiting" not in seen
        shot("skipped")
