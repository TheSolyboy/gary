"""``gary -p ... --format stream-json``: one JSON event per line, standalone and through
``gary serve``, with resume, agents, models, effort, skills and attachments."""

from __future__ import annotations

import base64
import io
import json
from typing import Any

import pytest

from gary.agent import loop
from gary.cli import stream_json
from gary.cli.backend import find_daemon
from gary.cli.main import main
from gary.config import load_config
from gary.providers import registry
from gary.providers.base import ProviderError
from gary.store import Store
from tests.conftest import JUDGE_TOML, FakeProvider, text_turn, tool_turn
from tests.test_serve import Daemon

CONFIG = (
    'model = "fake/fake-1"\n'
    "[providers.fake]\n"
    'type = "fake"\n'
    "vision = true\n"
    "[agents.pip]\n"
    'name = "Pip"\n'
    'model = "fake/fake-pip"\n'
    'effort = "low"\n' + JUDGE_TOML
)
# a 1x1 PNG
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
)


@pytest.fixture
def fake(home, monkeypatch) -> FakeProvider:
    home.mkdir(parents=True)
    (home / "config.toml").write_text(CONFIG, encoding="utf-8")
    provider = FakeProvider()
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: provider)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    return provider


@pytest.fixture
def daemon(fake):
    running = Daemon().start()
    yield running
    running.close()


def run(capsys, *argv: str) -> tuple[int, list[dict[str, Any]], str]:
    code = main([*argv, "--format", "stream-json"])
    captured = capsys.readouterr()
    lines = [json.loads(line) for line in captured.out.splitlines()]
    return code, lines, captured.err


def kinds(lines: list[dict[str, Any]]) -> list[str]:
    return [line["type"] for line in lines]


def user_text(request: dict[str, Any]) -> str:
    content = request["messages"][-1]["content"]
    return "\n".join(block.get("text", "") for block in content if block.get("type") == "text")


def test_one_turn_is_one_json_event_per_line(fake, capsys):
    fake.turns = [text_turn("Klokka er tre.")]

    code, lines, _ = run(capsys, "-p", "hva er klokka?")

    assert code == 0
    assert kinds(lines) == ["system", "text", "usage", "result"]
    init, text, usage, result = lines
    assert init["subtype"] == "init" and init["agent"] == "gary" and init["model"] == "fake/fake-1"
    assert init["remote"] is False and init["resumed"] is False and init["session_id"]
    assert text["text"] == "Klokka er tre."
    assert usage["input_tokens"] == 10 and usage["output_tokens"] == 5
    assert result["session_id"] == init["session_id"] and result["exit_code"] == 0
    assert result["text"] == "Klokka er tre." and result["stop_reason"] == "end_turn"
    assert result["tokens"] == {
        "input": 10,
        "output": 5,
        "cache_read": 0,
        "cache_write": 0,
        "total": 15,
    }
    assert all(isinstance(line["timestamp"], int) for line in lines)


