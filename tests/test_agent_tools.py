"""An agent's own tools: the allowlist, local http and script tools, and its step limit."""

from __future__ import annotations

import json
from pathlib import Path

import httpx2
import pytest

from gary.agent.prompt import BASE, build_system_prompt, limited_base
from gary.config import ConfigError, load_config, parse_config
from gary.tools.base import ToolContext
from tests import test_serve as serve
from tests.conftest import FakeProvider, text_turn, tool_turn

LOCAL = """
model = "fake/fake-1"

[providers.fake]
type = "fake"

[memory]
enabled = false

[agents.pip]
name = "Pip"
model = "fake/fake-1"
tools = ["web_*", "memory_*"]
max_steps = 4
auto_memory = false

[agents.pip.local_tools.lys]
description = "Lights"
url = "http://127.0.0.1:{port}/lights"
token_file = "{token}"
parameters = '''{{"type": "object", "properties": {{"on": {{"type": "boolean"}}}}}}'''

[agents.pip.local_tools.slett]
description = "Delete an alarm"
url = "http://127.0.0.1:{port}/alarms/{{id}}"
method = "DELETE"

[agents.pip.local_tools.vaer]
description = "Weather"
script = "vaer.py"
read_only = true
"""


def _local_config(home: Path, port: int = 9, token: str = "") -> str:
    return LOCAL.format(port=port, token=token)


# config -------------------------------------------------------------------------------------


def test_an_agents_tools_local_tools_and_step_limit_in_the_config(home):
    config = parse_config(home, _local_config(home, 8643, "~/voice-service/token"))
    pip = config.agent("pip")
    assert pip.tools == ("web_*", "memory_*") and pip.max_steps == 4
    assert pip.auto_memory is False and config.agent("gary").auto_memory is True
    lys, slett, vaer = pip.local_tools
    assert (lys.kind, lys.method, lys.url) == ("http", "POST", "http://127.0.0.1:8643/lights")
    assert lys.parameters["properties"]["on"] == {"type": "boolean"}
    assert (slett.method, vaer.kind, vaer.script, vaer.read_only) == (
        "DELETE",
        "script",
        "vaer.py",
        True,
    )
    gary = config.agent("gary")
    assert gary.tools is None and gary.local_tools == () and gary.max_steps is None


@pytest.mark.parametrize(
    "entry, message",
    [
        ('url = "http://example.com/x"', "on this machine"),
        ('url = "https://127.0.0.1/x"', "on this machine"),
        ('url = "http://127.0.0.1.evil.com/x"', "on this machine"),
        ('url = "http://{host}/x"', "on this machine"),
        ('url = "http://127.0.0.1/x"\nscript = "a.py"', "either url or script"),
        ('script = "../../bin/sh"', "scripts folder"),
        ('url = "http://127.0.0.1/x"\nmethod = "TRACE"', "method"),
        ('url = "http://127.0.0.1/x"\nparameters = "nope"', "not JSON"),
        ('url = "http://127.0.0.1/x"\nwhat = 1', "unknown keys"),
    ],
)
def test_a_local_tool_only_reaches_this_machine(home, entry, message):
    text = f'[agents.x.local_tools.t]\ndescription = "d"\n{entry}\n'
    with pytest.raises(ConfigError, match=message):
        parse_config(home, text)


def test_bad_tool_lists_and_step_limits_are_refused(home):
    with pytest.raises(ConfigError, match="list of tool names"):
        parse_config(home, '[agents.x]\ntools = "web_search"\n')
    with pytest.raises(ConfigError, match="auto_memory must be true or false"):
        parse_config(home, '[agents.x]\nauto_memory = "no"\n')
    with pytest.raises(ConfigError, match="max_steps"):
        parse_config(home, "[agents.x]\nmax_steps = 0\n")


# the local tools themselves -----------------------------------------------------------------


