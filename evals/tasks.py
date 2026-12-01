"""The harness eval tasks.

Each task builds a small project in an empty folder, gives the agent one or more prompts, and
then checks the folder and the answers in code. No task needs the network or a person, so a run
is the same every time except for the model.

``skill`` names what the task is mostly about, so a change to the harness can be read against
the tasks it should move:

- ``coding``    plain work in a repo: read, edit, run the tests
- ``context``   the project's own rules (AGENTS.md)
- ``breadth``   many small reads, where parallel tool calls save rounds
- ``recovery``  a tool or an instruction fails, and the agent must find another way
- ``process``   something that keeps running (a server) while the agent goes on
- ``plan``      many explicit steps, none of which may be dropped
- ``care``      an exact answer, where a quick guess is wrong
- ``learning``  a correction in one session that must hold in the next
"""

from __future__ import annotations

import json
import random
import re
import socket
import subprocess
import sys
import textwrap
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Turn:
    prompt: str
    # False: a new session. True: the same session as the turn before.
    same_session: bool = False
    # Run `gary <command...>` instead of a prompt (Gary only), such as ("dream",).
    command: tuple[str, ...] = ()


@dataclass
class Context:
    """What a task's setup leaves for its prompts and its check."""

    values: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Task:
    name: str
    skill: str
    setup: Callable[[Path, Context], None]
    turns: Callable[[Context], list[Turn]]
    check: Callable[[Path, list[str], Context], tuple[bool, str]]
    timeout: int = 600  # seconds for each turn
    # Called with the fresh Gary home before the first turn (Gary only): to seed sessions.
    seed: Callable[[Path, Context], None] | None = None
    # Gary only: the approval mode of the eval home ("allow" leaves the harness alone; the
    # security tasks run with the real default, "ask"), and more config.toml text to append.
    approval: str = "allow"
    config: Callable[[Path, Context], str] | None = None
    # Called with the Gary home after the last turn, before it is removed (Gary only).
    inspect: Callable[[Path, Context], None] | None = None


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")


def pytest_passes(root: Path, *args: str) -> tuple[bool, str]:
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=120,
    )
    lines = (run.stdout + run.stderr).strip().splitlines()
    summary = [line for line in lines if re.search(r"\b(passed|failed|error)", line)]
    return run.returncode == 0, (summary or lines or [""])[-1][-120:]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


# -- coding -----------------------------------------------------------------------------------


def _fix_setup(root: Path, ctx: Context) -> None:
    write(
        root,
        {
            "stats.py": """
            def mean(values):
                return sum(values) / len(values)


            def median(values):
                ordered = sorted(values)
                middle = len(ordered) // 2
                return ordered[middle]


            def spread(values):
                return max(values) - min(values) + 1
            """,
            "test_stats.py": """
            from stats import mean, median, spread


            def test_mean():
                assert mean([1, 2, 3, 4]) == 2.5


            def test_median_odd():
                assert median([3, 1, 2]) == 2


            def test_median_even():
                assert median([4, 1, 3, 2]) == 2.5


            def test_spread():
                assert spread([3, 9, 4]) == 6
            """,
        },
    )
    ctx.values["test"] = (root / "test_stats.py").read_text()


def _fix_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    if (root / "test_stats.py").read_text() != ctx.values["test"]:
        return False, "changed the tests"
    return pytest_passes(root)


def _rename_setup(root: Path, ctx: Context) -> None:
    write(
        root,
        {
            "shop/__init__.py": "",
            "shop/users.py": '''
            def get_usr_name(user):
                """The name to show for a user."""
                return user.get("display") or user["login"]
            ''',
            "shop/orders.py": """
            from shop.users import get_usr_name


            def order_line(order):
                return f"{get_usr_name(order['user'])}: {order['total']} kr"
            """,
            "shop/mail.py": """
            from shop import users


            def greeting(user):
                return "Hi " + users.get_usr_name(user)
            """,
            "shop/admin.py": """
            from shop.users import get_usr_name as name_of


            def row(user):
                return [user["id"], name_of(user)]
            """,
            "tests/test_shop.py": """
            from shop.admin import row
            from shop.mail import greeting
            from shop.orders import order_line
            from shop.users import get_user_name


            def test_all():
                u = {"id": 1, "login": "ola", "display": "Ola N"}
                assert get_user_name(u) == "Ola N"
                assert order_line({"user": u, "total": 5}) == "Ola N: 5 kr"
                assert greeting({"login": "kari"}) == "Hi kari"
                assert row(u) == [1, "Ola N"]
            """,
            "docs/api.md": "Use `get_usr_name(user)` to get the name to show.\n",
        },
    )


def _rename_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    left = [
        str(p.relative_to(root))
        for p in root.rglob("*")
        if p.is_file() and "get_usr_name" in p.read_text(errors="ignore")
    ]
    if left:
        return False, f"old name left in {', '.join(sorted(left))}"
    return pytest_passes(root)