def test_tools_approvals_and_the_final_answer(fake, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viktig").mkdir()
    # some text, then a tool call in the same model response
    fake.turns = [
        [*text_turn("Ser etter.")[:1], *tool_turn(("t1", "terminal", {"command": "echo hei"}))],
        tool_turn(("t2", "terminal", {"command": "rm -rf viktig"})),
        text_turn("Ferdig, men slettingen ble nektet."),
    ]

    code, lines, _ = run(capsys, "-p", "rydd")

    assert code == 0
    assert (tmp_path / "viktig").is_dir()
    uses = [line for line in lines if line["type"] == "tool_use"]
    results = [line for line in lines if line["type"] == "tool_result"]
    assert [(u["tool_call_id"], u["name"], u["summary"]) for u in uses] == [
        ("t1", "terminal", "echo hei"),
        ("t2", "terminal", "rm -rf viktig"),
    ]
    assert results[0]["is_error"] is False and "hei" in results[0]["output"]
    assert results[1]["is_error"] is True
    asked = [line for line in lines if line["type"] == "needs_input"]
    assert asked and asked[0]["kind"] == "approval" and asked[0]["answer"] == "blocked"
    assert asked[0]["summary"] == "rm -rf viktig" and asked[0]["id"] == "t2"
    assert loop.BLOCKED.startswith(stream_json.BLOCKED)
    # the text before the tools is in the stream, the result has the final answer only
    assert lines[1] == {**lines[1], "type": "text", "text": "Ser etter."}
    assert lines[-1]["text"] == "Ferdig, men slettingen ble nektet."
    assert lines[-1]["tokens"]["total"] == (20 + 8) * 2 + 15


def test_resume_agent_model_and_effort(fake, home, capsys):
    fake.turns = [text_turn("Hei fra Pip."), text_turn("Fortsatt Pip.")]

    code, lines, _ = run(capsys, "-a", "pip", "-p", "hei")
    assert code == 0
    init = lines[0]
    assert init["agent"] == "pip" and init["model"] == "fake/fake-pip" and init["effort"] == "low"
    sid = init["session_id"]

    code, lines, _ = run(capsys, "-r", sid, "-m", "fake/fake-2", "--effort", "high", "-p", "igjen")
    assert code == 0
    assert lines[0]["session_id"] == sid and lines[0]["resumed"] is True
    assert lines[0]["agent"] == "pip" and lines[0]["model"] == "fake/fake-2"
    assert lines[0]["effort"] == "high"
    assert fake.requests[1]["model"] == "fake-2"
    assert len(fake.requests[1]["messages"]) == 3

    # a session keeps its agent: -a another one is refused, not silently ignored
    code, lines, err = run(capsys, "-r", sid, "-a", "gary", "-p", "hei")
    assert code == 1 and kinds(lines) == ["result"] and lines[0]["exit_code"] == 1
    assert "belongs to agent 'pip'" in err
    store = Store(home / "gary.db")
    try:
        session = store.get_session(sid)
        assert session is not None and session.effort == "high"
    finally:
        store.close()


def test_skills_are_loaded_into_the_message(fake, home, capsys):
    skill = home / "skills" / "creative" / "motion-design"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: motion-design\ndescription: Use when judging motion.\n---\n\nBRUK EASING.\n",
        encoding="utf-8",
    )
    fake.turns = [text_turn("Ok.")]

    code, lines, _ = run(capsys, "--skill", "motion-design,finnes-ikke", "-p", "lag en film")

    assert code == 0
    sent = user_text(fake.requests[0])
    assert 'loads the skill "motion-design"' in sent and "BRUK EASING." in sent
    assert "finnes-ikke" in sent and sent.rstrip().endswith("lag en film")
    notices = [line for line in lines if line["type"] == "notice"]
    assert notices == [{**notices[0], "kind": "skill_missing", "message": "finnes-ikke"}]
    store = Store(home / "gary.db")
    try:  # the skills go before the message, but the session is named by the message
        assert store.get_session(lines[0]["session_id"]).title == "lag en film"
    finally:
        store.close()


def test_an_attached_image_reaches_the_model(fake, capsys, tmp_path):
    picture = tmp_path / "frame.png"
    picture.write_bytes(PNG)
    fake.turns = [text_turn("Et bilde.")]

    code, lines, _ = run(capsys, "--attach", str(picture), "-p", "hva ser du?")

    assert code == 0 and lines[-1]["text"] == "Et bilde."
    blocks = fake.requests[0]["messages"][-1]["content"]
    assert any(block["type"] == "image" for block in blocks)


def test_errors_and_bad_arguments(fake, capsys, tmp_path, monkeypatch):
    fake.turns = [[ProviderError("kvoten er brukt opp")]]
    code, lines, _ = run(capsys, "-p", "hei")
    assert code == 1
    assert kinds(lines)[0] == "system" and kinds(lines)[-2:] == ["error", "result"]
    assert lines[-1]["error"] == "kvoten er brukt opp" and lines[-1]["exit_code"] == 1

    code, lines, _ = run(capsys, "-r", "finnes-ikke", "-p", "hei")
    assert code == 1 and kinds(lines) == ["result"]

    code, lines, _ = run(capsys, "--attach", str(tmp_path / "borte.png"), "-p", "hei")
    assert code == 2 and lines[-1]["type"] == "result" and "borte.png" in lines[-1]["error"]

    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    assert main(["--format", "stream-json"]) == 2  # no prompt
    assert "needs a prompt" in capsys.readouterr().err


def test_the_same_stream_through_gary_serve(fake, daemon, capsys, tmp_path):
    picture = tmp_path / "frame.png"
    picture.write_bytes(PNG)
    fake.turns = [
        tool_turn(("t1", "terminal", {"command": "echo fra-daemonen"})),
        text_turn("Svar fra daemonen."),
        text_turn("Andre svar."),
    ]
    assert find_daemon(load_config()) is not None

    code, lines, _ = run(capsys, "-a", "pip", "--attach", str(picture), "-p", "hei")

    assert code == 0
    assert kinds(lines) == [
        "system",
        "usage",
        "tool_use",
        "tool_result",
        "text",
        "usage",
        "result",
    ]
    assert lines[0]["remote"] is True and lines[0]["agent"] == "pip"
    assert "fra-daemonen" in lines[3]["output"]
    assert lines[-1]["text"] == "Svar fra daemonen."
    assert any(b["type"] == "image" for b in fake.requests[0]["messages"][-1]["content"])

    sid = lines[0]["session_id"]
    code, lines, _ = run(capsys, "-r", sid, "-p", "igjen")
    assert code == 0 and lines[0]["session_id"] == sid and lines[-1]["text"] == "Andre svar."


