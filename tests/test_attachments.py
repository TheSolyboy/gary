"""Attachments: stored as files under the Gary home, referenced from messages, and turned into
image, document or text blocks for the model right before each request."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx2
import pytest

from gary.agent.compression import estimate_tokens, render_for_summary
from gary.agent.events import TurnError
from gary.attachments import (
    MAX_IMAGE_BYTES,
    MAX_PER_TURN,
    TEXT_INLINE_CHARS,
    AttachmentError,
    Uploads,
    kind_for,
    media_type_for,
    safe_name,
)
from gary.config import ProviderConfig
from gary.providers.openai_compat import to_openai_messages
from gary.providers.registry import media_support
from gary.store import blocks_to_text
from tests import test_serve as serve
from tests.conftest import FAKE_MODEL, FakeRegistry, collect, make_agent, text_turn

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


# storing -------------------------------------------------------------------------------------


def test_names_and_kinds():
    assert safe_name("../../etc/passwd") == "passwd"
    assert safe_name("C:\\Users\\me\\photo.png") == "photo.png"
    assert safe_name("\x00\x1b") == "file"
    assert len(safe_name("a" * 300 + ".txt")) <= 120 and safe_name("a" * 300 + ".txt").endswith(
        ".txt"
    )
    assert media_type_for("x.PNG", "application/octet-stream") == "image/png"
    assert media_type_for("notes.md", "") == "text/plain"
    assert kind_for("x.png", "image/png") == "image"
    assert kind_for("x.pdf", "application/pdf") == "pdf"
    assert kind_for("main.py", "text/x-python") == "text"
    assert kind_for("data.json", "application/json") == "text"
    assert kind_for("movie.mp4", "video/mp4") == "video"


def test_an_upload_is_a_file_under_the_home_and_moves_into_the_session(home):
    uploads = Uploads(home)
    shot = uploads.save("shot.png", PNG, "image/png")
    assert shot.kind == "image" and shot.size == len(PNG)
    pending = home / "uploads" / "pending" / shot.id
    assert (pending / "shot.png").read_bytes() == PNG
    [claimed] = uploads.claim("s1", [shot.id])
    assert claimed.id == shot.id and not pending.exists()
    assert (home / "uploads" / "s1" / shot.id / "shot.png").is_file()
    # sent again in the same session: still found
    assert uploads.claim("s1", [shot.id])[0].id == shot.id
    # another session cannot take it
    with pytest.raises(AttachmentError):
        uploads.claim("s2", [shot.id])
    assert uploads.get("s1", shot.id)[0].name == "shot.png"
    assert uploads.get("s1", "../../etc") is None


def test_uploads_are_checked(home):
    uploads = Uploads(home)
    with pytest.raises(AttachmentError, match="empty"):
        uploads.save("a.txt", b"")
    with pytest.raises(AttachmentError, match="not a PNG"):
        uploads.save("a.png", b"not a png at all", "image/png")
    with pytest.raises(AttachmentError, match="not a PDF"):
        uploads.save("a.pdf", b"hello", "application/pdf")
    with pytest.raises(AttachmentError, match="images can be at most"):
        uploads.save("big.png", PNG + b"\0" * MAX_IMAGE_BYTES, "image/png")
    with pytest.raises(AttachmentError, match="no upload"):
        uploads.claim("s1", ["../../x"])
    ids = [uploads.save(f"{i}.txt", b"x").id for i in range(MAX_PER_TURN + 1)]
    with pytest.raises(AttachmentError, match="at most"):
        uploads.claim("s1", ids)


def test_pending_uploads_are_cleaned_up_after_a_day(home):
    uploads = Uploads(home)
    old = uploads.save("old.txt", b"old")
    assert uploads.prune_pending(now=old.created_at + 25 * 3600) == 1
    assert not (home / "uploads" / "pending" / old.id).exists()


# what the model reads ------------------------------------------------------------------------


def _session_with(home, *files: tuple[str, bytes, str]) -> tuple[Uploads, list[dict[str, Any]]]:
    uploads = Uploads(home)
    saved = [uploads.save(name, data, media) for name, data, media in files]
    blocks = [a.block() for a in uploads.claim("s1", [a.id for a in saved])]
    return uploads, blocks


def test_expand_turns_references_into_model_blocks(home):
    long = "x" * (TEXT_INLINE_CHARS + 10)
    uploads, blocks = _session_with(
        home,
        ("shot.png", PNG, "image/png"),
        ("paper.pdf", PDF, "application/pdf"),
        ("notes.md", b"# Notes\nhello", "text/markdown"),
        ("long.txt", long.encode(), "text/plain"),
        ("clip.mp4", b"\0\0\0 ftypmp4", "video/mp4"),
    )
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "plain"}]},
        {"role": "user", "content": [{"type": "text", "text": "look"}, *blocks]},
    ]
    out = uploads.expand_for_model("s1", messages)
    assert out[0] is messages[0]  # nothing to do: the same object
    content = out[1]["content"]
    kinds = [b["type"] for b in content]
    assert kinds == ["text", "text", "image", "document", "text", "text", "text"]
    image = content[2]
    assert image["source"] == {
        "type": "base64",
        "media_type": "image/png",
        "data": base64.b64encode(PNG).decode(),
    }
    assert (
        content[3]["source"]["media_type"] == "application/pdf"
        and content[3]["title"] == "paper.pdf"
    )
    assert "# Notes\nhello" in content[4]["text"] and 'name="notes.md"' in content[4]["text"]
    assert "Only the first" in content[5]["text"]
    assert "saved at" in content[6]["text"] and "clip.mp4" in content[6]["text"]
    # the stored messages are untouched: only references
    assert all(b["type"] in ("text", "attachment") for b in messages[1]["content"])


def test_without_pdf_support_a_pdf_is_a_path_and_a_missing_file_says_so(home):
    uploads, blocks = _session_with(home, ("paper.pdf", PDF, "application/pdf"))
    out = uploads.expand_for_model("s1", [{"role": "user", "content": blocks}], pdfs=False)
    assert out[0]["content"][0]["type"] == "text" and "saved at" in out[0]["content"][0]["text"]
    gone = {**blocks[0], "id": "0" * 16}
    out = uploads.expand_for_model("s1", [{"role": "user", "content": [gone]}])
    assert "no longer stored" in out[0]["content"][0]["text"]


def test_openai_gets_image_url_and_file_parts(home):
    uploads, blocks = _session_with(
        home, ("shot.png", PNG, "image/png"), ("paper.pdf", PDF, "application/pdf")
    )
    messages = uploads.expand_for_model(
        "s1", [{"role": "user", "content": [{"type": "text", "text": "what is this"}, *blocks]}]
    )
    [_, user] = to_openai_messages("sys", messages)
    parts = user["content"]
    assert parts[0] == {"type": "text", "text": "what is this"}
    assert parts[2]["type"] == "image_url"
    assert parts[2]["image_url"]["url"].startswith("data:image/png;base64,")
    assert parts[3]["type"] == "file" and parts[3]["file"]["filename"] == "paper.pdf"
    assert parts[3]["file"]["file_data"].startswith("data:application/pdf;base64,")
    # a message with only text stays a plain string, as before
    assert to_openai_messages(
        "", [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]
    ) == [{"role": "user", "content": "hi"}]


def test_which_providers_take_images_and_pdfs():
    assert media_support(ProviderConfig(name="a", type="anthropic")) == (True, True)
    openai = ProviderConfig(name="o", type="openai", base_url="https://api.openai.com/v1")
    assert media_support(openai) == (True, True)
    router = ProviderConfig(name="r", type="openai", base_url="https://openrouter.ai/api/v1")
    assert media_support(router) == (True, True)
    local = ProviderConfig(name="l", type="openai", base_url="http://127.0.0.1:11434/v1")
    assert media_support(local) == (False, False)
    seeing = ProviderConfig(
        name="l", type="openai", base_url="http://127.0.0.1:11434/v1", options={"vision": True}
    )
    assert media_support(seeing) == (True, False)


def test_compaction_and_search_see_attachments_by_name(home):
    _, blocks = _session_with(
        home, ("shot.png", PNG, "image/png"), ("paper.pdf", PDF, "application/pdf")
    )
    assert estimate_tokens([blocks]) >= 1600 + 1500
    text = render_for_summary([("user", [{"type": "text", "text": "see"}, *blocks])])
    assert "USER ATTACHED image: shot.png" in text and "base64" not in text
    assert "[attached image: shot.png]" in blocks_to_text(blocks)


# the agent loop ------------------------------------------------------------------------------


async def test_a_turn_with_an_image_sends_it_and_stores_only_a_reference(config, store):
    from tests.conftest import FakeProvider

    provider = FakeProvider([text_turn("A cat.")])
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)
    shot = agent.uploads.save("cat.png", PNG, "image/png")
    [block] = [a.block() for a in agent.uploads.claim(session.id, [shot.id])]
    events = []
    async for event in agent.run_turn(session.id, "", attachments=[block]):
        events.append(event)
    sent = provider.requests[0]["messages"][-1]["content"]
    assert any(b["type"] == "image" for b in sent)
    stored = store.messages(session.id)[0]["content"]
    assert stored == [block]  # no text block for an empty message, and no base64
    assert "base64" not in json.dumps(store.messages(session.id))
    assert store.get_session(session.id).title == "cat.png"


async def test_a_model_that_cannot_see_says_so_before_the_turn_starts(config, store):
    from tests.conftest import FakeProvider

    provider = FakeProvider([text_turn("never")])
    agent = make_agent(config, store, provider)
    agent.providers = FakeRegistry(provider, media=(False, False))  # type: ignore[assignment]
    session = store.create_session(model=FAKE_MODEL)
    shot = agent.uploads.save("cat.png", PNG, "image/png")
    [block] = [a.block() for a in agent.uploads.claim(session.id, [shot.id])]
    events = [e async for e in agent.run_turn(session.id, "what is it", attachments=[block])]
    assert isinstance(events[0], TurnError) and "cannot read images" in events[0].message
    assert provider.requests == [] and store.messages(session.id) == []


async def test_a_text_only_turn_is_unchanged(config, store):
    from tests.conftest import FakeProvider

    provider = FakeProvider([text_turn("hei")])
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)
    await collect(agent, session.id, "hello")
    assert store.messages(session.id)[0]["content"] == [{"type": "text", "text": "hello"}]


# over the API --------------------------------------------------------------------------------

CONFIG_VISION = (
    'model = "fake/fake-1"\n[providers.fake]\ntype = "fake"\nvision = true\npdf = true\n'
)

provider = serve.provider
daemon = serve.daemon
api = serve.api


@pytest.fixture
def seeing(provider, home):
    (home / "config.toml").write_text(CONFIG_VISION, encoding="utf-8")
    return provider


def upload(api: httpx2.Client, name: str, data: bytes, media: str) -> httpx2.Response:
    from urllib.parse import quote

    return api.post(
        "/v1/uploads",
        content=data,
        headers={"Content-Type": media, "X-Gary-Filename": quote(name)},
    )


@pytest.mark.parametrize("vision", [True])
def test_upload_then_a_turn_with_it_then_read_it_back(seeing, api, home, vision):
    from tests.conftest import text_turn as answer

    seeing.turns = [answer("It is a tiny picture.")]
    made = upload(api, "tiny picture.png", PNG, "image/png")
    assert made.status_code == 201, made.text
    item = made.json()
    assert item["kind"] == "image" and item["name"] == "tiny picture.png"
    session_id = serve.new_session(api)
    events = serve.run_turn(api, session_id, "What is this?", attachments=[item["id"]])
    assert events[-1]["type"] == "stream_end"
    sent = seeing.requests[0]["messages"][-1]["content"]
    assert [b["type"] for b in sent][:3] == ["text", "text", "image"]
    detail = api.get(f"/v1/sessions/{session_id}", params={"messages": 1}).json()
    stored = detail["messages"][0]["content"]
    assert stored[1] == {k: item[k] for k in ("type", "id", "name", "media_type", "size", "kind")}
    back = api.get(f"/v1/sessions/{session_id}/attachments/{item['id']}")
    assert back.status_code == 200 and back.content == PNG
    assert back.headers["content-type"] == "image/png"
    assert api.get(f"/v1/sessions/{session_id}/attachments/{'0' * 16}").status_code == 404
    assert api.get("/v1/health").json()["api"] >= 6


def test_upload_limits_and_bad_ids_are_answered_clearly(seeing, api):
    assert upload(api, "a.png", b"nope", "image/png").status_code == 400
    session_id = serve.new_session(api)
    bad = api.post(f"/v1/sessions/{session_id}/turns", json={"text": "x", "attachments": ["zz"]})
    assert bad.status_code == 400 and "no upload" in bad.json()["error"]
    empty = api.post(f"/v1/sessions/{session_id}/turns", json={"text": "", "attachments": []})
    assert empty.status_code == 400


def test_an_image_for_a_model_that_cannot_see_is_refused_before_the_turn(provider, api):
    item = upload(api, "a.png", PNG, "image/png").json()
    session_id = serve.new_session(api)
    refused = api.post(
        f"/v1/sessions/{session_id}/turns", json={"text": "see", "attachments": [item["id"]]}
    )
    assert refused.status_code == 400 and "cannot read images" in refused.json()["error"]
    assert provider.requests == []


def test_a_new_session_can_start_with_an_effort(provider, api):
    made = api.post("/v1/sessions", json={"effort": "low"}).json()
    assert made["effort"] == "low"
    assert api.post("/v1/sessions", json={"effort": "loud"}).status_code == 400


def test_a_phone_video_is_a_video_up_to_95_mb(home):
    from gary.attachments import MAX_FILE_BYTES, MAX_VIDEO_BYTES

    uploads = Uploads(home)
    clip = uploads.save("IMG_0042.MOV", b"\0" * (MAX_FILE_BYTES + 1), "video/quicktime")
    assert clip.kind == "video"
    assert uploads.save("clip.mp4", b"\0\0", None).kind == "video"
    with pytest.raises(AttachmentError, match="videos can be at most 95"):
        uploads.save("long.mp4", b"\0" * (MAX_VIDEO_BYTES + 1), "video/mp4")
    with pytest.raises(AttachmentError, match="files can be at most"):
        uploads.save("big.zip", b"\0" * (MAX_FILE_BYTES + 1), "application/zip")


def test_a_sent_file_is_served_in_ranges_and_as_a_download(api, home, tmp_path):
    from gary.attachments import Uploads

    session_id = serve.new_session(api)
    film = tmp_path / "film.mp4"
    film.write_bytes(bytes(range(256)) * 40)
    uploads = Uploads(home)
    sent = uploads.claim(session_id, [uploads.save_sent(film).id], sent=True)[0]
    url = f"/v1/sessions/{session_id}/attachments/{sent.id}"

    whole = api.get(url)
    assert whole.status_code == 200 and whole.content == film.read_bytes()
    assert whole.headers["content-type"] == "video/mp4"
    assert whole.headers["accept-ranges"] == "bytes"
    part = api.get(url, headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == film.read_bytes()[10:20]
    assert part.headers["content-range"] == f"bytes 10-19/{film.stat().st_size}"
    tail = api.get(url, headers={"Range": "bytes=-5"})
    assert tail.status_code == 206 and tail.content == film.read_bytes()[-5:]
    assert api.get(url, headers={"Range": "bytes=99999-"}).status_code == 416
    saved = api.get(url, params={"download": "1"})
    assert saved.headers["content-disposition"].startswith("attachment;")

    page = tmp_path / "page.html"
    page.write_text("<script>alert(1)</script>")
    html = uploads.claim(session_id, [uploads.save_sent(page).id], sent=True)[0]
    shown = api.get(f"/v1/sessions/{session_id}/attachments/{html.id}")
    assert shown.headers["content-type"].startswith("text/plain")
    assert shown.headers["content-security-policy"] == "sandbox"


@pytest.mark.parametrize("vision", [True])
@pytest.mark.parametrize(
    ("name", "media", "body"),
    [
        ("report.html", "text/html", b"<script>document.title=1</script>"),
        ("x.svg", "image/svg+xml", b'<svg xmlns="http://www.w3.org/2000/svg" onload="x()"/>'),
        ("page.xhtml", "application/xhtml+xml", b"<html><script>1</script></html>"),
    ],
)
def test_an_uploaded_page_never_runs_on_the_daemons_origin(seeing, api, vision, name, media, body):
    """Audit lead v29: an HTML or SVG upload is not an active document on Gary's origin."""
    from tests.conftest import text_turn as answer

    seeing.turns = [answer("Read.")]
    made = upload(api, name, body, media)
    assert made.status_code == 201, made.text
    session_id = serve.new_session(api)
    serve.run_turn(api, session_id, "Read this.", attachments=[made.json()["id"]])
    url = f"/v1/sessions/{session_id}/attachments/{made.json()['id']}"
    for back in (api.get(url), api.get(url, headers={"Range": "bytes=0-3"})):
        assert back.status_code in (200, 206)
        assert back.headers["content-type"] == "text/plain; charset=utf-8"
        assert back.headers["x-content-type-options"] == "nosniff"
        assert back.headers["content-security-policy"].startswith("sandbox")


def test_only_passive_types_are_shown_in_the_browser(tmp_path):
    """v29: what is not on the allow-list is a download, whatever the uploader called it."""
    from gary.server.app import file_response

    path = tmp_path / "f"
    path.write_bytes(b"data")
    for media in ("image/png", "video/mp4", "audio/mpeg", "application/pdf", "text/plain"):
        shown = file_response(path, media, "f").headers
        assert shown["content-type"] == media
        assert shown["content-disposition"].startswith("inline;")
        assert shown["content-security-policy"].startswith("sandbox")
    for media in ("text/html", "image/svg+xml", "application/javascript", "text/xml"):
        shown = file_response(path, media, "f").headers
        assert shown["content-type"] == "text/plain; charset=utf-8"
    for media in ("application/x-shockwave-flash", "application/x-msdownload", "font/woff", ""):
        saved = file_response(path, media, "f").headers
        assert saved["content-type"] == "application/octet-stream"
        assert saved["content-disposition"].startswith("attachment;")
    # a type only shaped like a passive one is not one
    for media in ("text/plain-but-not", "application/pdfx", "image/pngx"):
        assert file_response(path, media, "f").headers["content-type"] != media
