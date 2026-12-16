"""A scripted OpenAI-compatible model for the apps' Auto end-to-end test (no real model):

    python -m tests.fake_auto_model --port 7701

It is two models in one server. The request's model picks which: `auto-fast` is the fast model,
`auto-smart` the smart one (a daemon's config says `[auto] fast = "lokal/auto-fast"` and
`model = "lokal/auto-smart"`). Words in the newest message the owner wrote pick what the fast
model does; the smart model always answers.

Fast model (the request carries the `hand_over` tool):

- "hard": calls `hand_over` first and alone (a message for the smart model).
- "look" and "hard": runs a `terminal` call (`echo looked`), then hands over after its result
  (a hand-over in the middle of a turn).
- a `hand_over` call that was answered "The person asked that you answer this message
  yourself": answers it itself, as the owner asked.
- anything else: a short answer that starts "Fast model:".

Smart model: an answer that starts "Smart model:", a list and a code block.

"slowly" in the message makes the words come a second apart (so a live state can be looked at),
and `POST /_fake {"hold": seconds}` holds each reply that long before its first word.
`GET /_fake` answers what it was asked: each request's model, its newest owner message and
whether it had `hand_over`.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# what the daemon puts at the end of a message that opened a turn, for the fast model
NOTE_MARK = "[Decide first"


def text_of(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return str(content or "")


def owner_words(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """The newest message the owner wrote, and what came after it (tool calls and results)."""
    last = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=-1)
    said = text_of(messages[last]) if last >= 0 else ""
    return said.split("\n[")[0].split(" [Auto:")[0].strip(), messages[last + 1 :]


class Model:
    def __init__(self, pause: float) -> None:
        self.pause = pause
        self.hold = 0.0
        self.asked: list[dict[str, Any]] = []

    def reply(self, request: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        messages = request["messages"]
        said, after = owner_words(messages)
        tools = [t["function"]["name"] for t in request.get("tools") or []]
        model = str(request.get("model", ""))
        self.asked.append(
            {
                "model": model,
                "text": said[:200],
                "hand_over": "hand_over" in tools,
                "at": time.time(),
            }
        )
        if not tools:
            return "A chat about Auto", None
        results = [
            text_of(m) if isinstance(m.get("content"), list) else str(m.get("content"))
            for m in after
            if m["role"] == "tool"
        ]
        low = said.lower()
        if model.endswith("auto-smart"):
            return (
                f"Smart model: here is the careful answer to {said[:60]!r}.\n\n"
                "- first, the catch is in the second step\n- then it follows\n\n"
                "```python\nprint(2 + 2)\n```\n\nThat is the whole proof.",
                None,
            )
        # the fast model
        if any("answer this message yourself" in r for r in results):
            return "Fast model: I will answer it myself. The short version is below.", None
        if "hard" in low:
            if "look" in low and not results:
                return "", {"name": "terminal", "arguments": {"command": "echo looked"}}
            if "hand_over" in tools and not any("Handed over" in r for r in results):
                return "", {
                    "name": "hand_over",
                    "arguments": {"reason": "a proof with a catch"},
                }
        return f"Fast model: {said[:70]} is a quick one, so here is a quick answer.", None


def serve(port: int, pause: float) -> ThreadingHTTPServer:
    model = Model(pause)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:
            pass

        def json(self, body: Any) -> None:
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/_fake":
                self.json({"asked": model.asked, "hold": model.hold})
            else:
                self.json({"data": [{"id": "auto-fast"}, {"id": "auto-smart"}]})

        def send(self, chunk: dict[str, Any]) -> None:
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/_fake":
                model.hold = float(body.get("hold", 0))
                if body.get("reset"):
                    model.asked.clear()
                self.json({"ok": True})
                return
            text, call = model.reply(body)
            said, _ = owner_words(body["messages"])
            slow = "slowly" in said.lower()
            if body.get("tools") and model.hold:
                time.sleep(model.hold)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            smart = str(body.get("model", "")).endswith("auto-smart")
            usage = {
                "prompt_tokens": 2400 if smart else 320,
                "completion_tokens": 150 if smart else 40,
            }
            for word in re.split(r"(?<= )", text) if text else []:
                self.send({"choices": [{"delta": {"content": word}}]})
                if body.get("tools"):
                    time.sleep(1.0 if slow else model.pause)
            if call:
                tool = {
                    "index": 0,
                    "id": f"call_{time.time_ns()}",
                    "function": {"name": call["name"], "arguments": json.dumps(call["arguments"])},
                }
                self.send({"choices": [{"delta": {"tool_calls": [tool]}}]})
                self.send(
                    {"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "usage": usage}
                )
            else:
                self.send({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage})
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            self.close_connection = True

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=7701)
    parser.add_argument("--pause", type=float, default=0.05, help="seconds between words")
    args = parser.parse_args()
    serve(args.port, args.pause)
    print(f"fake auto model on http://127.0.0.1:{args.port}/v1", flush=True)
    threading.Event().wait()
