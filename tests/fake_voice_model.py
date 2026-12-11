"""A scripted OpenAI-compatible model for the apps' voice mode end-to-end test (no real model):

    python -m tests.fake_voice_model --port 7528

Words in the newest user message pick what it does:

- "delete <folder>": says one sentence, then a `terminal` call `rm -rf <folder>` (which waits for
  an approval), then a short answer after the tool result.
- "choose": a `clarify` question with two choices, then an answer naming the choice.
- "write <file>": says one sentence, then a `write_file` call (a spoken turn that may only read is
  refused), then says whether it could.
- "tidy <folder>": says it hands the job over, then a `delegate` call with one task, "delete
  <folder>", which the subagent (this same fake, a request that starts with that goal) does with a
  `terminal` call that waits for an approval, then says the helper is done.
- "hello": one short sentence, the whole answer (the loop must not listen over its speech).
- "offer cheese": a short answer, then a `suggest` call with one next step; asked again after that,
  it waits ``STEP_WAIT`` seconds and says nothing more (what a model does after its buttons).
- anything else: a long answer of several sentences, a code block and a list, streamed a word at
  a time (`--pause` seconds apart), so the app can be seen speaking the start of it while the
  rest is still on its way.

`GET /_fake` answers what it was asked: each request's newest user text, the model the request
named (`lokal/voice-test` is the chat's, `lokal/voice-fast` a voice model), how many tools it had
and whether the voice note was on it (and the language note's language, `language`). A request
without tools (a title) gets a short answer.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

LONG = (
    "The backup folder holds three things. Most of it is photos, about four gigabytes. "
    "Then there is an old build that nobody uses, 812 megabytes, version 3.5 of the app. "
    "To see the sizes yourself, run this:\n\n"
    "```bash\ndu -sh /srv/backup/*\n```\n\n"
    "- photos, 4.1 GB\n- build-old, 812 MB\n- notes, 96 MB\n\n"
    "I would delete the old build first. Shall I do that?"
)
VOICE_NOTE = "[Voice turn:"
STEP_WAIT = 3.0
SHORT = "Hi there, I am listening."


def last_user(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message["role"] != "user":
            continue
        content = message["content"]
        if isinstance(content, list):
            return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        return str(content)
    return ""


def after_user(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    last = max(i for i, m in enumerate(messages) if m["role"] == "user")
    return messages[last + 1 :]


class Model:
    def __init__(self, pause: float) -> None:
        self.pause = pause
        self.asked: list[dict[str, Any]] = []

    def reply(self, request: dict[str, Any]) -> tuple[str, dict[str, Any] | None, str]:
        """(text before, a tool call or None, the text after it when there is one)."""
        messages = request["messages"]
        said = last_user(messages)
        self.asked.append(
            {
                "text": said.split("\n[")[0][:200],
                "voice": VOICE_NOTE in said,
                "language": (re.findall(r"\[The user spoke (\w+)\.", said) or [""])[-1],
                "model": str(request.get("model", "")),
                "tools": len(request.get("tools") or []),
                "at": time.time(),
            }
        )
        if not request.get("tools"):
            return "A spoken chat", None, ""
        low = said.lower()
        done = after_user(messages)
        results = [str(m.get("content")) for m in done if m["role"] == "tool"]
        if "offer cheese" in low:
            if not results:
                steps = {"steps": [{"label": "Add cheese", "prompt": "Add cheese to the list."}]}
                return "Milk is on the list.", {"name": "suggest", "arguments": steps}, ""
            time.sleep(STEP_WAIT)
            return "", None, ""
        if "hello" in low:
            return SHORT, None, ""
        if "tidy" in low:
            folder = re.search(r"tidy\s+(\S+)", low)
            path = folder.group(1).strip(".,!?") if folder else "/tmp/gary-voice-nothing"
            if not results:
                call = {
                    "name": "delegate",
                    "arguments": {"tasks": [{"name": "tidy", "goal": f"delete {path}"}]},
                }
                return "I will hand that to a helper.", call, ""
            return "The helper is done. The folder is gone.", None, ""
        if low.startswith("write ") or " write " in f" {low}":
            target = re.search(r"write\s+(\S+)", low)
            path = target.group(1).strip(".,!?") if target else "/tmp/gary-voice-nothing.txt"
            if not results:
                call = {"name": "write_file", "arguments": {"path": path, "content": "hello\n"}}
                return "Writing it.", call, ""
            if results[0].lower().startswith("refused"):
                return "I can only read while you talk, so I did not write it.", None, ""
            return "Written.", None, ""
        if "delete" in low and not any(m["role"] == "tool" for m in done):
            folder = re.search(r"delete\s+(\S+)", low)
            path = folder.group(1).strip(".,!?") if folder else "/tmp/gary-voice-nothing"
            return (
                "Deleting it now.",
                {"name": "terminal", "arguments": {"command": f"rm -rf {path}"}},
                "",
            )
        if "delete" in low:
            return "Done. The folder is gone.", None, ""
        if "choose" in low and not any(m["role"] == "tool" for m in done):
            call = {
                "name": "clarify",
                "arguments": {"question": "Tea or coffee?", "choices": ["Tea", "Coffee"]},
            }
            return "", call, ""
        if "choose" in low:
            answer = next((str(m.get("content")) for m in done if m["role"] == "tool"), "")
            return f"You chose {answer.strip()[:40] or 'nothing'}. Good choice.", None, ""
        return LONG, None, ""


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
                self.json({"asked": model.asked})
            else:
                self.json({"data": [{"id": "voice-test"}, {"id": "voice-fast"}]})

        def send(self, chunk: dict[str, Any]) -> None:
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()

        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            text, call, _ = model.reply(request)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            usage = {"prompt_tokens": 1200, "completion_tokens": 80}
            for i, word in enumerate(re.split(r"(?<= )", text) if text else []):
                self.send({"choices": [{"delta": {"content": word}}]})
                if request.get("tools") and i:
                    time.sleep(model.pause)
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
    parser.add_argument("--port", type=int, default=7528)
    parser.add_argument("--pause", type=float, default=0.12, help="seconds between words")
    args = parser.parse_args()
    serve(args.port, args.pause)
    print(f"fake voice model on http://127.0.0.1:{args.port}/v1", flush=True)
    threading.Event().wait()
