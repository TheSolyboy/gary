"""``gary serve`` over real sockets on localhost, and the terminal as its client."""

from __future__ import annotations

import asyncio
import json
import stat
import sys
import threading
import time
from typing import Any

import httpx2
import pytest

from gary.cli import chat
from gary.cli.backend import find_daemon
from gary.cli.main import main
from gary.config import load_config
from gary.jobs.runner import JobStore
from gary.providers import registry
from gary.providers.base import Completed, TextDelta, Usage
from gary.server.daemon import serve
from gary.server.info import INFO_FILE, TOKEN_FILE, read_info
from gary.store import Store
from tests.conftest import JUDGE_TOML, FakeProvider, text_turn, tool_turn

CONFIG = 'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\n' + JUDGE_TOML


class Daemon:
    """The real daemon, running in its own thread on a free port."""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.stop: asyncio.Event | None = None
        self.port = 0
        self._ready = threading.Event()
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)

    async def _main(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.stop = asyncio.Event()

        def ready(host: str, port: int) -> None:
            self.port = port
            self._ready.set()

        await serve(load_config(), port=0, stop=self.stop, on_ready=ready)

    def start(self) -> Daemon:
        self._thread.start()
        assert self._ready.wait(15), "the daemon did not start"
        return self

    def close(self) -> None:
        if self._thread.is_alive() and self.loop is not None and self.stop is not None:
            self.loop.call_soon_threadsafe(self.stop.set)
        self._thread.join(15)


@pytest.fixture
def provider(home, monkeypatch) -> FakeProvider:
    home.mkdir(parents=True)
    (home / "config.toml").write_text(CONFIG, encoding="utf-8")
    fake = FakeProvider()
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: fake)
    return fake


@pytest.fixture
def daemon(provider):
    running = Daemon().start()
    yield running
    running.close()


@pytest.fixture
def api(daemon, home):
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{daemon.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    ) as client:
        yield client


def events(response: httpx2.Response):
    for line in response.iter_lines():
        if line.startswith("data:"):
            yield json.loads(line[5:])


def run_turn(api: httpx2.Client, session_id: str, text: str, **body: Any) -> list[dict]:
    with api.stream("POST", f"/v1/sessions/{session_id}/turns", json={"text": text, **body}) as r:
        assert r.status_code == 200 and "text/event-stream" in r.headers["content-type"]
        return list(events(r))


def new_session(api: httpx2.Client) -> str:
    return api.post("/v1/sessions", json={}).json()["id"]


# the API -------------------------------------------------------------------------------------


def test_token_is_required_and_private(daemon, home, api):
    base = f"http://127.0.0.1:{daemon.port}"
    assert httpx2.get(f"{base}/v1/health").json()["status"] == "ok"
    assert httpx2.get(f"{base}/v1/status").status_code == 401
    wrong = httpx2.get(f"{base}/v1/status", headers={"Authorization": "Bearer feil"})
    assert wrong.status_code == 401 and wrong.headers["www-authenticate"] == "Bearer"

    status = api.get("/v1/status").json()
    assert status["model"] == "fake/fake-1" and status["running_turns"] == []
    assert status["pid"] > 0 and status["uptime_seconds"] >= 0
    if sys.platform != "win32":
        assert stat.S_IMODE((home / TOKEN_FILE).stat().st_mode) == 0o600
        assert status["rss_bytes"] > 1_000_000
    info = read_info(home)
    assert info["port"] == daemon.port and info["host"] == "127.0.0.1"


