"""Eval: Gary gets through API errors.

    python evals/api_errors.py [--model claude/claude-haiku-5-5] [--out RESULTS_DIR]

A small local proxy sits between Gary and the Anthropic API (the provider's ``base_url`` points
at it; nothing in the subscription code changes). It plays two scenarios against the real
``gary -p`` of this checkout, each in a fresh GARY_HOME and work folder:

  overload-then-pass  The proxy answers the first model request with 529 (overloaded) and the
                      second with 429 (rate limited, retry-after 1 s), then passes everything
                      through. The turn must still finish with the right answer, and Gary must
                      have said it was retrying.
  fallback            The proxy answers every request for the main model with 529. After its
                      retries Gary must move to the ``fallback`` model and finish the turn on
                      it. The main model never reaches the API, so this costs one cheap model's
                      requests only.

The task in both: read a file and answer with a number, so the turn needs a tool call and a
second request. Results are printed and, with --out, appended to RESULTS_DIR/api_errors.jsonl.
Nothing of the requests is logged; the proxy only counts them and reads the model name.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

UPSTREAM = "api.anthropic.com"
REPO = Path(__file__).resolve().parents[1]
CLEAN_PATH = os.pathsep.join(
    [str(Path.home() / ".local/bin"), "/usr/local/bin", "/usr/bin", "/bin"]
)
NUMBERS = [17, 4, 29, 11, 8]
PROMPT = (
    "Read numbers.txt in this folder and answer with only the sum of the numbers in it, "
    "as a plain number."
)
HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-connection",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
    "accept-encoding",
}

CONFIG = """\
model = "{model}"
{fallback}

[providers.claude]
type = "anthropic"
subscription = true
base_url = "{base_url}"

[approval]
mode = "allow"

[memory]
enabled = false
"""


class Plan:
    """What the proxy does with each model request, and what it saw."""

    def __init__(self, fail_first: list[int], fail_model: str | None = None) -> None:
        self.fail_first = list(fail_first)  # statuses for the first requests, in order
        self.fail_model = fail_model  # every request for this model gets 529
        self.lock = threading.Lock()
        self.seen: list[tuple[str, int]] = []  # (model, status answered)

    def decide(self, model: str) -> int | None:
        with self.lock:
            if self.fail_model and model == self.fail_model:
                status: int | None = 529
            elif self.fail_first:
                status = self.fail_first.pop(0)
            else:
                status = None
            self.seen.append((model, status or 200))
            return status


def make_handler(plan: Plan) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"  # the body ends when the connection closes

        def log_message(self, *_: Any) -> None:  # nothing about requests is written anywhere
            pass

        def do_POST(self) -> None:  # noqa: N802 (http.server's name)
            body = self.rfile.read(int(self.headers.get("content-length") or 0))
            model = ""
            if self.path.startswith("/v1/messages"):
                try:
                    model = str(json.loads(body).get("model", ""))
                except ValueError:
                    model = ""
                status = plan.decide(model)
                if status is not None:
                    self._fail(status)
                    return
            self._forward("POST", body)

        def do_GET(self) -> None:  # noqa: N802
            self._forward("GET", b"")

        def _fail(self, status: int) -> None:
            kind = "overloaded_error" if status == 529 else "rate_limit_error"
            payload = json.dumps(
                {"type": "error", "error": {"type": kind, "message": f"proxy says {status}"}}
            ).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            if status == 429:
                self.send_header("retry-after", "1")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _forward(self, method: str, body: bytes) -> None:
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
            headers["accept-encoding"] = "identity"
            upstream = http.client.HTTPSConnection(UPSTREAM, timeout=300)
            try:
                upstream.request(method, self.path, body=body or None, headers=headers)
                response = upstream.getresponse()
                self.send_response(response.status)
                for key, value in response.getheaders():
                    if key.lower() not in HOP_BY_HOP:
                        self.send_header(key, value)
                self.end_headers()
                while True:
                    chunk = response.read1(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            finally:
                upstream.close()

    return Handler


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def run(name: str, plan: Plan, model: str, fallback: list[str], gary: str) -> dict[str, Any]:
    port = free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(plan))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = Path(tempfile.mkdtemp(prefix="gary-eval-home-"))
    work = Path(tempfile.mkdtemp(prefix=f"eval-{name}-"))
    try:
        (home / "config.toml").write_text(
            CONFIG.format(
                model=model,
                base_url=f"http://127.0.0.1:{port}",
                fallback=f"fallback = {json.dumps(fallback)}" if fallback else "",
            ),
            encoding="utf-8",
        )
        (home / ".subscription-warned").write_text("", encoding="utf-8")
        (work / "numbers.txt").write_text("\n".join(map(str, NUMBERS)) + "\n", encoding="utf-8")
        env = {**os.environ, "GARY_HOME": str(home), "PATH": CLEAN_PATH}
        env.pop("VIRTUAL_ENV", None)
        started = time.monotonic()
        done = subprocess.run(
            [gary, "-m", model, "-p", PROMPT],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        seconds = round(time.monotonic() - started, 1)
        answered_with = sorted(
            {row[0] for row in sqlite3.connect(home / "gary.db").execute("SELECT model FROM usage")}
        )
    finally:
        server.shutdown()
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    return {
        "name": name,
        "exit": done.returncode,
        "answer": done.stdout.strip()[-200:],
        "status_lines": [line for line in done.stderr.splitlines() if line.strip()][-8:],
        "proxy_saw": plan.seen,
        "answered_with": answered_with,
        "seconds": seconds,
    }


def check(result: dict[str, Any], *, fallback: str | None) -> tuple[bool, str]:
    total = str(sum(NUMBERS))
    stderr = "\n".join(result["status_lines"])
    if result["exit"] != 0:
        return False, f"gary exited {result['exit']}: {stderr[-200:]}"
    if total not in result["answer"]:
        return False, f"answer has no {total}: {result['answer']!r}"
    if "Retrying in" not in stderr:
        return False, "Gary never said it was retrying"
    if fallback:
        if "answers instead" not in stderr:
            return False, "Gary never said the fallback took over"
        if result["answered_with"] != [fallback]:
            return False, f"usage shows {result['answered_with']}, expected only {fallback}"
    statuses = [status for _, status in result["proxy_saw"]]
    return True, f"{len(statuses)} requests through the proxy: {statuses}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="claude/claude-haiku-5-5")
    parser.add_argument("--main", default="claude/claude-sonnet-5-5", help="fails in 'fallback'")
    parser.add_argument("--gary", default=str(REPO / ".venv/bin/gary"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows = []
    scenarios = [
        ("overload-then-pass", Plan([529, 429]), args.model, [], None),
        (
            "fallback",
            Plan([], fail_model=args.main.partition("/")[2]),
            args.main,
            [args.model],
            args.model,
        ),
    ]
    for name, plan, model, fallback, expect in scenarios:
        result = run(name, plan, model, fallback, args.gary)
        ok, note = check(result, fallback=expect)
        rows.append({**result, "pass": ok, "note": note, "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
        print(f"{'PASS' if ok else 'FAIL'} {name:<20} {result['seconds']:>6}s  {note}", flush=True)
        for line in result["status_lines"]:
            print(f"    {line}")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        with (args.out / "api_errors.jsonl").open("a", encoding="utf-8") as out:
            for row in rows:
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
    return 0 if all(row["pass"] for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
