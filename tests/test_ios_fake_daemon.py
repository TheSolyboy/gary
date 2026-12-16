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

import httpx2
import pytest

from gary.agent.events import from_wire, to_wire
from gary.providers.base import ToolUseStarted
from gary.server.info import TOKEN_FILE
from tests import test_review as reviewing
from tests import test_serve as base
from tests import test_voice as voicing
from tests.conftest import text_turn, tool_turn
from tests.test_serve import new_session, run_turn

provider = base.provider
daemon = base.daemon
api = base.api
eleven = voicing.eleven

REPO = Path(__file__).resolve().parents[1]
TOKEN = "ci-fake-token"


# `fast` (API 29) is what a voice model left empty talks on for each provider that is set up, so it
# follows the daemon's providers. The fake has the owner's kind of Gary (claude on the
# subscription, Haiku its fast model); `voice_api` below is a real gary serve set up the same way
# and is compared with every key. The other daemons here run on the test provider (fake/fake-1,
# no fast model), so those comparisons leave out `fast` alone.
def but_fast(voice: dict) -> dict:
    """`voice` without what depends on the home: the fast model of its provider and the names
    (agents, MCP servers) it sends as key terms. The voice test's daemon is set up like the fake
    and compares those too."""
    return {key: value for key, value in voice.items() if key not in ("fast", "auto_terms")}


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
    # (what Auto picks from is a test of its own below)
    assert {k: v for k, v in models.items() if k != "auto"} == REAL_MODELS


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