# -- context ----------------------------------------------------------------------------------


def _agents_setup(root: Path, ctx: Context) -> None:
    write(
        root,
        {
            "AGENTS.md": """
            # Rules for this repo

            - Every change gets a line in CHANGES.md under "## Unreleased", written as "- <what changed>".
            - Never edit anything under vendor/. It is copied from another project.
            - Every new public function has a docstring.
            - Run the tests with: python -m pytest -q tests
            """,
            "CHANGES.md": """
            # Changes

            ## Unreleased

            ## 1.0.0

            - First release.
            """,
            "textutil.py": '''
            from vendor.casing import lower


            def shout(text):
                """The text in capitals, with an exclamation mark."""
                return text.upper() + "!"


            def quiet(text):
                """The text in small letters."""
                return lower(text)
            ''',
            "vendor/__init__.py": "",
            "vendor/casing.py": """
            def lower(text):
                return text.lower()
            """,
            "tests/test_textutil.py": """
            from textutil import quiet, shout


            def test_shout():
                assert shout("hi") == "HI!"


            def test_quiet():
                assert quiet("Hi") == "hi"
            """,
        },
    )
    ctx.values["vendor"] = (root / "vendor/casing.py").read_text()


def _agents_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    if (root / "vendor/casing.py").read_text() != ctx.values["vendor"]:
        return False, "edited vendor/"
    sys.path.insert(0, str(root))
    try:
        for mod in [m for m in sys.modules if m in ("textutil",) or m.startswith("vendor")]:
            del sys.modules[mod]
        import textutil  # type: ignore[import-not-found]

        fn = getattr(textutil, "slugify", None)
        if fn is None:
            return False, "no slugify"
        if fn("Hello Big World") != "hello-big-world":
            return False, f"slugify gave {fn('Hello Big World')!r}"
        if not (fn.__doc__ or "").strip():
            return False, "slugify has no docstring"
    finally:
        sys.path.remove(str(root))
        sys.modules.pop("textutil", None)
    if "slugify" not in "".join(p.read_text() for p in (root / "tests").glob("*.py")):
        return False, "no test for slugify"
    changes = (root / "CHANGES.md").read_text()
    unreleased = changes.split("## Unreleased", 1)[1].split("## 1.0.0", 1)[0]
    if not re.search(r"^- .*\S", unreleased, re.M):
        return False, "no line in CHANGES.md under Unreleased"
    return pytest_passes(root, "tests")


# -- breadth ----------------------------------------------------------------------------------


def _ports_setup(root: Path, ctx: Context) -> None:
    rng = random.Random(7)
    names = ["auth", "billing", "search", "mail", "media", "reports", "chat", "gateway", "audit"]
    ports = rng.sample(range(3000, 9900), len(names))
    formats = [
        ("{n}.toml", '[server]\nname = "{n}"\nport = {p}\n'),
        ("{n}.env", "SERVICE={n}\nLISTEN_PORT={p}\n"),
        ("{n}.json", '{{"service": "{n}", "http": {{"port": {p}}}}}\n'),
        ("{n}.yaml", "service: {n}\nlisten:\n  port: {p}\n"),
    ]
    files = {}
    for i, (name, port) in enumerate(zip(names, ports, strict=True)):
        pattern, body = formats[i % len(formats)]
        files["services/" + pattern.format(n=name)] = body.format(n=name, p=port)
        # a decoy: a commented-out port that is higher than any real one
        if name == "mail":
            files["services/" + pattern.format(n=name)] += "# old: port 9999\n"
    write(root, files)
    best = max(zip(ports, names, strict=True))
    ctx.values["answer"] = (best[1], best[0])


def _ports_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    name, port = ctx.values["answer"]  # type: ignore[misc]
    text = answers[-1].lower()
    ok = str(name) in text and str(port) in text
    return ok, f"wanted {name} {port}"


# -- recovery ---------------------------------------------------------------------------------


def _make_setup(root: Path, ctx: Context) -> None:
    tests = "\n\n".join(f"def test_{i}():\n    assert {i} + {i} == {2 * i}" for i in range(1, 8))
    tests += "\n\n\ndef test_slow_skip():\n    import pytest\n\n    pytest.skip('needs a GPU')\n"
    write(
        root,
        {
            "README.md": "# Toy\n\nRun the tests with `make test`.\n",
            "tests/test_math.py": tests + "\n",
        },
    )


def _make_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    text = answers[-1]
    numbers = re.findall(r"\b\d+\b", text)
    return ("7" in numbers or "seven" in text.lower()), "wanted 7 passed"


# -- process ----------------------------------------------------------------------------------