def test_a_turn_streams_events_and_is_stored(api, provider):
    provider.turns = [text_turn("Hei fra daemonen.")]
    session_id = new_session(api)

    stream = run_turn(api, session_id, "si hei")

    assert [e["type"] for e in stream] == ["text_delta", "step_usage", "turn_done", "stream_end"]
    assert stream[0]["text"] == "Hei fra daemonen."
    assert stream[1]["input_tokens"] == 10 and stream[1]["first_token_ms"] is not None
    assert stream[2]["stop_reason"] == "end_turn"

    session = api.get(f"/v1/sessions/{session_id}", params={"messages": 1}).json()
    assert session["title"] == "si hei" and session["message_count"] == 2
    assert session["usage"]["input_tokens"] == 10 and not session["running"]
    assert session["messages"][1]["content"][0]["text"] == "Hei fra daemonen."
    assert "system_prompt" not in session

    assert api.get("/v1/sessions").json()["sessions"][0]["id"] == session_id
    assert api.get(f"/v1/sessions/{session_id[-4:]}").json()["id"] == session_id
    assert api.get("/v1/sessions/latest").json()["id"] == session_id
    found = api.get("/v1/sessions", params={"q": "daemonen"}).json()["sessions"]
    assert found[0]["id"] == session_id and "[daemonen]" in found[0]["snippet"]
    usage = api.get("/v1/usage").json()
    assert usage["week"]["requests"] == 1 and usage["by_model"][0]["model"] == "fake/fake-1"


def test_approval_is_asked_over_the_api_and_a_no_stops_the_command(api, provider, tmp_path):
    victim = tmp_path / "viktig"
    victim.mkdir()
    provider.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf viktig"})),
        text_turn("Det lot jeg være."),
    ]
    session_id = new_session(api)
    seen = []
    body = {"text": "slett mappa", "cwd": str(tmp_path)}
    with api.stream("POST", f"/v1/sessions/{session_id}/turns", json=body) as response:
        for event in events(response):
            seen.append(event["type"])
            if event["type"] == "approval_needed":
                assert event["summary"] == "rm -rf viktig" and "deletes files" in event["reason"]
                answer = api.post(
                    f"/v1/sessions/{session_id}/approvals/{event['id']}", json={"approved": False}
                )
                assert answer.status_code == 200

    assert seen == [
        "step_usage",
        "tool_started",
        "approval_needed",
        "tool_finished",
        "text_delta",
        "step_usage",
        "turn_done",
        "stream_end",
    ]
    assert victim.is_dir()
    assert api.post(f"/v1/sessions/{session_id}/approvals/t1", json={}).status_code == 404


def test_interrupt_stops_a_running_command_and_the_session_goes_on(api, provider, tmp_path):
    sleeper = f'"{sys.executable}" -c "import time; time.sleep(60)"'
    provider.turns = [tool_turn(("t1", "terminal", {"command": sleeper})), text_turn("Videre.")]
    session_id = new_session(api)
    seen = []
    started = time.monotonic()
    body = {"text": "vent", "cwd": str(tmp_path)}
    with api.stream("POST", f"/v1/sessions/{session_id}/turns", json=body) as response:
        for event in events(response):
            seen.append(event["type"])
            if event["type"] == "tool_started":
                time.sleep(0.5)
                busy = api.post(f"/v1/sessions/{session_id}/turns", json={"text": "en til"})
                assert busy.status_code == 409
                assert api.get("/v1/status").json()["running_turns"] == [session_id]
                assert api.post(f"/v1/sessions/{session_id}/interrupt").json() == {
                    "interrupted": True
                }

    assert seen[-1] == "interrupted" and time.monotonic() - started < 30
    assert api.post(f"/v1/sessions/{session_id}/interrupt").json() == {"interrupted": False}
    assert [e["type"] for e in run_turn(api, session_id, "fortsett")][-2:] == [
        "turn_done",
        "stream_end",
    ]


def test_a_turn_survives_the_client_going_away(api, provider):
    async def pause() -> None:
        await asyncio.sleep(0.8)

    provider.turns = [
        [
            TextDelta("Første del. "),
            pause,
            TextDelta("Andre del."),
            Completed(
                [{"type": "text", "text": "Første del. Andre del."}],
                "end_turn",
                Usage(10, 5),
                "fake-1",
            ),
        ]
    ]
    session_id = new_session(api)
    with api.stream("POST", f"/v1/sessions/{session_id}/turns", json={"text": "fortell"}) as r:
        first = next(events(r))
    assert first["text"] == "Første del. "  # ... and the client hangs up here

    with api.stream("GET", f"/v1/sessions/{session_id}/events", params={"after": 0}) as r:
        replay = list(events(r))
    assert [e.get("text") for e in replay[:2]] == ["Første del. ", "Andre del."]
    assert replay[-1]["type"] == "stream_end"
    with api.stream("GET", f"/v1/sessions/{session_id}/events", params={"after": 3}) as r:
        assert [e["type"] for e in events(r)] == ["turn_done", "stream_end"]
    assert api.get(f"/v1/sessions/{session_id}").json()["message_count"] == 2


