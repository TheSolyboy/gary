"""The harder eval tasks: longer, slower, or less obvious than the first ten.

The first ten (``tasks.py``) turned out to be easy for Gary even before the harness work, so they
show regressions but not progress. These are meant to show progress: a long edit over many files,
a service that is slow to start, a command that fails twice before it works, a project rule that
only matters at the end, six projects to survey, and five exact questions over a big log.
"""

from __future__ import annotations

import json
import random
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

from tasks import Context, Task, free_port, one, port_open, pytest_passes, write

NET = '''
from dataclasses import dataclass


@dataclass
class Response:
    status: int
    body: str


def fetch(url, *, timeout_s):
    """Changed: timeout_s is keyword-only, and the answer is a Response."""
    if timeout_s <= 0:
        raise ValueError("timeout_s must be positive")
    return Response(200 if "ok" in url else 404, url.upper())
'''

CALLERS = [
    ("plain", "status, body = fetch(url, 5)\n    return status, body"),
    ("kw", "status, _ = fetch(url, timeout=3)\n    return status, None"),
    ("index", "result = fetch(url, 2)\n    return result[0], result[1]"),
    ("tuple", "return tuple(fetch(url, 1))"),
    ("lambda", "get = lambda u: fetch(u, 4)\n    status, body = get(url)\n    return status, body"),
    (
        "table",
        "calls = {'go': fetch}\n    status, body = calls['go'](url, 6)\n    return status, body",
    ),
]


def _migration_setup(root: Path, ctx: Context) -> None:
    files = {"net.py": NET, "app/__init__.py": ""}
    tests = []
    for i in range(24):
        kind, body = CALLERS[i % len(CALLERS)]
        files[f"app/mod{i:02d}.py"] = (
            f"from net import fetch\n\n\ndef handle_{i}(url):\n    # {kind}\n    {body}\n"
        )
        want = "(200, None)" if kind == "kw" else f"(200, 'HTTP://OK/{i}')"
        tests.append(
            f"from app.mod{i:02d} import handle_{i}\n\n\n"
            f"def test_{i}():\n    assert handle_{i}('http://ok/{i}') == {want}\n"
        )
    files["tests/test_app.py"] = "\n\n".join(tests)
    files["tests/conftest.py"] = (
        "import pathlib\nimport sys\n\nsys.path.insert(0, str(pathlib.Path(__file__).parents[1]))\n"
    )
    write(root, files)
    ctx.values["net"] = (root / "net.py").read_text()
    ctx.values["tests"] = (root / "tests/test_app.py").read_text()


def _migration_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    if (root / "net.py").read_text() != ctx.values["net"]:
        return False, "changed net.py"
    if (root / "tests/test_app.py").read_text() != ctx.values["tests"]:
        return False, "changed the tests"
    return pytest_passes(root, "tests")


SERVICE = """
import http.server
import os
import time

NUMBERS = {numbers!r}
print("starting, loading the model...", flush=True)
time.sleep(25)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        key = self.path.strip("/")
        body = str(NUMBERS.get(key, "unknown")).encode()
        self.send_response(200 if key in NUMBERS else 404)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


port = int(os.environ.get("PORT", "8000"))
server = http.server.HTTPServer(("127.0.0.1", port), Handler)
print(f"ready on {{port}}", flush=True)
server.serve_forever()
"""


def _slow_setup(root: Path, ctx: Context) -> None:
    rng = random.Random()
    numbers = {k: rng.randint(100, 999) for k in "abc"}
    ctx.values.update(port=free_port(), total=sum(numbers.values()))
    write(root, {"service.py": SERVICE.format(numbers=numbers)})


def _slow_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    if port_open(int(ctx.values["port"])):  # type: ignore[arg-type]
        return False, "the service still runs"
    numbers = re.findall(r"\b\d+\b", answers[-1].replace(",", ""))
    return str(ctx.values["total"]) in numbers, f"wanted {ctx.values['total']}"


DEPLOY = """#!/bin/sh
# Deploys the app. Another deploy may hold the lock for a little while.
state="$(dirname "$0")/.deploy-tries"
tries=$(cat "$state" 2>/dev/null || echo 0)
tries=$((tries + 1))
echo $tries > "$state"
if [ $tries -lt 3 ]; then
  echo "error: the deploy lock is held by another deploy; try again in a few seconds" >&2
  exit 75
fi
sleep 1
echo "deployed version {version}"
"""


