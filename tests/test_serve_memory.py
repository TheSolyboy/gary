"""Editing and deleting one memory through ``gary serve``, for the desktop app's Memory screen.
The real daemon over real sockets, against the fake Hindsight as a process of its own."""

from __future__ import annotations

import json

import httpx2
import pytest

from gary.memory.browse import FORGET_REASON, check_changes
from gary.providers import registry
from gary.server.info import TOKEN_FILE
from gary.store import Store
from tests.conftest import FakeProvider
from tests.test_memview import hindsight  # noqa: F401  fixture
from tests.test_serve import CONFIG, Daemon

FACTS = [
    "Ola keeps his Bike in Bergen",
    "Kari drinks green Tea",
    "an observation about Ola",
]


@pytest.fixture
def memory_api(home, monkeypatch, hindsight):  # noqa: F811
    url, state_file = hindsight
    state_file.write_text(
        json.dumps({"memories": FACTS, "operations": {}, "env": {}, "starts": 1}),
        encoding="utf-8",
    )
    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        CONFIG + f'[memory]\nurl = "{url}"\nauto_retain = false\n', encoding="utf-8"
    )
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda _config: FakeProvider())
    daemon = Daemon().start()
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    client = httpx2.Client(
        base_url=f"http://127.0.0.1:{daemon.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )
    try:
        yield client, state_file
    finally:
        client.close()
        daemon.close()


def _ids(api: httpx2.Client) -> dict[str, str]:
    items = api.get("/v1/memory/memories?limit=50").json()["items"]
    return {item["text"]: item["id"] for item in items}


def test_one_memory_can_be_read_edited_and_deleted(memory_api):
    api, state_file = memory_api
    assert api.get("/v1/health").json()["api"] >= 3
    ids = _ids(api)
    ola = ids["Ola keeps his Bike in Bergen"]

    one = api.get(f"/v1/memory/memories/{ola}")
    assert one.status_code == 200
    assert one.json()["text"] == "Ola keeps his Bike in Bergen"
    assert one.json()["entities"] == ["Ola", "Bike", "Bergen"]

    edited = api.patch(
        f"/v1/memory/memories/{ola}",
        json={
            "text": "  Ola keeps his road Bike in Bergen  ",
            "entities": ["Ola", " Bergen", "Ola"],
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["text"] == "Ola keeps his road Bike in Bergen"
    assert edited.json()["entities"] == ["Ola", "Bergen"]
    assert "Ola keeps his road Bike in Bergen" in _ids(api)

    # the type can change between the two kinds a person writes
    kari = ids["Kari drinks green Tea"]
    typed = api.patch(f"/v1/memory/memories/{kari}", json={"fact_type": "experience"})
    assert typed.status_code == 200 and typed.json()["fact_type"] == "experience"

    deleted = api.delete(f"/v1/memory/memories/{ola}")
    assert deleted.status_code == 200 and deleted.json()["deleted"] == ola
    assert deleted.json()["memory"]["state"] == "invalidated"
    assert ola not in _ids(api).values()
    # Hindsight keeps it in its archive, where it says so
    assert api.get(f"/v1/memory/memories/{ola}").json()["state"] == "invalidated"
    graph = api.get("/v1/memory/graph?limit=50").json()
    assert ola not in [node["id"] for node in graph["nodes"]]

    # what reached Hindsight: the edit with literal entities, and an invalidation, never more
    patches = json.loads(state_file.read_text(encoding="utf-8"))["patches"]
    assert patches[0]["resolve_entities"] is False
    assert patches[-1] == {"id": ola, "state": "invalidated", "reason": FORGET_REASON}
    assert len(patches) == 3


def test_bad_changes_and_observations_get_clear_answers(memory_api):
    api, state_file = memory_api
    ids = _ids(api)
    kari = ids["Kari drinks green Tea"]
    observation = ids["an observation about Ola"]

    for body, words in (
        ({}, "nothing to change"),
        ({"text": "  "}, "text must be"),
        ({"fact_type": "observation"}, "fact_type must be world or experience"),
        ({"entities": "Kari"}, "entities must be a list"),
        ({"state": "invalidated"}, "cannot change state"),
    ):
        answer = api.patch(f"/v1/memory/memories/{kari}", json=body)
        assert answer.status_code == 400 and words in answer.json()["error"], (body, answer.text)

    for method in ("PATCH", "DELETE"):
        answer = api.request(method, f"/v1/memory/memories/{observation}", json={"text": "x"})
        assert answer.status_code == 404 and "observation" in answer.json()["error"]
    assert api.delete("/v1/memory/memories/no-such-id").status_code == 404
    assert api.post("/v1/memory/stats").status_code == 405
    assert api.put(f"/v1/memory/memories/{kari}", json={}).status_code == 405
    assert "patches" not in json.loads(state_file.read_text(encoding="utf-8"))


def test_editing_says_why_when_memory_is_off_or_down(home, monkeypatch):
    home.mkdir(parents=True)
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda _config: FakeProvider())
    for extra, reason in (
        ("[memory]\nenabled = false\n", "off"),
        ('[memory]\nurl = "http://127.0.0.1:9"\n', "down"),
    ):
        (home / "config.toml").write_text(CONFIG + extra, encoding="utf-8")
        daemon = Daemon().start()
        try:
            token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
            answer = httpx2.patch(
                f"http://127.0.0.1:{daemon.port}/v1/memory/memories/x",
                json={"text": "y"},
                headers={"Authorization": f"Bearer {token}"},
                timeout=20,
            )
            assert answer.status_code == 503 and answer.json()["reason"] == reason
        finally:
            daemon.close()


def test_changes_are_checked_before_anything_is_sent():
    assert check_changes({"text": " a ", "context": " c "}) == {"text": "a", "context": "c"}
    assert check_changes({"entities": ["A", "", "A", " B "]}) == {"entities": ["A", "B"]}
    for bad in ([], {"id": "x"}, {"text": 3}, {"context": None}, {"entities": [1]}):
        with pytest.raises(ValueError):
            check_changes(bad)


def test_the_cors_preflight_allows_patch_and_delete_from_every_app_origin(home, monkeypatch):
    home.mkdir(parents=True)
    (home / "config.toml").write_text(CONFIG, encoding="utf-8")
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda _config: FakeProvider())
    daemon = Daemon().start()
    try:
        for origin in ("tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"):
            for method in ("PATCH", "DELETE"):
                answer = httpx2.options(
                    f"http://127.0.0.1:{daemon.port}/v1/memory/memories/x",
                    headers={
                        "Origin": origin,
                        "Access-Control-Request-Method": method,
                        "Access-Control-Request-Headers": "authorization, content-type",
                    },
                )
                assert answer.status_code == 204
                assert answer.headers["access-control-allow-origin"] == origin
                assert method in answer.headers["access-control-allow-methods"]
    finally:
        daemon.close()


def test_home_gets_links_by_type_memories_over_time_and_the_latest_documents(memory_api, home):
    api, state_file = memory_api
    session = api.post("/v1/sessions", json={}).json()
    store = Store(home / "gary.db")
    store.set_title(session["id"], "Fix the bike")
    store.close()
    state = json.loads(state_file.read_text(encoding="utf-8"))
    tag = f"session:{session['id']}"
    state["items"] = [
        {
            "content": "Ola rides on Sundays",
            "tags": [tag],
            "document_id": session["id"],
            "timestamp": "2026-11-23T09:00:00+00:00",
        },
        {
            "content": "From Hermes",
            "tags": ["session:hermes-1"],
            "document_id": "hermes-1",
            "timestamp": "2026-11-22T09:00:00+00:00",
        },
    ]
    state["memories"] += ["Ola rides on Sundays", "From Hermes"]
    state["pending"] = 4
    state_file.write_text(json.dumps(state), encoding="utf-8")
    before = state_file.read_text(encoding="utf-8")

    stats = api.get("/v1/memory/stats").json()
    assert stats["links"] == 12
    assert stats["links_by_type"] == {"semantic": 6, "temporal": 3, "entity": 2, "causal": 0}
    assert stats["pending_consolidation"] == 4

    week = api.get("/v1/memory/timeseries?period=7d").json()
    assert week["period"] == "7d" and week["time_field"] == "created_at"
    assert len(week["buckets"]) == 7
    assert set(week["buckets"][-1]) == {"time", "world", "experience", "observation"}
    assert week["buckets"][-1]["experience"] == 1 and week["buckets"][-2]["experience"] == 1
    month = api.get("/v1/memory/timeseries?period=30d&time_field=mentioned_at").json()
    assert len(month["buckets"]) == 30 and month["time_field"] == "mentioned_at"
    for bad in ("period=2w", "time_field=updated_at"):
        answer = api.get(f"/v1/memory/timeseries?{bad}")
        assert answer.status_code == 400 and "must be one of" in answer.json()["error"]

    docs = api.get("/v1/memory/documents?limit=5").json()
    assert docs["total"] == 2
    first, second = docs["items"]
    assert first["id"] == session["id"] and first["title"] == "Fix the bike"
    assert first["gary_session"] is True and first["session"] == session["id"]
    assert first["memories"] == 1 and first["updated_at"].startswith("2026-11-23")
    assert second["id"] == "hermes-1" and second["title"] is None
    assert second["gary_session"] is False and second["session"] == "hermes-1"
    assert api.get("/v1/memory/documents?limit=1").json()["items"][0]["id"] == session["id"]

    assert state_file.read_text(encoding="utf-8") == before  # Home only reads
    for path in ("/v1/memory/timeseries", "/v1/memory/documents"):
        assert api.post(path, json={}).status_code == 405


def test_home_memory_routes_say_why_when_memory_is_off(home, monkeypatch):
    home.mkdir(parents=True)
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda _config: FakeProvider())
    (home / "config.toml").write_text(CONFIG + "[memory]\nenabled = false\n", encoding="utf-8")
    daemon = Daemon().start()
    try:
        token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
        for path in ("timeseries?period=1d", "documents"):
            answer = httpx2.get(
                f"http://127.0.0.1:{daemon.port}/v1/memory/{path}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=20,
            )
            assert answer.status_code == 503 and answer.json()["reason"] == "off"
    finally:
        daemon.close()


