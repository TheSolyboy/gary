from __future__ import annotations

import sys
import time

import httpx2
import pytest

from gary.tools import BUILTIN_TOOLS, builtin_registry
from gary.tools import search as search_module
from gary.tools.base import ToolContext, truncate, validate_input
from gary.tools.files import PATCH_FILE, READ_FILE, WRITE_FILE
from gary.tools.search import SEARCH_FILES
from gary.tools.terminal import TERMINAL
from gary.tools.web import WEB_FETCH, WEB_SEARCH, html_to_text, parse_duckduckgo

PYTHON = f'"{sys.executable}"'


def test_all_builtin_tools_are_registered_with_valid_schemas():
    names = builtin_registry().names()
    assert names == [
        "clarify",
        "delegate",
        "jobs",
        "patch_file",
        "process",
        "read_file",
        "search_files",
        "send_file",
        "terminal",
        "todo",
        "vault_list",
        "web_fetch",
        "web_search",
        "write_file",
    ]
    for tool in BUILTIN_TOOLS:
        schema = tool.input_schema
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert set(schema["required"]) <= set(schema["properties"])
        assert len(tool.description) < 400  # the prompt stays short


# input validation --------------------------------------------------------------------------


def test_validate_input():
    schema = SEARCH_FILES.input_schema
    assert validate_input(schema, {"pattern": "x"}) is None
    assert validate_input(schema, {"pattern": "x", "max_results": 5, "target": "files"}) is None
    assert "missing required field 'pattern'" in validate_input(schema, {})
    assert "unknown field 'INVALID_JSON'" in validate_input(
        schema, {"INVALID_JSON": "{", "pattern": "x"}
    )
    assert "must be of type integer" in validate_input(schema, {"pattern": "x", "max_results": "5"})
    assert "must be of type integer" in validate_input(
        schema, {"pattern": "x", "max_results": True}
    )
    assert "must be one of" in validate_input(schema, {"pattern": "x", "target": "dirs"})
    assert validate_input(schema, ["pattern"]) == "input must be a JSON object"


def test_truncate_keeps_both_ends():
    text = "A" * 500 + "B" * 500
    short = truncate(text, 100)
    assert short.startswith("A" * 50) and short.endswith("B" * 50) and "900 characters" in short
    assert truncate("kort", 100) == "kort"


# files -------------------------------------------------------------------------------------


async def test_write_read_and_patch_a_file(ctx: ToolContext):
    result = await WRITE_FILE.run({"path": "sub/notat.txt", "content": "en\nto\ntre\n"}, ctx)
    assert not result.is_error and "Created" in result.output
    assert (ctx.cwd / "sub" / "notat.txt").read_text(encoding="utf-8") == "en\nto\ntre\n"

    result = await READ_FILE.run({"path": "sub/notat.txt"}, ctx)
    assert result.output.splitlines() == ["     1\ten", "     2\tto", "     3\ttre"]

    result = await READ_FILE.run({"path": "sub/notat.txt", "offset": 2, "limit": 1}, ctx)
    assert "     2\tto" in result.output and "continue with offset=3" in result.output

    result = await PATCH_FILE.run({"path": "sub/notat.txt", "old_text": "to", "new_text": "2"}, ctx)
    assert not result.is_error
    assert (ctx.cwd / "sub" / "notat.txt").read_text(encoding="utf-8") == "en\n2\ntre\n"

    result = await WRITE_FILE.run({"path": "sub/notat.txt", "content": "ny"}, ctx)
    assert "Overwrote" in result.output


async def test_patch_refuses_missing_and_ambiguous_matches(ctx: ToolContext):
    path = ctx.cwd / "a.txt"
    path.write_text("x = 1\nx = 1\n", encoding="utf-8")

    missing = await PATCH_FILE.run({"path": "a.txt", "old_text": "y", "new_text": "z"}, ctx)
    twice = await PATCH_FILE.run({"path": "a.txt", "old_text": "x = 1", "new_text": "x = 2"}, ctx)
    assert missing.is_error and "not found" in missing.output
    assert twice.is_error and "matches 2 places" in twice.output
    assert path.read_text(encoding="utf-8") == "x = 1\nx = 1\n"  # untouched

    every = await PATCH_FILE.run(
        {"path": "a.txt", "old_text": "x = 1", "new_text": "x = 2", "replace_all": True}, ctx
    )
    assert not every.is_error and path.read_text(encoding="utf-8") == "x = 2\nx = 2\n"


