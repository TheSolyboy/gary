"""Artifacts: the store and its versions, the artifact tool, the [artifacts] switch with its
built-in skill, every /v1/artifacts route (404s and /raw's sandbox), and both backends."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from gary.agent.events import ToolFinished, ToolWriting, from_wire, to_wire
from gary.artifacts import MAX_BYTES, RAW_CSP, ArtifactError, ArtifactStore, excerpt, file_name
from gary.cli.backend import LocalBackend, RemoteBackend
from gary.cli.main import main
from gary.config import load_config
from gary.db import MIGRATIONS, connect
from gary.providers.base import ToolUseStarted
from gary.runtime import Runtime
from gary.server.app import API_LEVEL
from gary.store import Store
from gary.tools.artifact import ARTIFACT
from gary.tools.base import ToolContext
from tests import test_serve as base
from tests.conftest import text_turn, tool_turn
from tests.test_serve import new_session, run_turn

provider = base.provider
daemon = base.daemon
api = base.api

PAGE = "<!doctype html><title>Timer</title><h1>Pomodoro</h1><script>let n = 25;</script>"


def _store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(Store(tmp_path / "gary.db").conn)


# the store ------------------------------------------------------------------------------------


def test_the_migration_makes_both_tables(tmp_path: Path):
    conn = connect(tmp_path / "a.db")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS) >= 15
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"artifacts", "artifact_versions"} <= tables


def test_versions_count_up_and_old_ones_stay(tmp_path: Path):
    store = _store(tmp_path)
    made = store.create(title="Timer", kind="html", content=PAGE, session_id="s1", agent="gary")
    assert made.id.startswith("art-") and made.version == 1 and made.size == len(PAGE)
    second = store.update(made.id, edits=[{"old": "25", "new": "50"}])
    third = store.update(made.id, content="<p>new</p>", title="Timer v3")
    assert (second.version, third.version, third.title) == (2, 3, "Timer v3")
    assert store.content(made.id, 1) == (1, PAGE)
    assert "let n = 50" in store.content(made.id, 2)[1]
    assert store.content(made.id) == (3, "<p>new</p>")
    assert [v["version"] for v in store.versions(made.id)] == [1, 2, 3]
    with pytest.raises(ArtifactError, match="no version 9"):
        store.content(made.id, 9)


def test_edits_must_match_once_and_nothing_changes_on_a_bad_one(tmp_path: Path):
    store = _store(tmp_path)
    made = store.create(title="Doc", kind="markdown", content="# A\n\nx x\n")
    with pytest.raises(ArtifactError, match="not found"):
        store.update(made.id, edits=[{"old": "nope", "new": "y"}])
    with pytest.raises(ArtifactError, match="matches 2 places"):
        store.update(made.id, edits=[{"old": "x", "new": "y"}])
    with pytest.raises(ArtifactError, match="either content"):
        store.update(made.id, content="a", edits=[])
    with pytest.raises(ArtifactError, match="Nothing changed"):
        store.update(made.id, content="# A\n\nx x\n")
    assert store.get(made.id).version == 1


def test_a_version_is_capped_at_two_megabytes_with_a_clear_error(tmp_path: Path):
    store = _store(tmp_path)
    with pytest.raises(ArtifactError, match="at most 2 MB"):
        store.create(title="Big", kind="code", language="python", content="x" * (MAX_BYTES + 1))
    made = store.create(
        title="Ok", kind="code", language="python", content="y" + "x" * (MAX_BYTES - 1)
    )
    with pytest.raises(ArtifactError, match="at most 2 MB"):
        store.update(made.id, edits=[{"old": "y", "new": "zz"}])


def test_kind_language_and_title_are_checked(tmp_path: Path):
    store = _store(tmp_path)
    with pytest.raises(ArtifactError, match="kind must be"):
        store.create(title="X", kind="pdf", content="x")
    with pytest.raises(ArtifactError, match="needs its language"):
        store.create(title="X", kind="code", content="x")
    with pytest.raises(ArtifactError, match="title"):
        store.create(title="  ", kind="svg", content="<svg/>")
    assert store.create(title="X", kind="svg", content="<svg/>", language="go").language == ""


def test_list_search_filters_and_pinned_first(tmp_path: Path):
    store = _store(tmp_path)
    a = store.create(title="Budget", kind="markdown", content="money 100%", agent="merlin")
    b = store.create(title="Chart", kind="svg", content="<svg>budget</svg>", session_id="s2")
    c = store.create(title="Script", kind="code", language="bash", content="echo hi")
    assert [x.id for x in store.list()][0] == c.id
    store.set_pinned(a.id, True)
    assert [x.id for x in store.list()] == [a.id, c.id, b.id]
    assert {x.id for x in store.list(query="budget")} == {a.id, b.id}  # title or content
    assert [x.id for x in store.list(query="100%")] == [a.id]  # % is literal
    assert [x.id for x in store.list(kind="svg")] == [b.id]
    assert [x.id for x in store.list(agent="merlin")] == [a.id]
    assert [x.id for x in store.list(session="s2")] == [b.id]
    store.delete(b.id)
    assert store.count() == 2
    assert store.conn.execute("SELECT COUNT(*) FROM artifact_versions").fetchone()[0] == 2


def test_excerpts_and_file_names():
    assert excerpt("html", "<style>x{}</style><h1>Hi</h1><p>there &nbsp; you</p>") == "Hi there you"
    assert excerpt("markdown", "# Title\n\n- **one**\n- two") == "Title one two"
    assert len(excerpt("code", "x" * 500)) == 160
    assert file_name("Pomodoro timer!", "html") == "Pomodoro-timer.html"
    assert file_name("fetch", "code", "python") == "fetch.py"
    assert file_name("x", "code", "brainfuck") == "x.txt"


def test_artifacts_outlive_their_session(tmp_path: Path):
    store = Store(tmp_path / "gary.db")
    session = store.create_session(model="fake/fake-1")
    made = ArtifactStore(store.conn).create(
        title="Kept", kind="markdown", content="# kept", session_id=session.id
    )
    store.delete_session(session.id)
    assert ArtifactStore(store.conn).get(made.id).session_id == session.id


# the tool -------------------------------------------------------------------------------------


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(cwd=tmp_path, session_id="s1", store=Store(tmp_path / "gary.db"))


def test_the_tool_creates_updates_lists_and_reads(tmp_path: Path):
    ctx = _ctx(tmp_path)

    async def call(**args):
        return await ARTIFACT.run(args, ctx)

    made = asyncio.run(call(action="create", title="Timer", kind="html", content=PAGE))
    assert not made.is_error and PAGE not in made.output  # never the content back
    assert made.artifact and made.artifact["version"] == 1 and made.artifact["action"] == "create"
    artifact_id = made.artifact["id"]
    assert artifact_id in made.output and "v1" in made.output

    edited = asyncio.run(call(action="update", id=artifact_id, edits=[{"old": "25", "new": "5"}]))
    assert edited.artifact["version"] == 2 and "v2" in edited.output
    full = asyncio.run(call(action="update", id=artifact_id, content="<p>3</p>", title="T3"))
    assert full.artifact == {**full.artifact, "version": 3, "title": "T3", "action": "update"}

    listed = asyncio.run(call(action="list"))
    assert artifact_id in listed.output and '"T3"' in listed.output

    read = asyncio.run(call(action="read", id=artifact_id, version=2))
    assert read.source == f"artifact {artifact_id} v2"  # the content comes back as data
    assert "let n = 5;" in read.output and "version 2 of 3" in read.output

    bad = asyncio.run(call(action="update", id=artifact_id, edits=[{"old": "zzz", "new": "y"}]))
    assert bad.is_error and bad.artifact is None
    missing = asyncio.run(call(action="read", id="art-nope"))
    assert missing.is_error and "no artifact" in missing.output
    assert asyncio.run(call(action="create", title="x", kind="html", content="")).is_error


def test_the_tool_summary_and_read_only_calls():
    assert (
        ARTIFACT.summarize({"action": "create", "kind": "html", "title": "T"}) == "create html: T"
    )
    assert (
        ARTIFACT.summarize({"action": "update", "id": "a", "edits": [{}]}) == "update a (1 edits)"
    )
    assert ARTIFACT.reads_only({"action": "read"}) and not ARTIFACT.reads_only({"action": "create"})


def test_tool_events_carry_the_artifact_on_the_wire():
    made = {"id": "art-1", "version": 2, "title": "T", "kind": "svg", "language": "", "action": "x"}
    wire = to_wire(ToolFinished("c1", "artifact", False, 0.1, "ok", artifact=made))
    assert wire["artifact"] == made and from_wire(wire).artifact == made
    assert "artifact" not in to_wire(ToolFinished("c1", "terminal", False, 0.1, "ok"))
    writing = to_wire(ToolWriting("c2", "artifact"))
    assert writing == {"type": "tool_writing", "id": "c2", "name": "artifact"}
    assert from_wire(writing) == ToolWriting("c2", "artifact")


# the switch and the skill ---------------------------------------------------------------------


def _runtime_home(tmp_path, monkeypatch, extra: str = "") -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("GARY_HOME", str(home))
    (home / "config.toml").write_text(
        'model = "x/y"\n[providers.x]\ntype = "openai"\n'
        'base_url = "http://127.0.0.1:9/v1"\n[memory]\nenabled = false\n' + extra
    )
    return home


def test_artifacts_are_on_by_default_and_off_hides_tool_and_skill(tmp_path, monkeypatch):
    home = _runtime_home(tmp_path, monkeypatch)
    runtime = Runtime(load_config(), can_ask=False)
    try:
        assert "artifact" in runtime.tools.names()
        asyncio.run(runtime.start())
        assert "- artifacts: " in runtime.agent.prompt_sections[0]
        (home / "config.toml").write_text(
            (home / "config.toml").read_text() + "[artifacts]\nenabled = false\n"
        )
        runtime.reconfigure(load_config())
        assert "artifact" not in runtime.tools.names()
        assert "- artifacts: " not in runtime.agent.prompt_sections[0]
        assert "artifact" not in [s["name"] for s in runtime.agent.tools.specs()]
        (home / "config.toml").write_text(
            (home / "config.toml").read_text().replace("false", "true")
        )
        runtime.reconfigure(load_config())
        assert "- artifacts: " in runtime.agent.prompt_sections[0]
    finally:
        asyncio.run(runtime.aclose())
        runtime.close()


def test_a_runtime_started_with_artifacts_off_has_neither(tmp_path, monkeypatch):
    _runtime_home(tmp_path, monkeypatch, "[artifacts]\nenabled = false\n")
    runtime = Runtime(load_config(), can_ask=False)
    try:
        assert "artifact" not in runtime.tools.names()
        assert "- artifacts: " not in runtime.skills.prompt_section()
    finally:
        runtime.close()


def test_the_skill_matches_the_tool():
    """The built-in skill was written before the tool: its actions and kinds must be real."""
    text = (Path(__file__).parents[1] / "gary/skills/builtin/artifacts/SKILL.md").read_text()
    schema = ARTIFACT.input_schema["properties"]
    for action in ("create", "update", "list", "read"):
        assert f"`{action}`" in text and action in schema["action"]["enum"]
    for kind in ("html", "svg", "markdown", "code"):
        assert f"`{kind}`" in text and kind in schema["kind"]["enum"]
    for field in ("language", "edits", "content"):
        assert f"`{field}`" in text and field in schema
    assert "requires: artifact" in text


# the API --------------------------------------------------------------------------------------


def _artifact_turn(api, provider, session_id: str) -> str:
    provider.turns = [
        [ToolUseStarted("a1", "artifact"), *tool_turn(("a1", "artifact", _create_args()))],
        text_turn("Made it."),
    ]
    stream = run_turn(api, session_id, "make a timer page")
    types = [e["type"] for e in stream]
    assert types.index("tool_writing") < types.index("tool_started")
    finished = next(e for e in stream if e["type"] == "tool_finished")
    assert finished["artifact"]["version"] == 1 and finished["artifact"]["kind"] == "html"
    return str(finished["artifact"]["id"])


def _create_args() -> dict:
    return {"action": "create", "title": "Pomodoro", "kind": "html", "content": PAGE}


def test_every_artifact_route(api, provider, daemon):
    assert api.get("/v1/health").json()["api"] == API_LEVEL >= 15
    session_id = new_session(api)
    artifact_id = _artifact_turn(api, provider, session_id)

    provider.turns = [
        tool_turn(
            ("a2", "artifact", {"action": "update", "id": artifact_id, "content": "<p>2</p>"})
        ),
        text_turn("Changed."),
    ]
    stream = run_turn(api, session_id, "change it")
    assert next(e for e in stream if e["type"] == "tool_finished")["artifact"]["version"] == 2

    listed = api.get("/v1/artifacts").json()
    (item,) = listed["artifacts"]
    assert listed["total"] == 1 and "content" not in item
    assert item["versions"] == 2 and item["excerpt"] == "2" and item["session_id"] == session_id
    assert item["agent"] == "gary" and item["raw"].startswith(f"/v1/artifacts/{artifact_id}/raw?")
    assert api.get("/v1/artifacts", params={"kind": "svg"}).json()["artifacts"] == []
    assert api.get("/v1/artifacts", params={"q": "Pomodoro"}).json()["artifacts"]
    assert api.get("/v1/artifacts", params={"session": "nope"}).json()["artifacts"] == []
    assert api.get("/v1/artifacts", params={"kind": "pdf"}).status_code == 400

    one = api.get(f"/v1/artifacts/{artifact_id}").json()
    assert one["content"] == "<p>2</p>" and one["shown"] == 2
    assert [v["version"] for v in one["history"]] == [1, 2] and one["session_title"]
    old = api.get(f"/v1/artifacts/{artifact_id}", params={"version": 1}).json()
    assert old["content"] == PAGE and old["shown"] == 1 and old["version"] == 2
    assert api.get(f"/v1/artifacts/{artifact_id}", params={"version": 7}).status_code == 404
    assert api.get("/v1/artifacts/art-none").status_code == 404

    renamed = api.patch(f"/v1/artifacts/{artifact_id}", json={"title": "Timer", "pinned": True})
    assert renamed.json()["title"] == "Timer" and renamed.json()["pinned"] is True
    assert api.patch(f"/v1/artifacts/{artifact_id}", json={"kind": "svg"}).status_code == 400
    assert api.patch("/v1/artifacts/art-none", json={"title": "x"}).status_code == 404

    # the chat goes, the artifact stays and says so
    assert api.delete(f"/v1/sessions/{session_id}").status_code == 200
    assert api.get(f"/v1/artifacts/{artifact_id}").json()["session_title"] is None

    assert api.get("/v1/status").json()["artifacts"] == 1
    assert api.delete(f"/v1/artifacts/{artifact_id}").json() == {"deleted": artifact_id}
    assert api.delete(f"/v1/artifacts/{artifact_id}").status_code == 404


def test_raw_is_a_sandboxed_document_with_the_token_or_the_signed_link(api, provider, daemon, home):
    import httpx2

    session_id = new_session(api)
    artifact_id = _artifact_turn(api, provider, session_id)
    raw = api.get(f"/v1/artifacts/{artifact_id}/raw")
    assert raw.status_code == 200 and raw.text == PAGE
    assert raw.headers["content-type"] == "text/html; charset=utf-8"
    csp = raw.headers["content-security-policy"]
    assert csp == RAW_CSP and csp.startswith("sandbox allow-scripts allow-popups allow-forms")
    assert "allow-same-origin" not in csp and "connect-src 'none'" in csp
    assert raw.headers["x-content-type-options"] == "nosniff"
    assert "Pomodoro.html" in raw.headers["content-disposition"]
    assert api.get(f"/v1/artifacts/{artifact_id}/raw", params={"version": 3}).status_code == 404
    # an html artifact ignores frame=1; an svg gets a page that fits it
    assert api.get(f"/v1/artifacts/{artifact_id}/raw", params={"frame": 1}).text == PAGE
    svg = ArtifactStore(Store(home / "gary.db").conn).create(
        title="Dot", kind="svg", content="<svg viewBox='0 0 1 1'/>"
    )
    framed = api.get(f"/v1/artifacts/{svg.id}/raw", params={"frame": 1})
    assert framed.headers["content-type"].startswith("text/html")
    assert framed.text.endswith("<svg viewBox='0 0 1 1'/>") and "max-width:100%" in framed.text
    assert framed.headers["content-security-policy"] == RAW_CSP
    plain = api.get(f"/v1/artifacts/{svg.id}/raw")
    assert plain.headers["content-type"].startswith("image/svg+xml")

    listed = api.get("/v1/artifacts").json()["artifacts"]
    signed = next(a["raw"] for a in listed if a["id"] == artifact_id)
    base_url = f"http://127.0.0.1:{daemon.port}"
    assert httpx2.get(base_url + signed).text == PAGE  # no token needed with the signature
    assert httpx2.get(base_url + signed + "&version=1").headers["x-artifact-version"] == "1"
    assert httpx2.get(f"{base_url}/v1/artifacts/{artifact_id}/raw").status_code == 401
    forged = f"{base_url}/v1/artifacts/{artifact_id}/raw?sig=" + "0" * 32
    assert httpx2.get(forged).status_code == 403
    # a signature opens that artifact's /raw and nothing else
    sig = signed.split("sig=")[1]
    assert httpx2.get(f"{base_url}/v1/artifacts/{artifact_id}?sig={sig}").status_code == 401
    assert httpx2.get(f"{base_url}/v1/artifacts?sig={sig}").status_code == 401


def test_the_config_api_switches_artifacts(api, provider, daemon, home):
    assert api.get("/v1/config").json()["artifacts"] == {"enabled": True}
    changed = api.patch("/v1/config", json={"artifacts": {"enabled": False}})
    assert changed.status_code == 200, changed.text
    assert api.get("/v1/config").json()["artifacts"] == {"enabled": False}
    assert "enabled = false" in (home / "config.toml").read_text()
    assert api.patch("/v1/config", json={"artifacts": {"kind": "x"}}).status_code == 400
    # off: a model that still calls it is told the tool isn't there
    provider.turns = [tool_turn(("a1", "artifact", _create_args())), text_turn("ok")]
    stream = run_turn(api, new_session(api), "make one")
    finished = next(e for e in stream if e["type"] == "tool_finished")
    assert finished["is_error"] and "Unknown tool 'artifact'" in finished["preview"]
    assert api.get("/v1/artifacts").json()["artifacts"] == []


# both backends and the terminal -------------------------------------------------------------


def test_both_backends_list_a_sessions_artifacts(api, provider, daemon, home):
    session_id = new_session(api)
    artifact_id = _artifact_turn(api, provider, session_id)
    token = (home / "serve.token").read_text().strip()
    config = load_config()

    async def remote():
        backend = RemoteBackend(config, f"http://127.0.0.1:{daemon.port}", token)
        try:
            return await backend.artifacts(session_id)
        finally:
            await backend.aclose()

    (via_daemon,) = asyncio.run(remote())
    local = LocalBackend(config, can_ask=False)
    try:
        (direct,) = asyncio.run(local.artifacts(session_id))
        assert asyncio.run(local.artifacts("other")) == []
    finally:
        local.close()
    keys = ("id", "title", "kind", "version", "versions", "excerpt", "pinned", "session_id")
    assert {k: via_daemon[k] for k in keys} == {k: direct[k] for k in keys}
    assert direct["id"] == artifact_id


def test_gary_artifacts_lists_shows_and_exports(api, provider, daemon, tmp_path, capsys):
    artifact_id = _artifact_turn(api, provider, new_session(api))
    assert main(["artifacts"]) == 0
    out = capsys.readouterr().out
    assert artifact_id in out and "Pomodoro" in out and "html" in out and "Artifacts" in out
    assert main(["artifacts", "show", artifact_id]) == 0
    assert capsys.readouterr().out.strip() == PAGE
    assert main(["artifacts", "export", artifact_id, str(tmp_path)]) == 0
    assert (tmp_path / "Pomodoro.html").read_text() == PAGE
    assert main(["artifacts", "show", "art-none"]) == 1


def test_the_terminal_rows_say_what_was_made():
    from gary.artifacts import artifact_row

    row = artifact_row({"title": "T", "kind": "code", "language": "python", "version": 3})
    assert row == "T · code/python · v3 · open in the app: Artifacts"
    made = artifact_row({"title": "T", "kind": "html", "version": 1, "action": "create"})
    assert made == "v1 · open in the app: Artifacts"  # its summary says "create html: T"
