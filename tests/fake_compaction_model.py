"""A scripted OpenAI-compatible model for the apps' compaction end-to-end test (no real model):

    python -m tests.fake_compaction_model --port 7528

It answers every chat message with a short sentence and reports how big the context was, as a
provider does: `context` tokens (set with ``POST /_fake {"context": 60000}``; 2,000 at first). The
request that asks for a summary (the compaction's helper call, told by its system prompt) is
answered with a short summary, but only after it has been let go: while ``hold`` is true it
waits (``POST /_fake {"hold": true}`` and later ``{"hold": false}``), so a test can look at the
apps while a compaction is running. ``POST /_fake {"turn_hold": true}`` holds every answer of a
chat turn the same way, until ``{"turn_hold": false}``: a turn that runs for as long as a test
needs (the fork e2e's Fork item while a turn runs).

A message that says "mid-turn read <path>" makes the model call `read_file` on that path first,
reporting ``midturn`` tokens (60,000 at first) for that request: a turn whose context passes the
threshold in the middle, so the agent compacts between two of its own steps. After the tool
result it answers, reporting 12,000.

A message that says "delegate: <goal>" makes the model call `delegate` with that goal (one task,
"helper"), then say it handed it off. A subagent (its system prompt says so) answers "Child
report: <its brief>" after ``child_seconds`` (4 at first), so a test can talk to the chat while
it works. The note a delegate turn starts with is answered "Report: the helper is done."

A job whose prompt says "job says: <words>" answers those words. The note its delivery starts a
turn with in the orchestrator is answered "The job found something you should see.", or
"[SILENT]" when the words are "all quiet".

``POST /_fake {"rules": [{"when": "<words>", ...}]}`` scripts the rest: the first rule whose words
are in the last user message answers. ``says`` is the answer and ``seconds`` how long it takes;
``calls`` are tool calls made first (``[{"name", "arguments"}]``, all in one step), said with
``first``; ``error`` refuses the request, so the turn fails.

`GET /_fake` says how many summaries were asked for (`summaries`), whether one waits now
(`waiting`), and the settings.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

HANDED_OFF = "Handed it off; ask me anything meanwhile."
SUMMARY = (
    "## Goal\nKeep the test chat going.\n\n## Progress\n### Done\nMany short messages.\n\n"
    "## Next steps\nAnswer the next one."
)


def last_user(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message["role"] != "user":
            continue
        content = message["content"]
        if isinstance(content, list):
            return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        return str(content)
    return ""


def serve(port: int) -> ThreadingHTTPServer:
    state: dict[str, Any] = {
        "context": 2_000,
        "midturn": 60_000,
        "child_seconds": 4.0,
        "hold": False,
        "turn_hold": False,
        "summaries": 0,
        "waiting": 0,
        "rules": [],
    }
    lock = threading.Lock()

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
                self.json(state)
            else:
                self.json({"data": [{"id": "compact-test"}]})

        def send(self, chunk: dict[str, Any]) -> None:
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()

        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/_fake":
                with lock:
                    state.update(request)
                self.json(state)
                return
            messages = request["messages"]
            summary = "handoff summaries" in json.dumps(messages[:1])
            calls: list[dict[str, Any]] = []
            rule: dict[str, Any] | None = None
            if summary:
                with lock:
                    state["summaries"] += 1
                    state["waiting"] += 1
                while state["hold"]:
                    time.sleep(0.05)
                with lock:
                    state["waiting"] -= 1
                text, tokens = SUMMARY, 3_000
            elif not request.get("tools"):
                text, tokens = "A test chat", 100
            else:
                while state["turn_hold"]:
                    time.sleep(0.05)
                said = last_user(messages)
                done = messages[max(i for i, m in enumerate(messages) if m["role"] == "user") + 1 :]
                has_result = any(m["role"] == "tool" for m in done)
                child = "You are a subagent" in json.dumps(messages[:1])
                rule = next((r for r in state["rules"] if r["when"] in said), None)
                if rule is not None:
                    tokens = int(state["context"])
                    if rule.get("error"):
                        raw = json.dumps({"error": {"message": "no credit left"}}).encode()
                        self.send_response(400)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(raw)))
                        self.end_headers()
                        self.wfile.write(raw)
                        return
                    if rule.get("calls") and not has_result:
                        calls, text = list(rule["calls"]), str(rule.get("first") or "")
                    else:
                        time.sleep(float(rule.get("seconds") or 0))
                        text = str(rule["says"])
                elif child:
                    time.sleep(float(state["child_seconds"]))
                    text, tokens = f"Child report: {said.strip()[:80]}", 1_000
                elif "[Gary note] The subagents" in said:
                    text, tokens = "Report: the helper is done.", int(state["context"])
                elif "[Gary note] The job" in said:
                    quiet = "all quiet" in said
                    text = "[SILENT]" if quiet else "The job found something you should see."
                    tokens = int(state["context"])
                elif "job says: " in said:
                    text = said.split("job says: ", 1)[1].splitlines()[0].strip()
                    tokens = 1_000
                elif "delegate: " in said and not has_result:
                    goal = said.split("delegate: ", 1)[1].strip()
                    task = {"goal": goal, "name": "helper"}
                    calls = [{"name": "delegate", "arguments": {"tasks": [task]}}]
                    text, tokens = "Handing it off.", int(state["context"])
                elif "delegate: " in said:
                    text, tokens = HANDED_OFF, int(state["context"])
                elif "mid-turn read " in said and not has_result:
                    path = said.split("mid-turn read ", 1)[1].split()[0]
                    calls = [{"name": "read_file", "arguments": {"path": path}}]
                    text, tokens = "Reading it.", int(state["midturn"])
                elif "mid-turn read " in said:
                    text, tokens = "I read it.", 12_000
                else:
                    text, tokens = "Noted.", int(state["context"])
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            usage = {"prompt_tokens": tokens, "completion_tokens": 20}
            # a rule with "pieces" streams its answer in that many, "every" seconds apart
            count = int((rule or {}).get("pieces") or 1)
            size = max(1, -(-len(text) // count))
            for at in range(0, max(1, len(text)), size):
                if at:
                    time.sleep(float(rule.get("every") or 0))
                self.send({"choices": [{"delta": {"content": text[at : at + size]}}]})
            for index, call in enumerate(calls):
                tool = {
                    "index": index,
                    "id": f"call_{time.time_ns()}",
                    "function": {"name": call["name"], "arguments": json.dumps(call["arguments"])},
                }
                self.send({"choices": [{"delta": {"tool_calls": [tool]}}]})
            finish = "tool_calls" if calls else "stop"
            self.send({"choices": [{"delta": {}, "finish_reason": finish}], "usage": usage})
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            self.close_connection = True

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=7528)
    args = parser.parse_args()
    serve(args.port)
    print(f"fake compaction model on http://127.0.0.1:{args.port}/v1", flush=True)
    threading.Event().wait()
