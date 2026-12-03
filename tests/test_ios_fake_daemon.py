"""The iPhone app's fake gary serve (apps/ios/ci/fake_daemon.py) must answer like the real one
where the app once got it wrong: /v1/models names models without their provider, and the session
routes only take "provider/model". Build 1 sent the bare name and could not change model at all,
while the old fake (which listed "anthropic/..." names) hid that. Also drives a new chat and an
existing one through model and effort the way the app's picker does.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from gary.providers.base import ToolUseStarted
from tests import test_serve as base
from tests.conftest import text_turn, tool_turn
from tests.test_serve import new_session, run_turn

provider = base.provider
daemon = base.daemon
api = base.api

REPO = Path(__file__).resolve().parents[1]
TOKEN = "ci-fake-token"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def fake():
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, str(REPO / "apps/ios/ci/fake_daemon.py"), "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/v1/health", timeout=1)
            break
        except OSError:
            time.sleep(0.05)
    yield base
    proc.terminate()
    proc.wait(5)


def call(base: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method)
    request.add_header("Authorization", f"Bearer {TOKEN}")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


REAL_MODELS = {
    "providers": [
        {
            "name": "claude",
            "access": "subscription",
            "models": [
                "claude-fable-5-2",
                "claude-opus-5-5",
                "claude-sonnet-5-5",
                "claude-haiku-5-5",
            ],
        }
    ],
    "efforts": ["low", "medium", "high", "xhigh", "max"],
    "default_effort": "medium",
}


def test_models_are_in_the_real_daemons_shape(fake):
    status, models = call(fake, "GET", "/v1/models")
    assert status == 200
    assert models == REAL_MODELS


def test_a_bare_model_name_is_refused_like_the_daemon(fake):
    status, answer = call(fake, "POST", "/v1/sessions", {"model": "claude-opus-5-5"})
    assert status == 400
    assert "provider/model" in answer["error"]


def test_a_new_chat_starts_on_the_chosen_model_and_effort(fake):
    status, created = call(
        fake, "POST", "/v1/sessions", {"model": "claude/claude-haiku-5-5", "effort": "xhigh"}
    )
    assert status == 201
    assert created["model"] == "claude/claude-haiku-5-5"
    assert created["effort"] == "xhigh"
    # no messages yet: in no list (the server's rule for empty sessions)
    _, listed = call(fake, "GET", "/v1/sessions?limit=60")
    assert created["id"] not in [s["id"] for s in listed["sessions"]]


def test_an_existing_chat_changes_model_and_effort(fake):
    status, changed = call(
        fake, "POST", "/v1/sessions/s-old/model", {"model": "claude/claude-fable-5-2"}
    )
    assert status == 200 and changed["model"] == "claude/claude-fable-5-2"
    status, changed = call(fake, "POST", "/v1/sessions/s-old/effort", {"effort": "max"})
    assert status == 200 and changed["effort"] == "max"
    status, changed = call(fake, "POST", "/v1/sessions/s-old/effort", {"effort": None})
    assert status == 200 and changed["effort"] is None
    status, answer = call(fake, "POST", "/v1/sessions/s-old/effort", {"effort": "turbo"})
    assert status == 400 and "effort must be one of" in answer["error"]


def test_pins_and_deletes_like_the_daemon(fake):
    _, listed = call(fake, "GET", "/v1/sessions?limit=60")
    assert listed["sessions"][0]["pinned"] is True
    status, _ = call(fake, "DELETE", "/v1/sessions/s-live")
    assert status == 409
    status, answer = call(fake, "POST", "/v1/sessions/s-note/pin", {"pinned": True})
    assert status == 200 and answer["pinned"] is True


def test_serves_a_memory_graph_and_banks(fake):
    _, banks = call(fake, "GET", "/v1/memory/banks")
    assert [b["bank"] for b in banks["banks"]] == ["gary", "merlin"]
    _, graph = call(fake, "GET", "/v1/memory/graph?limit=150")
    assert len(graph["nodes"]) > 50 and graph["edges"]
    assert all(len(edge) == 4 for edge in graph["edges"])
    status, _ = call(fake, "GET", "/v1/memory/graph?bank=nope")
    assert status == 404


# The keys a real gary serve (API 13, `artifacts` from 15) sends, read once from GET /v1/config,
# /v1/learning and /v1/skills/{name}: the iPhone's Settings, Learning and Skills pages decode these.
REAL_CONFIG_KEYS = {
    "artifacts",
    "model",
    "effort",
    "fallback",
    "efforts",
    "approval",
    "memory",
    "mcp_servers",
    "learning",
    "agents",
    "channels",
    "serve",
    "ui",
    "secrets",
    "providers",
    "restart",
    "path",
}
REAL_LEARNING_KEYS = {
    "agent",
    "agents",
    "lessons",
    "cap",
    "log",
    "dreams",
    "dreaming",
    "next_dream",
    "memory",
    "settings",
}


def test_settings_are_in_the_real_daemons_shape(fake):
    _, config = call(fake, "GET", "/v1/config")
    assert set(config) == REAL_CONFIG_KEYS
    assert set(config["memory"]) == {"enabled", "auto_retain", "bank", "running"}
    assert set(config["learning"]) == {"live", "dream", "dream_at", "dream_model"}
    assert set(config["providers"]) == {"list", "subscription", "claude_code_login"}
    assert {"name", "enabled", "allow", "agent", "token", "running", "connected", "bot"} <= set(
        config["channels"][0]
    )
    assert set(config["agents"][0]) == {
        "id",
        "name",
        "colour",
        "model",
        "effort",
        "bank",
        "prompt_text",
    }


def test_settings_change_like_the_daemon(fake):
    status, config = call(fake, "PATCH", "/v1/config", {"memory": {"auto_retain": False}})
    assert (
        status == 200 and config["memory"]["auto_retain"] is False and "memory" in config["restart"]
    )
    status, config = call(fake, "PATCH", "/v1/config", {"model": "opus"})
    assert status == 400
    status, config = call(
        fake, "PATCH", "/v1/config", {"agents": {"ada": {"name": "Ada", "colour": "#5bd68a"}}}
    )
    assert status == 200 and any(a["id"] == "ada" for a in config["agents"])
    _, config = call(fake, "PATCH", "/v1/config", {"agents": {"ada": None}})
    assert not any(a["id"] == "ada" for a in config["agents"])
    status, config = call(fake, "PUT", "/v1/config/secrets/GARY_DISCORD_TOKEN", {"value": "x"})
    assert status == 200 and config["secrets"]["GARY_DISCORD_TOKEN"] is True
    assert next(c for c in config["channels"] if c["name"] == "discord")["token"] is True
    _, config = call(fake, "DELETE", "/v1/config/secrets/GARY_DISCORD_TOKEN")
    assert config["secrets"]["GARY_DISCORD_TOKEN"] is False
    assert "value" not in json.dumps(config["secrets"])


def test_skills_learning_and_jobs(fake):
    _, skills = call(fake, "GET", "/v1/skills")
    assert {"name", "description", "path", "category"} == set(skills["skills"][0])
    _, skill = call(fake, "GET", "/v1/skills/coolify")
    assert {"meta", "body", "files"} <= set(skill)
    _, learning = call(fake, "GET", "/v1/learning")
    assert set(learning) == REAL_LEARNING_KEYS
    _, learning = call(fake, "PATCH", "/v1/learning/lessons/3", {"status": "retired"})
    assert next(x for x in learning["lessons"] if x["id"] == 3)["status"] == "retired"
    status, made = call(
        fake,
        "POST",
        "/v1/jobs",
        {"name": "N", "schedule": "0 7 * * *", "prompt": "p", "model": None, "cwd": ""},
    )
    assert status == 201
    _, changed = call(fake, "PATCH", f"/v1/jobs/{made['id']}", {"schedule": "0 8 * * *"})
    assert changed["schedule"] == "0 8 * * *"
    status, _ = call(fake, "DELETE", f"/v1/jobs/{made['id']}")
    assert status == 200
    _, usage = call(fake, "GET", "/v1/usage?days=31")
    assert usage["month_daily"] and usage["month"]["total_tokens"] > 0


def fake_stream(base_url: str, session_id: str, text: str) -> list[dict]:
    request = urllib.request.Request(
        f"{base_url}/v1/sessions/{session_id}/turns",
        data=json.dumps({"text": text}).encode(),
        method="POST",
    )
    request.add_header("Authorization", f"Bearer {TOKEN}")
    request.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(request, timeout=15) as answer:
        lines = answer.read().decode().splitlines()
    return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]


def test_artifacts_are_in_the_real_daemons_shape(fake, api, provider, daemon):
    """The phone's Artifacts card, sheet and page decode what a real gary serve (API 15) sends;
    the fake must send the same keys on every route and event the app reads."""
    session_id = new_session(api)
    provider.turns = [
        [
            ToolUseStarted("a1", "artifact"),
            *tool_turn(
                (
                    "a1",
                    "artifact",
                    {"action": "create", "title": "Timer", "kind": "html", "content": "<p>1</p>"},
                )
            ),
        ],
        text_turn("Made it."),
    ]
    real_events = run_turn(api, session_id, "make a page")
    real_id = api.get("/v1/artifacts").json()["artifacts"][0]["id"]
    provider.turns = [
        tool_turn(("a2", "artifact", {"action": "update", "id": real_id, "content": "<p>2</p>"})),
        text_turn("Changed."),
    ]
    run_turn(api, session_id, "change it")

    real_list = api.get("/v1/artifacts").json()
    _, fake_list = call(fake, "GET", "/v1/artifacts")
    assert set(fake_list) == set(real_list) == {"artifacts", "total"}
    assert set(fake_list["artifacts"][0]) == set(real_list["artifacts"][0])

    real_one = api.get(f"/v1/artifacts/{real_id}", params={"version": 1}).json()
    _, fake_one = call(fake, "GET", "/v1/artifacts/art-52a5a17a?version=1")
    assert set(fake_one) == set(real_one)
    assert set(fake_one["history"][0]) == set(real_one["history"][0])
    assert fake_one["shown"] == real_one["shown"] == 1
    assert fake_one["version"] == real_one["version"] == 2

    real_pin = api.patch(f"/v1/artifacts/{real_id}", json={"pinned": True}).json()
    _, fake_pin = call(fake, "PATCH", "/v1/artifacts/art-4b42b441", {"pinned": True})
    assert set(fake_pin) == set(real_pin) and fake_pin["pinned"] is True
    status, _ = call(fake, "PATCH", "/v1/artifacts/art-4b42b441", {"kind": "svg"})
    assert status == 400 == api.patch(f"/v1/artifacts/{real_id}", json={"kind": "svg"}).status_code
    status, answer = call(fake, "GET", "/v1/artifacts/art-none")
    assert status == 404 and answer == api.get("/v1/artifacts/art-none").json()

    # the signed raw link opens without the token, with the same sandbox
    raw = urllib.request.urlopen(fake + fake_list["artifacts"][0]["raw"], timeout=5)
    real_raw = api.get(real_list["artifacts"][0]["raw"])
    assert raw.headers["content-security-policy"] == real_raw.headers["content-security-policy"]
    forged = fake_list["artifacts"][0]["raw"].split("sig=")[0] + "sig=0"
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(fake + forged, timeout=5)
    assert refused.value.code == 403

    # a live turn: the card says writing (tool_writing), then tool_finished carries `artifact`
    _, created = call(fake, "POST", "/v1/sessions", {})
    fake_events = fake_stream(fake, created["id"], "make me a page")
    for kind in ("tool_writing", "tool_started", "tool_finished"):
        real = next(e for e in real_events if e["type"] == kind)
        made = next(e for e in fake_events if e["type"] == kind)
        assert set(made) == set(real), kind
    real_made = next(e for e in real_events if e["type"] == "tool_finished")["artifact"]
    fake_made = next(e for e in fake_events if e["type"] == "tool_finished")["artifact"]
    assert set(fake_made) == set(real_made)

    real_deleted = api.delete(f"/v1/artifacts/{real_id}").json()
    _, fake_deleted = call(fake, "DELETE", f"/v1/artifacts/{fake_made['id']}")
    assert set(fake_deleted) == set(real_deleted) == {"deleted"}
    _, status = call(fake, "GET", "/v1/status")
    assert "artifacts" in status and "artifacts" in api.get("/v1/status").json()
    _, health = call(fake, "GET", "/v1/health")
    # the fake may lag the real daemon by the levels the iPhone app does not draw yet (API 20,
    # review cards and next-step buttons, comes to the app and its fake in phase 2)
    assert 15 <= health["api"] <= api.get("/v1/health").json()["api"]


def test_the_artifact_chat_is_stored_like_the_daemon_stores_it(fake):
    _, chat = call(fake, "GET", "/v1/sessions/s-art?messages=1")
    calls = [
        block
        for message in chat["messages"]
        for block in message["content"]
        if block.get("type") == "tool_use"
    ]
    assert [c["name"] for c in calls] == ["artifact"] * 4
    assert {"type", "id", "name", "input", "summary"} == set(calls[0])
    assert calls[0]["summary"] == "create html: Focus timer"
    assert calls[2]["summary"] == "create python: SQLite backup"
    results = [
        block["content"]
        for message in chat["messages"]
        for block in message["content"]
        if block.get("type") == "tool_result"
    ]
    assert results[0].startswith('Created artifact art-52a5a17a v1: "Focus timer" (html, ')
    assert results[-1].startswith('Updated artifact art-52a5a17a v2: "Focus timer" (html, ')