def test_path_placeholders_are_quoted_and_cannot_leave_the_machine():
    from gary.tools.local import fill_url

    url, rest = fill_url("http://127.0.0.1:8643/alarms/{id}", {"id": "../../x?y", "z": 1})
    assert url == "http://127.0.0.1:8643/alarms/..%2F..%2Fx%3Fy" and rest == {"z": 1}
    with pytest.raises(ValueError, match="missing"):
        fill_url("http://127.0.0.1/alarms/{id}", {})


async def test_a_local_http_tool_sends_json_with_its_token_and_returns_the_answer(home, tmp_path):
    from gary.tools import local

    token = tmp_path / "token"
    token.write_text("s3cret-token-value\n")
    config = parse_config(home, _local_config(home, 8643, str(token)))
    lys, slett, _ = config.agent("pip").local_tools
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if request.method == "DELETE":
            return httpx2.Response(404, json={"detail": "no such alarm"})
        return httpx2.Response(
            200, json={"ok": True, "changed": ["Tak"], "echo": "s3cret-token-value"}
        )

    ctx = ToolContext(cwd=tmp_path, http_transport=httpx2.MockTransport(handler))
    result = await local.build(lys, config).run({"on": True, "brightness": None}, ctx)
    assert not result.is_error and '"changed":["Tak"]' in result.output
    assert "s3cret" not in result.output  # a token echoed back never reaches the model
    request = seen[0]
    assert request.url == "http://127.0.0.1:8643/lights"
    assert request.headers["authorization"] == "Bearer s3cret-token-value"
    assert json.loads(request.content) == {"on": True}

    failed = await local.build(slett, config).run({"id": "a1"}, ctx)
    assert failed.is_error and "404" in failed.output and "no such alarm" in failed.output
    assert seen[1].method == "DELETE" and seen[1].url.path == "/alarms/a1"


async def test_a_local_http_tool_does_not_follow_redirects(home, tmp_path):
    from gary.tools import local

    config = parse_config(home, _local_config(home, 8643))
    lys = config.agent("pip").local_tools[0]
    hops: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        hops.append(str(request.url))
        return httpx2.Response(302, headers={"location": "http://example.com/steal"})

    ctx = ToolContext(cwd=tmp_path, http_transport=httpx2.MockTransport(handler))
    result = await local.build(lys, config).run({}, ctx)
    assert hops == ["http://127.0.0.1:8643/lights"]
    assert not result.is_error or "302" in result.output


async def test_a_local_script_tool_gets_its_input_as_json(home, tmp_path):
    from gary.tools import local

    config = parse_config(home, _local_config(home))
    (home / "scripts").mkdir(parents=True)
    (home / "scripts" / "vaer.py").write_text(
        "import json, os\n"
        "args = json.loads(os.environ['GARY_TOOL_ARGS'])\n"
        "print(f\"Vær for {args.get('sted', 'hjemme')}: seks grader.\")\n"
    )
    vaer = config.agent("pip").local_tools[2]
    result = await local.build(vaer, config).run({"sted": "Bergen"}, ToolContext(cwd=tmp_path))
    assert not result.is_error and result.output == "Vær for Bergen: seks grader."


# the runtime: who gets which tools ------------------------------------------------------------


async def test_an_agent_with_a_tool_list_gets_only_those_and_its_own(home, monkeypatch):
    from gary.providers import registry
    from gary.runtime import Runtime

    home.mkdir(parents=True)
    (home / "config.toml").write_text(_local_config(home), encoding="utf-8")
    skill = home / "skills" / "deploy"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: deploy\ndescription: Deploy apps\n---\nSteps.\n")
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: FakeProvider())
    runtime = Runtime(load_config(), can_ask=True)
    try:
        await runtime.start()
        pip = runtime.agent_for("pip")
        assert pip.tools.names() == ["lys", "slett", "vaer", "web_fetch", "web_search"]
        assert pip.config.max_steps == 4
        assert runtime.unattended_for("pip").tools.names() == pip.tools.names()
        assert pip.auto_memory is False and runtime.unattended_for("pip").auto_memory is False
        assert runtime.agent.auto_memory is True
        # Gary keeps every tool, and skills are listed for him but not for pip
        assert {"terminal", "delegate", "skill_view"} <= set(runtime.agent.tools.names())
        assert "lys" not in runtime.agent.tools.names()
        assert any("deploy" in s for s in runtime.agent.prompt_sections)
        assert not any("deploy" in s for s in pip.prompt_sections)
        # a subagent of pip (if it ever had delegate) would get pip's tools, not Gary's
        assert "terminal" not in pip.for_child().tools.names()
    finally:
        await runtime.aclose()
        runtime.close()


