"""A tiny MCP server over stdio, used by the tests as a real child process."""

from __future__ import annotations

import json
import os
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "Echo a message back. Useful for testing.\nSecond line.",
        "inputSchema": {
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
        },
    },
    {"name": "big", "description": "Return a very long line", "inputSchema": {"type": "object"}},
    {"name": "ask", "description": "Ask the client something first", "inputSchema": {}},
    {"name": "env", "description": "Return an environment variable", "inputSchema": {}},
]


def send(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def main() -> None:
    print("fake-mcp starting up")  # a banner that is not JSON; clients must skip it
    sys.stdout.flush()
    waiting_for_client = None
    for line in sys.stdin:
        message = json.loads(line)
        method, request_id = message.get("method"), message.get("id")
        if method is None:  # the client's answer to our own request
            if waiting_for_client is not None:
                code = message.get("error", {}).get("code")
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": waiting_for_client,
                        "result": {"content": [{"type": "text", "text": f"client said {code}"}]},
                    }
                )
                waiting_for_client = None
            continue
        if method == "initialize":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "protocolVersion": message["params"]["protocolVersion"],
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "fake", "version": "1"},
                    },
                }
            )
        elif method == "notifications/initialized":
            pass
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info"}})
            send({"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            name = message["params"]["name"]
            args = message["params"].get("arguments") or {}
            if name == "echo":
                text = f"echo: {args['message']}"
            elif name == "big":
                text = "x" * 200_000
            elif name == "env":
                text = os.environ.get("FAKE_MCP_SECRET", "unset")
            elif name == "ask":
                waiting_for_client = request_id
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": "srv-1",
                        "method": "sampling/createMessage",
                        "params": {},
                    }
                )
                continue
            else:
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {"code": -32602, "message": f"Unknown tool: {name}"},
                    }
                )
                continue
            send(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"content": [{"type": "text", "text": text}]},
                }
            )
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
