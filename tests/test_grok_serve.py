"""Grok through all of Gary: the loop with its approvals, and the routes the apps use."""

from __future__ import annotations

import time

import httpx2
import pytest

from gary import grok_plan
from gary.agent.events import ApprovalNeeded, TextDelta, TurnDone
from gary.providers import grok_cli
from gary.providers.grok import GrokProvider
from gary.server.info import TOKEN_FILE
from tests import test_serve as serve
from tests.conftest import Recorder, collect, make_agent
from tests.test_grok import FAKE, Home, billing, call
from tests.test_ios_fake_daemon import call as ask
from tests.test_ios_fake_daemon import fake  # noqa: F401  the phone's stand-in, a fixture


@pytest.fixture
def grok(home):
    grok_plan.reset()
    yield Home(home)
    grok_plan.reset()


@pytest.mark.parametrize("approve", [True, False])
async def test_garys_approval_decides_what_grok_runs(grok, config, store, approve):
    risky = {"command": "rm -rf /tmp/x"}
    grok.play(steps=[{"calls": [call("a", **risky)]}, {"text": "Finished"}])
    recorder = Recorder()
    provider = GrokProvider(grok.config)
    agent = make_agent(config, store, provider, [recorder.tool])  # type: ignore[arg-type]
    session = store.create_session(model="fake/grok-9")
    try:
        events = await collect(agent, session.id, "clean up", approve=approve)
    finally:
        await provider.aclose()
    assert [e for e in events if isinstance(e, ApprovalNeeded)]
    assert len(recorder.calls) == (1 if approve else 0)
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Finished "]
    assert isinstance(events[-1], TurnDone)
    # the model was told what came of it, in the same session
    (told,) = grok.seen("tool")
    assert told["isError"] is not approve
    assert len(grok.calls("session/load")) == 1


@pytest.fixture
def api(grok, monkeypatch):
    monkeypatch.setattr(grok_cli, "find", lambda config=None: str(FAKE))
    (grok.path / "config.toml").write_text(
        'model = "claude/x"\n[providers.claude]\ntype = "anthropic"\n', encoding="utf-8"
    )
    running = serve.Daemon().start()
    token = (grok.path / TOKEN_FILE).read_text(encoding="ascii").strip()
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{running.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    ) as client:
        yield client
    running.close()


def until(check, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := check():
            return found
        time.sleep(0.05)
    raise AssertionError("it never came")


def test_signing_in_from_an_app(grok, api):
    (grok.grok / "auth.json").unlink()
    first = api.get("/v1/grok").json()
    assert first["installed"] and not first["signed_in"] and not first["enabled"]

    grok.play(login="wait")
    assert api.post("/v1/grok/login").status_code == 200
    shown = until(lambda: (s := api.get("/v1/grok").json())["login"]["code"] and s)
    assert shown["login"]["state"] == "waiting" and shown["login"]["code"] == "AB12-CD34"
    assert api.delete("/v1/grok/login").status_code == 200
    until(lambda: api.get("/v1/grok").json()["login"]["state"] == "idle")

    grok.play(login="yes", billing=billing(12))
    api.post("/v1/grok/login")
    done = until(lambda: (s := api.get("/v1/grok").json())["enabled"] and s)
    assert done["signed_in"] and done["login"]["url"] is None and "SECRET" not in str(done)
    models = api.get("/v1/models").json()["providers"]
    assert {"name": "grok", "access": "subscription", "models": ["grok-9", "grok-tiny"]} in models
    usage = api.get("/v1/usage").json()
    assert usage["grok_plan"]["windows"][0]["percent"] == 12 and usage["plan"] is None
    # what the apps call the Claude subscription is not Grok
    assert api.get("/v1/config").json()["providers"]["subscription"] is None

    out = api.post("/v1/grok/logout").json()
    assert not out["signed_in"] and api.get("/v1/usage").json()["grok_plan"] is None


def test_gary_without_the_command_is_as_before(grok, api, monkeypatch):
    (grok.grok / "auth.json").unlink()
    monkeypatch.setattr(grok_cli, "find", lambda config=None: None)
    monkeypatch.setattr(grok_cli.GrokProcess, "start", None)  # starting one would fail loudly
    state = api.get("/v1/grok").json()
    assert not (state["installed"] or state["signed_in"] or state["enabled"])
    assert "x.ai/cli/install.sh" in state["install"]
    assert api.get("/v1/usage").json()["grok_plan"] is None
    models = api.get("/v1/models").json()["providers"]
    assert [group["name"] for group in models] == ["claude"]
    assert "grok" not in (grok.path / "config.toml").read_text()
    api.post("/v1/grok/login")
    failed = until(lambda: (s := api.get("/v1/grok").json())["login"]["state"] == "failed" and s)
    assert "Install it with" in failed["login"]["error"]


def test_a_failed_sign_in_says_so_without_the_commands_words(grok, api):
    (grok.grok / "auth.json").unlink()
    grok.play(login="no")
    api.post("/v1/grok/login")
    failed = until(lambda: (s := api.get("/v1/grok").json())["login"]["state"] == "failed" and s)
    assert "did not confirm" in failed["login"]["error"] and "SECRET" not in str(failed)


def test_gary_cannot_sign_himself_in_or_out(grok, api):
    mark = {"x-gary-agent": "1"}
    assert api.post("/v1/grok/login", headers=mark).status_code == 403
    assert api.post("/v1/grok/logout", headers=mark).status_code == 403
    assert grok_cli.signed_in()


def test_the_phones_stand_in_answers_in_the_same_shape(grok, api, fake):  # noqa: F811
    real = api.get("/v1/grok").json()
    _, seen = ask(fake, "POST", "/v1/grok/login")
    assert set(seen) == set(real) and set(seen["login"]) == set(real["login"])
    assert seen["login"]["state"] == "waiting" and seen["login"]["code"]
    ask(fake, "GET", "/v1/grok")
    assert ask(fake, "GET", "/v1/grok")[1]["signed_in"]
    plan = ask(fake, "GET", "/v1/usage")[1]["grok_plan"]
    mine = grok_plan.parse(billing(1)).to_json()
    assert set(plan) == set(mine) and set(plan["windows"][0]) == set(mine["windows"][0])