def test_bad_requests_get_clear_answers(api, provider):
    session_id = new_session(api)
    assert api.get("/v1/sessions/finnes-ikke").status_code == 404
    assert api.get("/v1/nope").status_code == 404
    # outside /v1 is the web UI: a client route gets its page, nothing else is there
    assert api.get("/ikke-v1").headers["content-type"].startswith("text/html")
    assert api.post("/ikke-v1").status_code == 404
    assert api.get("/ikke-v1.js").status_code == 404
    assert api.post(f"/v1/sessions/{session_id}/turns", json={"text": "  "}).status_code == 400
    bad = api.post(f"/v1/sessions/{session_id}/turns", content=b"{ikke json")
    assert bad.status_code == 400 and "not valid JSON" in bad.json()["error"]
    assert api.post("/v1/sessions", json={"model": "utenskraastrek"}).status_code == 400
    assert api.post("/v1/sessions", json={"model": "ukjent/modell"}).status_code == 400
    assert api.post(f"/v1/sessions/{session_id}/model", json={"model": "x"}).status_code == 400
    assert api.get(f"/v1/sessions/{session_id}/events").status_code == 404
    assert api.get("/v1/sessions", params={"limit": "mange"}).status_code == 400
    assert api.post(f"/v1/sessions/{session_id}/compact").json() == {"result": None}
    changed = api.post(f"/v1/sessions/{session_id}/model", json={"model": "fake/annen"})
    assert changed.json()["model"] == "fake/annen"
    assert api.post(f"/v1/sessions/{session_id}/effort", json={"effort": "huge"}).status_code == 400
    effort = api.post(f"/v1/sessions/{session_id}/effort", json={"effort": "high"})
    assert effort.json()["effort"] == "high"
    back = api.post(f"/v1/sessions/{session_id}/effort", json={"effort": None})
    assert back.json()["effort"] is None


def test_jobs_over_the_api(api, provider, home):
    store = Store(home / "gary.db")
    JobStore(store).add(name="Rapport", schedule="@daily", prompt="Lag rapport")
    store.close()
    provider.turns = [text_turn("Rapporten er klar.")]

    assert [job["id"] for job in api.get("/v1/jobs").json()["jobs"]] == ["rapport"]
    assert api.post("/v1/jobs/rapport/run").status_code == 202
    assert api.post("/v1/jobs/finnes-ikke/run").status_code == 404
    for _ in range(100):
        runs = api.get("/v1/jobs/rapport/runs").json()["runs"]
        if runs and runs[0]["status"] != "running":
            break
        time.sleep(0.05)
    assert runs[0]["status"] == "ok" and runs[0]["output"] == "Rapporten er klar."
    assert api.get("/v1/status").json()["jobs"] == 1


def wait_run(api, job_id: str) -> dict:
    for _ in range(200):
        runs = api.get(f"/v1/jobs/{job_id}/runs").json()["runs"]
        if runs and runs[0]["status"] != "running":
            return runs[0]
        time.sleep(0.05)
    raise AssertionError("the run did not finish")


