import asyncio
from pathlib import Path
from types import SimpleNamespace

from gary.attachments import Uploads
from gary.tools.base import ToolContext
from gary.tools.send_file import SEND_FILE

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f"
    b"\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00"
    b"\x00IEND\xaeB`\x82"
)
SESSION = "s" + "0" * 15


def _ctx(tmp_path: Path) -> tuple[ToolContext, Uploads]:
    uploads = Uploads(tmp_path / "home")
    ctx = ToolContext(cwd=tmp_path, session_id=SESSION, agent=SimpleNamespace(uploads=uploads))
    return ctx, uploads


def _run(args, ctx):
    return asyncio.run(SEND_FILE.run(args, ctx))


def test_an_image_goes_into_the_session_and_the_result_carries_it(tmp_path):
    (tmp_path / "banner.png").write_bytes(PNG)
    ctx, uploads = _ctx(tmp_path)
    result = _run({"path": "banner.png"}, ctx)
    assert not result.is_error, result.output
    assert "Sent the image banner.png" in result.output
    [block] = result.attachments
    assert block["type"] == "attachment" and block["kind"] == "image"
    found = uploads.get(SESSION, block["id"])
    assert found is not None and found[1].read_bytes() == PNG


def test_any_other_file_is_sent_as_a_file(tmp_path):
    (tmp_path / "notes.txt").write_text("hello")
    ctx, _ = _ctx(tmp_path)
    result = _run({"path": str(tmp_path / "notes.txt")}, ctx)
    assert not result.is_error and "the file notes.txt" in result.output


def test_a_missing_file_or_a_folder_is_an_error(tmp_path):
    ctx, _ = _ctx(tmp_path)
    assert _run({"path": "nope.png"}, ctx).is_error
    assert _run({"path": str(tmp_path)}, ctx).is_error
    assert _run({"path": ""}, ctx).is_error


def test_without_a_chat_nothing_is_sent(tmp_path):
    (tmp_path / "banner.png").write_bytes(PNG)
    result = _run({"path": "banner.png"}, ToolContext(cwd=tmp_path))
    assert result.is_error


def test_a_big_gif_a_video_and_any_file_are_sent(tmp_path):
    ctx, uploads = _ctx(tmp_path)
    big_gif = b"GIF89a" + b"\0" * (8 * 1024 * 1024)  # over the model's 5 MB for images
    (tmp_path / "loop.gif").write_bytes(big_gif)
    (tmp_path / "film.mp4").write_bytes(b"\0\0\0\x18ftypmp42" + b"\0" * 1000)
    (tmp_path / "song.mp3").write_bytes(b"ID3" + b"\0" * 100)
    (tmp_path / "bundle.zip").write_bytes(b"PK\x03\x04" + b"\0" * 100)
    kinds = {}
    for name in ("loop.gif", "film.mp4", "song.mp3", "bundle.zip"):
        result = _run({"path": name}, ctx)
        assert not result.is_error, result.output
        [block] = result.attachments
        kinds[name] = (block["kind"], block["media_type"])
    assert kinds == {
        "loop.gif": ("image", "image/gif"),
        "film.mp4": ("video", "video/mp4"),
        "song.mp3": ("audio", "audio/mpeg"),
        "bundle.zip": ("file", "application/zip"),
    }
    # the big picture is not sent to the model again, only named
    block = {"type": "attachment", **{k: v for k, v in result.attachments[0].items()}}
    gif = next(iter(uploads.root.joinpath(SESSION).glob("*/loop.gif")))
    gif_block = {
        **block,
        "id": gif.parent.name,
        "name": "loop.gif",
        "kind": "image",
        "media_type": "image/gif",
        "size": len(big_gif),
    }
    shown = uploads._for_model(SESSION, gif_block, images=True, pdfs=True)
    assert [b["type"] for b in shown] == ["text"] and "loop.gif" in shown[0]["text"]


def test_a_file_over_the_limit_is_refused(tmp_path, monkeypatch):
    from gary import attachments

    monkeypatch.setattr(attachments, "MAX_SENT_BYTES", 10)
    (tmp_path / "big.bin").write_bytes(b"x" * 11)
    ctx, _ = _ctx(tmp_path)
    result = _run({"path": "big.bin"}, ctx)
    assert result.is_error and "at most" in result.output
