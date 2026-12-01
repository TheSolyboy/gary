"""The real ``gary`` in a pseudo-terminal, read through pyte, with a model that is a local server.

Used by ``test_resize.py``, and by hand to make pictures of the screen. It does not import
``gary``, so it also runs from another environment that only has pyte.
"""

from __future__ import annotations

import fcntl
import json
import os
import pty
import select
import signal
import struct
import termios
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pyte

ANSWER = (
    "The file holds three settings. The first one turns the cache on, the second one sets "
    "how long an entry lives, and the third one names the folder where everything is kept "
    "between runs.\n\n"
    "To read it from Python:\n\n"
    "```python\n"
    "import tomllib\n"
    "\n"
    'with open("settings.toml", "rb") as fh:\n'
    "    settings = tomllib.load(fh)\n"
    'print(settings["cache"]["ttl"], settings["cache"]["folder"], settings["cache"]["on"])\n'
    "```\n\n"
    "That prints the lifetime in seconds. Change it in the file and run the snippet again to "
    "see the new value."
)
SETTINGS = '[cache]\non = true\nttl = 3600\nfolder = "/tmp/cache"\n'
CHUNK = 12  # characters per streamed piece


class FakeModel:
    """An OpenAI-compatible server: the first answer to a message is a read_file call, the
    answer after the tool result is ``ANSWER``, streamed in small pieces."""

    def __init__(self, path: str, delay: float = 0.0) -> None:
        self.path = path
        self.delay = delay  # seconds between streamed pieces
        self.requests = 0
        model = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                body = json.dumps({"data": [{"id": "test-model"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                model.requests += 1
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for chunk in model.chunks(request["messages"]):
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.flush()
                    if model.delay:
                        time.sleep(model.delay)
                self.wfile.write(b"data: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def start(self) -> None:
        """Start answering. Call it after the pty is forked: forking a process with threads
        is asking for trouble."""
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def chunks(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        usage = {"prompt_tokens": 1200, "completion_tokens": 80}
        if messages[-1]["role"] != "tool":
            call = {
                "index": 0,
                "id": "call_1",
                "function": {"name": "read_file", "arguments": json.dumps({"path": self.path})},
            }
            return [
                {"choices": [{"delta": {"tool_calls": [call]}}]},
                {"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "usage": usage},
            ]
        pieces = [ANSWER[i : i + CHUNK] for i in range(0, len(ANSWER), CHUNK)]
        return [{"choices": [{"delta": {"content": piece}}]} for piece in pieces] + [
            {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage}
        ]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def make_home(home: Path, model_url: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        'model = "lokal/test-model"\n\n'
        "[providers.lokal]\n"
        'type = "openai"\n'
        f'base_url = "{model_url}"\n\n'
        "[memory]\nenabled = false\n",
        encoding="utf-8",
    )


class PtyGary:
    """``argv`` running in a pty of ``columns`` x ``rows``, drawn on a pyte screen with
    scrollback. Cursor position requests are answered, as a terminal would."""

    def __init__(
        self, argv: list[str], env: dict[str, str], cwd: str, columns: int, rows: int
    ) -> None:
        self.screen = pyte.HistoryScreen(columns, rows, history=10_000, ratio=0.5)
        self.screen.write_process_input = self._answer  # type: ignore[method-assign]
        self.stream = pyte.ByteStream(self.screen)
        self.raw = b""
        pid, fd = pty.fork()
        if pid == 0:  # the child
            try:
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
                os.chdir(cwd)
                os.execvpe(argv[0], argv, env)
            finally:
                os._exit(127)
        self.pid, self.fd = pid, fd

    def _answer(self, data: str) -> None:
        os.write(self.fd, data.encode())

    # moving time -----------------------------------------------------------------------------

    def pump(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            ready, _, _ = select.select([self.fd], [], [], min(left, 0.05))
            if ready:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                self.raw += data
                self.stream.feed(data)

    def quiet(self, still: float = 0.4, limit: float = 15.0) -> None:
        """Wait until nothing has been drawn for ``still`` seconds."""
        end = time.monotonic() + limit
        while time.monotonic() < end:
            before = len(self.raw)
            self.pump(still)
            if len(self.raw) == before:
                return

    def wait_for(self, text: str, limit: float = 20.0) -> None:
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if any(text in line for line in self.lines()):
                return
            self.pump(0.05)
        raise AssertionError(f"{text!r} never showed up:\n" + "\n".join(self.lines()))

    def type(self, keys: str) -> None:
        for ch in keys:
            os.write(self.fd, ch.encode())
            self.pump(0.02)

    def resize(self, columns: int, rows: int) -> None:
        """What a terminal does when its window is dragged: a new size and a SIGWINCH."""
        self.screen.resize(rows, columns)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))

    def close(self) -> int | None:
        try:
            os.write(self.fd, b"\x04")
            self.pump(1.0)
        except OSError:
            pass
        for _ in range(40):
            done, status = os.waitpid(self.pid, os.WNOHANG)
            if done:
                os.close(self.fd)
                return os.waitstatus_to_exitcode(status)
            time.sleep(0.05)
        os.kill(self.pid, signal.SIGKILL)
        os.waitpid(self.pid, 0)
        os.close(self.fd)
        return None

    # what is on the screen ---------------------------------------------------------------

    def lines(self) -> list[str]:
        """The visible screen, one string per row."""
        return list(self.screen.display)

    def scrollback(self) -> list[str]:
        """What scrolling back shows above the screen, oldest first."""
        columns = self.screen.columns
        return ["".join(line[x].data for x in range(columns)) for line in self.screen.history.top]
