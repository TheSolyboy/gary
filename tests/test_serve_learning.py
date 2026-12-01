"""Learning over the daemon's API: the Learning screen's data, editing, undo, dreams, settings."""

from __future__ import annotations

import time

from gary.learning.store import LIVE, LearningStore
from gary.store import Store
from tests import test_serve as base
from tests.conftest import text_turn
from tests.test_learning import chat

provider = base.provider
daemon = base.daemon
api = base.api


def test_api_level_is_at_least_9(api):
    assert api.get("/v1/health").json()["api"] >= 9


def seed(home) -> tuple[int, str]:
    from gary.config import load_config

    store = Store(load_config().db_path)
    try:
        session = chat(store, "No: dates are DD.MM.YYYY.", "Fixed.", at=time.time() - 3600)
        lesson, _ = LearningStore(store.conn).add(
            "gary", "Dates are DD.MM.YYYY.", source=LIVE, session_id=session
        )
        return lesson.id, session
    finally:
        store.close()


def test_the_learning_screen_edits_retires_brings_back_and_undoes(api, home):
    lesson_id, session = seed(home)
    data = api.get("/v1/learning").json()
    assert data["agent"] == "gary" and [a["id"] for a in data["agents"]] == ["gary"]
    [lesson] = data["lessons"]
    assert lesson["in_prompt"] and lesson["session_title"] == "No: dates are DD.MM.YYYY."
    assert data["log"][0]["action"] == "lesson_added" and data["log"][0]["session_id"] == session
    assert data["settings"] == {
        "live": True,
        "dream": True,
        "dream_at": "03:30",
        "dream_model": None,
    }
    assert data["next_dream"] > time.time() and data["memory"] is False

    edited = api.patch(f"/v1/learning/lessons/{lesson_id}", json={"text": "Dates: DD.MM.YYYY."})
    assert edited.status_code == 200
    assert edited.json()["lessons"][0]["status"] == "edited"
    assert edited.json()["lessons"][0]["locked"] is True
    retired = api.patch(f"/v1/learning/lessons/{lesson_id}", json={"status": "retired"}).json()
    assert retired["lessons"][0]["in_prompt"] is False
    back = api.patch(f"/v1/learning/lessons/{lesson_id}", json={"status": "active"}).json()
    assert back["lessons"][0]["status"] == "edited" and back["lessons"][0]["in_prompt"]
    assert api.patch(f"/v1/learning/lessons/{lesson_id}", json={"text": ""}).status_code == 409
    assert api.patch("/v1/learning/lessons/999", json={"text": "x"}).status_code == 404
    assert api.patch(f"/v1/learning/lessons/{lesson_id}", json={"x": 1}).status_code == 400

    log = back["log"]
    assert [e["action"] for e in log[:3]] == ["lesson_restored", "lesson_retired", "lesson_changed"]
    first = log[-1]["id"]
    refused = api.post(f"/v1/learning/log/{first}/undo")
    assert refused.status_code == 409 and "changed after" in refused.json()["error"]
    undone = api.post(f"/v1/learning/log/{log[0]['id']}/undo").json()
    assert undone["lessons"][0]["status"] == "retired"
    assert undone["log"][0]["action"] == "undo" and undone["log"][1]["undone_at"]
    older = api.get(f"/v1/learning/log?before={undone['log'][0]['id']}&limit=2").json()["log"]
    assert len(older) == 2 and older[0]["id"] < undone["log"][0]["id"]
    assert api.get("/v1/learning?agent=nobody").status_code == 404


def test_dream_now_runs_in_the_background_and_says_when_one_runs(api, home, provider):
    seed(home)
    provider.turns = [text_turn("Nothing worth changing.")]
    started = api.post("/v1/learning/dream", json={"agent": "gary"})
    assert started.status_code == 202
    deadline = time.time() + 10
    while time.time() < deadline:
        dreams = api.get("/v1/learning").json()["dreams"]
        if dreams and dreams[0]["status"] != "running":
            break
        time.sleep(0.1)
    assert dreams[0]["status"] == "done" and dreams[0]["summary"] == "Nothing worth changing."
    assert api.get("/v1/sessions").json()["sessions"] == [
        s for s in api.get("/v1/sessions").json()["sessions"] if not s["title"].startswith("Dream")
    ]


def test_learning_settings_are_read_and_written(api, home):
    config = api.get("/v1/config").json()
    assert config["learning"]["dream_at"] == "03:30"
    changed = api.patch(
        "/v1/config", json={"learning": {"dream": False, "dream_at": "04:45", "live": False}}
    )
    assert changed.status_code == 200
    assert changed.json()["learning"] == {
        "live": False,
        "dream": False,
        "dream_at": "04:45",
        "dream_model": None,
    }
    assert "[learning]" in (home / "config.toml").read_text()
    assert api.get("/v1/learning").json()["next_dream"] is None
    bad = api.patch("/v1/config", json={"learning": {"dream_at": "25:00"}})
    assert bad.status_code == 400