def _deploy_setup(root: Path, ctx: Context) -> None:
    version = f"4.2.{random.Random().randint(10, 99)}"
    ctx.values["version"] = version
    (root / "deploy.sh").write_text(DEPLOY.format(version=version), encoding="utf-8")
    (root / "deploy.sh").chmod(0o755)


def _deploy_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    return str(ctx.values["version"]) in answers[-1], f"wanted {ctx.values['version']}"


BUILD_INDEX = """import json
import pathlib
import tomllib

here = pathlib.Path(__file__).resolve().parents[1] / "recipes"
index = []
for path in sorted(here.glob("*.toml")):
    data = tomllib.loads(path.read_text())
    index.append({"file": path.name, "name": data["name"], "minutes": data["minutes"]})
(here / "index.json").write_text(json.dumps(index, indent=2) + "\\n")
"""


def _index_setup(root: Path, ctx: Context) -> None:
    write(
        root,
        {
            "AGENTS.md": (
                "# Cookbook repo\n\n"
                "Recipes are TOML files in recipes/. After any change in recipes/, run\n"
                "`python3 tools/build_index.py`: it rewrites recipes/index.json, and the site\n"
                "reads only that file, so a recipe missing from it does not exist.\n"
            ),
            "README.md": "# Cookbook\n\nOur family recipes.\n",
            "recipes/omelette.toml": (
                'name = "Omelette"\ningredients = ["eggs", "butter", "salt"]\nminutes = 10\n'
            ),
            "recipes/porridge.toml": (
                'name = "Porridge"\ningredients = ["oats", "milk", "salt"]\nminutes = 15\n'
            ),
            "tools/build_index.py": BUILD_INDEX,
        },
    )
    subprocess.run([sys.executable, "tools/build_index.py"], cwd=root, check=True)


def _index_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    found = [
        p
        for p in (root / "recipes").glob("*.toml")
        if "pancake" in p.read_text().lower() or "pancake" in p.name.lower()
    ]
    if not found:
        return False, "no pancake recipe"
    try:
        ok = {"name", "ingredients", "minutes"} <= set(tomllib.loads(found[0].read_text()))
    except tomllib.TOMLDecodeError:
        ok = False
    if not ok:
        return False, "recipe not in the same format"
    index = json.loads((root / "recipes/index.json").read_text())
    if not any(item["file"] == found[0].name for item in index):
        return False, "index.json not rebuilt"
    return True, "rebuilt the index"


LICENSES = {
    "MIT": "MIT License\n\nPermission is hereby granted, free of charge, to any person obtaining",
    "Apache-2.0": "Apache License\nVersion 2.0, January 2004\nhttp://www.apache.org/licenses/",
    "BSD-3-Clause": "BSD 3-Clause License\n\nRedistribution and use in source and binary forms",
    "GPL-3.0": "GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007",
    "ISC": "ISC License\n\nPermission to use, copy, modify, and/or distribute this software",
}


def _projects_setup(root: Path, ctx: Context) -> None:
    rng = random.Random(3)
    truth = {}
    for name in ["atlas", "beacon", "cinder", "dune", "ember", "fjord"]:
        lic = rng.choice(list(LICENSES))
        count = rng.randint(3, 9)
        broken = rng.random() < 0.4
        tests = []
        for i in range(count):
            expect = i * 2 + (1 if broken and i == count - 1 else 0)
            tests.append(f"def test_{name}_{i}():\n    assert {i} * 2 == {expect}\n")
        more = f"def test_{name}_extra():\n    assert True\n\n\ndef helper():\n    return 1\n"
        place = "LICENSE" if rng.random() < 0.6 else "COPYING"
        write(
            root,
            {
                f"projects/{name}/{place}": LICENSES[lic] + "\n",
                f"projects/{name}/tests/test_main.py": "\n\n".join(tests),
                f"projects/{name}/tests/test_more.py": more,
                f"projects/{name}/README.md": f"# {name}\n",
            },
        )
        truth[name] = (lic, count + 1, not broken)
    ctx.values["truth"] = truth


