"""Themes: ids, the store on disk, the config sections, and every /v1/themes route against a fake
GitHub (port 7528) and a fake theme website (port 7529)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import httpx2
import pytest

from gary.config import DEFAULT_MARKET, ConfigError, parse_config
from gary.configedit import ChangeError, ConfigEditor
from gary.server.app import API_LEVEL
from gary.server.http import Response
from gary.server.info import TOKEN_FILE
from gary.themes import market as market_module
from gary.themes import schema
from gary.themes.ids import ThemeIdError, parse_id
from gary.themes.store import ThemeInvalid, ThemeStore, active_id
from tests import test_serve as serve
from tests.fake_themes import FakeGitHub, FakeSite

# the real daemon's provider fixture, shared with test_serve
provider = serve.provider

GITHUB_PORT, SITE_PORT = 7528, 7529
SHA1, SHA2 = "a" * 40, "b" * 40

DUSK = {
    "gary_theme": 1,
    "name": "Dusk",
    "author": "someone",
    "description": "Calm teal on blue-black.",
    "version": "1.0",
    "colors": {"bg": "#101820", "accent": "#4fd1c5", "text": "#e8f0f2"},
}


def listing(theme_id: str = "someone/dusk", sha: str = SHA1, **over) -> dict:
    owner, repo, *folder = [*theme_id.split("/"), ""][:2] + theme_id.split("/")[2:]
    full, errors = schema.validate(DUSK)
    assert full is not None, errors
    return {
        "id": theme_id,
        "repo": f"{owner}/{repo}",
        "path": "/".join(folder),
        "sha": sha,
        "url": f"https://github.com/{owner}/{repo}",
        "name": "Dusk",
        "author": "someone",
        "description": "Calm teal on blue-black.",
        "version": "1.0",
        "theme": DUSK,
        "installs": 7,
        "created_at": "2026-12-01T10:00:00Z",
        "updated_at": "2026-12-02T10:00:00Z",
        **over,
    }


# ids -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind", "key"),
    [
        ("gary", "builtin", "gary"),
        ("Someone/Dusk", "market", "someone/dusk"),
        ("a/b.c_d-e", "market", "a/b.c_d-e"),
        ("owner/repo/Folder/sub", "market", "owner/repo/folder/sub"),
        ("owner/repo/a/b/c/d", "market", "owner/repo/a/b/c/d"),
        ("owner-1/.github", "market", "owner-1/.github"),
        ("file/my-theme", "file", "file/my-theme"),
        ("file/My_Theme.v2", "file", "file/My_Theme.v2"),
    ],
)
def test_ids_that_are_fine(text, kind, key):
    tid = parse_id(text)
    assert (tid.kind, tid.id) == (kind, key)


@pytest.mark.parametrize(
    "text",
    [
        "",
        None,
        5,
        "dusk",
        "/",
        "owner/",
        "/repo",
        "owner//repo",
        "owner/repo/",
        "owner/repo//x",
        "owner/..",
        "owner/.",
        "owner/repo/..",
        "owner/repo/.",
        "owner/repo/a/..",
        "../x",
        "../../etc/passwd",
        "owner/repo/../../x",
        "%2e%2e/x",
        "owner/%2e%2e",
        "owner/repo%2fx",
        "owner/repo/a%2fb",
        "own er/repo",
        "owner/re po",
        "owner/repo\n",
        "owner\n/repo",
        "owner/repo/a/b/c/d/e",
        "-x_/repo",
        "own_er/repo",
        "x" * 40 + "/repo",
        "owner/" + "r" * 101,
        "owner/repo/" + "f" * 61,
        "owner/repo/\u0131",
        "owner/rep\u00f6",
        "file/",
        "file/.hidden",
        "file/..",
        "file/a b",
        "file/x\n",
        "file\\x",
        "C:/x",
        "owner/repo?x=1",
        "owner/repo#x",
        "owner/repo:x",
    ],
)
def test_ids_that_are_refused(text):
    with pytest.raises(ThemeIdError):
        parse_id(text)


def test_three_parts_that_start_with_file_are_a_repo_called_file_not_a_file_theme():
    assert parse_id("file/a/b").kind == "market"  # owner `file`; a file theme has two parts


def test_the_id_and_the_folder_are_lower_case():
    # the website lists only themes whose folder is lower case, so the id says where the file is
    tid = parse_id("Owner/Repo/Themes/Dusk")
    assert (tid.id, tid.folder, tid.full_repo) == (
        "owner/repo/themes/dusk",
        "themes/dusk",
        "owner/repo",
    )


# the store -------------------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path) -> ThemeStore:
    return ThemeStore(tmp_path / "home")


def test_a_fresh_store_lists_only_gary(store):
    entries = store.list()
    assert [(e["id"], e["source"]) for e in entries] == [("gary", "builtin")]
    assert entries[0]["theme"] == schema.default_theme()
    assert active_id("gary", entries) == "gary"
    assert active_id("someone/dusk", entries) == "gary"


def test_a_file_the_user_dropped_in_is_a_file_theme(store):
    store.dir.mkdir(parents=True)
    (store.dir / "mine.json").write_text(json.dumps(DUSK))
    entry = store.list()[1]
    assert (entry["id"], entry["source"]) == ("file/mine", "file")
    assert entry["theme"]["colors"]["bg"] == "#101820" and "problem" not in entry
    assert store.get(parse_id("file/mine")) == entry
    assert active_id("file/mine", store.list()) == "file/mine"


def test_broken_stored_files_are_listed_with_a_problem_and_never_break_the_list(store):
    store.dir.mkdir(parents=True)
    bad_colour = {**DUSK, "colors": {**DUSK["colors"], "bg": "#e8f0f2"}}  # no contrast
    (store.dir / "good.json").write_text(json.dumps(DUSK))
    (store.dir / "notjson.json").write_text("{nope")
    (store.dir / "nocontrast.json").write_text(json.dumps(bad_colour))
    (store.dir / "extra.json").write_text(json.dumps({**DUSK, "css": "a{}"}))
    (store.dir / "array.json").write_text("[1, 2]")
    (store.dir / "binary.json").write_bytes(b"\xff\xfe\x00")
    (store.dir / "huge.json").write_text(" " * (schema.MAX_BYTES + 10) + json.dumps(DUSK))
    (store.dir / "deep.json").write_text("[" * 100_000)

    by_id = {e["id"]: e for e in store.list()}
    assert "problem" not in by_id["file/good"]
    for name in ("notjson", "nocontrast", "extra", "array", "binary", "huge", "deep"):
        entry = by_id[f"file/{name}"]
        assert entry["theme"] is None and entry["problem"], name
    assert "valid JSON" in by_id["file/notjson"]["problem"]
    assert by_id["file/extra"]["problem"].startswith("css:")
    assert "contrast" in by_id["file/nocontrast"]["problem"]
    assert "larger" in by_id["file/huge"]["problem"]
    assert active_id("file/extra", store.list()) == "gary"  # a broken theme is never active


def test_files_that_are_not_themes_are_left_alone(store, tmp_path):
    store.dir.mkdir(parents=True)
    (store.dir / "note.txt").write_text("hi")
    (store.dir / ".hidden.json").write_text(json.dumps(DUSK))
    (store.dir / "has space.json").write_text(json.dumps(DUSK))
    (store.dir / "folder.json").mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(DUSK))
    (store.dir / "link.json").symlink_to(outside)
    assert [e["id"] for e in store.list()] == ["gary"]


def test_a_market_theme_is_stored_with_where_it_came_from_and_updates_in_place(store):
    tid = parse_id("Someone/Pack/Dusk")
    entry, first = store.save_market(tid, SHA1, DUSK)
    assert first is True
    assert entry["id"] == "someone/pack/dusk" and entry["source"] == "market"
    assert (entry["repo"], entry["path"], entry["sha"]) == ("someone/pack", "dusk", SHA1)
    assert entry["installed_at"].endswith("Z") and entry["theme"]["name"] == "Dusk"
    stored = store.dir / "market" / "someone~pack~dusk.json"
    assert json.loads(stored.read_text())["theme"] == DUSK

    entry2, first2 = store.save_market(tid, SHA2, {**DUSK, "version": "1.1"})
    assert first2 is False and entry2["sha"] == SHA2 and entry2["theme"]["version"] == "1.1"
    assert [e["id"] for e in store.list()] == ["gary", "someone/pack/dusk"]

    assert store.remove(tid) is True and store.remove(tid) is False
    assert [e["id"] for e in store.list()] == ["gary"]


def test_the_store_checks_a_theme_before_it_keeps_it(store):
    tid = parse_id("someone/dusk")
    with pytest.raises(ThemeInvalid) as raised:
        store.save_market(tid, SHA1, {**DUSK, "colors": {"bg": "#000000"}})
    assert any("colors.accent" in e for e in raised.value.errors)
    with pytest.raises(ThemeInvalid):
        store.save_market(tid, SHA1, {**DUSK, "evil": "url(http://x)"})
    with pytest.raises(ValueError):
        store.save_market(tid, "main", DUSK)
    with pytest.raises(ValueError):
        store.save_market(parse_id("file/x"), SHA1, DUSK)
    assert not (store.dir / "market").exists()


def test_a_market_file_that_was_changed_by_hand_shows_its_problem(store):
    tid = parse_id("someone/dusk")
    store.save_market(tid, SHA1, DUSK)
    path = store.dir / "market" / "someone~dusk.json"
    record = json.loads(path.read_text())
    record["theme"]["colors"]["accent"] = "red"
    path.write_text(json.dumps(record))
    entry = store.get(tid)
    assert entry["theme"] is None and entry["problem"].startswith("colors.accent")
    assert entry["sha"] == SHA1  # where it came from is still known
    path.write_text("[]")
    assert store.get(tid)["problem"]
    (store.dir / "market" / "not~an~id~at~all~x~y.json").write_text("{}")
    (store.dir / "market" / "Upper~case.json").write_text("{}")  # not what the store writes
    assert [e["id"] for e in store.list()] == ["gary", "someone/dusk"]


def test_gary_cannot_be_removed(store):
    with pytest.raises(ValueError):
        store.remove(parse_id("gary"))


# config ----------------------------------------------------------------------------------------


def test_the_config_has_the_theme_and_the_market_with_defaults(tmp_path):
    config = parse_config(tmp_path, "")
    assert config.appearance.theme == "gary" and config.themes.market == DEFAULT_MARKET
    config = parse_config(
        tmp_path,
        '[appearance]\ntheme = "Someone/Dusk"\n[themes]\nmarket = "http://127.0.0.1:7529/"\n',
    )
    assert config.appearance.theme == "someone/dusk"
    assert config.themes.market == "http://127.0.0.1:7529"
    assert parse_config(tmp_path, '[themes]\nmarket = ""\n').themes.market == ""


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('[appearance]\ntheme = "../x"\n', "[appearance] theme"),
        ('[appearance]\ntheme = "dusk"\n', "[appearance] theme"),
        ("[appearance]\ntheme = 3\n", "[appearance] theme"),
        ('[appearance]\ncolour = "red"\n', "unknown keys"),
        ("appearance = 1\n", "[appearance] must be a table"),
        ('[themes]\nmarket = "ftp://x.y"\n', "[themes] market"),
        ('[themes]\nmarket = "gary-agent.space"\n', "[themes] market"),
        ('[themes]\nmarket = "https://u:p@x.y"\n', "[themes] market"),
        ('[themes]\nmarket = "https://x.y:99999"\n', "[themes] market"),
        ('[themes]\nmarket = "https://x.y/?a=1"\n', "without ? or #"),
        ("[themes]\nmarket = 5\n", "[themes] market"),
        ('[themes]\nurl = "https://x.y"\n', "unknown keys"),
        ("themes = []\n", "[themes] must be a table"),
    ],
)
def test_config_errors_for_the_theme_sections(tmp_path, text, message):
    with pytest.raises(ConfigError, match=re.escape(message)):
        parse_config(tmp_path, text)


def test_the_editor_writes_the_theme_and_the_market_and_keeps_comments(tmp_path):
    (tmp_path / "config.toml").write_text(
        '# my config\nmodel = "anthropic/claude-opus-5-5"  # the model\n'
    )
    editor = ConfigEditor(tmp_path)
    config, restart = editor.change({"appearance": {"theme": "Someone/Dusk"}})
    assert config.appearance.theme == "someone/dusk" and restart == []
    config, _ = editor.change({"themes": {"market": " https://example.org/ "}})
    assert config.themes.market == "https://example.org"
    text = (tmp_path / "config.toml").read_text()
    assert "# my config" in text and "# the model" in text
    assert 'theme = "someone/dusk"' in text
    for bad in (
        {"appearance": {"theme": "../x"}},
        {"appearance": {}},
        {"appearance": {"theme": "gary", "x": 1}},
        {"themes": {"market": "ftp://x"}},
        {"themes": {"market": 3}},
        {"themes": {}},
        {"themes": {"market": "", "x": 1}},
    ):
        with pytest.raises(ChangeError):
            editor.change(bad)
    assert (tmp_path / "config.toml").read_text() == text  # nothing half written


# the routes ------------------------------------------------------------------------------------


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub(GITHUB_PORT).start()
    monkeypatch.setenv("GARY_THEMES_GITHUB_API", f"{fake.url}/api")
    monkeypatch.setenv("GARY_THEMES_GITHUB_RAW", f"{fake.url}/raw")
    yield fake
    fake.stop()


@pytest.fixture
def site():
    fake = FakeSite(SITE_PORT).start()
    yield fake
    fake.stop()


CONFIG_COMMENTS = "# my own comment\n"


@pytest.fixture
def themed(provider, home, github, site):
    """A real daemon whose marketplace is the fake site and whose GitHub is the fake one."""
    (home / "config.toml").write_text(
        CONFIG_COMMENTS + serve.CONFIG + f'\n[themes]\nmarket = "{site.url}"  # the site\n',
        encoding="utf-8",
    )
    running = serve.Daemon().start()
    token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{running.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    ) as client:
        yield client
    running.close()


def wait_for(check, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def test_the_api_level_and_the_login(themed):
    assert themed.get("/v1/health").json()["api"] == API_LEVEL >= 24
    with httpx2.Client(base_url=str(themed.base_url)) as bare:
        assert bare.get("/v1/themes").status_code == 401
        assert bare.put("/v1/themes/active", json={"id": "gary"}).status_code == 401
        assert bare.post("/v1/themes/install", json={"id": "a/b"}).status_code == 401
        assert bare.delete("/v1/themes/file%2Fx").status_code == 401
        assert bare.get("/v1/themes/market").status_code == 401


def test_the_list_starts_with_gary_and_the_config_says_the_same(themed):
    body = themed.get("/v1/themes").json()
    assert body["active"] == "gary" and body["schema"] == schema.SCHEMA
    assert [e["id"] for e in body["themes"]] == ["gary"]
    assert body["themes"][0]["theme"] == schema.default_theme()
    config = themed.get("/v1/config").json()
    assert config["appearance"] == {"theme": "gary"}
    assert config["themes"] == {"market": f"http://127.0.0.1:{SITE_PORT}"}


def test_a_theme_file_is_used_and_the_choice_is_written_with_comments_kept(themed, home):
    (home / "themes").mkdir()
    (home / "themes" / "mine.json").write_text(json.dumps(DUSK))
    (home / "themes" / "broken.json").write_text('{"gary_theme": 1}')

    listed = themed.get("/v1/themes").json()
    assert [e["id"] for e in listed["themes"]] == ["gary", "file/broken", "file/mine"]
    assert listed["themes"][1]["problem"] and listed["themes"][1]["theme"] is None

    answer = themed.put("/v1/themes/active", json={"id": "file/mine"})
    assert answer.status_code == 200 and answer.json()["active"] == "file/mine"
    assert themed.get("/v1/themes").json()["active"] == "file/mine"
    assert themed.get("/v1/config").json()["appearance"]["theme"] == "file/mine"
    text = (home / "config.toml").read_text()
    assert CONFIG_COMMENTS in text and "# the site" in text and 'theme = "file/mine"' in text

    assert themed.put("/v1/themes/active", json={"id": "file/broken"}).status_code == 409
    assert themed.put("/v1/themes/active", json={"id": "file/nothere"}).status_code == 404
    assert themed.put("/v1/themes/active", json={"id": "someone/nothere"}).status_code == 404
    for bad in ("../x", "", None, 4, "file/../x"):
        assert themed.put("/v1/themes/active", json={"id": bad}).status_code == 400
    assert themed.put("/v1/themes/active", json={}).status_code == 400
    assert themed.get("/v1/themes").json()["active"] == "file/mine"

    assert themed.put("/v1/themes/active", json={"id": "gary"}).json()["active"] == "gary"


def test_an_active_theme_that_breaks_or_goes_missing_falls_back_to_gary(themed, home):
    (home / "themes").mkdir()
    path = home / "themes" / "mine.json"
    path.write_text(json.dumps(DUSK))
    themed.put("/v1/themes/active", json={"id": "file/mine"})
    path.write_text("{")
    body = themed.get("/v1/themes").json()
    assert body["active"] == "gary"
    assert body["themes"][1]["problem"]
    path.unlink()
    assert themed.get("/v1/themes").json()["active"] == "gary"
    # the file still says what the owner chose; GET /v1/themes is what the apps follow
    assert themed.get("/v1/config").json()["appearance"]["theme"] == "file/mine"


def test_install_asks_github_for_the_head_pins_it_and_stores_the_checked_theme(
    themed, github, site, home
):
    github.put("someone/dusk", SHA1, "gary-theme.json", DUSK)

    answer = themed.post("/v1/themes/install", json={"id": "Someone/Dusk"})
    assert answer.status_code == 200, answer.text
    entry = answer.json()["theme"]
    assert (entry["id"], entry["source"], entry["repo"], entry["path"]) == (
        "someone/dusk",
        "market",
        "someone/dusk",
        "",
    )
    assert entry["sha"] == SHA1 and entry["installed_at"]
    assert entry["theme"]["colors"]["glow"]  # defaults filled in by the daemon's own check
    assert entry["theme"]["scheme"] == "dark" and "problem" not in entry

    head, raw = github.requests
    assert head.path == "/api/repos/someone/dusk/commits/HEAD"
    assert head.headers["accept"] == "application/vnd.github.sha"
    assert head.headers["user-agent"].startswith("gary-agent/")
    assert raw.path == f"/raw/someone/dusk/{SHA1}/gary-theme.json"
    assert (home / "themes" / "market" / "someone~dusk.json").is_file()
    assert [e["id"] for e in themed.get("/v1/themes").json()["themes"]] == [
        "gary",
        "someone/dusk",
    ]
    assert wait_for(lambda: site.installed == ["someone/dusk"])


def test_install_in_a_folder_with_a_given_commit_and_again_as_an_update(themed, github, site, home):
    github.put("someone/pack", SHA1, "themes/dusk/gary-theme.json", DUSK, head=False)
    body = {"id": "someone/pack/themes/dusk", "sha": SHA1.upper()}
    first = themed.post("/v1/themes/install", json=body).json()["theme"]
    assert (first["id"], first["path"], first["sha"]) == (
        "someone/pack/themes/dusk",
        "themes/dusk",
        SHA1,
    )
    assert [r.path for r in github.requests] == [
        f"/raw/someone/pack/{SHA1}/themes/dusk/gary-theme.json"
    ]

    github.put("someone/pack", SHA2, "themes/dusk/gary-theme.json", {**DUSK, "version": "1.1"})
    second = themed.post("/v1/themes/install", json={"id": "someone/pack/themes/dusk"}).json()
    assert second["theme"]["sha"] == SHA2 and second["theme"]["theme"]["version"] == "1.1"
    stored = list((home / "themes" / "market").iterdir())
    assert [p.name for p in stored] == ["someone~pack~themes~dusk.json"]
    # the website is told about a first install only, and the second one is an update
    assert wait_for(lambda: site.installed == ["someone/pack/themes/dusk"])
    time.sleep(0.3)
    assert site.installed == ["someone/pack/themes/dusk"]


def test_a_website_that_is_down_does_not_fail_an_install(themed, github, site):
    github.put("someone/dusk", SHA1, "gary-theme.json", DUSK)
    site.status = 500
    assert themed.post("/v1/themes/install", json={"id": "someone/dusk"}).status_code == 200
    site.stop()
    github.put("someone/other", SHA1, "gary-theme.json", DUSK)
    assert themed.post("/v1/themes/install", json={"id": "someone/other"}).status_code == 200


def test_the_marketplace_is_not_told_when_it_is_off(themed, github, site):
    themed.patch("/v1/config", json={"themes": {"market": ""}})
    github.put("someone/dusk", SHA1, "gary-theme.json", DUSK)
    assert themed.post("/v1/themes/install", json={"id": "someone/dusk"}).status_code == 200
    time.sleep(0.3)
    assert site.requests == [] and site.installed == []


def test_an_invalid_theme_is_refused_with_the_validators_list_and_nothing_is_kept(
    themed, github, home
):
    bad = {**DUSK, "background": "url(http://evil)", "colors": {**DUSK["colors"], "bg": "red"}}
    github.put("someone/bad", SHA1, "gary-theme.json", bad)
    answer = themed.post("/v1/themes/install", json={"id": "someone/bad"})
    assert answer.status_code == 422
    body = answer.json()
    assert body["error"] and isinstance(body["errors"], list)
    assert any(e.startswith("background:") for e in body["errors"])
    assert any(e.startswith("colors.bg:") for e in body["errors"])
    unreadable = {**DUSK, "colors": {**DUSK["colors"], "text": "#101820"}}
    github.put("someone/dim", SHA1, "gary-theme.json", unreadable)
    dim = themed.post("/v1/themes/install", json={"id": "someone/dim"})
    assert dim.status_code == 422 and any("contrast" in e for e in dim.json()["errors"])
    assert not (home / "themes").exists() or not list((home / "themes").rglob("*.json"))

    github.put("someone/css", SHA1, "gary-theme.json", b"body { color: red }")
    css = themed.post("/v1/themes/install", json={"id": "someone/css"})
    assert css.status_code == 422 and "JSON" in css.json()["error"]
    github.put("someone/arr", SHA1, "gary-theme.json", b"[1]")
    assert themed.post("/v1/themes/install", json={"id": "someone/arr"}).status_code == 422
    github.put("someone/bin", SHA1, "gary-theme.json", b"\xff\xfe")
    assert themed.post("/v1/themes/install", json={"id": "someone/bin"}).status_code == 422


def test_a_theme_file_over_the_size_cap_is_refused(themed, github):
    padding = " " * (schema.MAX_BYTES - len(json.dumps(DUSK)))
    exact = json.dumps(DUSK) + padding
    assert len(exact) == schema.MAX_BYTES
    github.put("someone/exact", SHA1, "gary-theme.json", exact.encode())
    assert themed.post("/v1/themes/install", json={"id": "someone/exact"}).status_code == 200

    github.put("someone/big", SHA1, "gary-theme.json", (exact + " ").encode())
    answer = themed.post("/v1/themes/install", json={"id": "someone/big"})
    assert answer.status_code == 422 and "larger than 16 KB" in answer.json()["error"]
    github.put("someone/huge", SHA1, "gary-theme.json", b" " * (5 * 1024 * 1024))
    assert themed.post("/v1/themes/install", json={"id": "someone/huge"}).status_code == 422
    assert [e["id"] for e in themed.get("/v1/themes").json()["themes"]] == [
        "gary",
        "someone/exact",
    ]


def test_install_does_not_follow_a_redirect(themed, github, site):
    github.put("someone/dusk", SHA1, "gary-theme.json", DUSK)
    github.redirect = f"{site.url}/api/themes"  # somewhere that must stay unasked
    answer = themed.post("/v1/themes/install", json={"id": "someone/dusk"})
    assert answer.status_code == 502 and "somewhere else" in answer.json()["error"]
    github.redirect = None

    # a redirect on the file itself, after the commit was found
    answer_from = github.answer
    github.handler = lambda request: (
        Response(302, headers={"location": f"{site.url}/x"})
        if request.path.startswith("/raw/")
        else answer_from(request)
    )
    answer = themed.post("/v1/themes/install", json={"id": "someone/dusk"})
    assert answer.status_code == 502 and "somewhere else" in answer.json()["error"]
    assert site.requests == []
    assert [e["id"] for e in themed.get("/v1/themes").json()["themes"]] == ["gary"]


def test_install_errors_say_what_went_wrong_in_plain_words(themed, github):
    assert themed.post("/v1/themes/install", json={"id": "someone/none"}).status_code == 404
    github.put("someone/dusk", SHA1, "gary-theme.json", DUSK)
    missing = themed.post("/v1/themes/install", json={"id": "someone/dusk/folder"})
    assert missing.status_code == 404 and "no gary-theme.json" in missing.json()["error"]
    unpinned = themed.post("/v1/themes/install", json={"id": "someone/dusk", "sha": SHA2})
    assert unpinned.status_code == 404

    github.status = 403
    limited = themed.post("/v1/themes/install", json={"id": "someone/dusk"})
    assert limited.status_code == 502 and "limiting" in limited.json()["error"]
    github.status = 500
    broken = themed.post("/v1/themes/install", json={"id": "someone/dusk"})
    assert broken.status_code == 502 and "error 500" in broken.json()["error"]
    github.status = None

    github.head_body = b"not a sha"
    nosha = themed.post("/v1/themes/install", json={"id": "someone/dusk"})
    assert nosha.status_code == 502 and "commit id" in nosha.json()["error"]
    github.head_body = (SHA1 + "\n<script>").encode()
    assert themed.post("/v1/themes/install", json={"id": "someone/dusk"}).status_code == 502
    github.head_body = None

    github.stop()
    gone = themed.post("/v1/themes/install", json={"id": "someone/dusk"})
    assert gone.status_code == 502 and "Could not reach GitHub" in gone.json()["error"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"id": ""},
        {"id": 5},
        {"id": "dusk"},
        {"id": "../x"},
        {"id": "%2e%2e/x"},
        {"id": "owner/repo/.."},
        {"id": "owner/repo\n"},
        {"id": "owner/repo/a/b/c/d/e"},
        {"id": "gary"},
        {"id": "file/mine"},
        {"id": "someone/dusk", "sha": "main"},
        {"id": "someone/dusk", "sha": "a" * 39},
        {"id": "someone/dusk", "sha": "a" * 41},
        {"id": "someone/dusk", "sha": "g" * 40},
        {"id": "someone/dusk", "sha": 5},
        {"id": "someone/dusk", "sha": ""},
        {"id": "someone/dusk", "sha": "../../x" + "a" * 33},
    ],
)
def test_install_refuses_a_bad_id_or_commit_before_it_asks_anyone(themed, github, body):
    answer = themed.post("/v1/themes/install", json=body)
    assert answer.status_code == 400 and answer.json()["error"]
    assert github.requests == []


def test_a_theme_is_removed_and_the_active_one_falls_back_to_gary(themed, github, home):
    github.put("someone/pack", SHA1, "a/b/gary-theme.json", DUSK)
    github.put("someone/dusk", SHA1, "gary-theme.json", DUSK)
    themed.post("/v1/themes/install", json={"id": "someone/pack/a/b"})
    themed.post("/v1/themes/install", json={"id": "someone/dusk"})
    (home / "themes" / "mine.json").write_text(json.dumps(DUSK))
    themed.put("/v1/themes/active", json={"id": "someone/pack/a/b"})
    assert themed.get("/v1/themes").json()["active"] == "someone/pack/a/b"

    # the id is url-encoded, slashes too
    answer = themed.delete("/v1/themes/someone%2Fpack%2Fa%2Fb")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["deleted"] == "someone/pack/a/b" and body["active"] == "gary"
    assert [e["id"] for e in body["themes"]] == ["gary", "someone/dusk", "file/mine"]
    assert 'theme = "gary"' in (home / "config.toml").read_text()
    assert themed.get("/v1/config").json()["appearance"]["theme"] == "gary"

    # one that was not active leaves the choice alone
    themed.put("/v1/themes/active", json={"id": "file/mine"})
    assert themed.delete("/v1/themes/someone/dusk").json()["active"] == "file/mine"
    assert themed.delete("/v1/themes/file%2Fmine").json()["active"] == "gary"
    assert not (home / "themes" / "mine.json").exists()
    assert themed.delete("/v1/themes/file%2Fmine").status_code == 404
    assert themed.delete("/v1/themes/someone%2Fdusk").status_code == 404


def test_gary_is_not_removed_and_a_bad_id_deletes_nothing(themed, home, tmp_path):
    assert themed.delete("/v1/themes/gary").status_code == 409
    assert themed.get("/v1/themes").json()["themes"][0]["id"] == "gary"

    (home / "themes").mkdir()
    (home / "themes" / "mine.json").write_text(json.dumps(DUSK))
    precious = home / "config.toml"
    outside = tmp_path / "keep.json"
    outside.write_text("keep")
    for raw in (
        "..",
        "%2e%2e",
        "file%2F..%2Fconfig",
        "file%2F%2e%2e%2F%2e%2e%2Fkeep",
        "file%2F..%2F..%2F..%2Fkeep",
        "..%2Fkeep",
        "file%2Fmine.json",
        "file%2Fmine%00",
        "file/%2e%2e/config.toml",
        "someone%2Fdusk%2F..",
        "active",
        "install",
        "market",
        "file%252Fmine",
        "file//mine",
        "file/mine/",
    ):
        answer = themed.request("DELETE", f"/v1/themes/{raw}")
        assert answer.status_code in (400, 404), (raw, answer.status_code)
    assert (home / "themes" / "mine.json").is_file() and precious.is_file() and outside.is_file()


def test_gary_own_tools_cannot_change_the_look(themed):
    marked = {"x-gary-agent": "gary"}
    assert themed.get("/v1/themes", headers=marked).status_code == 200
    assert themed.put("/v1/themes/active", json={"id": "gary"}, headers=marked).status_code == 403
    assert themed.post("/v1/themes/install", json={"id": "a/b"}, headers=marked).status_code == 403
    assert themed.delete("/v1/themes/file%2Fx", headers=marked).status_code == 403


def test_the_market_list_is_passed_on_with_installed_and_update(themed, github, site):
    site.listing = [listing("someone/dusk", SHA1), listing("other/night", SHA2)]
    site.total = 41
    github.put("someone/dusk", SHA1, "gary-theme.json", DUSK)
    themed.post("/v1/themes/install", json={"id": "someone/dusk"})

    body = themed.get("/v1/themes/market", params={"q": "dus k", "sort": "top"}).json()
    assert body["total"] == 41 and "stale" not in body and "off" not in body
    first, second = body["themes"]
    assert (first["id"], first["installed"], first["update"]) == ("someone/dusk", True, False)
    assert (second["id"], second["installed"], second["update"]) == ("other/night", False, False)
    assert first["theme"]["colors"]["glow"] and first["theme"]["scheme"] == "dark"
    assert (first["name"], first["author"], first["installs"]) == ("Dusk", "someone", 7)
    assert set(first) == {
        "id", "repo", "path", "sha", "url", "name", "author", "description", "version",
        "theme", "installs", "created_at", "updated_at", "installed", "update", "has_css",
    }  # fmt: skip
    assert first["has_css"] is False
    asked = [r for r in site.seen("/api/themes") if r.method == "GET"][0]
    assert asked.query == {"q": "dus k", "sort": "top", "limit": "100", "offset": "0"}

    # the website has a newer commit than the one that is installed: an update, no refetch
    site.listing = [listing("someone/dusk", SHA2)]
    again = themed.get("/v1/themes/market", params={"q": "dus k", "sort": "top"}).json()
    assert again["themes"][0]["sha"] == SHA1 and again["themes"][0]["update"] is False
    other = themed.get("/v1/themes/market", params={"q": "other", "sort": "top"}).json()
    assert other["themes"][0]["sha"] == SHA2 and other["themes"][0]["update"] is True
    assert themed.get("/v1/themes/market", params={"q": "other", "sort": "top"}).json() == other


def test_the_market_list_is_cached_for_five_minutes_per_query(themed, site):
    assert market_module.LIST_TTL == 300
    site.listing = [listing()]
    for _ in range(3):
        assert len(themed.get("/v1/themes/market").json()["themes"]) == 1
    assert len(site.seen("/api/themes")) == 1
    themed.get("/v1/themes/market", params={"sort": "top"})
    themed.get("/v1/themes/market", params={"q": "x"})
    assert len(site.seen("/api/themes")) == 3
    # new is the default sort, and a query is trimmed before it is used
    themed.get("/v1/themes/market", params={"sort": "new", "q": "  "})
    assert len(site.seen("/api/themes")) == 3


def test_an_old_list_is_asked_for_again_and_kept_as_stale_when_the_website_is_down(
    themed, site, monkeypatch
):
    site.listing = [listing()]
    assert themed.get("/v1/themes/market").status_code == 200
    monkeypatch.setattr(market_module, "LIST_TTL", 0.0)
    site.listing = [listing("other/night")]
    fresh = themed.get("/v1/themes/market").json()
    assert fresh["themes"][0]["id"] == "other/night" and "stale" not in fresh

    site.status = 503
    down = themed.get("/v1/themes/market")
    assert down.status_code == 502
    body = down.json()
    assert body["stale"] is True and "error 503" in body["error"]
    assert [t["id"] for t in body["themes"]] == ["other/night"]  # the last list that worked

    site.stop()
    assert themed.get("/v1/themes/market").json()["stale"] is True
    # a query nobody asked before has nothing to fall back on
    plain = themed.get("/v1/themes/market", params={"q": "never"})
    assert plain.status_code == 502 and "stale" not in plain.json() and plain.json()["error"]
    assert "themes" not in plain.json()


def test_the_website_being_down_is_a_plain_502(themed, site):
    site.status = 500
    answer = themed.get("/v1/themes/market")
    assert answer.status_code == 502 and answer.json() == {
        "error": "The marketplace answered with error 500."
    }
    site.status = None
    site.body = b"<html>not json</html>"
    assert (
        "does not understand" in themed.get("/v1/themes/market", params={"q": "a"}).json()["error"]
    )
    site.body = b'{"themes": "no"}'
    assert themed.get("/v1/themes/market", params={"q": "b"}).status_code == 502
    site.body = b"[]"
    assert themed.get("/v1/themes/market", params={"q": "c"}).status_code == 502
    site.body = b" " * (market_module.LIST_MAX_BYTES + 10)
    assert "more than" in themed.get("/v1/themes/market", params={"q": "d"}).json()["error"]
    site.stop()
    assert (
        "could not be reached" in themed.get("/v1/themes/market", params={"q": "e"}).json()["error"]
    )


def test_the_website_cannot_redirect_the_daemon(themed, site, github):
    site.redirect = f"{github.url}/api/themes"
    answer = themed.get("/v1/themes/market")
    assert answer.status_code == 502 and "error 302" in answer.json()["error"]
    assert github.requests == []


def test_a_theme_from_the_marketplace_is_checked_again_here(themed, site):
    worse = {**DUSK, "colors": {"bg": "#101820", "accent": "#101820", "text": "#e8f0f2"}}
    full, _ = schema.validate(DUSK)
    site.listing = [
        listing("someone/good"),
        listing("someone/lowcontrast", theme=worse),
        listing("someone/css", theme={**DUSK, "css": "body{}"}),
        listing("someone/url", theme={**DUSK, "colors": {**DUSK["colors"], "bg": "url(x)"}}),
        listing("someone/notatheme", theme="body { }"),
        listing("someone/missing", theme=None),
        listing("someone/../etc", sha=SHA1),
        listing("bad id", sha=SHA1),
        listing("file/mine"),
        listing("gary"),
        listing("someone/nosha", sha="main"),
        listing("someone/shortsha", sha="a" * 39),
        listing("someone/fullform", theme=full),  # the full theme, with `scheme`, is fine
        listing("someone/lies", name="<script>", author="x" * 900, description="<b>"),
        listing("someone/badurl", url="javascript:alert(1)"),
        listing("someone/otherurl", url="https://evil.example/x"),
        listing("someone/count", installs="lots", created_at=5, updated_at="y" * 90),
        "a string",
        None,
        5,
        {"id": 5},
    ]
    body = themed.get("/v1/themes/market").json()
    by_id = {t["id"]: t for t in body["themes"]}
    assert list(by_id) == [
        "someone/good",
        "someone/fullform",
        "someone/lies",
        "someone/badurl",
        "someone/otherurl",
        "someone/count",
    ]
    lies = by_id["someone/lies"]
    assert (lies["name"], lies["author"], lies["description"]) == (
        "Dusk",
        "someone",
        "Calm teal on blue-black.",
    )  # what the daemon checked, not what the website wrote beside it
    assert by_id["someone/badurl"]["url"] == "https://github.com/someone/badurl"
    assert by_id["someone/otherurl"]["url"] == "https://github.com/someone/otherurl"
    counted = by_id["someone/count"]
    assert (counted["installs"], counted["created_at"], len(counted["updated_at"])) == (0, "", 40)
    assert body["total"] >= 6


def test_a_market_id_in_another_case_is_one_theme(themed, site, github):
    site.listing = [listing("Someone/Dusk")]
    github.put("someone/dusk", SHA1, "gary-theme.json", DUSK)
    themed.post("/v1/themes/install", json={"id": "SOMEONE/DUSK"})
    item = themed.get("/v1/themes/market").json()["themes"][0]
    assert item["id"] == "someone/dusk" and item["installed"] is True


def test_the_marketplace_can_be_turned_off_and_on_from_the_config(themed, site):
    site.listing = [listing()]
    assert themed.get("/v1/themes/market").json()["themes"]
    answer = themed.patch("/v1/config", json={"themes": {"market": ""}})
    assert answer.status_code == 200 and answer.json()["themes"] == {"market": ""}
    assert themed.get("/v1/themes/market").json() == {"themes": [], "off": True}
    assert len(site.seen("/api/themes")) == 1  # off means it is not asked

    back = themed.patch("/v1/config", json={"themes": {"market": f"{site.url}/"}})
    assert back.json()["themes"]["market"] == site.url
    assert themed.get("/v1/themes/market").json()["themes"]

    for bad in ({"market": "javascript:alert(1)"}, {"market": 7}, {"market": "http://x y"}, {}):
        assert themed.patch("/v1/config", json={"themes": bad}).status_code == 400
    assert themed.get("/v1/config").json()["themes"]["market"] == site.url


def test_a_bad_sort_is_refused(themed, site):
    assert themed.get("/v1/themes/market", params={"sort": "hot"}).status_code == 400
    assert site.requests == []


def test_unknown_routes_and_methods(themed):
    assert themed.post("/v1/themes").status_code == 404
    assert themed.get("/v1/themes/active").status_code == 404
    assert themed.get("/v1/themes/install").status_code == 404
    assert themed.put("/v1/themes/market", json={}).status_code == 404
    assert themed.delete("/v1/themes").status_code == 404


def test_a_daemon_with_a_broken_theme_config_refuses_to_start_with_a_clear_error(home):
    home.mkdir(parents=True)
    (home / "config.toml").write_text('[appearance]\ntheme = "../../etc/passwd"\n')
    from gary.config import load_config

    with pytest.raises(ConfigError, match=r"\[appearance\] theme"):
        load_config()


def test_the_default_market_is_the_website():
    assert DEFAULT_MARKET == "https://gary-agent.space"
    assert Path(market_module.__file__).name == "market.py"
