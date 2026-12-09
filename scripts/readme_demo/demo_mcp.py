"""A demo MCP server over stdio: tool names only, every call answers 'ok'."""

import json
import sys

SETS = {
    "calendar": ["list_events", "add_event", "find_free_time", "delete_event"],
    "github": [
        "list_pull_requests",
        "get_pull_request",
        "create_issue",
        "list_workflow_runs",
        "comment",
    ],
    "home-assistant": ["get_state", "call_service", "list_entities"],
}
TOOLS = [
    {
        "name": n,
        "description": n.replace("_", " ").capitalize() + ".",
        "inputSchema": {"type": "object"},
    }
    for n in SETS[sys.argv[1]]
]


def send(m):
    sys.stdout.write(json.dumps(m) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    m = json.loads(line)
    method, rid = m.get("method"), m.get("id")
    if method == "initialize":
        send(
            {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "protocolVersion": m["params"]["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": sys.argv[1], "version": "1"},
                },
            }
        )
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": "ok"}]}})
    elif rid is not None:
        send(
            {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found"}}
        )
