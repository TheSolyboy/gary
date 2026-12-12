"""Review after build and next steps through ``gary serve``: a tapped step's label and gate
action on POST /turns, the meta a stored session carries, the config switches. Real daemon."""

from __future__ import annotations

import json

from gary.agent import gate
from tests import test_serve as base
from tests.conftest import text_turn, tool_turn
from tests.test_serve import new_session, run_turn

provider = base.provider
daemon = base.daemon
api = base.api


def test_api_level_20(api):
    assert api.get("/v1/health").json()["api"] >= 20


def test_a_tapped_step_sends_the_gate_and_shows_the_label(api, provider):
    steps = [{"label": "Run the quality gate", "prompt": "the parser", "action": "quality_gate"}]
    provider.turns = [
        tool_turn(("s1", "suggest", {"steps": steps})),
        text_turn("Fixed the parser."),
        text_turn("All four gates pass."),
    ]
    session_id = new_session(api)
    first = run_turn(api, session_id, "fix the parser")
    kinds = [e["type"] for e in first]
    assert kinds.index("suggestions") < kinds.index("turn_done")
    assert next(e for e in first if e["type"] == "suggestions")["steps"] == steps

    run_turn(api, session_id, "the parser", label="Run the quality gate", action="quality_gate")
    sent = provider.requests[-1]["messages"][-1]["content"][-1]["text"]
    assert sent == gate.expand("the parser", gate.QUALITY_GATE)

    messages = api.get(f"/v1/sessions/{session_id}?messages=1").json()["messages"]
    # the answer that offered them, and the model that wrote it
    assert messages[3]["meta"] == {"model": "fake/fake-1", "suggestions": steps}
    assert messages[4]["meta"] == {"label": "Run the quality gate"}
    assert "meta" not in messages[0]


def test_a_bad_step_is_refused(api):
    session_id = new_session(api)
    for body in (
        {"text": "x", "action": "quality_gate"},  # an action needs its label
        {"text": "x", "label": ""},
        {"text": "x", "label": "y" * 41},
        {"text": "x", "label": "Deploy", "action": "deploy"},
    ):
        response = api.post(f"/v1/sessions/{session_id}/turns", json=body)
        assert response.status_code == 400, body


def test_review_and_suggestions_in_the_config_api(api, home):
    config = api.get("/v1/config").json()
    assert config["review"] == {"enabled": False, "max_rounds": 2, "model": ""}
    assert config["suggestions"] == {"enabled": True}
    changed = api.patch(
        "/v1/config",
        json={"review": {"enabled": True, "max_rounds": 3}, "suggestions": {"enabled": False}},
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["review"]["enabled"] is True and body["review"]["max_rounds"] == 3
    assert body["suggestions"]["enabled"] is False
    assert "review" not in body["restart"] and "suggestions" not in body["restart"]
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "[review]" in text and "max_rounds = 3" in text
    bad = api.patch("/v1/config", json={"review": {"max_rounds": 0}})
    assert bad.status_code == 400
    assert json.loads(bad.text)  # an error the apps can show
