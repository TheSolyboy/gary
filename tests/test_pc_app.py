"""The PC's side as it ships (apps/desktop/src-tauri/pc, its `try` example) against the real
daemon. It needs the compiled example, so it runs where Rust does (desktop-check.yml):

    cargo build -p gary-pc --example try
    GARY_PC_TRY=.../target/debug/examples/try pytest tests/test_pc_app.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import text_turn, tool_turn
from tests.test_serve import api, daemon, new_session, provider, run_turn  # noqa: F401

TRY = os.environ.get("GARY_PC_TRY", "")

pytestmark = pytest.mark.skipif(not TRY, reason="GARY_PC_TRY names no compiled example")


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
        end = time.monotonic() + 10
        while not any(n["online"] for n in api.get("/v1/nodes").json()["nodes"]):
            assert time.monotonic() < end
            time.sleep(0.05)
        yield home
    finally:
        process.kill()
        process.wait()


def call(api: Any, provider: Any, name: str, args: dict[str, Any]) -> tuple[str, bool, list[str]]:  # noqa: F811
    provider.turns += [tool_turn(("call_1", name, args)), text_turn("ok")]
    stream = run_turn(api, new_session(api), "go")
    done = next(e for e in stream if e["type"] == "tool_finished")
    return done["preview"], done["is_error"], [e["type"] for e in stream]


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