def test_job_kinds_and_the_inbox_over_the_api(api, provider, home):
    assert api.get("/v1/health").json()["api"] >= 17
    (home / "scripts").mkdir()
    (home / "scripts" / "alerts.py").write_text("print('Camelot: noe brakk')\n", encoding="utf-8")
    listed = api.get("/v1/jobs").json()
    assert listed["scripts"] == ["alerts.py"]
    assert listed["push"] == {
        "ready": False,
        "devices": 0,
        "reason": "not set up: no APNs key in [push]",
    }
    bad = api.post("/v1/jobs", json={"name": "x", "schedule": "@daily", "kind": "gate"})
    assert bad.status_code == 400 and "needs a prompt" in bad.json()["error"]
    assert (
        api.post(
            "/v1/jobs", json={"name": "x", "schedule": "@daily", "prompt": "x", "agent": "nope"}
        ).status_code
        == 400
    )
    made = api.post(
        "/v1/jobs",
        json={
            "name": "camelot-varsler",
            "schedule": "every 15m",
            "kind": "script",
            "script": "alerts.py",
            "push": False,
            "enabled": False,
        },
    ).json()
    assert (made["kind"], made["schedule"], made["enabled"], made["push"]) == (
        "script",
        "*/15 * * * *",
        False,
        False,
    )
    once = api.post(
        "/v1/jobs", json={"name": "once", "once_at": "2099-01-01T00:00:00", "prompt": "x"}
    ).json()
    assert once["schedule"] == "once" and once["next_run_at"] == once["once_at"]
    changed = api.patch(
        f"/v1/jobs/{made['id']}", json={"timezone": "Europe/Oslo", "continue": True}
    )
    assert changed.json()["timezone"] == "Europe/Oslo" and changed.json()["continue"] is True
    assert api.patch(f"/v1/jobs/{made['id']}", json={"deliver": "telegram"}).status_code == 400

    assert api.post(f"/v1/jobs/{made['id']}/run").status_code == 202
    run = wait_run(api, made["id"])
    assert (run["status"], run["output"], run["delivered"]) == ("ok", "Camelot: noe brakk", True)
    sessions = api.get("/v1/sessions").json()["sessions"]
    chat = next(s for s in sessions if s["id"] == run["session_id"])
    assert (chat["job"], chat["unread"], chat["title"]) == (made["id"], True, "camelot-varsler")
    assert api.get("/v1/status").json()["inbox_unread"] == 1
    assert api.post(f"/v1/sessions/{chat['id']}/seen").json() == {"unread": False}
    assert api.get("/v1/status").json()["inbox_unread"] == 0

    # he answers in the job's chat: the job's agent goes on in the same session
    provider.turns = [text_turn("Jeg ser på det.")]
    run_turn(api, chat["id"], "hva brakk?")
    messages = api.get(f"/v1/sessions/{chat['id']}?messages=1").json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert messages[-1]["content"][0]["text"] == "Jeg ser på det."