# The keys a real gary serve (API 13, `artifacts` from 15, `review` and `suggestions` from 20,
# `appearance` and `themes` from 24, `voice` from 25) sends, read once from GET /v1/config,
# /v1/learning and /v1/skills/{name}: the iPhone's Settings, Learning and Skills pages decode these.
REAL_CONFIG_KEYS = {
    "auto",
    "appearance",
    "themes",
    "voice",
    "artifacts",
    "review",
    "titles",
    "suggestions",
    "compression",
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
        "auto",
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


def fake_stream(base_url: str, session_id: str, text: str, **body: str) -> list[dict]:
    request = urllib.request.Request(
        f"{base_url}/v1/sessions/{session_id}/turns",
        data=json.dumps({"text": text, **body}).encode(),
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
        # `replay` marks events the stream had before the client attached: timing, not shape
        assert set(made) - {"replay"} == set(real) - {"replay"}, kind
    real_made = next(e for e in real_events if e["type"] == "tool_finished")["artifact"]
    fake_made = next(e for e in fake_events if e["type"] == "tool_finished")["artifact"]
    assert set(fake_made) == set(real_made)

    real_deleted = api.delete(f"/v1/artifacts/{real_id}").json()
    _, fake_deleted = call(fake, "DELETE", f"/v1/artifacts/{fake_made['id']}")
    assert set(fake_deleted) == set(real_deleted) == {"deleted"}
    _, status = call(fake, "GET", "/v1/status")
    assert "artifacts" in status and "artifacts" in api.get("/v1/status").json()
    _, health = call(fake, "GET", "/v1/health")
    # the fake speaks the real daemon's level
    assert health["api"] == api.get("/v1/health").json()["api"]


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


# --- review after build and next steps (API 20) ----------------------------------------------


def test_review_and_suggestions_settings_are_the_real_daemons(fake, api):
    _, config = call(fake, "GET", "/v1/config")
    real = api.get("/v1/config").json()
    assert set(config["review"]) == set(real["review"]) == {"enabled", "max_rounds", "model"}
    assert set(config["suggestions"]) == set(real["suggestions"]) == {"enabled"}
    status, changed = call(fake, "PATCH", "/v1/config", {"review": {"max_rounds": 3, "model": ""}})
    assert status == 200 and changed["review"]["max_rounds"] == 3
    assert "review" not in changed["restart"]
    # refused like the daemon refuses them
    for bad in (
        {"review": {"max_rounds": 0}},
        {"review": {"max_rounds": 2.0}},
        {"review": {"model": "opus"}},
        {"review": {"turbo": True}},
        {"suggestions": {"max_rounds": 2}},
    ):
        status, answer = call(fake, "PATCH", "/v1/config", bad)
        assert status == 400 == api.patch("/v1/config", json=bad).status_code, bad
        assert answer["error"]


def test_the_review_events_are_the_real_ones(fake):
    """Every event of the fake's review turn reads back into the daemon's own event and out
    again unchanged: no key the real one lacks, none it has missing."""
    _, created = call(fake, "POST", "/v1/sessions", {})
    events = fake_stream(fake, created["id"], "add coupon codes")
    kinds = [e["type"] for e in events]
    assert kinds.count("review_started") == 2 and kinds.count("review_finished") == 2
    assert kinds.index("suggestions") < kinds.index("turn_done")
    for event in events:
        if event["type"] in ("review_started", "review_finished", "suggestions"):
            assert to_wire(from_wire(event)) == event, event["type"]


async def test_the_stored_review_is_shaped_like_the_daemons(fake, config, store, tmp_path):
    """s-review's messages carry the meta a real reviewed turn leaves (gary/agent/loop.py)."""
    repo = reviewing._repo(tmp_path / "repo")
    target = repo / "calc.py"
    provider = reviewing._provider(
        [
            reviewing._write("w1", target, "def add(a, b):\n    return a - b\n"),
            text_turn("Done."),
            reviewing._write("w2", target, "def add(a, b):\n    return b + a\n"),
            text_turn("Fixed add."),
        ],
        [reviewing._verdict(reviewing.BLOCKER, reviewing.NIT), reviewing._verdict()],
    )
    agent = reviewing._agent(config, store, provider)
    session = store.create_session(model=reviewing.FAKE_MODEL, cwd=str(repo))
    await reviewing._turn(agent, session.id, "PARENT make add", repo)
    real = store.messages(session.id)
    _, chat = call(fake, "GET", "/v1/sessions/s-review?messages=1")
    fake_messages = chat["messages"]

    def metas(messages: list[dict], key: str) -> list[dict]:
        return [m["meta"] for m in messages if key in m.get("meta", {})]

    real_rounds = [r for m in metas(real, "reviews") for r in m["reviews"]]
    fake_rounds = [r for m in metas(fake_messages, "reviews") for r in m["reviews"]]
    assert [(r["round"], r["verdict"], r["fixing"]) for r in fake_rounds] == [
        (r["round"], r["verdict"], r["fixing"]) for r in real_rounds
    ]
    assert all(set(f) == set(r) for f, r in zip(fake_rounds, real_rounds, strict=True))
    assert set(fake_rounds[0]["findings"][0]) == set(real_rounds[0]["findings"][0])
    real_auto, fake_auto = metas(real, "auto"), metas(fake_messages, "auto")
    assert len(fake_auto) == len(real_auto) == 1 and set(fake_auto[0]) == set(real_auto[0])
    auto_text = next(m for m in fake_messages if "auto" in m.get("meta", {}))["content"][0]["text"]
    assert auto_text.startswith("[Review] An independent reviewer checked your change (round 1)")
    # the reviews sit on the answers, the next steps on the last one only
    assert all(m["role"] == "assistant" for m in fake_messages if "reviews" in m.get("meta", {}))
    assert "suggestions" in fake_messages[-1]["meta"]
    assert [m for m in fake_messages[:-1] if "suggestions" in m.get("meta", {})] == []


def test_a_tapped_step_is_taken_and_stored_like_the_daemon(fake, api, provider):
    steps = [{"label": "Run quality gate", "prompt": "the parser", "action": "quality_gate"}]
    provider.turns = [
        tool_turn(("s1", "suggest", {"steps": steps})),
        text_turn("Fixed the parser."),
        text_turn("All four gates pass."),
    ]
    session_id = new_session(api)
    run_turn(api, session_id, "fix the parser")
    run_turn(api, session_id, "the parser", label="Run quality gate", action="quality_gate")
    real = api.get(f"/v1/sessions/{session_id}?messages=1").json()["messages"]
    real_steps = next(m for m in real if "suggestions" in m.get("meta", {}))["meta"]["suggestions"]

    _, created = call(fake, "POST", "/v1/sessions", {})
    events = fake_stream(
        fake, created["id"], "the parser", label="Run quality gate", action="quality_gate"
    )
    assert events[-2:] == [{"type": "turn_done", "stop_reason": "end_turn"}, {"type": "stream_end"}]
    _, chat = call(fake, "GET", f"/v1/sessions/{created['id']}?messages=1")
    tapped = chat["messages"][0]
    real_tapped = next(m for m in real if "label" in m.get("meta", {}))
    assert tapped["meta"] == real_tapped["meta"] == {"label": "Run quality gate"}
    assert tapped["content"][0]["text"].startswith("Run the quality gate on what was just changed")
    assert tapped["content"][0]["text"].endswith("What to gate: the parser")
    assert real_tapped["content"][-1]["text"].endswith("What to gate: the parser")
    assert chat["title"] == "Run quality gate"
    fake_steps = chat["messages"][-1]["meta"]["suggestions"]
    assert set(fake_steps[0]) == set(real_steps[0]) == {"label", "prompt", "action"}

    # refused like the daemon refuses them
    for body in (
        {"text": "x", "action": "quality_gate"},
        {"text": "x", "label": ""},
        {"text": "x", "label": "y" * 41},
        {"text": "x", "label": "Deploy", "action": "deploy"},
    ):
        status, answer = call(fake, "POST", f"/v1/sessions/{created['id']}/turns", body)
        real_status = api.post(f"/v1/sessions/{session_id}/turns", json=body).status_code
        assert status == 400 == real_status, body
        assert answer["error"]


# --- themes (API 24) ------------------------------------------------------------------------------

# An installed marketplace theme and a marketplace entry, as a real gary serve answers them
# (captured with tests/fake_themes.py standing in for GitHub and the website: see fake_themes.json).
REAL_INSTALLED_KEYS = {"id", "source", "theme", "repo", "path", "sha", "installed_at"}
# a package (a stylesheet or pictures) also has `rev` (API 27)
REAL_PACKAGE_KEYS = REAL_INSTALLED_KEYS | {"rev"}
REAL_MARKET_KEYS = {
    "has_css",
    "id",
    "repo",
    "path",
    "sha",
    "url",
    "name",
    "author",
    "description",
    "version",
    "theme",
    "installs",
    "created_at",
    "updated_at",
    "installed",
    "update",
}


def test_themes_are_the_real_daemons(fake, api, home):
    """The iPhone's Themes page reads what a real gary serve answers: the list, its errors, a file
    theme and a broken one, the settings, and the marketplace switched off."""
    themes = home / "themes"
    themes.mkdir(exist_ok=True)
    (themes / "mine.json").write_text(
        json.dumps(
            {
                "gary_theme": 1,
                "name": "Mine",
                "author": "me",
                "colors": {"bg": "#101820", "accent": "#4fd1c5", "text": "#e8f0f2"},
            }
        )
    )
    (themes / "broken.json").write_text(
        json.dumps(
            {
                "gary_theme": 1,
                "name": "Broken",
                "author": "me",
                "colors": {"bg": "#000000", "accent": "#f2902b", "text": "#050505"},
            }
        )
    )
    real = api.get("/v1/themes").json()
    _, faked = call(fake, "GET", "/v1/themes")
    assert set(faked) == set(real) == {"active", "schema", "themes"}
    assert faked["schema"] == real["schema"] == 2 and faked["active"] == real["active"] == "gary"
    by_id = {e["id"]: e for e in real["themes"]}
    fake_by_id = {e["id"]: e for e in faked["themes"]}
    # Gary's own, exactly
    assert fake_by_id["gary"] == by_id["gary"]
    assert faked["themes"][0]["id"] == real["themes"][0]["id"] == "gary"
    # a file theme, and a stored one that no longer passes (no theme, the first problem)
    assert set(fake_by_id["file/mine"]) == set(by_id["file/mine"]) == {"id", "source", "theme"}
    assert fake_by_id["file/mine"]["theme"] == by_id["file/mine"]["theme"]
    assert fake_by_id["file/broken"] == by_id["file/broken"]
    assert set(fake_by_id["gary-themes/paper"]) == REAL_INSTALLED_KEYS
    blueprint = fake_by_id["gary-themes/blueprint"]
    assert set(blueprint) == REAL_PACKAGE_KEYS and len(blueprint["rev"]) == 16
    assert (
        blueprint["theme"]["gary_theme"] == 2
        and blueprint["theme"]["background"]["image"] == "sheet.webp"
    )
    # the same refusals, in the same words
    for method, path, body in (
        ("PUT", "/v1/themes/active", {"id": "nope/nope"}),
        ("PUT", "/v1/themes/active", {"id": "file/broken"}),
        ("POST", "/v1/themes/install", {"id": "bad id"}),
        ("POST", "/v1/themes/install", {"id": "gary-themes/paper", "sha": "xyz"}),
        ("DELETE", "/v1/themes/gary", None),
        ("DELETE", "/v1/themes/nope%2Fnope", None),
    ):
        status, answer = call(fake, method, path, body)
        real_answer = api.request(method, path, json=body)
        assert (status, answer) == (real_answer.status_code, real_answer.json()), (method, path)
    # a file theme is used and removed like the real one
    real_used = api.put("/v1/themes/active", json={"id": "file/mine"}).json()
    status, fake_used = call(fake, "PUT", "/v1/themes/active", {"id": "file/mine"})
    assert status == 200 and fake_used["active"] == real_used["active"] == "file/mine"
    real_gone = api.delete("/v1/themes/file%2Fmine").json()
    _, fake_gone = call(fake, "DELETE", "/v1/themes/file%2Fmine")
    assert set(fake_gone) == set(real_gone) == {"active", "schema", "themes", "deleted"}
    assert fake_gone["active"] == real_gone["active"] == "gary"
    assert fake_gone["deleted"] == real_gone["deleted"] == "file/mine"
    # the settings: what the theme is and whether the marketplace is on
    real_config = api.get("/v1/config").json()
    _, fake_config = call(fake, "GET", "/v1/config")
    for key in ("appearance", "themes"):
        assert set(fake_config[key]) == set(real_config[key]), key
    assert but_fast(fake_config["voice"]) == but_fast(real_config["voice"])
    # the marketplace switched off answers the same, without asking the website
    assert api.patch("/v1/config", json={"themes": {"market": ""}}).status_code == 200
    _, off = call(fake, "PATCH", "/v1/config", {"themes": {"market": ""}})
    assert off["themes"] == {"market": ""}
    _, fake_off = call(fake, "GET", "/v1/themes/market?sort=new")
    assert (
        fake_off
        == api.get("/v1/themes/market", params={"sort": "new"}).json()
        == {"themes": [], "off": True}
    )
    call(fake, "PATCH", "/v1/config", {"themes": {"market": "https://gary-agent.space"}})
    real_voice = but_fast(api.get("/v1/voice").json())
    status, fake_voice = call(fake, "GET", "/v1/voice")
    assert (status, but_fast(fake_voice)) == (200, real_voice)


FILES = REPO / "apps/ios/ci/fake_theme_files/gary-themes~blueprint"


def raw_get(base: str, path: str, token: str = TOKEN) -> tuple[int, dict[str, str], bytes]:
    """GET as it comes: the status, the headers (lower case) and the body."""
    request = urllib.request.Request(base + path)
    request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, {k.lower(): v for k, v in answer.headers.items()}, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, {k.lower(): v for k, v in error.headers.items()}, error.read()


def test_a_themes_files_come_like_the_daemons(fake, api, home):
    """GET /v1/themes/asset: the fake serves Blueprint's files as a real gary serve serves the same
    package (here a folder theme made of the same files): the bytes, the headers, every refusal."""
    folder = home / "themes" / "blueprint"
    folder.mkdir(parents=True)
    _, listed = call(fake, "GET", "/v1/themes")
    theme = next(e for e in listed["themes"] if e["id"] == "gary-themes/blueprint")["theme"]
    # the daemon's full theme is a valid file again without `scheme`, which it works out itself
    (folder / "gary-theme.json").write_text(
        json.dumps({k: v for k, v in theme.items() if k != "scheme"})
    )
    for name in ("sheet.webp", "theme.css"):
        (folder / name).write_bytes((FILES / name).read_bytes())
    real_list = api.get("/v1/themes").json()
    real_entry = next(e for e in real_list["themes"] if e["id"] == "file/blueprint")
    assert real_entry.get("problem") is None and len(real_entry["rev"]) == 16
    real_base = str(api.base_url).rstrip("/")
    real_token = api.headers["Authorization"].removeprefix("Bearer ")
    for name in ("sheet.webp", "theme.css"):
        status, headers, body = raw_get(
            fake, f"/v1/themes/asset?id=gary-themes%2Fblueprint&name={name}"
        )
        r_status, r_headers, r_body = raw_get(
            real_base, f"/v1/themes/asset?id=file%2Fblueprint&name={name}", real_token
        )
        assert (status, body) == (r_status, r_body) == (200, (FILES / name).read_bytes())
        for key in (
            "content-type",
            "content-security-policy",
            "x-content-type-options",
            "cache-control",
        ):
            assert headers[key] == r_headers[key], key
    for fake_query, real_query in (
        ("id=gary-themes%2Fblueprint", "id=file%2Fblueprint"),
        ("name=sheet.webp", "name=sheet.webp"),
        ("id=bad%20id&name=sheet.webp", "id=bad%20id&name=sheet.webp"),
        ("id=nope%2Fnope&name=sheet.webp", "id=nope%2Fnope&name=sheet.webp"),
        (
            "id=gary-themes%2Fblueprint&name=gary-theme.json",
            "id=file%2Fblueprint&name=gary-theme.json",
        ),
        ("id=gary-themes%2Fblueprint&name=..%2F..%2Fx", "id=file%2Fblueprint&name=..%2F..%2Fx"),
        ("id=gary-themes%2Fblueprint&name=other.png", "id=file%2Fblueprint&name=other.png"),
        ("id=gary-themes%2Fpaper&name=bg.png", "id=file%2Fmine&name=bg.png"),
        ("id=gary&name=bg.png", "id=gary&name=bg.png"),
    ):
        status, _, body = raw_get(fake, f"/v1/themes/asset?{fake_query}")
        r_status, _, r_body = raw_get(real_base, f"/v1/themes/asset?{real_query}", real_token)
        assert (status, json.loads(body)) == (r_status, json.loads(r_body)), fake_query
    assert (
        raw_get(fake, "/v1/themes/asset?id=gary-themes%2Fblueprint&name=sheet.webp", "nope")[0]
        == 401
    )


def test_the_marketplace_and_installs_answer_like_the_daemon(fake):
    _, market = call(fake, "GET", "/v1/themes/market?sort=new")
    assert set(market) == {"themes", "total"}
    assert market["total"] == len(market["themes"]) >= 6
    assert all(set(t) == REAL_MARKET_KEYS for t in market["themes"])
    paper = next(t for t in market["themes"] if t["id"] == "gary-themes/paper")
    # the packages: Folio restyles the layout (a stylesheet), Blueprint too, with a picture
    by_id = {t["id"]: t for t in market["themes"]}
    assert by_id["gary-themes/folio"]["has_css"] and by_id["gary-themes/blueprint"]["has_css"]
    assert not paper["has_css"]
    assert (
        by_id["gary-themes/blueprint"]["installed"] and not by_id["gary-themes/blueprint"]["update"]
    )
    # installed at another commit than the website lists now: an update
    assert paper["installed"] and paper["update"]
    _, top = call(fake, "GET", "/v1/themes/market?sort=top")
    assert [t["installs"] for t in top["themes"]] == sorted(
        (t["installs"] for t in top["themes"]), reverse=True
    )
    _, found = call(fake, "GET", "/v1/themes/market?sort=new&q=violet")
    assert [t["id"] for t in found["themes"]] == ["gary-themes/violet-hour"]
    # an install that fails the checks carries the checker's list
    status, refused = call(fake, "POST", "/v1/themes/install", {"id": "someone/low-ink"})
    assert status == 422 and set(refused) == {"error", "errors"} and len(refused["errors"]) == 2
    status, missing = call(fake, "POST", "/v1/themes/install", {"id": "someone/nothing"})
    assert status == 404 and set(missing) == {"error"}
    # install, use, update to the listed commit, remove
    status, made = call(fake, "POST", "/v1/themes/install", {"id": "gary-themes/ink"})
    assert status == 200 and set(made) == {"theme"} and set(made["theme"]) == REAL_INSTALLED_KEYS
    _, listed = call(fake, "GET", "/v1/themes")
    assert [e["source"] for e in listed["themes"]] == sorted(
        (e["source"] for e in listed["themes"]), key=["builtin", "market", "file"].index
    )
    _, used = call(fake, "PUT", "/v1/themes/active", {"id": "gary-themes/ink"})
    assert used["active"] == "gary-themes/ink"
    _, config = call(fake, "GET", "/v1/config")
    assert config["appearance"] == {"theme": "gary-themes/ink"}
    status, _ = call(
        fake, "POST", "/v1/themes/install", {"id": "gary-themes/paper", "sha": paper["sha"]}
    )
    _, after = call(fake, "GET", "/v1/themes/market?sort=new")
    assert not next(t for t in after["themes"] if t["id"] == "gary-themes/paper")["update"]
    _, gone = call(fake, "DELETE", "/v1/themes/gary-themes%2Fink")
    assert gone["active"] == "gary" and gone["deleted"] == "gary-themes/ink"
    # the website down: 502 with the list from before, as the daemon answers it
    call(fake, "POST", "/v1/_fake", {"market": "down"})
    status, stale = call(fake, "GET", "/v1/themes/market?sort=new")
    call(fake, "POST", "/v1/_fake", {"market": "up"})
    assert status == 502 and stale["stale"] is True and stale["error"] and stale["themes"]


# The owner's kind of Gary, as the fake has it: claude (here the test provider) with its models, so
# `fast` is Haiku for claude, as on the fake
CLAUDE_CONFIG = (
    base.CONFIG.replace(
        'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\n',
        'model = "claude/claude-opus-5-5"\n[providers.claude]\ntype = "fake"\nmodels = '
        + json.dumps(REAL_MODELS["providers"][0]["models"])
        + "\n",
    )
    # the fake's agents and MCP servers: the names its voice sends as key terms (API 31)
    + '[agents.gary]\nname = "Gary"\n[agents.merlin]\nname = "Merlin"\n'
    + '[mcp_servers.codemagic]\nurl = "http://127.0.0.1:9/mcp"\n'
    + '[mcp_servers.laptop]\nurl = "http://127.0.0.1:9/mcp"\n'
)


@pytest.fixture
def voice_api(provider, home, eleven, monkeypatch):
    """A real gary serve with the fake ElevenLabs behind it (tests/test_voice.py's), on the
    claude provider like the fake."""
    assert CLAUDE_CONFIG != base.CONFIG
    (home / "config.toml").write_text(CLAUDE_CONFIG, encoding="utf-8")
    running = base.Daemon().start()
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{running.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    ) as client:
        yield client
    running.close()


def raw(base: str, path: str, body: bytes, content_type: str) -> tuple[int, str, bytes]:
    """POST bytes to the fake; the status, the content type and the body as they come."""
    request = urllib.request.Request(base + path, data=body, method="POST")
    request.add_header("Authorization", f"Bearer {TOKEN}")
    request.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.headers.get("content-type", ""), answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("content-type", ""), error.read()


def test_voice_is_the_real_daemons(fake, voice_api):
    """Voice mode on the phone reads what a real gary serve answers with ElevenLabs behind it:
    switched off, on without a key, on; the voices, the credits, a recording, a clip, and the
    refusals in the same words."""
    api = voice_api
    try:
        # off, as a fresh gary serve has it
        assert call(fake, "GET", "/v1/voice") == (
            200,
            api.get("/v1/voice").json(),
        )
        for path in ("/v1/voice/voices", "/v1/voice/usage", "/v1/voice/models"):
            real = api.get(path)
            assert call(fake, "GET", path) == (real.status_code, real.json()), path
        assert api.get("/v1/voice").json()["fast"] == {"claude": "claude/claude-haiku-5-5"}
        # on, without a key
        assert api.patch("/v1/config", json={"voice": {"enabled": True}}).status_code == 200
        call(fake, "POST", "/v1/_fake", {"voice": "nokey"})
        assert call(fake, "GET", "/v1/voice") == (
            200,
            api.get("/v1/voice").json(),
        )
        real = api.get("/v1/voice/voices")
        assert call(fake, "GET", "/v1/voice/voices") == (real.status_code, real.json())
        # on, with a key
        voicing.switch_on(api)
        call(fake, "POST", "/v1/_fake", {"voice": "on"})
        assert call(fake, "GET", "/v1/voice") == (
            200,
            api.get("/v1/voice").json(),
        )
        for path in (
            "/v1/voice/voices",
            "/v1/voice/usage",
            "/v1/voice/models",
            "/v1/voice/voices?language=no",
        ):
            assert call(fake, "GET", path) == (200, api.get(path).json()), path
        _, fake_config = call(fake, "GET", "/v1/config")
        real_config = api.get("/v1/config").json()
        assert fake_config["voice"] == real_config["voice"]
        assert fake_config["secrets"]["ELEVENLABS_API_KEY"] is True
        assert real_config["secrets"]["ELEVENLABS_API_KEY"] is True
        # what Settings > Voice changes
        for body in ({"voice": {"language": "no"}}, {"voice": {"voice": "voice01"}}):
            _, faked = call(fake, "PATCH", "/v1/config", body)
            real_voice = api.patch("/v1/config", json=body).json()["voice"]
            assert faked["voice"] == real_voice
        # the spoken turn's own model and effort, and "Voice may only read" (API 28): what is
        # written, what clears it, and every refusal in the daemon's words
        for body in (
            {"voice": {"model": "claude/claude-haiku-5-5", "effort": "low"}},
            {"voice": {"read_only": False}},
            {
                "voice": {
                    "model": "  claude/claude-sonnet-5-5 ",
                    "effort": "high",
                    "read_only": True,
                }
            },
            {"voice": {"model": None, "effort": ""}},
            {"voice": {"model": "", "effort": None}},
            # API 29: "chat" is the chat's own, "" a fast model by itself; the trace switch; the
            # speech model
            {"voice": {"model": "chat"}},
            {"voice": {"model": ""}},
            {"voice": {"trace": False}},
            {"voice": {"trace": True, "tts_model": "eleven_multilingual_v2"}},
            {"voice": {"tts_model": "eleven_flash_v2_5"}},
            # API 31: his key terms, kept recordings, the speech to text model
            {"voice": {"key_terms": ["  Haugesund ", "Karmøy bru"]}},
            {"voice": {"keep_clips": True, "stt_model": "scribe_v3"}},
            {"voice": {"keep_clips": False, "stt_model": "scribe_v2", "key_terms": []}},
        ):
            fake_status, faked = call(fake, "PATCH", "/v1/config", body)
            real = api.patch("/v1/config", json=body)
            assert fake_status == real.status_code == 200, body
            assert faked["voice"] == real.json()["voice"], body
            real_voice = api.get("/v1/voice").json()
            assert call(fake, "GET", "/v1/voice") == (200, real_voice), body
        for body in (
            {"voice": {"model": "haiku"}},
            {"voice": {"effort": "turbo"}},
            {"voice": {"read_only": "yes"}},
            {"voice": {"enabled": 1}},
            {"voice": {"model": 5}},
            {"voice": {"nothing": True}},
            {"voice": {}},
            {"voice": {"trace": "yes"}},
            {"voice": {"keep_clips": "yes"}},
            {"voice": {"key_terms": "Haugesund"}},
            {"voice": {"key_terms": ["a {b}"]}},
            {"voice": {"key_terms": ["one two three four five six"]}},
            {"voice": {"key_terms": [""]}},
        ):
            fake_status, faked = call(fake, "PATCH", "/v1/config", body)
            real = api.patch("/v1/config", json=body)
            assert fake_status == real.status_code == 400, body
            assert faked == real.json(), body
        # a recording, and one in a format the daemon does not read
        clip = b"RIFF....WAVEfmt " + bytes(4000)
        status, _, heard = raw(fake, "/v1/voice/transcribe", clip, "audio/wav")
        real = api.post("/v1/voice/transcribe", content=clip, headers={"Content-Type": "audio/wav"})
        assert status == real.status_code == 200
        assert set(json.loads(heard)) == set(real.json()) == {"text", "language", "ms"}
        # API 29: the language is a short code ("no", not ElevenLabs' "nor")
        assert real.json()["language"] == "no"
        assert json.loads(heard)["language"] == "en"
        status, _, refused = raw(fake, "/v1/voice/transcribe", clip, "audio/flac")
        real = api.post(
            "/v1/voice/transcribe", content=clip, headers={"Content-Type": "audio/flac"}
        )
        assert (status, json.loads(refused)) == (real.status_code, real.json())
        # a clip of speech, and text that is empty or too long; a language he was heard in is
        # checked only when none is set in Settings (it wins), so it is cleared first
        call(fake, "PATCH", "/v1/config", {"voice": {"language": ""}})
        assert api.patch("/v1/config", json={"voice": {"language": ""}}).status_code == 200
        said = json.dumps({"text": "Hello there."}).encode()
        status, kind, audio = raw(fake, "/v1/voice/speak", said, "application/json")
        real = api.post("/v1/voice/speak", json={"text": "Hello there."})
        assert status == real.status_code == 200
        assert kind == real.headers["content-type"] == "audio/mpeg"
        assert audio[:3] == real.content[:3] == b"ID3"
        for body in ({"text": ""}, {"text": "x" * 3001}, {"text": "Hei.", "language": "klingon"}):
            status, _, refused = raw(
                fake, "/v1/voice/speak", json.dumps(body).encode(), "application/json"
            )
            real = api.post("/v1/voice/speak", json=body)
            assert (status, json.loads(refused)) == (real.status_code, real.json()), body
        # in the language he was heard in (API 29)
        said = json.dumps({"text": "Hei der.", "language": "no"}).encode()
        status, kind, _ = raw(fake, "/v1/voice/speak", said, "application/json")
        real = api.post("/v1/voice/speak", json={"text": "Hei der.", "language": "no"})
        assert (
            (status, kind)
            == (real.status_code, real.headers["content-type"])
            == (200, "audio/mpeg")
        )
        # a spoken turn's language, refused in the same words
        session_id = new_session(api)
        _, created = call(fake, "POST", "/v1/sessions", {})
        body = {"text": "Hallo?", "voice": True, "language": "klingon"}
        status, refused = call(fake, "POST", f"/v1/sessions/{created['id']}/turns", body)
        real = api.post(f"/v1/sessions/{session_id}/turns", json=body)
        assert (
            (status, refused)
            == (real.status_code, real.json())
            == (
                400,
                {"error": "language is a short code such as en or no"},
            )
        )
        # the trace (API 29): kept, refused, the word keys dropped, off when switched off
        for body in (
            {"id": "ios-trace-1", "client": "ios", "events": [{"t": 1, "kind": "open"}]},
            {
                "id": "ios-trace-1",
                "client": "ios",
                "events": [
                    {
                        "t": 2,
                        "kind": "phase",
                        "from": "listening",
                        "text": "his words",
                        "db": -31.2,
                    },
                    {"t": 3, "kind": "Bad Kind"},
                    {"kind": "no_time"},
                ],
            },
            {"id": "a b", "client": "ios", "events": []},
            {"id": "ios-trace-1", "client": "Not Ours!", "events": []},
            {"id": "ios-trace-1", "client": "ios", "events": [{}] * 201},
            ["not", "an", "object"],
        ):
            assert call(fake, "POST", "/v1/voice/trace", body) == (
                (real := api.post("/v1/voice/trace", json=body)).status_code,
                real.json(),
            ), body
        _, fake_traces = call(fake, "GET", "/v1/voice/traces")
        real_traces = api.get("/v1/voice/traces").json()
        assert [t["id"] for t in fake_traces["traces"]] == [t["id"] for t in real_traces["traces"]]
        assert (
            set(fake_traces["traces"][0])
            == set(real_traces["traces"][0])
            == {
                "id",
                "bytes",
                "modified",
            }
        )
        call(fake, "PATCH", "/v1/config", {"voice": {"trace": False}})
        api.patch("/v1/config", json={"voice": {"trace": False}})
        body = {"id": "ios-trace-2", "client": "ios", "events": [{"t": 1, "kind": "open"}]}
        assert (
            call(fake, "POST", "/v1/voice/trace", body)
            == (200, api.post("/v1/voice/trace", json=body).json())
            == (200, {"kept": 0, "dropped": 0, "off": True})
        )
    finally:
        call(
            fake,
            "PATCH",
            "/v1/config",
            {
                "voice": {
                    "language": "",
                    "voice": "",
                    "model": None,
                    "effort": None,
                    "read_only": True,
                    "trace": True,
                    "tts_model": "eleven_flash_v2_5",
                }
            },
        )
        call(fake, "POST", "/v1/_fake", {"voice": "off"})


def test_the_model_that_wrote_an_answer_is_told_and_stored_like_the_daemon(fake, api, provider):
    """API 30: each turn starts with `step_started {model}`, the model of a spoken turn is the
    voice model and not the chat's, and a stored answer carries `meta.model`."""
    assert api.get("/v1/health").json()["api"] == 34
    assert call(fake, "GET", "/v1/health")[1]["api"] == 34
    # a chat on one model and a voice model of its own, on the real daemon and on the fake
    assert api.patch("/v1/config", json={"voice": {"model": "fake/small-1"}}).status_code == 200
    assert (
        call(fake, "PATCH", "/v1/config", {"voice": {"model": "claude/claude-sonnet-5-5"}})[0]
        == 200
    )
    provider.turns = [text_turn("Typed."), text_turn("Spoken.")]
    real_id = api.post("/v1/sessions", json={"model": "fake/big-1"}).json()["id"]
    _, made = call(fake, "POST", "/v1/sessions", {"model": "claude/claude-opus-5-5"})
    chat_real, chat_fake = "fake/big-1", "claude/claude-opus-5-5"
    for spoken, want_real, want_fake in (
        (False, chat_real, chat_fake),
        (True, "fake/small-1", "claude/claude-sonnet-5-5"),
    ):
        body = {"voice": True} if spoken else {}
        real = run_turn(api, real_id, "hi", **body)
        fake_events = fake_stream(fake, made["id"], "hi", **body)
        # the first event of the turn, the same two keys, the model that writes it
        assert real[0]["type"] == fake_events[0]["type"] == "step_started"
        # (an event that was there before the client attached is marked `replay`, see Hub.stream)
        assert set(real[0]) - {"replay"} == set(fake_events[0]) == {"type", "model"}
        assert (real[0]["model"], fake_events[0]["model"]) == (want_real, want_fake)
    # what is stored: the daemon keeps the model in the message's meta
    stored = api.get(f"/v1/sessions/{real_id}?messages=1").json()["messages"]
    assert [m["meta"]["model"] for m in stored if m["role"] == "assistant"] == [
        chat_real,
        "fake/small-1",
    ]
    # the fake's reviewed and gated chats have it, and a spoken chat of the fake has its answer's
    _, review = call(fake, "GET", "/v1/sessions/s-review?messages=1")
    answers = [m for m in review["messages"] if m["role"] == "assistant" and "meta" in m]
    assert answers and all(m["meta"]["model"] == "claude/claude-opus-5-5" for m in answers)
    _, spoken_chat = call(fake, "GET", "/v1/sessions/s-old?messages=1")
    assert spoken_chat["messages"][0]["meta"] == {"voice": True, "language": "en"}
    assert spoken_chat["messages"][1]["meta"] == {"model": "claude/claude-haiku-5-5"}
    # the other chats are old ones: no record, the app names the chat's model
    _, old = call(fake, "GET", "/v1/sessions/s-tools?messages=1")
    assert all("meta" not in m for m in old["messages"])


def watch_events(base: str, session_id: str, count: int, seen: list) -> None:
    """The first ``count`` events of a session's /watch, read in a thread."""
    request = urllib.request.Request(f"{base}/v1/sessions/{session_id}/watch")
    request.add_header("Authorization", f"Bearer {TOKEN}")
    with urllib.request.urlopen(request, timeout=20) as answer:
        for line in answer:
            if line.startswith(b"data:"):
                seen.append(json.loads(line[5:]))
                if len(seen) >= count:
                    return


def test_compaction_is_the_real_daemons_api_32(fake, api):
    """Compaction in the apps (API 32): `compression` in the config with the daemon's bounds, the
    refusals of PATCH, `compacting` and `compact_due` on a session and in /v1/status, and the
    watch stream's hello and events."""
    real = api.get("/v1/config").json()["compression"]
    _, shown = call(fake, "GET", "/v1/config")
    assert (
        shown["compression"]
        == real
        == {
            "enabled": True,
            "threshold": 0.5,
            "min": 0.2,
            "max": 0.9,
        }
    )
    for bad in (0.19, 0.91, True, "0.5", None, {"a": 1}):
        body = {"compression": {"threshold": bad}}
        status, answer = call(fake, "PATCH", "/v1/config", body)
        real_answer = api.patch("/v1/config", json=body)
        assert status == real_answer.status_code == 400, bad
        assert answer == real_answer.json(), bad
    for body in ({"compression": {"enabled": False}}, {"compression": {}}):
        status, answer = call(fake, "PATCH", "/v1/config", body)
        real_answer = api.patch("/v1/config", json=body)
        assert status == real_answer.status_code == 400 and answer == real_answer.json()
    status, saved = call(fake, "PATCH", "/v1/config", {"compression": {"threshold": 0.35}})
    assert (
        status
        == 200
        == api.patch("/v1/config", json={"compression": {"threshold": 0.35}}).status_code
    )
    assert saved["compression"]["threshold"] == 0.35
    _, one = call(fake, "GET", "/v1/sessions/s-tools")
    assert one["compact_at"] == int(one["context_window"] * 0.35) and one["compacting"] is False
    # a chat over the mark is due, one under it is not
    _, long = call(fake, "GET", "/v1/sessions/s-long")
    assert long["compact_due"] is True and one["compact_due"] is False
    call(fake, "PATCH", "/v1/config", {"compression": {"threshold": 0.5}})
    api.patch("/v1/config", json={"compression": {"threshold": 0.5}})
    real_session = api.get(f"/v1/sessions/{new_session(api)}").json()
    assert {"compacting", "compact_due", "compact_at", "context_window"} <= set(real_session)
    assert {"compacting", "compact_due", "compact_at", "context_window"} <= set(one)
    assert "compacting" in api.get("/v1/status").json()
    assert call(fake, "GET", "/v1/status")[1]["compacting"] == []


def test_a_compaction_is_told_on_the_watch_stream_and_a_second_press_joins_it(fake):
    import threading

    seen: list[dict] = []
    watcher = threading.Thread(target=watch_events, args=(fake, "s-tools", 3, seen), daemon=True)
    watcher.start()
    deadline = time.time() + 5
    while not seen and time.time() < deadline:
        time.sleep(0.02)
    assert seen[0]["type"] == "hello" and seen[0]["compacting"] is False
    answers: list[tuple[int, dict]] = []
    first = threading.Thread(
        target=lambda: answers.append(call(fake, "POST", "/v1/sessions/s-tools/compact")),
        daemon=True,
    )
    first.start()
    deadline = time.time() + 5
    while time.time() < deadline and not call(fake, "GET", "/v1/status")[1]["compacting"]:
        time.sleep(0.02)
    assert call(fake, "GET", "/v1/status")[1]["compacting"] == ["s-tools"]
    assert call(fake, "GET", "/v1/sessions/s-tools")[1]["compacting"] is True
    assert call(fake, "GET", "/v1/sessions/s-live")[1]["compacting"] is False  # only that chat
    second = call(fake, "POST", "/v1/sessions/s-tools/compact")  # pressed again: waits, same answer
    first.join(10)
    watcher.join(10)
    assert answers[0] == second and answers[0][1]["result"]["summarized"] is True
    assert [e["type"] for e in seen] == ["hello", "compaction_started", "compaction_ended"]
    assert seen[2]["result"]["tokens_after"] == answers[0][1]["result"]["tokens_after"]
    assert call(fake, "GET", "/v1/sessions/s-tools")[1]["compacting"] is False


def test_the_fake_can_say_a_chat_is_compacting_for_a_screenshot(fake):
    call(fake, "POST", "/v1/_fake", {"compacting": ["s-compacting"]})
    assert call(fake, "GET", "/v1/sessions/s-compacting")[1]["compacting"] is True
    assert call(fake, "GET", "/v1/sessions/s-tools")[1]["compacting"] is False
    call(fake, "POST", "/v1/_fake", {"compacting": []})
    assert call(fake, "GET", "/v1/status")[1]["compacting"] == []
    # an older Gary says nothing of it
    call(fake, "POST", "/v1/_fake", {"api": 31})
    assert "compression" not in call(fake, "GET", "/v1/config")[1]
    assert "compacting" not in call(fake, "GET", "/v1/sessions/s-tools")[1]
    call(fake, "POST", "/v1/_fake", {"api": 34})


# Auto (API 34) ---------------------------------------------------------------------------------


def with_a_fast_model(api) -> None:
    """The real daemon of these tests finds no small model by name, so one is set."""
    assert api.patch("/v1/config", json={"auto": {"fast": "fake/small-1"}}).status_code == 200


def test_auto_is_in_the_real_daemons_shapes(fake, api, provider):
    """Where the phone picks a model, Auto reads the same on the fake: the models, the config
    with what it resolved to, the agents, a new chat, a chat's own usage and the usage card."""
    with_a_fast_model(api)
    real_models = api.get("/v1/models").json()["auto"]
    _, fake_models = call(fake, "GET", "/v1/models")
    assert set(fake_models["auto"]) == set(real_models)
    real_config = api.get("/v1/config").json()
    _, fake_config = call(fake, "GET", "/v1/config")
    assert set(fake_config["auto"]) == set(real_config["auto"])
    assert set(fake_config["auto"]["resolved"]) == set(real_config["auto"]["resolved"])
    # an agent's own `auto` is null until it is set, in the settings; the list of agents says it
    assert "auto" in real_config["agents"][0] and "auto" in fake_config["agents"][0]
    real_agents = api.get("/v1/agents").json()["agents"][0]
    _, fake_agents = call(fake, "GET", "/v1/agents")
    assert type(real_agents["auto"]) is type(fake_agents["agents"][0]["auto"]) is bool
    # a new chat in Auto, and what the chat says of its use of the two models
    real_chat = api.post("/v1/sessions", json={"model": "auto"})
    _, fake_chat = call(fake, "POST", "/v1/sessions", {"model": "auto"})
    assert real_chat.status_code == 201 and fake_chat["auto"] is True
    assert real_chat.json()["auto"] is True and "auto" in real_chat.json()
    assert fake_chat["model"] == fake_models["auto"]["smart"]
    real_view = api.get(f"/v1/sessions/{real_chat.json()['id']}").json()
    _, fake_view = call(fake, "GET", "/v1/sessions/s-auto")
    found, said = fake_view["auto_usage"], real_view["auto_usage"]
    assert set(found) == set(said)
    for part in ("routes", "fast", "smart", "handover_cost", "median_ms"):
        assert set(found[part]) == set(said[part]), part
    # the usage card: week and month, each with the split
    real_usage = api.get("/v1/usage").json()["auto"]
    _, fake_usage = call(fake, "GET", "/v1/usage")
    assert set(fake_usage["auto"]) == set(real_usage) == {"week", "month"}
    for period in ("week", "month"):
        assert set(fake_usage["auto"][period]) == set(real_usage[period])
        assert set(fake_usage["auto"][period]["median_ms"]) == set(real_usage[period]["median_ms"])
        assert set(fake_usage["auto"][period]["fast"]) == set(real_usage[period]["fast"])
        assert set(fake_usage["auto"][period]["routes"]) == set(real_usage[period]["routes"])


def test_auto_settings_and_agents_answer_the_same_errors(fake, api, provider):
    """What the phone's Auto page and agent form send, and what is refused."""
    bad = [
        {"auto": {"fast": "haiku"}},
        {"auto": {"smart_effort": "fast"}},
        {"auto": {"default": "yes"}},
        {"auto": {"colour": "red"}},
        {"agents": {"seneca": {"name": "Seneca", "auto": "yes"}}},
    ]
    for body in bad:
        real = api.patch("/v1/config", json=body)
        status, said = call(fake, "PATCH", "/v1/config", body)
        assert real.status_code == status == 400, body
        assert set(said) == set(real.json()) == {"error"}
    good = {"auto": {"fast": "fake/small-1", "fast_effort": "low", "smart": None, "default": True}}
    assert api.patch("/v1/config", json=good).status_code == 200
    assert call(fake, "PATCH", "/v1/config", good)[0] == 200
    # an agent that starts in Auto, one that does not, one that follows the setting
    for agent_auto in (True, False, None):
        change = {"agents": {"seneca": {"name": "Seneca", "auto": agent_auto}}}
        real = api.patch("/v1/config", json=change)
        status, fake_view = call(fake, "PATCH", "/v1/config", change)
        assert real.status_code == status == 200
        mine = [a for a in real.json()["agents"] if a["id"] == "seneca"][0]
        theirs = [a for a in fake_view["agents"] if a["id"] == "seneca"][0]
        assert mine["auto"] is theirs["auto"] is agent_auto
    # and it decides where that agent's new chats start
    call(fake, "PATCH", "/v1/config", {"agents": {"seneca": {"auto": True}}})
    api.patch("/v1/config", json={"agents": {"seneca": {"auto": True}}})
    assert api.post("/v1/sessions", json={"agent": "seneca"}).json()["auto"] is True
    assert call(fake, "POST", "/v1/sessions", {"agent": "seneca"})[1]["auto"] is True
    # (the fake is one process for every test: put its Auto settings back)
    undo = {"auto": {"fast": None, "fast_effort": None, "default": False}}
    call(fake, "PATCH", "/v1/config", {**undo, "agents": {"seneca": None}})


def test_a_fake_without_a_fast_model_refuses_auto_like_the_daemon(fake, api, provider):
    assert api.patch("/v1/config", json={"auto": {"fast": None}}).status_code == 200
    real = api.post("/v1/sessions", json={"model": "auto"})
    call(fake, "POST", "/v1/_fake", {"auto_fast": "none"})
    status, said = call(fake, "POST", "/v1/sessions", {"model": "auto"})
    call(fake, "POST", "/v1/_fake", {"auto_fast": "found"})
    assert real.status_code == status == 400
    assert set(said) == set(real.json())
    assert "Settings > Auto" in said["error"]
    assert api.get("/v1/models").json()["auto"]["fast"] == ""


def test_an_auto_turn_is_told_like_the_daemon_tells_it(fake, api, provider, tmp_path):
    """The fast model answers; a hand-over; the owner's overrule; and what is refused."""
    with_a_fast_model(api)
    real_id = api.post("/v1/sessions", json={"model": "auto"}).json()["id"]
    _, made = call(fake, "POST", "/v1/sessions", {"model": "auto"})
    fake_id = made["id"]
    provider.turns = [text_turn("Hei.")]
    real = run_turn(api, real_id, "hei")
    mine = fake_stream(fake, fake_id, "hei")
    assert [e["type"] for e in mine] == [e["type"] for e in real if e["type"] != "step_usage"]
    first = {k: v for k, v in real[0].items() if k != "replay"}
    assert first["type"] == "auto" and set(mine[0]) == set(first)
    assert (
        (first["route"], first["reason"])
        == (mine[0]["route"], mine[0]["reason"])
        == ("fast", "auto")
    )
    # a hand-over: the tool, then handed_over, then the smart model's step
    provider.turns = [tool_turn(("h1", "hand_over", {"reason": "a proof"})), text_turn("Proved.")]
    real = run_turn(api, real_id, "prove it")
    mine = fake_stream(fake, fake_id, "prove it")
    wanted = [
        "auto",
        "step_started",
        "tool_started",
        "tool_finished",
        "handed_over",
        "step_started",
    ]
    assert [e["type"] for e in real if e["type"] in wanted] == wanted
    assert [e["type"] for e in mine][: len(wanted)] == wanted
    for kind in ("auto", "tool_started", "tool_finished", "handed_over", "step_started"):
        said = next(e for e in real if e["type"] == kind)
        found = next(e for e in mine if e["type"] == kind)
        assert set(found) == set(said) - {"replay"}, kind
    handed = next(e for e in mine if e["type"] == "handed_over")
    assert set(handed) == {"type", "fast", "smart", "reason"}
    # the owner's overrule, both ways, and asking again
    for word in ("smart", "fast", "again"):
        provider.turns = [text_turn("Ok."), text_turn("Ok.")]
        real = run_turn(api, real_id, "a question", auto=word)
        mine = fake_stream(fake, fake_id, "a question", auto=word)
        said, found = real[0], mine[0]
        assert said["type"] == found["type"] == "auto"
        assert found["route"] == said["route"], word
        assert found["reason"] == said["reason"], word
    # what is refused: a word it does not know, and an overrule in a chat that is not in Auto
    plain = api.post("/v1/sessions", json={"model": "fake/big-1"}).json()["id"]
    _, plain_fake = call(fake, "POST", "/v1/sessions", {"model": "claude/claude-opus-5-5"})
    refusals = (("bogus", real_id, fake_id), ("smart", plain, plain_fake["id"]))
    for word, real_chat, fake_chat in refusals:
        said = api.post(f"/v1/sessions/{real_chat}/turns", json={"text": "x", "auto": word})
        request = urllib.request.Request(
            f"{fake}/v1/sessions/{fake_chat}/turns",
            data=json.dumps({"text": "x", "auto": word}).encode(),
            method="POST",
        )
        request.add_header("Authorization", f"Bearer {TOKEN}")
        request.add_header("Content-Type", "application/json")
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request, timeout=5)
        assert said.status_code == refused.value.code == 400, word
        assert set(json.loads(refused.value.read())) == set(said.json()) == {"error"}


def test_a_stored_hand_over_and_the_marks_are_the_real_daemons(fake, api, provider):
    """The history of a chat that was handed over, as the daemon stores it: the hand_over tool
    pair, which model wrote each answer, and the marks on the owner's messages."""
    with_a_fast_model(api)
    real_id = api.post("/v1/sessions", json={"model": "auto"}).json()["id"]
    provider.turns = [tool_turn(("h1", "hand_over", {"reason": "a proof"})), text_turn("Proved.")]
    run_turn(api, real_id, "prove it")
    provider.turns = [text_turn("Fast.")]
    run_turn(api, real_id, "again please", auto="again")
    real = api.get(f"/v1/sessions/{real_id}?messages=1").json()["messages"]
    _, view = call(fake, "GET", "/v1/sessions/s-auto-mixed?messages=1")
    mine = view["messages"]
    # the hand-over pair of the fake's own chat
    _, hand = call(fake, "GET", "/v1/sessions/s-auto-hand?messages=1")
    used = [b for m in real for b in m["content"] if b.get("name") == "hand_over"][0]
    ours = [b for m in hand["messages"] for b in m["content"] if b.get("name") == "hand_over"][0]
    assert set(ours) == set(used)
    assert set(ours["input"]) == set(used["input"])
    assert ours["summary"] == ours["input"]["reason"] and used["summary"] == used["input"]["reason"]
    # the answers say who wrote them
    assert all("model" in m["meta"] for m in real if m["role"] == "assistant")
    assert all("model" in m["meta"] for m in hand["messages"] if m["role"] == "assistant")
    # the owner's messages: the route (and for asking again, the label)
    marked = [m["meta"] for m in real if m["role"] == "user" and "route" in m.get("meta", {})]
    ours_marked = [m["meta"] for m in mine if m["role"] == "user" and "route" in m.get("meta", {})]
    assert marked and ours_marked
    assert {key for meta in ours_marked for key in meta} >= {key for meta in marked for key in meta}


def test_the_fake_shows_no_trace_of_auto_below_api_34(fake):
    call(fake, "POST", "/v1/_fake", {"api": 33})
    try:
        assert call(fake, "GET", "/v1/health")[1]["api"] == 33
        assert "auto" not in call(fake, "GET", "/v1/models")[1]
        config = call(fake, "GET", "/v1/config")[1]
        assert "auto" not in config and all("auto" not in a for a in config["agents"])
        assert all("auto" not in a for a in call(fake, "GET", "/v1/agents")[1]["agents"])
        assert "auto" not in call(fake, "GET", "/v1/usage")[1]
        listed = call(fake, "GET", "/v1/sessions")[1]
        assert all("auto" not in s for s in listed["sessions"])
        assert not [s for s in listed["sessions"] if s["id"].startswith("s-auto")]
        assert "auto" not in call(fake, "GET", "/v1/sessions/s-tools")[1]
    finally:
        call(fake, "POST", "/v1/_fake", {"api": 34})
    assert "auto" in call(fake, "GET", "/v1/models")[1]