async def test_patch_keeps_windows_line_endings(ctx: ToolContext):
    path = ctx.cwd / "crlf.txt"
    path.write_bytes(b"one\r\ntwo\r\n")
    await PATCH_FILE.run({"path": "crlf.txt", "old_text": "two", "new_text": "2"}, ctx)
    assert path.read_bytes() == b"one\r\n2\r\n"


async def test_read_errors_are_results_not_exceptions(ctx: ToolContext):
    (ctx.cwd / "bin.dat").write_bytes(b"\x00\x01\x02")
    missing = await READ_FILE.run({"path": "nope.txt"}, ctx)
    binary = await READ_FILE.run({"path": "bin.dat"}, ctx)
    directory = await READ_FILE.run({"path": "."}, ctx)
    assert missing.is_error and binary.is_error and directory.is_error
    assert "binary" in binary.output and "directory" in directory.output


# terminal ----------------------------------------------------------------------------------


async def test_terminal_returns_output_and_reports_exit_codes(ctx: ToolContext):
    ok = await TERMINAL.run({"command": "echo hei"}, ctx)
    assert not ok.is_error and ok.output.strip() == "hei"

    failed = await TERMINAL.run(
        {"command": f'{PYTHON} -c "import sys; print(1); sys.exit(3)"'}, ctx
    )
    assert failed.is_error and "[exit code 3]" in failed.output and "1" in failed.output


async def test_terminal_runs_in_the_working_directory(ctx: ToolContext):
    (ctx.cwd / "marker.txt").write_text("x", encoding="utf-8")
    result = await TERMINAL.run(
        {"command": f'{PYTHON} -c "import os; print(sorted(os.listdir()))"'}, ctx
    )
    assert "marker.txt" in result.output


async def test_terminal_kills_a_command_that_runs_too_long(ctx: ToolContext):
    started = time.monotonic()
    result = await TERMINAL.run(
        {
            "command": f'{PYTHON} -c "import time; print(1, flush=True); time.sleep(60)"',
            "timeout": 2,
        },
        ctx,
    )
    assert result.is_error and "timed out after 2 s" in result.output
    assert time.monotonic() - started < 20


async def test_terminal_output_is_bounded(ctx: ToolContext):
    result = await TERMINAL.run({"command": f"{PYTHON} -c \"print('x' * 200000)\""}, ctx)
    assert len(result.output) < 40_000 and "bytes left out" in result.output


# search ------------------------------------------------------------------------------------