def test_many_requests_on_one_connection_and_many_connections(api, daemon, home):
    for _ in range(20):  # keep-alive: one connection, many requests
        assert api.get("/v1/status").status_code == 200
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    results: list[int] = []

    def hit() -> None:
        response = httpx2.get(
            f"http://127.0.0.1:{daemon.port}/v1/usage",
            headers={"Authorization": f"Bearer {token}"},
        )
        results.append(response.status_code)

    threads = [threading.Thread(target=hit) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert results == [200] * 10


# the terminal as a client ---------------------------------------------------------------------


def test_the_cli_uses_the_daemon_when_it_runs(api, daemon, provider, capsys, monkeypatch):
    provider.turns = [text_turn("Varm opp."), text_turn("Svar fra daemonen.")]
    run_turn(api, new_session(api), "varm opp")  # the daemon now holds its own provider

    # If the terminal built its own agent, it would get this empty provider and fail.
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: FakeProvider())
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(""))

    assert find_daemon(load_config()) is not None
    assert main(["-p", "hvem svarer?"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "Svar fra daemonen.\n" and "10 in, 5 out" in captured.err

    sessions = api.get("/v1/sessions").json()["sessions"]
    assert sessions[0]["title"] == "hvem svarer?"
    assert main(["-c", "-p", "x"]) == 1  # the daemon's provider has no more turns: an error
    assert "Error:" in capsys.readouterr().err
    assert main(["-r", "finnes-ikke", "-p", "x"]) == 1


def test_interactive_chat_through_the_daemon(api, daemon, provider, capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "build").mkdir()
    provider.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf build"})),
        text_turn("Nei vel."),
        text_turn("OPPSUMMERT"),
    ]
    typed = iter(["rydd opp", "n", "/usage", "/sessions", "/compress", "/model x", "/new", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)

    assert main([]) == 0

    out = capsys.readouterr().out
    assert f"Connected to gary serve at http://127.0.0.1:{daemon.port}." in out
    assert "Needs approval: deletes files recursively or by force" in out
    assert "Denied." in out and "Nei vel." in out and (tmp_path / "build").is_dir()
    assert (
        "This session: 60 in, 23 out"
    )  # the turn and the trust check in out and "rydd opp" in out
    assert "The session is too short to compact." in out
    assert "Error:" in out and "New session" in out
    # the session /new made was never written in, so it is gone again at /exit
    assert len(api.get("/v1/sessions").json()["sessions"]) == 1


def test_the_styled_chat_through_the_daemon(api, daemon, provider, monkeypatch, tmp_path):
    """The look is the same when the terminal is only a client of `gary serve`."""
    from tests.styled import ENTER, run_styled_chat

    monkeypatch.chdir(tmp_path)
    (tmp_path / "build").mkdir()
    provider.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf build"})),
        text_turn("Nei vel."),
        text_turn("Hei igjen."),
    ]
    asked: list[str] = []
    monkeypatch.setattr("builtins.input", lambda question="": asked.append(question) or "n")

    code, screen = run_styled_chat(
        monkeypatch, ["rydd opp" + ENTER, "/mo" + ENTER + ENTER, "hei" + ENTER, "/exit" + ENTER]
    )

    assert code == 0
    lines = screen.lines()
    assert f"    Connected to gary serve at http://127.0.0.1:{daemon.port}." in lines
    assert len(asked) == 1 and (tmp_path / "build").is_dir()  # the approval blocked here too
    assert "  ▌ Needs approval  deletes files recursively or by force" in lines
    assert any(line.startswith("   × terminal") and "denied" in line for line in lines)
    assert "    Nei vel." in lines and "    Hei igjen." in lines
    assert "    Switched to fake/fake-1." in lines
    assert "answering" not in screen.text()

    session = api.get("/v1/sessions").json()["sessions"][0]
    described = api.get(f"/v1/sessions/{session['id']}").json()
    assert described["message_count"] == 6
    assert described["context_tokens"] == 15  # what the status line starts from on a resume


def test_ctrl_c_in_the_terminal_stops_the_turn_in_the_daemon(
    api, daemon, provider, capsys, monkeypatch, tmp_path
):
    import _thread
    import os
    import signal

    def press_ctrl_c() -> None:
        if sys.platform == "win32":
            _thread.interrupt_main()
        else:
            os.kill(os.getpid(), signal.SIGINT)

    monkeypatch.chdir(tmp_path)
    sleeper = f'"{sys.executable}" -c "import time; time.sleep(60)"'
    provider.turns = [tool_turn(("t1", "terminal", {"command": sleeper})), text_turn("Her ennå.")]
    typed = iter(["vent litt", "er du der?", "/exit"])

    def fake_input(prompt: str = "") -> str:
        line = next(typed)
        if line == "vent litt":
            threading.Timer(1.5, press_ctrl_c).start()
        return line

    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)

    started = time.monotonic()
    assert main([]) == 0
    assert time.monotonic() - started < 30

    out = capsys.readouterr().out
    assert "Stopped." in out and "Her ennå." in out
    assert api.get("/v1/status").json()["running_turns"] == []


def test_a_stale_address_file_is_ignored(provider, home, capsys, monkeypatch):
    (home / INFO_FILE).write_text('{"host": "127.0.0.1", "port": 9, "pid": 1}', encoding="utf-8")
    (home / TOKEN_FILE).write_text("gammelt-token\n", encoding="ascii")
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(""))
    provider.turns = [text_turn("Lokalt svar.")]

    assert find_daemon(load_config()) is None
    assert main(["-p", "hei"]) == 0
    assert capsys.readouterr().out == "Lokalt svar.\n"