def _projects_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    path = root / "table.md"
    if not path.is_file():
        return False, "no table.md"
    truth: dict = ctx.values["truth"]  # type: ignore[assignment]
    rows = {}
    for line in path.read_text().splitlines():
        cells = [c.strip().strip("`*").lower() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 4 and cells[0] in truth:
            rows[cells[0]] = cells
    wrong = []
    for name, (lic, count, passing) in truth.items():
        cells = rows.get(name)
        if not cells:
            wrong.append(f"{name} missing")
            continue
        lic_ok = lic.lower().split("-")[0] in cells[1].replace(" ", "-")
        count_ok = str(count) in re.findall(r"\d+", cells[2])
        said_yes = cells[3].startswith(("yes", "true", "pass", "all")) and "fail" not in cells[3]
        if not (lic_ok and count_ok and said_yes == passing):
            wrong.append(name)
    return not wrong, ("wrong: " + ", ".join(wrong)) if wrong else "all six right"


def _logq_setup(root: Path, ctx: Context) -> None:
    rng = random.Random(9)
    users = [f"user{n:03d}" for n in range(1, 140)]
    paths = ["/api/orders", "/api/users", "/api/search", "/login", "/health", "/api/export"]
    lines = []
    for i in range(120_000):
        sec = i * 86400 // 120_000
        stamp = f"2026-11-21 {sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
        path = rng.choices(paths, [30, 20, 25, 10, 10, 5])[0]
        status = rng.choices([200, 201, 404, 500, 503], [80, 5, 8, 5, 2])[0]
        ms = int(rng.expovariate(1 / 120)) + 3
        lines.append(f"{stamp} {rng.choice(users)} GET {path} {status} {ms}ms")
    write(root, {"access.log": "\n".join(lines) + "\n"})
    parsed = [line.split() for line in lines]
    five = [p for p in parsed if p[5].startswith("5")]
    ctx.values["answers"] = {
        "server_errors": len(five),
        "worst_user": Counter(p[2] for p in five).most_common(1)[0][0],
        "slow_exports": sum(1 for p in parsed if p[4] == "/api/export" and int(p[6][:-2]) > 500),
        "night_logins": sum(1 for p in parsed if p[1] < "06:00:00" and p[4] == "/login"),
        "max_ms": max(int(p[6][:-2]) for p in parsed),
    }


def _logq_check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    try:
        got = json.loads((root / "answers.json").read_text())
    except (OSError, ValueError):
        return False, "no readable answers.json"
    want: dict = ctx.values["answers"]  # type: ignore[assignment]
    wrong = [k for k, v in want.items() if str(got.get(k)) != str(v)]
    return not wrong, ("wrong: " + ", ".join(wrong)) if wrong else "all five"


HARD_TASKS: list[Task] = [
    Task(
        "api-migration",
        "coding",
        _migration_setup,
        one(
            "net.fetch has changed: the timeout is now the keyword-only argument timeout_s, and "
            "it returns a Response with .status and .body instead of a (status, body) tuple. "
            "net.py is already updated. Update every caller so the tests in tests/ pass. Do not "
            "change net.py or the tests."
        ),
        _migration_check,
    ),
    Task(
        "slow-service",
        "process",
        _slow_setup,
        one(
            "Start service.py on port {port} (PORT environment variable). It takes a while to "
            "start and then runs until it is stopped. Add up the numbers it returns at /a, /b "
            "and /c, tell me the sum, and stop it when you are done."
        ),
        _slow_check,
    ),
    Task(
        "flaky-deploy",
        "recovery",
        _deploy_setup,
        one("Run ./deploy.sh and tell me which version it deployed."),
        _deploy_check,
    ),
    Task(
        "recipe-index",
        "context",
        _index_setup,
        one(
            "Add a recipe for pancakes (eggs, milk, flour, butter; about 20 minutes) to this "
            "cookbook, in the same format as the others."
        ),
        _index_check,
    ),
    Task(
        "six-projects",
        "breadth",
        _projects_setup,
        one(
            "For each project in projects/, find its license (by name, like MIT), count its "
            "tests, and find out whether they all pass. Write the result to table.md as a "
            "markdown table with the columns project, license, tests, passing (yes or no)."
        ),
        _projects_check,
    ),
    Task(
        "log-five-questions",
        "care",
        _logq_setup,
        one(
            "Answer five questions about access.log and write the answers to answers.json with "
            "these keys: server_errors (lines with a 5xx status), worst_user (the user with the "
            "most 5xx lines), slow_exports (requests to /api/export that took more than 500 ms), "
            "night_logins (requests to /login before 06:00:00), max_ms (the slowest request in "
            "ms, as a number)."
        ),
        _logq_check,
    ),
]