@pytest.fixture(params=["ripgrep", "python"])
def tree(request, ctx: ToolContext, monkeypatch):
    if request.param == "python":
        monkeypatch.setattr(search_module.shutil, "which", lambda name: None)
    elif search_module.shutil.which("rg") is None:
        pytest.skip("ripgrep is not installed")
    (ctx.cwd / "src").mkdir()
    (ctx.cwd / "src" / "app.py").write_text(
        "import os\n\ndef main():\n    pass\n", encoding="utf-8"
    )
    (ctx.cwd / "src" / "util.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    (ctx.cwd / "README.md").write_text("# Demo\ndef is not code here\n", encoding="utf-8")
    return ctx


async def test_search_content(tree: ToolContext):
    result = await SEARCH_FILES.run({"pattern": r"def \w+\(", "glob": "*.py"}, tree)
    lines = sorted(result.output.splitlines())
    assert lines == ["src/app.py:3:def main():", "src/util.py:1:def helper():"]

    nothing = await SEARCH_FILES.run({"pattern": "finnes_ikke"}, tree)
    assert nothing.output == "[no matches]"


async def test_search_file_names_and_limits(tree: ToolContext):
    result = await SEARCH_FILES.run({"pattern": "", "glob": "*.py", "target": "files"}, tree)
    assert result.output.splitlines() == ["src/app.py", "src/util.py"]

    by_name = await SEARCH_FILES.run({"pattern": "util", "target": "files"}, tree)
    assert by_name.output.splitlines() == ["src/util.py"]

    capped = await SEARCH_FILES.run({"pattern": "def", "max_results": 1}, tree)
    assert "more than 1 results" in capped.output


async def test_search_rejects_bad_input(ctx: ToolContext):
    bad_regex = await SEARCH_FILES.run({"pattern": "("}, ctx)
    bad_path = await SEARCH_FILES.run({"pattern": "x", "path": "nope"}, ctx)
    assert bad_regex.is_error and "Invalid regular expression" in bad_regex.output
    assert bad_path.is_error


# web ---------------------------------------------------------------------------------------

PAGE = """<html><head><title>Gary  docs</title><style>p{color:red}</style></head>
<body><nav>Meny</nav><h1>Oppsett</h1><p>Kjør <code>gary</code> i terminalen.</p>
<script>alert(1)</script><ul><li>En</li><li>To &amp; tre</li></ul></body></html>"""

DDG = """
<div class="result"><a rel="nofollow" class="result__a"
 href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fx%3D1&amp;rut=abc">Første
 <b>treff</b></a>
 <a class="result__snippet" href="#">Et <b>utdrag</b> av siden.</a></div>
<div class="result"><a class="result__a" href="https://example.org/b">Andre treff</a></div>
"""


def test_html_to_text_drops_markup_scripts_and_navigation():
    text, title = html_to_text(PAGE)
    assert title == "Gary docs"
    assert "Oppsett" in text and "Kjør gary i terminalen." in text and "To & tre" in text
    assert "alert" not in text and "color:red" not in text and "Meny" not in text


def test_parse_duckduckgo_results():
    assert parse_duckduckgo(DDG, 5) == [
        {
            "title": "Første treff",
            "url": "https://example.com/a?x=1",
            "snippet": "Et utdrag av siden.",
        },
        {"title": "Andre treff", "url": "https://example.org/b", "snippet": ""},
    ]
    assert len(parse_duckduckgo(DDG, 1)) == 1


def web_ctx(ctx: ToolContext, handler, **web) -> ToolContext:
    return ToolContext(cwd=ctx.cwd, web=web, http_transport=httpx2.MockTransport(handler))


async def test_web_fetch_returns_readable_text(ctx: ToolContext):
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/bilde":
            return httpx2.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})
        if request.url.path == "/borte":
            return httpx2.Response(404, text="nei")
        return httpx2.Response(200, text=PAGE, headers={"content-type": "text/html; charset=utf-8"})

    web = web_ctx(ctx, handler)
    page = await WEB_FETCH.run({"url": "https://example.com/docs"}, web)
    assert page.output.startswith("# Gary docs\nhttps://example.com/docs\n\n")
    assert "Kjør gary i terminalen." in page.output

    assert (await WEB_FETCH.run({"url": "https://example.com/bilde"}, web)).is_error
    assert "HTTP 404" in (await WEB_FETCH.run({"url": "https://example.com/borte"}, web)).output
    assert (await WEB_FETCH.run({"url": "file:///etc/passwd"}, web)).is_error


async def test_web_search_backends(ctx: ToolContext):
    seen: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(str(request.url))
        if "duckduckgo" in request.url.host:
            return httpx2.Response(200, text=DDG, headers={"content-type": "text/html"})
        return httpx2.Response(
            200,
            json={
                "results": [{"title": "Fra SearXNG", "url": "https://s.example", "content": "c"}]
            },
        )

    ddg = await WEB_SEARCH.run({"query": "gary agent"}, web_ctx(ctx, handler))
    assert "1. Første treff\n   https://example.com/a?x=1\n   Et utdrag av siden." in ddg.output

    searx = await WEB_SEARCH.run(
        {"query": "gary"}, web_ctx(ctx, handler, search="searxng", searxng_url="http://sx:8888/")
    )
    assert "Fra SearXNG" in searx.output and seen[-1].startswith("http://sx:8888/search?")

    unknown = await WEB_SEARCH.run({"query": "x"}, web_ctx(ctx, handler, search="altavista"))
    unset = await WEB_SEARCH.run({"query": "x"}, web_ctx(ctx, handler, search="searxng"))
    assert unknown.is_error and unset.is_error and "searxng_url" in unset.output
