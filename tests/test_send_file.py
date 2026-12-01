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
