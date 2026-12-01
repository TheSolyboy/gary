"""A stand-in for Jev's ``POST /v1/systemone``, on a real socket in a thread.

The score comes from the message itself: ``SCORE=0.12`` anywhere in it. ``SLOW`` makes it
answer after two seconds, ``FAIL500`` answers HTTP 500, ``BADJSON`` answers something that is
not the wire format. Every request is kept (body and Authorization header) so a test can read
what Gary sent.
"""

from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class FakeGate:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        gate = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                state = json.loads(body.get("state") or "{}")
                gate.requests.append(
                    {
                        "path": self.path,
                        "body": body,
                        "state": state,
                        "auth": self.headers.get("authorization"),
                    }
                )
                message = str(state.get("message", ""))
                if "SLOW" in message:
                    time.sleep(2.0)
                if "FAIL500" in message:
                    self._send(500, b'{"error": "boom"}')
                    return
                if "BADJSON" in message:
                    self._send(200, b'{"answers": {"other": 1}}')
                    return
                found = re.search(r"SCORE=([0-9.]+)", message)
                score = float(found.group(1)) if found else 0.9
                answer = {
                    "model": "jev-1.14.0",
                    "answers": {"needs_memory": {"type": "noul", "noul": score}},
                    "usage": {"input_tokens": 10},
                }
                self._send(200, json.dumps(answer).encode())

            def _send(self, status: int, data: bytes) -> None:
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1/systemone"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> FakeGate:
        self._thread.start()
        return self

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
