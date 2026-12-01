"""The trust check through gary serve: /v1/trust, the log, the config switches, the events on
the wire, and that Gary's own tools can't change its settings."""

from __future__ import annotations

from tests import test_serve as base
from tests.conftest import JUDGE_REASON, text_turn, tool_turn
from tests.test_serve import events, new_session

provider = base.provider
daemon = base.daemon
api = base.api


def test_api_level_14_and_the_trust_state(api):
    assert api.get("/v1/health").json()["api"] >= 14
    state = api.get("/v1/trust").json()
    assert state["enabled"] is True and state["payment_locked"] is True
    assert state["model"] == "judge/always-ask" and state["timeout"] == 15.0
    config = api.get("/v1/config").json()
    assert config["trust"]["enabled"] is True
    assert set(config["security"]) >= {"sandbox", "sandbox_available", "sandbox_active"}


def test_the_switches_round_trip_through_config_toml(api, home):
    changed = api.patch(
        "/v1/config",
        json={"trust": {"enabled": False, "model": "fake/judge"}, "security": {"sandbox": False}},
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["trust"]["enabled"] is False and body["trust"]["model"] == "fake/judge"
    assert body["security"]["sandbox"] is False
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "[trust]" in text and "[security]" in text
    back = api.patch("/v1/config", json={"trust": {"enabled": True, "model": ""}}).json()
    assert back["trust"]["enabled"] is True and back["trust"]["model"] == ""
    assert api.patch("/v1/config", json={"trust": {"enabled": "yes"}}).status_code == 400
    assert api.patch("/v1/config", json={"trust": {"payments": False}}).status_code == 400


def test_gary_s_own_tools_cannot_change_its_settings(api):
    refused = api.patch(
        "/v1/config", json={"trust": {"enabled": False}}, headers={"X-Gary-Agent": "1"}
    )
    assert refused.status_code == 403
    assert api.get("/v1/trust").json()["enabled"] is True


def test_a_rule_hit_asks_with_the_check_s_reason_and_lands_in_the_log(api, provider):
    """The owner typed "hello", the agent wants to force push: the checker (the test judge)
    asks, the card carries both reasons, the owner says no, and the log has it all."""
    session = new_session(api)
    provider.turns = [
        tool_turn(("c1", "terminal", {"command": "git push --force origin main"})),
        text_turn("ok"),
    ]
    seen: list[dict] = []
    with api.stream("POST", f"/v1/sessions/{session}/turns", json={"text": "hello"}) as stream:
        for event in events(stream):
            seen.append(event)
            if event["type"] == "approval_needed":
                api.post(
                    f"/v1/sessions/{session}/approvals/{event['id']}", json={"approved": False}
                )
    asked = [e for e in seen if e["type"] == "approval_needed"]
    # the rule's reason stays on the card; the check's own reason comes with it
    assert asked and asked[0]["trust_reason"] == JUDGE_REASON
    assert "force" in asked[0]["reason"]
    log = api.get(f"/v1/trust/log?session={session}").json()["entries"]
    assert log[0]["decision"] == "ask" and log[0]["outcome"] == "denied"
    assert log[0]["tool"] == "terminal" and "force" in log[0]["action"]
    assert log[0]["session_title"]
    assert api.get("/v1/trust/log?limit=1").json()["entries"][0]["id"] == log[0]["id"]