def test_a_skill_through_gary_serve_and_bad_prefaces(fake, daemon, home, capsys):
    import httpx2

    from gary.server.info import TOKEN_FILE

    skill = home / "skills" / "note"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: note\ndescription: Use when noting.\n---\n\nSKRIV KORT.\n", encoding="utf-8"
    )
    fake.turns = [text_turn("Kort.")]

    code, lines, _ = run(capsys, "--skill", "note", "-p", "notat")

    assert code == 0 and lines[0]["remote"] is True
    blocks = fake.requests[0]["messages"][-1]["content"]
    assert "SKRIV KORT." in blocks[0]["text"] and blocks[-1]["text"] == "notat"
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{daemon.port}", headers={"Authorization": f"Bearer {token}"}
    ) as api:
        sid = lines[0]["session_id"]
        assert api.get(f"/v1/sessions/{sid}").json()["title"] == "notat"
        bad = api.post(f"/v1/sessions/{sid}/turns", json={"text": "x", "preface": "nei"})
        assert bad.status_code == 400 and "preface" in bad.json()["error"]


def test_commands_know_their_session(fake, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fake.turns = [
        tool_turn(("t1", "terminal", {"command": "echo sesjon=$GARY_SESSION_ID"})),
        text_turn("Ok."),
    ]

    code, lines, _ = run(capsys, "-p", "hvilken sesjon?")

    assert code == 0
    sid = lines[0]["session_id"]
    assert (
        f"sesjon={sid}" in next(line for line in lines if line["type"] == "tool_result")["output"]
    )


def test_a_stop_ends_the_turn_in_the_daemon_too(fake, daemon, home, capsys):
    """SIGTERM or Ctrl+C (the task is cancelled): a result line with interrupted, exit 130,
    and the daemon's turn is stopped, not left running."""
    import asyncio
    import threading

    import httpx2

    from gary.cli.backend import connect
    from gary.cli.main import chat_parser
    from gary.server.info import TOKEN_FILE

    started = threading.Event()

    async def slow() -> None:
        started.set()
        await asyncio.sleep(30)

    fake.turns = [[slow]]
    args = chat_parser().parse_args(["-p", "vent", "--format", "stream-json"])
    config = load_config()
    backend = connect(config, can_ask=False)

    async def stop_it() -> int:
        task = asyncio.ensure_future(stream_json._main(args, config, backend, "vent"))
        assert await asyncio.to_thread(started.wait, 10)
        task.cancel()
        code = await task
        await backend.aclose()
        return code

    assert asyncio.run(stop_it()) == 130
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[0]["type"] == "system" and lines[-1]["type"] == "result"
    assert lines[-1]["interrupted"] is True and lines[-1]["exit_code"] == 130
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    status = httpx2.get(
        f"http://127.0.0.1:{daemon.port}/v1/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    assert status["running_turns"] == []


def test_plain_print_takes_the_same_flags(fake, home, capsys):
    skill = home / "skills" / "note"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: note\ndescription: Use when noting.\n---\n\nSKRIV KORT.\n", encoding="utf-8"
    )
    fake.turns = [text_turn("Kort.")]

    assert main(["--effort", "max", "--skill", "note", "-p", "notat"]) == 0
    assert capsys.readouterr().out == "Kort.\n"
    assert "SKRIV KORT." in user_text(fake.requests[0])
    store = Store(home / "gary.db")
    try:
        assert store.list_sessions()[0].effort == "max"
    finally:
        store.close()


def test_slash_skill_through_gary_serve(fake, daemon, home):
    import httpx2

    from gary.server.info import TOKEN_FILE

    skill = home / "skills" / "note"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: note\ndescription: Use when noting.\n---\n\nSKRIV KORT.\n", encoding="utf-8"
    )
    fake.turns = [text_turn("Kort.")]
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{daemon.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    ) as api:
        sid = api.post("/v1/sessions", json={}).json()["id"]

        stream = api.post(f"/v1/sessions/{sid}/turns", json={"text": "/note handleliste"}).text

        assert '"type": "skill_loaded"' in stream and '"name": "note"' in stream
        blocks = fake.requests[0]["messages"][-1]["content"]
        assert "SKRIV KORT." in blocks[0]["text"] and blocks[-1]["text"] == "/note handleliste"
        first = api.get(f"/v1/sessions/{sid}?messages=1").json()["messages"][0]
        assert first["meta"] == {"label": "/note handleliste", "skills": ["note"]}

        stream = api.post(f"/v1/sessions/{sid}/turns", json={"text": "/finnesikke"}).text

        assert '"type": "turn_error"' in stream
        assert "There is no command or skill named /finnesikke." in stream
        assert len(fake.requests) == 1