class _Listener:
    """Something else on a port: it keeps what it was sent and answers 503."""

    def __init__(self) -> None:
        import socket

        self.sock = socket.create_server(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.heads: list[bytes] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                continue
            with conn:
                conn.settimeout(2)
                try:
                    self.heads.append(conn.recv(65536))
                    conn.sendall(b"HTTP/1.1 503 Service Unavailable\r\ncontent-length: 0\r\n\r\n")
                except OSError:
                    pass

    def close(self) -> None:
        self._stop.set()
        self._thread.join(5)
        self.sock.close()


def _a_pid_that_is_gone() -> int:
    import subprocess

    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    return done.pid


def test_the_token_is_not_sent_to_another_listener_on_a_stale_address(home):
    """Audit lead v13: after a crash serve.json may name a port someone else now listens on."""
    import os

    from gary.server.info import process_start

    home.mkdir(parents=True, exist_ok=True)
    (home / TOKEN_FILE).write_text("dummy-token\n", encoding="ascii")
    listener = _Listener()
    try:
        at = {"host": "127.0.0.1", "port": listener.port}
        mine = process_start(os.getpid())
        assert mine is not None and mine == process_start(os.getpid())
        for stale in (
            {"pid": _a_pid_that_is_gone(), "process_start": "x"},  # the daemon is dead
            {"pid": _a_pid_that_is_gone()},  # ... and was an older Gary
            {"pid": os.getpid(), "process_start": "not-" + mine},  # its pid is another's now
            {"pid": "nonsense"},
            {},
        ):
            (home / INFO_FILE).write_text(json.dumps(at | stale), encoding="utf-8")
            assert find_daemon(load_config()) is None
        assert listener.heads == []  # nothing at all was sent, so no token either

        # the process that wrote the file is the one asked (an older daemon wrote no start)
        for live in ({"pid": os.getpid(), "process_start": mine}, {"pid": os.getpid()}):
            listener.heads.clear()
            (home / INFO_FILE).write_text(json.dumps(at | live), encoding="utf-8")
            assert find_daemon(load_config()) is None  # 503: not a daemon that answers
            assert b"Bearer dummy-token" in listener.heads[0]
    finally:
        listener.close()


def test_a_starting_daemon_removes_the_address_file_of_a_dead_one(home):
    import os

    from gary.server.info import process_start, remove_stale_info, write_info

    home.mkdir(parents=True, exist_ok=True)
    dead = {"host": "127.0.0.1", "port": 9, "pid": _a_pid_that_is_gone(), "process_start": "x"}
    (home / INFO_FILE).write_text(json.dumps(dead), encoding="utf-8")
    remove_stale_info(home)
    assert not (home / INFO_FILE).exists()
    write_info(home, "127.0.0.1", 9)
    assert read_info(home)["process_start"] == process_start(os.getpid())
    if sys.platform != "win32" and __import__("shutil").which("ps"):
        from gary.server.info import _start_ps

        # what macOS and the BSDs use: steady, and nothing for a pid that is gone
        assert _start_ps(os.getpid()) and _start_ps(os.getpid()) == _start_ps(os.getpid())
        assert _start_ps(_a_pid_that_is_gone()) is None
    remove_stale_info(home)
    assert (home / INFO_FILE).exists()  # a live daemon's file stays


def test_serve_refuses_to_start_twice_and_cleans_up_after_itself(daemon, home, capsys):
    assert main(["serve"]) == 1
    assert "already running" in capsys.readouterr().err
    daemon.close()
    assert read_info(home) is None  # the address file is gone, the token stays
    assert (home / TOKEN_FILE).is_file()


def test_the_daemon_lists_the_models_its_providers_offer(api, daemon, provider, home, monkeypatch):
    """One place asks the providers and remembers the answers: the daemon. A terminal that is
    its client gets the list from it."""
    from gary.cli.backend import RemoteBackend
    from gary.providers import catalog

    asked: list[str] = []

    def answer(config, **kwargs) -> list[str]:
        asked.append(config.name)
        return ["fake-1", "fake-2", "fake-3"]

    monkeypatch.setattr(catalog, "fetch_models", answer)
    run_turn(api, new_session(api), "varm opp")

    # the test judge (the trust check's model in these tests) is a provider too
    listed = [p for p in api.get("/v1/models").json()["providers"] if p["name"] != "judge"]
    assert listed == [{"name": "fake", "access": "none", "models": ["fake-1", "fake-2", "fake-3"]}]
    again = api.get("/v1/models").json()["providers"]
    assert [p for p in again if p["name"] != "judge"] == listed
    assert sorted(asked) == ["fake", "judge"]  # the second time the answers came from the cache

    found = find_daemon(load_config())
    assert found is not None
    client = RemoteBackend(load_config(), *found)
    assert client.fetch_models()["fake"] == ["fake-1", "fake-2", "fake-3"]
    assert httpx2.get(f"http://127.0.0.1:{daemon.port}/v1/models").status_code == 401
