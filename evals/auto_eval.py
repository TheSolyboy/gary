"""Measure Auto (docs/design/auto.md) against a running `gary serve`: the eval set in
``tasks_auto.py`` on Auto, on the fast model alone and on the smart model alone.

    GARY_HOME=<a throwaway home> gary serve        # in another terminal
    python evals/auto_eval.py --home <that home> --out RESULTS_DIR [--configs auto fast smart]
        [--only names] [--max-requests 140] [--cache-chat]
    python evals/auto_eval.py --report RESULTS_DIR

Each message runs once per config, in a fresh chat with a folder of its own under RESULTS_DIR
(so no two chats share a system prompt, and no run reads another's prompt cache), in the order
fast, smart, auto for each message. Auto's fast and smart models are what ``GET /v1/models``
says Auto uses; the fast model alone runs at Auto's fast effort, the smart model alone at the
home's effort, as an Auto turn on it would.

Every model request is counted from the daemon's own usage (``GET /v1/usage``, this week's
``requests``), side requests included, and the run stops before ``--max-requests`` would be
passed, or at the first error that says a limit was hit. One JSON line per run in
RESULTS_DIR/auto.jsonl: the route Auto took, whether the answer passed, the requests and tokens
per model, the turn's time and the time to the first word of the answer.

``--cache-chat`` runs one more Auto chat of four messages (fast, a hand-over, fast, the smart
model by the owner's choice) and keeps every step's cache numbers, for "what a switch costs in
the prompt cache".
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tasks_auto import AUTO_TASKS, AutoTask  # noqa: E402

CONFIGS = ("fast", "smart", "auto")
LIMIT_WORDS = ("limit", "429", "quota", "overloaded")


class Gary:
    def __init__(self, home: Path) -> None:
        info = json.loads((home / "serve.json").read_text(encoding="utf-8"))
        self.base = f"http://{info.get('host', '127.0.0.1')}:{info['port']}"
        self.token = (home / "serve.token").read_text(encoding="ascii").strip()

    def call(self, method: str, path: str, body: dict | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=self._headers()
        )
        with urllib.request.urlopen(request, timeout=60) as answer:
            return json.loads(answer.read())

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}

    def turn(self, session: str, body: dict) -> tuple[list[tuple[float, dict]], float]:
        """The turn's events, each with the seconds since it was sent, and its whole time."""
        request = urllib.request.Request(
            f"{self.base}/v1/sessions/{session}/turns",
            data=json.dumps(body).encode(),
            method="POST",
            headers=self._headers(),
        )
        started = time.monotonic()
        seen: list[tuple[float, dict]] = []
        with urllib.request.urlopen(request, timeout=900) as answer:
            for raw in answer:
                line = raw.decode("utf-8").rstrip("\n")
                if line.startswith("data:"):
                    seen.append((time.monotonic() - started, json.loads(line[5:])))
        return seen, time.monotonic() - started

    def requests(self) -> int:
        return int(self.call("GET", "/v1/usage?days=1")["week"]["requests"])


def summarize(seen: list[tuple[float, dict]], seconds: float) -> dict[str, Any]:
    """What one turn did: its route, the answer the owner reads (after a hand-over, the smart
    model's words only), its requests and tokens per model, and its times."""
    route = next((e for _, e in seen if e["type"] == "auto"), None)
    handed = next(((at, e) for at, e in seen if e["type"] == "handed_over"), None)
    after = handed[0] if handed else -1.0
    words = [(at, e["text"]) for at, e in seen if e["type"] == "text_delta"]
    answer = "".join(text for at, text in words if at > after)
    said_before = "".join(text for at, text in words if at <= after)
    models: dict[str, dict[str, int]] = {}
    first_token = None
    step = ""  # the model of the step running now, as Gary names it (provider/model)
    for _, event in seen:
        if event["type"] == "step_started":
            step = event["model"]
        if event["type"] != "step_usage":
            continue
        if first_token is None:
            first_token = event.get("first_token_ms")
        row = models.setdefault(
            step or event["model"],
            {"requests": 0, "input": 0, "output": 0, "cache_read": 0, "write": 0},
        )
        row["requests"] += 1
        row["input"] += event["input_tokens"]
        row["output"] += event["output_tokens"]
        row["cache_read"] += event["cache_read_tokens"]
        row["write"] += event["cache_write_tokens"]
    errors = [e["message"] for _, e in seen if e["type"] == "turn_error"]
    first_word = next((at for at, _ in words if at > after), None)
    return {
        "route": route["route"] if route else None,
        "route_reason": route["reason"] if route else None,
        "handed": handed is not None,
        "handed_reason": handed[1]["reason"] if handed else "",
        "said_before_hand_over": said_before[:200],
        "answer": answer,
        "models": models,
        "requests": sum(m["requests"] for m in models.values()),
        "first_token_ms": first_token,
        "seconds": round(seconds, 2),
        "answer_seconds": round(first_word, 2) if first_word is not None else None,
        "errors": errors,
        "tools": [e["name"] for _, e in seen if e["type"] == "tool_started"],
    }