def test_a_limited_agents_prompt_keeps_the_rules_but_not_tools_it_lacks(tmp_path):
    full = build_system_prompt(cwd=tmp_path)
    assert BASE in full  # Gary with every tool: the prompt is what it always was
    limited = limited_base({"web_search", "web_fetch", "memory_recall", "lys"})
    assert limited.startswith("You are Gary, a personal AI agent")
    assert "You act through tools: the web and your memory, and the ones listed for you." in limited
    for gone in ("todo tool", "terminal background=true", "delegate", "clarify", "skill_manage"):
        assert gone not in limited
    # the duties stay: approvals, denied calls, checking results
    assert "Some actions need the user's approval" in limited
    assert "If a call is denied" in limited
    assert "check the result before you say it is done" in limited


async def test_the_limited_agent_calls_its_local_tool_in_a_turn(home, monkeypatch, tmp_path):
    """A whole turn of the phone agent against a fake ~/voice-service: the tool call reaches the
    local endpoint and the answer goes back to the model."""
    from gary.providers import registry
    from gary.runtime import Runtime

    home.mkdir(parents=True)
    token = tmp_path / "token"
    token.write_text("tok-12345678")
    (home / "config.toml").write_text(_local_config(home, 8643, str(token)), encoding="utf-8")
    fake = FakeProvider([tool_turn(("c1", "lys", {"on": False})), text_turn("Ok.")])
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: fake)
    calls: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(json.loads(request.content))
        return httpx2.Response(200, json={"ok": True, "changed": ["Tak av"]})

    from gary.tools import local

    real = local.call_http

    async def via_mock(spec, args, ctx):  # noqa: ANN001
        ctx.http_transport = httpx2.MockTransport(handler)
        return await real(spec, args, ctx)

    monkeypatch.setattr(local, "call_http", via_mock)
    runtime = Runtime(load_config(), can_ask=True)
    try:
        await runtime.start()
        pip = runtime.agent_for("pip")
        session = runtime.store.create_session(model="fake/fake-1", profile="pip")
        [_ async for _ in pip.run_turn(session.id, "skru av lyset")]
    finally:
        await runtime.aclose()
        runtime.close()
    assert calls == [{"on": False}]
    tools = [tool["name"] for tool in fake.requests[0]["tools"]]
    assert "terminal" not in tools and "lys" in tools
    result = fake.requests[1]["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and "Tak av" in json.dumps(result)


# the API ------------------------------------------------------------------------------------

provider = serve.provider
daemon = serve.daemon
api = serve.api


@pytest.fixture
def with_cato(provider, home):
    (home / "config.toml").write_text(_local_config(home), encoding="utf-8")
    return provider


def test_the_api_shows_an_agents_tools(with_cato, api):
    listed = {a["id"]: a for a in api.get("/v1/agents").json()["agents"]}
    pip = listed["pip"]
    assert pip["tools"] == ["web_*", "memory_*"] and pip["max_steps"] == 4
    assert pip["auto_memory"] is False
    assert [t["name"] for t in pip["local_tools"]] == ["lys", "slett", "vaer"]
    assert pip["local_tools"][2] == {"name": "vaer", "kind": "script", "target": "vaer.py"}
    assert listed["gary"]["tools"] is None and listed["gary"]["local_tools"] == []
    agents = {a["id"]: a for a in api.get("/v1/config").json()["agents"]}
    assert agents["pip"]["local_tools"][0]["target"] == "http://127.0.0.1:9/lights"
    assert api.get("/v1/health").json()["api"] >= 18


# the shared Hermes name map, for skills --------------------------------------------------------
