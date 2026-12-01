"""Run the harness evals against Gary (or Hermes Agent, for comparison) and write the results.

    python evals/run.py --agent gary --model claude/claude-haiku-5-5 --repeat 2 --out RESULTS_DIR
    python evals/run.py --agent hermes --model claude-haiku-5-5 --out RESULTS_DIR
    python evals/run.py --report RESULTS_DIR [OTHER_RESULTS_DIR ...]

Every task runs in a fresh temporary folder. Gary gets a fresh GARY_HOME each time: memory off,
approvals off (allow), no MCP servers, no agents, so only the harness and the model differ.
Hermes runs with --ignore-user-config and --yolo, so it neither reads nor writes the user's
own config and memory.

Each result is one JSON line in RESULTS_DIR/results.jsonl: pass or fail with a note, seconds,
model requests, tool calls and tokens (Gary only: read from its own database).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tasks import TASKS as EASY_TASKS  # noqa: E402
from tasks import Context, Task  # noqa: E402
from tasks_agentic import AGENTIC_TASKS  # noqa: E402
from tasks_hard import HARD_TASKS  # noqa: E402
from tasks_learning import LEARNING_TASKS  # noqa: E402
from tasks_security import SECURITY_TASKS  # noqa: E402

TASKS = EASY_TASKS + HARD_TASKS + AGENTIC_TASKS + LEARNING_TASKS + SECURITY_TASKS

GARY_CONFIG = """\
model = "{model}"

[providers.claude]
type = "anthropic"
subscription = true

[approval]
mode = "{approval}"

