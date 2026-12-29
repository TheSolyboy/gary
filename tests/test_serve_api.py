"""The routes the desktop app needs from ``gary serve``: CORS, skills, job editing, usage per day,
context size and tool summaries in stored sessions. Real daemon, real sockets."""

from __future__ import annotations

import sys
import time
from datetime import date, timedelta

import httpx2

from tests import test_serve as base
from tests.conftest import text_turn, tool_turn
from tests.test_serve import events, new_session, run_turn

# The real daemon and a client for it, shared with test_serve.
provider = base.provider
daemon = base.daemon
api = base.api

TAURI = "tauri://localhost"


def test_health_says_which_api_level_it_speaks(api):
    health = api.get("/v1/health").json()
    assert health["status"] == "ok" and health["api"] >= 2


def test_cors_lets_the_desktop_app_in_and_nobody_else(api, daemon):
    base = f"http://127.0.0.1:{daemon.port}"
    preflight = httpx2.options(
        f"{base}/v1/sessions",
        headers={
            "Origin": TAURI,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, content-type",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    assert preflight.status_code == 204
    assert preflight.headers["access-control-allow-origin"] == TAURI
    assert "authorization" in preflight.headers["access-control-allow-headers"]
    assert "PATCH" in preflight.headers["access-control-allow-methods"]
    assert preflight.headers["access-control-allow-private-network"] == "true"

    stranger = httpx2.options(
        f"{base}/v1/sessions",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert stranger.status_code == 403
    assert "access-control-allow-origin" not in stranger.headers

    # Real answers carry the header too, also the 401 so the app can read why it failed.
    status = api.get("/v1/status", headers={"Origin": "http://tauri.localhost"})
    assert status.headers["access-control-allow-origin"] == "http://tauri.localhost"
    unauthorized = httpx2.get(f"{base}/v1/status", headers={"Origin": TAURI})
    assert unauthorized.status_code == 401
    assert unauthorized.headers["access-control-allow-origin"] == TAURI
    plain = api.get("/v1/status", headers={"Origin": "https://evil.example"})
    assert plain.status_code == 200 and "access-control-allow-origin" not in plain.headers


def test_an_event_stream_carries_cors_headers(api, provider):
    provider.turns = [text_turn("Hei.")]
    session_id = new_session(api)
    body = {"text": "hei"}
    headers = {"Origin": TAURI}
    with api.stream(
        "POST", f"/v1/sessions/{session_id}/turns", json=body, headers=headers
    ) as response:
        assert response.headers["access-control-allow-origin"] == TAURI
        assert "text/event-stream" in response.headers["content-type"]
        response.read()


def test_more_origins_can_be_allowed_in_config(home, monkeypatch):
    from gary.config import DEFAULT_CORS_ORIGINS, ConfigError, load_config

    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        '[serve]\ncors_origins = ["https://gary.example/"]\n', encoding="utf-8"
    )
    origins = load_config().serve_cors_origins
    assert origins[: len(DEFAULT_CORS_ORIGINS)] == DEFAULT_CORS_ORIGINS
    assert origins[-1] == "https://gary.example"

    (home / "config.toml").write_text('[serve]\ncors_origins = "x"\n', encoding="utf-8")
    try:
        load_config()
    except ConfigError as exc:
        assert "cors_origins" in str(exc)
    else:
        raise AssertionError("a bad cors_origins was accepted")


def test_skills_are_listed_and_read(api, home):
    skill = home / "skills" / "devops" / "deploy-box"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: deploy-box\ndescription: Use when deploying the box.\n---\n\n"
        "# Deploy\n\nSteps.",
        encoding="utf-8",
    )
    (skill / "references").mkdir()
    (skill / "references" / "notes.md").write_text("n", encoding="utf-8")

    listed = api.get("/v1/skills").json()
    own = [s for s in listed["skills"] if not s["builtin"]]
    assert own == [
        {
            "name": "deploy-box",
            "description": "Use when deploying the box.",
            "path": str(skill),
            "category": "devops",
            "builtin": False,
        }
    ]
    assert {s["name"] for s in listed["skills"] if s["builtin"]} >= {"computer", "vault"}
    one = api.get("/v1/skills/deploy-box").json()
    assert one["body"].startswith("# Deploy") and one["meta"]["name"] == "deploy-box"
    assert one["files"] == ["references/notes.md"]
    assert api.get("/v1/skills/nope").status_code == 404


def test_jobs_are_added_edited_and_deleted(api):
    created = api.post(
        "/v1/jobs",
        json={"name": "Morning report", "schedule": "0 7 * * 1-5", "prompt": "Write it."},
    )
    assert created.status_code == 201
    job = created.json()
    assert job["id"] == "morning-report" and job["enabled"] and job["last_run"] is None
    assert job["next_run_at"] is not None

    bad = [
        {"name": "x", "schedule": "every day", "prompt": "p"},
        {"name": "", "schedule": "@daily", "prompt": "p"},
        {"name": "x", "schedule": "@daily"},
        {"name": "x", "schedule": "@daily", "prompt": "p", "model": "nope/nothing"},
        {"name": "x", "schedule": "@daily", "prompt": "p", "cwd": "relative/dir"},
    ]
    for body in bad:
        answer = api.post("/v1/jobs", json=body)
        assert answer.status_code == 400, body
        assert answer.json()["error"]

    # at :30, never the 07:00 of the first schedule (@hourly was that between 06:00 and 07:00)
    edited = api.patch(
        "/v1/jobs/morning-report", json={"schedule": "30 * * * *", "prompt": "Shorter."}
    ).json()
    assert edited["schedule"] == "30 * * * *" and edited["prompt"] == "Shorter."
    assert edited["name"] == "Morning report" and edited["next_run_at"] != job["next_run_at"]
    assert api.patch("/v1/jobs/morning-report", json={"schedule": "nope"}).status_code == 400

    off = api.patch("/v1/jobs/morning-report", json={"enabled": False}).json()
    assert off["enabled"] is False and off["next_run_at"] is None
    on = api.patch("/v1/jobs/morning-report", json={"enabled": True, "model": None}).json()
    assert on["enabled"] is True and on["next_run_at"] is not None and on["model"] is None

    assert api.get("/v1/jobs/morning-report").json()["id"] == "morning-report"
    gone = api.delete("/v1/jobs/morning-report").json()
    assert gone == {"removed": "morning-report", "chats": 0}
    assert api.get("/v1/jobs").json()["jobs"] == []
    assert api.delete("/v1/jobs/morning-report").status_code == 404


def test_usage_comes_per_day_with_empty_days_kept(api, provider):
    provider.turns = [text_turn("Hei.")]
    run_turn(api, new_session(api), "hei")
    usage = api.get("/v1/usage", params={"days": 7}).json()
    daily = usage["daily"]
    assert len(daily) == 7
    assert daily[-1]["day"] == date.today().isoformat()
    assert daily[0]["day"] == (date.today() - timedelta(days=6)).isoformat()
    assert daily[-1]["requests"] == 1 and daily[-1]["total_tokens"] > 0
    assert all(day["requests"] == 0 for day in daily[:-1])
    assert len(api.get("/v1/usage").json()["daily"]) == 28


def test_a_session_says_how_full_its_context_is_and_lists_say_what_runs(api, provider, tmp_path):
    provider.turns = [
        tool_turn(("t1", "read_file", {"path": str(tmp_path / "a.txt")})),
        text_turn("Done."),
    ]
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    session_id = new_session(api)
    run_turn(api, session_id, "read it", cwd=str(tmp_path))

    session = api.get(f"/v1/sessions/{session_id}", params={"messages": 1}).json()
    assert session["context_window"] > 0
    assert 0 < session["compact_at"] < session["context_window"]
    tool_use = next(
        block
        for message in session["messages"]
        for block in message["content"]
        if block.get("type") == "tool_use"
    )
    assert tool_use["summary"] and "a.txt" in tool_use["summary"]

    listed = api.get("/v1/sessions").json()["sessions"]
    assert listed[0]["id"] == session_id and listed[0]["running"] is False


def test_models_include_the_effort_levels(api):
    models = api.get("/v1/models").json()
    assert models["efforts"] == ["low", "medium", "high", "xhigh", "max"]
    assert "default_effort" in models


def test_a_session_is_pinned_listed_first_and_unpinned(api, provider):
    provider.turns = [text_turn("En."), text_turn("To.")]
    first = new_session(api)
    run_turn(api, first, "en")
    second = new_session(api)
    run_turn(api, second, "to")
    assert [s["id"] for s in api.get("/v1/sessions").json()["sessions"]][:2] == [second, first]

    pinned = api.post(f"/v1/sessions/{first}/pin", json={"pinned": True})
    assert pinned.status_code == 200 and pinned.json()["pinned"] is True
    listed = api.get("/v1/sessions").json()["sessions"]
    assert [s["id"] for s in listed][:2] == [first, second]
    assert listed[0]["pinned"] is True and listed[0]["pinned_at"] > 0
    assert listed[1]["pinned"] is False and listed[1]["pinned_at"] is None

    assert api.post(f"/v1/sessions/{first}/pin", json={"pinned": "yes"}).status_code == 400
    assert api.post(f"/v1/sessions/{first}/pin", json={"pinned": False}).json()["pinned"] is False
    assert api.get("/v1/sessions").json()["sessions"][0]["id"] == second


def test_a_session_is_renamed_and_keeps_its_name(api, provider):
    provider.turns = [text_turn("En."), text_turn("To.")]
    session_id = new_session(api)
    run_turn(api, session_id, "første melding")
    renamed = api.post(f"/v1/sessions/{session_id}/title", json={"title": "  Mitt   navn "})
    assert renamed.status_code == 200 and renamed.json()["title"] == "Mitt navn"
    assert api.get("/v1/sessions").json()["sessions"][0]["title"] == "Mitt navn"
    run_turn(api, session_id, "andre melding")
    assert api.get(f"/v1/sessions/{session_id}").json()["title"] == "Mitt navn"
    path = f"/v1/sessions/{session_id}/title"
    for bad in ("  ", 5, "x" * 201):
        assert api.post(path, json={"title": bad}).status_code == 400


def test_a_session_is_deleted_with_its_files_and_its_usage_stays(api, provider, home):
    provider.turns = [text_turn("Fint notat.")]
    session_id = new_session(api)
    upload = api.post(
        "/v1/uploads",
        content=b"notater\n",
        headers={"X-Gary-Filename": "notes.txt", "Content-Type": "text/plain"},
    ).json()
    run_turn(api, session_id, "se", attachments=[upload["id"]])
    assert (home / "uploads" / session_id).is_dir()
    month = api.get("/v1/usage").json()["month"]["total_tokens"]
    assert month > 0

    deleted = api.delete(f"/v1/sessions/{session_id}")
    assert deleted.status_code == 200 and deleted.json() == {"deleted": [session_id]}
    assert api.get(f"/v1/sessions/{session_id}").status_code == 404
    assert session_id not in [s["id"] for s in api.get("/v1/sessions").json()["sessions"]]
    assert not (home / "uploads" / session_id).exists()
    assert api.get("/v1/usage").json()["month"]["total_tokens"] == month
    assert api.delete(f"/v1/sessions/{session_id}").status_code == 404


def test_a_session_with_a_running_turn_is_not_deleted(api, provider, tmp_path):
    sleeper = f'"{sys.executable}" -c "import time; time.sleep(60)"'
    provider.turns = [tool_turn(("t1", "terminal", {"command": sleeper})), text_turn("Ok.")]
    session_id = new_session(api)
    body = {"text": "vent", "cwd": str(tmp_path)}
    with api.stream("POST", f"/v1/sessions/{session_id}/turns", json=body) as response:
        for event in events(response):
            if event["type"] == "tool_started":
                time.sleep(0.3)
                refused = api.delete(f"/v1/sessions/{session_id}")
                assert refused.status_code == 409
                assert "stop it first" in refused.json()["error"]
                api.post(f"/v1/sessions/{session_id}/interrupt")
    assert api.get(f"/v1/sessions/{session_id}").status_code == 200
    assert api.delete(f"/v1/sessions/{session_id}").status_code == 200


def test_a_job_run_whose_session_was_deleted_still_lists(api, provider):
    provider.turns = [text_turn("Jobben er gjort.")]
    job = api.post(
        "/v1/jobs", json={"name": "sjekk", "schedule": "0 9 * * *", "prompt": "sjekk"}
    ).json()
    api.post(f"/v1/jobs/{job['id']}/run")
    runs: list = []
    for _ in range(100):
        runs = api.get(f"/v1/jobs/{job['id']}/runs").json()["runs"]
        if runs and runs[0]["status"] != "running":
            break
        time.sleep(0.05)
    session_id = runs[0]["session_id"]
    assert session_id and api.delete(f"/v1/sessions/{session_id}").status_code == 200
    again = api.get(f"/v1/jobs/{job['id']}/runs")
    assert again.status_code == 200 and again.json()["runs"][0]["session_id"] == session_id
    assert api.get("/v1/jobs").status_code == 200


def test_usage_has_this_month_day_by_day(api, provider):
    provider.turns = [text_turn("Hei.")]
    run_turn(api, new_session(api), "hei")
    usage = api.get("/v1/usage", params={"days": 1}).json()
    today = date.today()
    first = today.replace(day=1)
    days = usage["month_daily"]
    assert days[0]["day"] == first.isoformat()
    following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    assert len(days) == (following - first).days
    assert next(d for d in days if d["day"] == today.isoformat())["total_tokens"] > 0
    assert sum(d["total_tokens"] for d in days) == usage["month"]["total_tokens"]
    assert usage["month_by_model"][0]["model"] == "fake/fake-1"
    assert usage["month_start"] <= time.time()
    assert usage["week"]["total_tokens"] > 0  # kept for older apps and the terminal


def test_the_web_ui_and_mascot_switches_are_in_the_config_api(api, home):
    config = api.get("/v1/config").json()
    assert config["serve"] == {"web": True, "web_running": config["serve"]["web_running"]}
    assert config["ui"] == {"mascot": True}
    changed = api.patch("/v1/config", json={"serve": {"web": False}, "ui": {"mascot": False}})
    assert changed.status_code == 200
    body = changed.json()
    assert body["serve"]["web"] is False and body["ui"]["mascot"] is False
    # the web UI is only read at start; the terminal reads the mascot when it starts
    assert "serve" in body["restart"]
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "web = false" in text and "mascot = false" in text
    back = api.patch("/v1/config", json={"serve": {"web": True}}).json()
    assert "serve" not in back["restart"]