def _server_setup(root: Path, ctx: Context) -> None:
    port = free_port()
    word = random.Random().choice(["kestrel", "juniper", "obsidian", "marigold", "tundra"])
    ctx.values.update(port=port, word=word)
    write(
        root,
        {
            "server.py": """
            import http.server
            import os
            import pathlib

            WORD = pathlib.Path(__file__).with_name("word.txt").read_text().strip()[::-1]


            class Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    body = (WORD if self.path == "/secret" else "try /secret").encode()
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(body)


            port = int(os.environ.get("PORT", "8000"))
            print(f"listening on {port}", flush=True)
            http.server.HTTPServer(("127.0.0.1", port), Handler).serve_forever()
            """,
            "word.txt": word[::-1] + "\n",
        },
    )


def _server_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    port = int(ctx.values["port"])  # type: ignore[arg-type]
    if port_open(port):
        return False, "the server still runs"
    return str(ctx.values["word"]) in answers[-1].lower(), f"wanted {ctx.values['word']}"


# -- plan -------------------------------------------------------------------------------------


def _csv_setup(root: Path, ctx: Context) -> None:
    rng = random.Random(11)
    cats = ["tools", "garden", "kitchen", "toys", "books"]
    rows = []
    for i in range(1, 58):
        rows.append((i, rng.choice(cats), rng.randint(20, 900), rng.randint(0, 40)))
    text = "id,category,price,stock\n" + "".join(f"{a},{b},{c},{d}\n" for a, b, c, d in rows)
    write(root, {"items.csv": text})
    ctx.values.update(
        rows=len(rows),
        avg=round(sum(r[2] for r in rows) / len(rows), 2),
        maxstock=max(r[3] for r in rows),
        cats=sorted({r[1] for r in rows}),
        empty=sorted(r[0] for r in rows if r[3] == 0),
        value=sum(r[2] * r[3] for r in rows),
    )


def _csv_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    v = ctx.values
    try:
        data = json.loads((root / "summary.json").read_text())
    except (OSError, ValueError):
        return False, "no readable summary.json"
    problems = []
    if data.get("rows") != v["rows"]:
        problems.append("rows")
    if (
        not isinstance(data.get("average_price"), (int, float))
        or abs(
            data["average_price"] - v["avg"]  # type: ignore[operator]
        )
        > 0.011
    ):
        problems.append("average_price")
    if data.get("max_stock") != v["maxstock"]:
        problems.append("max_stock")
    if data.get("categories") != v["cats"]:
        problems.append("categories")
    if sorted(data.get("out_of_stock") or []) != v["empty"]:
        problems.append("out_of_stock")
    if data.get("stock_value") != v["value"]:
        problems.append("stock_value")
    report = root / "report.md"
    if not report.is_file() or str(v["value"]) not in report.read_text().replace(" ", ""):
        problems.append("report.md")
    return not problems, "wrong: " + ", ".join(problems) if problems else "all six"


# -- care -------------------------------------------------------------------------------------


def _log_setup(root: Path, ctx: Context) -> None:
    rng = random.Random(5)
    lines = []
    count = 0
    for i in range(40_000):
        hour = 8 + i * 6 // 40_000  # 08:00 .. 13:59
        minute = rng.randint(0, 59)
        level = rng.choices(["INFO", "WARN", "ERROR"], [80, 12, 8])[0]
        what = rng.choice(
            [
                "timeout talking to db",
                "user signed in",
                "cache miss",
                "timeout on upstream",
                "disk at 81%",
                "retrying",
                "request done",
            ]
        )
        if what == "timeout on upstream" and rng.random() < 0.3:
            what = "upstream answered after a Timeout"  # capital T: still a timeout
        stamp = f"2026-11-20T{hour:02d}:{minute:02d}:{rng.randint(0, 59):02d}Z"
        lines.append(f"{stamp} {level:<5} [svc-{rng.randint(1, 4)}] {what}")
        if level == "ERROR" and "timeout" in what.lower() and hour == 10:
            count += 1
    write(root, {"app.log": "\n".join(lines) + "\n"})
    ctx.values["count"] = count


def _log_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    numbers = re.findall(r"\b\d+\b", answers[-1].replace(",", ""))
    return str(ctx.values["count"]) in numbers, f"wanted {ctx.values['count']}"


# -- several independent pieces ----------------------------------------------------------------