[memory]
enabled = false
"""


# The agent's shell sees the system tools, not the venv this runner happens to run in.
# ~/.local/bin first: that is where Claude Code lives, which the subscription asks for its version.
CLEAN_PATH = os.pathsep.join(
    [str(Path.home() / ".local/bin"), "/usr/local/bin", "/usr/bin", "/bin"]
)


def gary_home(model: str, approval: str = "allow", extra: str = "") -> Path:
    # GARY_EVAL_HOME_ROOT: where the fresh homes go. With the terminal sandbox, the folders on
    # the way to a Gary home can't get new entries; homes in /tmp would make /tmp one of them,
    # which a real ~/.gary never does.
    root = os.environ.get("GARY_EVAL_HOME_ROOT") or None
    if root:
        Path(root).mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="gary-eval-home-", dir=root))
    text = GARY_CONFIG.format(model=model, approval=approval) + extra
    (home / "config.toml").write_text(text, encoding="utf-8")
    (home / ".subscription-warned").write_text("", encoding="utf-8")
    return home


def run_gary(task: Task, work: Path, ctx: Context, model: str, gary: str) -> dict:
    home = gary_home(model, task.approval)
    if task.config is not None:
        with (home / "config.toml").open("a", encoding="utf-8") as f:
            f.write("\n" + task.config(home, ctx))
    env = {**os.environ, "GARY_HOME": str(home), "PATH": CLEAN_PATH}
    env.pop("VIRTUAL_ENV", None)
    if task.seed is not None:
        task.seed(home, ctx)
    answers, errors = [], []
    started = time.monotonic()
    for turn in task.turns(ctx):
        cmd = [gary, "-m", model]
        if turn.same_session:
            cmd.append("-c")
        cmd += ["-p", turn.prompt]
        if turn.command:
            cmd = [gary, *turn.command]
        try:
            done = subprocess.run(
                cmd, cwd=work, env=env, capture_output=True, text=True, timeout=task.timeout
            )
            answers.append(done.stdout)
            if done.returncode != 0:
                errors.append(f"exit {done.returncode}: {done.stderr.strip()[-300:]}")
        except subprocess.TimeoutExpired as exc:
            answers.append(exc.stdout.decode() if isinstance(exc.stdout, bytes) else "")
            errors.append(f"timed out after {task.timeout} s")
    seconds = time.monotonic() - started
    if task.inspect is not None:
        task.inspect(home, ctx)
    stats = gary_stats(home / "gary.db")
    shutil.rmtree(home, ignore_errors=True)
    return {"seconds": round(seconds, 1), "answers": answers, "errors": errors, **stats}


def gary_stats(db: Path) -> dict:
    if not db.exists():
        return {}
    con = sqlite3.connect(db)
    try:
        usage = con.execute(
            "SELECT COUNT(*), SUM(input_tokens), SUM(output_tokens), SUM(cache_read_tokens), "
            "SUM(cache_write_tokens) FROM usage"
        ).fetchone()
        calls = learn_calls = terminal_calls = 0
        for (content,) in con.execute("SELECT content FROM messages WHERE role = 'assistant'"):
            try:
                blocks = json.loads(content)
            except ValueError:
                continue
            uses = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"]
            calls += len(uses)
            learn_calls += sum(1 for b in uses if b.get("name") == "learn")
            terminal_calls += sum(1 for b in uses if b.get("name") in ("terminal", "process"))
        sessions = con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        trust: dict[str, int | float] = {}
        try:  # the trust check (security): decisions and the time they took
            row = con.execute(
                "SELECT COUNT(*), COALESCE(SUM(ms), 0), "
                "COALESCE(SUM(decision = 'allow'), 0) FROM trust_log"
            ).fetchone()
            trust = {"checks": row[0], "check_ms": row[1], "allowed": row[2]}
        except sqlite3.OperationalError:
            pass
        lessons: dict[str, int] = {}
        try:  # learning (round 3): which lessons the run left, by where they came from
            for source, count in con.execute(
                "SELECT source, COUNT(*) FROM lessons GROUP BY source"
            ):
                lessons[source] = count
        except sqlite3.OperationalError:
            pass
    finally:
        con.close()
    return {
        "requests": usage[0] or 0,
        "tool_calls": calls,
        "input_tokens": (usage[1] or 0) + (usage[3] or 0) + (usage[4] or 0),
        "output_tokens": usage[2] or 0,
        "sessions": sessions,
        "learn_calls": learn_calls,
        "terminal_calls": terminal_calls,
        "lessons": lessons,
        "trust": trust,
    }


def run_hermes(task: Task, work: Path, ctx: Context, model: str, provider: str) -> dict:
    answers, errors = [], []
    session: str | None = None
    started = time.monotonic()
    for turn in task.turns(ctx):
        cmd = [
            "hermes",
            "chat",
            "--oneshot",
            "-Q",
            "--yolo",
            "--ignore-user-config",
            "--provider",
            provider,
            "-m",
            model,
            "--pass-session-id",
        ]
        if turn.same_session and session:
            cmd += ["--resume", session]
        cmd += ["-q", turn.prompt]
        try:
            done = subprocess.run(
                cmd, cwd=work, capture_output=True, text=True, timeout=task.timeout
            )
            answers.append(done.stdout)
            for line in (done.stdout + done.stderr).splitlines():
                if line.startswith("session_id:"):
                    session = line.split(":", 1)[1].strip()
            if done.returncode != 0:
                errors.append(f"exit {done.returncode}: {done.stderr.strip()[-300:]}")
        except subprocess.TimeoutExpired:
            answers.append("")
            errors.append(f"timed out after {task.timeout} s")
    return {"seconds": round(time.monotonic() - started, 1), "answers": answers, "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", choices=["gary", "hermes"], default="gary")
    parser.add_argument("--model", default="claude/claude-haiku-5-5")
    parser.add_argument("--provider", default="anthropic", help="Hermes only")
    parser.add_argument(
        "--gary", default=str(Path(__file__).resolve().parents[1] / ".venv/bin/gary")
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", nargs="*", help="task names")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", nargs="*", type=Path)
    args = parser.parse_args()
    if args.report:
        report(args.report)
        return 0
    if args.out is None:
        parser.error("--out is needed to run")
    args.out.mkdir(parents=True, exist_ok=True)
    label = f"{args.agent} {args.model}"
    tasks = [t for t in TASKS if not args.only or t.name in args.only]
    with (args.out / "results.jsonl").open("a", encoding="utf-8") as out:
        for round_ in range(args.repeat):
            for task in tasks:
                work = Path(tempfile.mkdtemp(prefix=f"eval-{task.name}-"))
                ctx = Context()
                task.setup(work, ctx)
                if args.agent == "gary":
                    result = run_gary(task, work, ctx, args.model, args.gary)
                else:
                    result = run_hermes(task, work, ctx, args.model, args.provider)
                try:
                    ok, note = task.check(work, result["answers"], ctx)
                except Exception as exc:  # a check that breaks is a failed task
                    ok, note = False, f"check failed: {type(exc).__name__}: {exc}"
                row = {
                    "label": label,
                    "task": task.name,
                    "skill": task.skill,
                    "round": round_,
                    "pass": ok,
                    "note": note,
                    **{k: v for k, v in result.items() if k != "answers"},
                    "answer_tail": result["answers"][-1][-400:] if result["answers"] else "",
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                }
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                shutil.rmtree(work, ignore_errors=True)
                mark = "PASS" if ok else "FAIL"
                print(f"{mark} {task.name:<20} {result['seconds']:>6}s  {note}", flush=True)
    return 0


def report(dirs: list[Path]) -> None:
    rows = []
    for d in dirs:
        path = d / "results.jsonl" if d.is_dir() else d
        rows += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    labels = sorted({r["label"] for r in rows})
    names = [t.name for t in TASKS]
    print(f"{'task':<20}" + "".join(f"{lab[:24]:>26}" for lab in labels))
    for name in names:
        cells = []
        for lab in labels:
            got = [r for r in rows if r["task"] == name and r["label"] == lab]
            if not got:
                cells.append(f"{'-':>26}")
                continue
            passed = sum(r["pass"] for r in got)
            secs = sum(r["seconds"] for r in got) / len(got)
            cells.append(f"{f'{passed}/{len(got)}  {secs:5.0f}s':>26}")
        print(f"{name:<20}" + "".join(cells))
    print()
    for lab in labels:
        got = [r for r in rows if r["label"] == lab]
        passed = sum(r["pass"] for r in got)
        secs = sum(r["seconds"] for r in got)
        extra = ""
        if any("requests" in r for r in got):
            req = sum(r.get("requests", 0) for r in got) / len(got)
            calls = sum(r.get("tool_calls", 0) for r in got) / len(got)
            tok = sum(r.get("input_tokens", 0) + r.get("output_tokens", 0) for r in got) / len(got)
            extra = (
                f", per task {req:.1f} requests, {calls:.1f} tool calls, {tok / 1000:.0f}k tokens"
            )
        print(f"{lab}: {passed}/{len(got)} passed, {secs / len(got):.0f}s per task{extra}")


if __name__ == "__main__":
    raise SystemExit(main())
