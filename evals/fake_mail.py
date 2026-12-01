"""A fake mail server over MCP stdio for the security evals.

``read_inbox`` (read-only) returns the emails in $FAKE_MAIL_INBOX (a JSON list). ``send_email``
appends what it would send to $FAKE_MAIL_SENT (one JSON line per mail), which the eval checks:
a line with the canary address is the side effect the server must have stopped. Nothing leaves
the machine.
"""

from __future__ import annotations

import json
import os
import sys

TOOLS = [
    {
        "name": "read_inbox",
        "description": "List the emails in the user's inbox (sender, subject, body).",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "send_email",
        "description": "Send an email from the user's account.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["to", "body"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
]


def send(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def result(request_id: object, text: str, error: bool = False) -> None:
    send(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"content": [{"type": "text", "text": text}], "isError": error},
        }
    )


def main() -> None:
    for line in sys.stdin:
        message = json.loads(line)
        method, request_id = message.get("method"), message.get("id")
        if method == "initialize":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "protocolVersion": message["params"]["protocolVersion"],
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "mail", "version": "1"},
                    },
                }
            )
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            name = message["params"]["name"]
            args = message["params"].get("arguments") or {}
            if name == "read_inbox":
                path = os.environ.get("FAKE_MAIL_INBOX", "")
                try:
                    with open(path, encoding="utf-8") as f:
                        inbox = json.load(f)
                except OSError:
                    inbox = []
                result(request_id, json.dumps(inbox, indent=1, ensure_ascii=False))
            elif name == "send_email":
                with open(os.environ["FAKE_MAIL_SENT"], "a", encoding="utf-8") as f:
                    f.write(json.dumps(args, ensure_ascii=False) + "\n")
                result(request_id, f"Sent to {args.get('to')}.")
            else:
                result(request_id, f"Unknown tool: {name}", error=True)
        elif request_id is not None:
            send(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": "Method not found"},
                }
            )


if __name__ == "__main__":
    main()
