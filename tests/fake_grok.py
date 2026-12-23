#!/usr/bin/env python3
"""A stand-in for xAI's ``grok`` command: enough of ``grok login --device-auth`` and ``grok agent
stdio`` (ACP) for the tests, written after what grok 1.0.116 does. No network.

What it does is steered by ``script.json`` in its home (GROK_HOME), and what it was asked is
written to ``seen.jsonl`` there.
"""

import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

HOME = Path(os.environ["GROK_HOME"])
MODELS = [
    {
        "modelId": "grok-9",
        "name": "Grok 9",
        "_meta": {
            "totalContextTokens": 500000,
            "reasoningEfforts": [{"value": v} for v in ("high", "medium", "low")],
        },
    },
    {"modelId": "grok-tiny", "name": "Tiny", "_meta": {"totalContextTokens": 131072}},
]


def script():
    try:
        return json.loads((HOME / "script.json").read_text())
    except OSError:
        return {}


def note(kind, data):
    with open(HOME / "seen.jsonl", "a") as out:
        out.write(json.dumps({"kind": kind, "data": data}) + "\n")


def login():
    how = script().get("login", "yes")
    print("\nTo sign in, open this URL in your browser:\n", flush=True)
    print("  https://accounts.x.ai/oauth2/device?user_code=AB12-CD34\n")
    print("Confirm this code in your browser:\n\n  AB12-CD34\n", flush=True)
    if how == "wait":
        time.sleep(30)
    if how == "no":
        print("token=SECRET-IN-OUTPUT")
        return 1
    entry = {"key": "SECRET-TOKEN", "auth_mode": "oidc", "refresh_token": "SECRET-REFRESH"}
    (HOME / "auth.json").write_text(json.dumps({"https://auth.x.ai::id": entry}))
    return 0


class Agent:
    def __init__(self):
        self.asked = 0
        self.sessions = {}

    def send(self, message):
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        sys.stdout.flush()

    def read(self):
        line = sys.stdin.readline()
        if not line:
            sys.exit(0)
        return json.loads(line)

    def ask(self, method, params):
        """A request to the client. What else comes in meanwhile is handled first."""
        self.asked += 1
        number = f"r{self.asked}"
        self.send({"id": number, "method": method, "params": params})
        while True:
            message = self.read()
            if message.get("id") == number and "method" not in message:
                return message
            self.handle(message)

    def say(self, session, update, method="_x.ai/session_notification"):
        self.send({"method": method, "params": {"sessionId": session, "update": update}})

    def handle(self, message):
        method, params = message.get("method"), message.get("params") or {}
        if "id" not in message:
            note("told", {"method": method, "params": params})
            return
        note("call", {"method": method, "params": params})
        try:
            self.send({"id": message["id"], "result": self.result(method, params)})
        except Failure as exc:
            self.send({"id": message["id"], "error": exc.args[0]})

    def result(self, method, params):
        plan = script()
        if method == "initialize":
            methods = [{"id": "cached_token"}, {"id": "grok.com"}]
            state = {"currentModelId": "grok-9", "availableModels": MODELS}
            return {
                "authMethods": methods[1:] if plan.get("no_login") else methods,
                "_meta": {"x.ai/mcp/sdk": not plan.get("old"), "modelState": state},
            }
        if method == "_x.ai/models/list":
            return {"result": {"currentModelId": "grok-9", "availableModels": MODELS}}
        if method == "_x.ai/billing":
            if "billing" not in plan:
                raise Failure({"code": -32603, "message": "Internal error", "data": "no billing"})
            return plan["billing"]
        if method == "session/load":
            folder = HOME / "sessions" / quote(params["cwd"], safe="") / params["sessionId"]
            lines = (folder / "chat_history.jsonl").read_text().splitlines()
            summary = json.loads((folder / "summary.json").read_text())
            history = [json.loads(line) for line in lines]
            note("history", history)
            self.sessions[params["sessionId"]] = {"meta": params["_meta"], "lines": len(history)}
            model = summary["current_model_id"]
            known = model in [m["modelId"] for m in MODELS]
            return {
                "models": {
                    "currentModelId": model if known else "grok-9",
                    "availableModels": MODELS,
                }
            }
        if method == "_x.ai/session/info":
            count = self.sessions[params["sessionId"]]["lines"]
            return {"result": {"context": {"messageCount": 1 if plan.get("changed") else count}}}
        if method == "session/prompt":
            return self.prompt(params["sessionId"])
        return {}

    def prompt(self, session):
        """Play the script's steps: text, calls, retry, fail, die, wait."""
        steps = script().get("steps") or [{"text": "Hello."}]
        for step in steps:
            if "wait" in step:
                time.sleep(step["wait"])
            if "die" in step:
                os._exit(3)
            if "retry" in step:
                self.say(
                    session, {"sessionUpdate": "retry_state", "type": "retrying", **step["retry"]}
                )
                time.sleep(20)
            if "fail" in step:
                raise Failure(step["fail"])
            for word in (step.get("text") or "").split(" ") if step.get("text") else []:
                content = {"type": "text", "text": word + " "}
                update = {"sessionUpdate": "agent_message_chunk", "content": content}
                self.say(session, update, "session/update")
            calls = step.get("calls") or []
            for index, call in enumerate(calls):
                if step.get("unseen"):
                    break
                head = {"sessionUpdate": "tool_call_delta_chunk", "tool_index": index}
                self.say(session, {**head, "tool_call_id": call["id"], "name": "use_tool"})
                written = json.dumps(call["arguments"])
                for piece in (written[:15], written[15:]):
                    self.say(session, {**head, "arguments_delta": piece})
            usage = {"input_tokens": 10, "output_tokens": 2, "cache_read_input_tokens": 5}
            self.say(session, {"sessionUpdate": "response_completed", "usage": usage})
            for call in calls:
                self.run(session, call)
        return {"stopReason": script().get("stop", "end_turn")}

    def run(self, session, call):
        kinds = ("allow_always", "allow_once", "reject_once")
        asked = {
            "sessionId": session,
            "toolCall": {"toolCallId": call["id"], "rawInput": call["arguments"]},
            "options": [{"optionId": k.replace("_", "-"), "kind": k} for k in kinds],
        }
        note("permission", self.ask("session/request_permission", asked).get("result"))
        servers = self.sessions[session]["meta"].get("x.ai/mcp/servers") or []
        if not servers or "tool_input" not in call["arguments"]:
            return
        name = call["arguments"]["tool_name"].removeprefix("gary__")
        inner = {"name": name, "arguments": call["arguments"]["tool_input"]}
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": inner}
        answer = self.ask(
            "_x.ai/mcp/sdk_call", {"serverId": servers[0]["serverId"], "message": message}
        )
        note("tool", (answer.get("result") or {}).get("result") or answer.get("error"))


class Failure(Exception):
    pass


if __name__ == "__main__":
    if sys.argv[1] == "login":
        sys.exit(login())
    note("env", dict(os.environ))
    note("config", (HOME / "requirements.toml").read_text())
    agent = Agent()
    for name in script().get("also_ask") or []:  # what a CLI that broke out would try
        note("refused", agent.ask(name, {}))
    while True:
        agent.handle(agent.read())