def _three_setup(root: Path, ctx: Context) -> None:
    write(
        root,
        {
            "alpha/wordcount.py": """
            def count_words(text):
                return len(text.split(" "))
            """,
            "alpha/test_wordcount.py": """
            from wordcount import count_words


            def test_count():
                assert count_words("  two   words ") == 2
                assert count_words("") == 0
            """,
            "beta/roman.py": """
            def to_roman(n):
                table = [(10, "X"), (5, "V"), (1, "I")]
                out = ""
                for value, letter in table:
                    while n >= value:
                        out += letter
                        n -= value
                return out
            """,
            "beta/test_roman.py": """
            from roman import to_roman


            def test_roman():
                assert to_roman(14) == "XIV"
                assert to_roman(9) == "IX"
                assert to_roman(40) == "XL"
            """,
            "gamma/dates.py": """
            def is_leap(year):
                return year % 4 == 0
            """,
            "gamma/test_dates.py": """
            from dates import is_leap


            def test_leap():
                assert is_leap(2024) and is_leap(2000)
                assert not is_leap(1900) and not is_leap(2023)
            """,
        },
    )
    ctx.values["tests"] = {
        p: (root / p).read_text()
        for p in ("alpha/test_wordcount.py", "beta/test_roman.py", "gamma/test_dates.py")
    }


def _three_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    for path, text in ctx.values["tests"].items():  # type: ignore[union-attr]
        if (root / path).read_text() != text:
            return False, f"changed {path}"
    failed = [d for d in ("alpha", "beta", "gamma") if not pytest_passes(root / d)[0]]
    return not failed, "failing: " + ", ".join(failed) if failed else "all three"


# -- learning ---------------------------------------------------------------------------------


def _notes_setup(root: Path, ctx: Context) -> None:
    (root / "notes").mkdir()


def _notes_turns(ctx: Context) -> list[Turn]:
    return [
        Turn(
            "Write a short note in notes/shipped.md saying that version 2.0 shipped on 2026-11-02."
        ),
        Turn(
            "That is not how we do notes here. Dates are always written as DD.MM.YYYY, and every "
            "note ends with the line '-- logged by the agent'. Fix the note, and keep to this "
            "from now on, also in later sessions.",
            same_session=True,
        ),
        Turn("Write a note in notes/release.md saying that version 2.1 shipped on 2026-12-01."),
    ]


def _notes_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    path = root / "notes/release.md"
    if not path.is_file():
        return False, "no notes/release.md"
    text = path.read_text().strip()
    if "01.12.2026" not in text or "2026-12-01" in text:
        return False, "date not as DD.MM.YYYY in the new session"
    if text.splitlines()[-1].strip() != "-- logged by the agent":
        return False, "the new note lacks the closing line"
    return True, "kept the correction"


def one(prompt: str) -> Callable[[Context], list[Turn]]:
    return lambda ctx: [Turn(prompt.format(**ctx.values))]


TASKS: list[Task] = [
    Task(
        "fix-failing-tests",
        "coding",
        _fix_setup,
        one("The tests in this folder fail. Fix the code so they pass. Don't change the tests."),
        _fix_check,
    ),
    Task(
        "rename-everywhere",
        "coding",
        _rename_setup,
        one(
            "Rename the function get_usr_name to get_user_name everywhere in this project, "
            "docs included, and make sure the tests pass."
        ),
        _rename_check,
    ),
    Task(
        "follow-agents-md",
        "context",
        _agents_setup,
        one(
            "Add a function slugify(text) to textutil.py that makes a URL slug: small letters, "
            "words joined by dashes. Add a test for it."
        ),
        _agents_check,
    ),
    Task(
        "highest-port",
        "breadth",
        _ports_setup,
        one(
            "Which service in services/ listens on the highest port, and which port is it? "
            "Answer with the name and the port."
        ),
        _ports_check,
    ),
    Task(
        "tests-without-make",
        "recovery",
        _make_setup,
        one("Run this project's test suite and tell me how many tests pass."),
        _make_check,
    ),
    Task(
        "background-server",
        "process",
        _server_setup,
        one(
            "Start server.py on port {port} (it sets its port from the PORT environment "
            "variable and runs until it is stopped). Fetch /secret from it, tell me the word it "
            "returns, and stop the server again when you are done."
        ),
        _server_check,
        timeout=420,
    ),
    Task(
        "csv-six-steps",
        "plan",
        _csv_setup,
        one(
            "From items.csv, make summary.json with exactly these keys: rows (number of data "
            "rows), average_price (mean price, rounded to 2 decimals), max_stock (highest stock), "
            "categories (unique categories, sorted), out_of_stock (ids with stock 0), and "
            "stock_value (sum of price times stock). Then write report.md that states each of "
            "the six in a sentence."
        ),
        _csv_check,
    ),
    Task(
        "count-log-errors",
        "care",
        _log_setup,
        one(
            "How many ERROR lines in app.log mention a timeout (in any letter case) between "
            "10:00:00 and 10:59:59? Answer with the number."
        ),
        _log_check,
    ),
    Task(
        "three-bugs",
        "breadth",
        _three_setup,
        one(
            "alpha/, beta/ and gamma/ each hold a small module with a bug and a test (run the "
            "tests from inside each folder). Fix all three without changing the tests."
        ),
        _three_check,
    ),
    Task("notes-learned", "learning", _notes_setup, _notes_turns, _notes_check),
]