def new_chat(gary: Gary, config: str, cwd: Path, models: dict[str, str]) -> str:
    if config == "auto":
        body = {"model": "auto"}
    elif config == "fast":
        body = {"model": models["fast"], "effort": models["fast_effort"]}
    else:
        body = {"model": models["smart"]}
    return str(gary.call("POST", "/v1/sessions", {**body, "cwd": str(cwd)})["id"])


def one(
    gary: Gary, task: AutoTask, config: str, out: Path, models: dict[str, str]
) -> dict[str, Any]:
    cwd = out / "work" / f"{task.name}-{config}"
    cwd.mkdir(parents=True, exist_ok=True)
    for name, text in task.files.items():
        (cwd / name).write_text(text, encoding="utf-8")
    session = new_chat(gary, config, cwd, models)
    seen, seconds = gary.turn(session, {"text": task.prompt, "cwd": str(cwd)})
    row = summarize(seen, seconds)
    passed = None
    if task.check is not None and not row["errors"]:
        passed = bool(task.check(row["answer"]))
    return {
        "task": task.name,
        "hard": task.hard,
        "config": config,
        "session": session,
        "pass": passed,
        **row,
        "answer": row["answer"][-600:],
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


CACHE_CHAT = (
    ("Hi, I am testing something. Reply in one short sentence.", ""),
    (
        "Two fair six-sided dice are rolled. You are told that at least one of them shows a 6. "
        "What is the probability that both show a 6? Give a reduced fraction.",
        "",
    ),
    ("Thanks. In one word: what was the denominator?", ""),
    ("Explain it once more, in two sentences.", "smart"),
)


def cache_chat(gary: Gary, out: Path) -> list[dict[str, Any]]:
    cwd = out / "work" / "cache-chat"
    cwd.mkdir(parents=True, exist_ok=True)
    session = str(gary.call("POST", "/v1/sessions", {"model": "auto", "cwd": str(cwd)})["id"])
    rows = []
    for number, (text, pick) in enumerate(CACHE_CHAT, start=1):
        body = {"text": text, "cwd": str(cwd), **({"auto": pick} if pick else {})}
        seen, seconds = gary.turn(session, body)
        named = [e["model"] for _, e in seen if e["type"] == "step_started"]
        usage = [e for _, e in seen if e["type"] == "step_usage"]
        steps = [
            {
                "model": named[i] if i < len(named) else e["model"],
                "input": e["input_tokens"],
                "output": e["output_tokens"],
                "cache_read": e["cache_read_tokens"],
                "cache_write": e["cache_write_tokens"],
                "first_token_ms": e["first_token_ms"],
            }
            for i, e in enumerate(usage)
        ]
        route = next((e for _, e in seen if e["type"] == "auto"), {})
        handed = any(e["type"] == "handed_over" for _, e in seen)
        rows.append(
            {
                "turn": number,
                "route": route.get("route"),
                "handed": handed,
                "steps": steps,
                "seconds": round(seconds, 2),
                "errors": [e["message"] for _, e in seen if e["type"] == "turn_error"],
            }
        )
        if rows[-1]["errors"]:
            break
    return rows


def run(args: argparse.Namespace) -> int:
    gary = Gary(args.home)
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    described = gary.call("GET", "/v1/models")["auto"]
    models = {
        "fast": described["fast"],
        "fast_effort": described["fast_effort"],
        "smart": described["smart"],
    }
    print(f"fast {models['fast']} at {models['fast_effort']}, smart {models['smart']}", flush=True)
    tasks = [t for t in AUTO_TASKS if not args.only or t.name in args.only]
    configs = [c for c in CONFIGS if c in args.configs]
    start = gary.requests()
    spent = 0
    stopped = ""
    with (out / "auto.jsonl").open("a", encoding="utf-8") as results:
        for task in tasks:
            # the hard messages without a check are only for the hand-over rate: Auto only
            wanted = configs if task.check is not None else [c for c in configs if c == "auto"]
            for config in wanted:
                if spent + 3 > args.max_requests:
                    stopped = f"stopped before {task.name} {config}: {spent} requests spent"
                    break
                try:
                    row = one(gary, task, config, out, models)
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    stopped = f"{task.name} {config}: {type(exc).__name__}: {exc}"
                    break
                spent = gary.requests() - start
                row["spent_so_far"] = spent
                results.write(json.dumps(row, ensure_ascii=False) + "\n")
                results.flush()
                mark = {True: "PASS", False: "FAIL", None: "----"}[row["pass"]]
                route = row["route"] or "-"
                handed = " handed" if row["handed"] else ""
                print(
                    f"{mark} {task.name:<12} {config:<5} {route:<5}{handed:<7} "
                    f"{row['requests']} req {row['seconds']:>6}s  total {spent}",
                    flush=True,
                )
                if any(w in e.lower() for e in row["errors"] for w in LIMIT_WORDS):
                    stopped = f"a limit: {row['errors'][-1][:200]}"
                    break
            if stopped:
                break
        if args.cache_chat and not stopped and spent + 8 <= args.max_requests:
            rows = cache_chat(gary, out)
            (out / "cache-chat.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
            spent = gary.requests() - start
            print(f"cache chat: {len(rows)} turns, total {spent}", flush=True)
    note = {"requests": spent, "stopped": stopped, "models": models}
    (out / "run.json").write_text(json.dumps(note, indent=2), encoding="utf-8")
    print(json.dumps(note), flush=True)
    return 0


def report(out: Path) -> None:
    rows = [json.loads(line) for line in (out / "auto.jsonl").read_text().splitlines() if line]
    print(f"{'task':<13}{'hard':<6}" + "".join(f"{c:>22}" for c in CONFIGS))
    for task in AUTO_TASKS:
        cells = []
        for config in CONFIGS:
            got = [r for r in rows if r["task"] == task.name and r["config"] == config]
            if not got:
                cells.append(f"{'-':>22}")
                continue
            r = got[-1]
            mark = {True: "pass", False: "FAIL", None: "--"}[r["pass"]]
            extra = " handed" if r["handed"] else (" smart" if r["route"] == "smart" else "")
            cells.append(f"{mark + extra + ' ' + str(r['seconds']) + 's':>22}")
        print(f"{task.name:<13}{str(task.hard):<6}" + "".join(cells))
    print()
    auto = [r for r in rows if r["config"] == "auto"]
    hard = [r for r in auto if r["hard"]]
    easy = [r for r in auto if not r["hard"]]
    print(
        f"Auto handed over {sum(r['handed'] for r in hard)} of {len(hard)} hard messages and "
        f"{sum(r['handed'] for r in easy)} of {len(easy)} easy ones"
    )
    for config in CONFIGS:
        scored = [r for r in rows if r["config"] == config and r["pass"] is not None]
        both = [r for r in scored if any(o["task"] == r["task"] for o in rows if o is not r)]
        for label, group in (("hard", True), ("easy", False)):
            part = [r for r in both if r["hard"] == group]
            if not part:
                continue
            passed = sum(r["pass"] for r in part)
            seconds = sum(r["seconds"] for r in part) / len(part)
            tokens = sum(
                m["input"] + m["output"] + m["cache_read"] + m["write"]
                for r in part
                for m in r["models"].values()
            ) / len(part)
            requests = sum(r["requests"] for r in part) / len(part)
            print(
                f"{config:<6}{label:<5} {passed}/{len(part)} right, {seconds:.1f} s, "
                f"{requests:.1f} requests, {tokens / 1000:.1f}k tokens per message"
            )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--configs", nargs="*", default=list(CONFIGS))
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--max-requests", type=int, default=140)
    parser.add_argument("--cache-chat", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.report:
        report(args.report)
        return 0
    if args.home is None or args.out is None:
        parser.error("--home and --out are needed to run")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