def test_every_agents_bank_can_be_read_with_bank(home, monkeypatch, hindsight):  # noqa: F811
    """The Memory screen switches between banks: /v1/memory/banks lists Gary's and the agents'
    own, every route takes ?bank=, and a bank no agent uses is refused (no new empty bank)."""
    url, state_file = hindsight
    state_file.write_text(
        json.dumps({"memories": FACTS, "operations": {}, "env": {}, "starts": 1}),
        encoding="utf-8",
    )
    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        CONFIG
        + f'[memory]\nurl = "{url}"\nauto_retain = false\n'
        + '[agents.seneca]\nname = "Seneca"\nbank = "seneca"\n'
        + '[agents.merlin]\nname = "Merlin"\n',
        encoding="utf-8",
    )
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda _config: FakeProvider())
    daemon = Daemon().start()
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    api = httpx2.Client(
        base_url=f"http://127.0.0.1:{daemon.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )
    try:
        banks = api.get("/v1/memory/banks").json()["banks"]
        assert banks == [
            {"bank": "gary", "agents": ["gary", "merlin"], "default": True},
            {"bank": "seneca", "agents": ["seneca"], "default": False},
        ]
        assert api.get("/v1/memory/stats").json()["bank"] == "gary"
        assert api.get("/v1/memory/stats?bank=seneca").json()["bank"] == "seneca"
        assert api.get("/v1/memory/memories?bank=seneca&limit=5").status_code == 200
        assert api.get("/v1/memory/graph?bank=seneca&limit=5").json()["bank"] == "seneca"
        refused = api.get("/v1/memory/stats?bank=nobody")
        assert refused.status_code == 404 and "no agent uses" in refused.json()["error"]
    finally:
        api.close()
        daemon.close()


def test_the_graph_is_kept_with_an_etag_and_comes_compact_or_whole(memory_api):
    """API 13: ``limit=all``, ``shape=compact``, an ETag and 304, gzip when asked."""
    api, _state = memory_api
    full = api.get("/v1/memory/graph?limit=all")
    assert full.status_code == 200, full.text
    etag = full.headers["etag"]
    assert etag.endswith('-full"')
    assert {node["text"] for node in full.json()["nodes"]} >= {"Kari drinks green Tea"}

    small = api.get("/v1/memory/graph?limit=all&shape=compact")
    data = small.json()
    assert data["shape"] == "compact"
    assert data["fields"] == [
        *("id", "fact_type", "saved", "text"),
        *("semantic", "temporal", "entity", "causal"),
    ]
    assert len(data["nodes"]) == len(full.json()["nodes"])
    assert all(len(node) == 8 for node in data["nodes"])
    assert small.headers["etag"] != etag

    # nothing changed: 304 and no body
    same = api.get(
        "/v1/memory/graph?limit=all&shape=compact", headers={"If-None-Match": small.headers["etag"]}
    )
    assert same.status_code == 304 and same.content == b""
    # gzip for whoever asks for it (httpx unpacks it)
    packed = api.get(
        "/v1/memory/graph?limit=all&shape=compact", headers={"Accept-Encoding": "gzip"}
    )
    assert packed.headers["content-encoding"] == "gzip" and packed.json() == data

    # a change through Gary forgets the kept answer: a new ETag
    kari = _ids(api)["Kari drinks green Tea"]
    api.patch(f"/v1/memory/memories/{kari}", json={"text": "Kari drinks black Tea"})
    after = api.get(
        "/v1/memory/graph?limit=all&shape=compact", headers={"If-None-Match": small.headers["etag"]}
    )
    assert after.status_code == 200
    assert "Kari drinks black Tea" in [node[3] for node in after.json()["nodes"]]


def test_a_search_of_the_graph_is_answered_but_not_kept(memory_api):
    api, _state = memory_api
    whole = api.get("/v1/memory/graph?limit=all&shape=compact")
    found = api.get("/v1/memory/graph?q=Kari&links=0&limit=1000")
    assert found.status_code == 200 and "etag" not in found.headers
    assert all("Kari" in node["text"] for node in found.json()["nodes"])
    # the whole bank's answer is still the kept one
    same = api.get(
        "/v1/memory/graph?limit=all&shape=compact", headers={"If-None-Match": whole.headers["etag"]}
    )
    assert same.status_code == 304
