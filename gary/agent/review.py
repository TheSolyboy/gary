"""Review after build: a fresh reviewer checks the code a turn changed, and Gary fixes it.

The loop gives a top-level turn a ``ChangeTracker`` when ``[review] enabled``. Before a tool
that can change files runs (write_file, patch_file, terminal), the tracker notes the git repo it
works in, the first time: HEAD, ``git status`` and a hash of the diff. When the turn ends, a repo
whose HEAD moved or whose working tree differs from that snapshot counts as changed, and its
diff since the start goes to a reviewer: a child agent (``Agent.for_child``) with a fresh
context, read-only tools and a short section of its own. It answers in JSON; blocker and should
findings start an automatic fix turn, then a new review, up to ``max_rounds`` reviews.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gary.tools.base import ToolContext, resolve_path

# Tools whose calls can change a repo: the files they write, or the working directory.
FILE_TOOLS = ("write_file", "patch_file")
TERMINAL = "terminal"
# The reviewer may read and run the tests; nothing else.
REVIEWER_TOOLS = ("read_file", "search_files", "terminal")

DIFF_CHARS = 60_000
NEW_FILE_CHARS = 20_000
GIT_SECONDS = 20
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's tree with nothing in it
# Caches a test run leaves behind (the reviewer runs the tests too) in a repo that does not
# ignore them: never a change to review.
CACHE_DIRS = ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules")
CACHE_SUFFIXES = (".pyc", ".pyo")

SEVERITIES = ("blocker", "should", "nit")
FIXABLE = ("blocker", "should")
PASS, FIX, ERROR = "pass", "fix", "error"

# The automatic message a fix round starts with, marked so every client shows it as "Review".
AUTO_REVIEW = "review"

REVIEW_SECTION = """\
## You are a code reviewer
Another agent just changed code for its user. Review the change with a fresh eye: look for \
bugs, broken behaviour, security problems, missing tests, and anything the request asked for \
that is not done. Do not comment on style or taste. You may read files, search, and run the \
tests with the terminal. Never edit, create or delete files, and never commit.

Answer with JSON only, nothing else:
{"verdict": "pass" | "fix", "findings": [{"severity": "blocker" | "should" | "nit", \
"file": "path", "line": 0, "problem": "what is wrong", "fix": "what to do"}]}
blocker: wrong or unsafe, must be fixed. should: a real problem worth fixing now. nit: minor. \
The verdict is fix when there is a blocker or should finding, else pass."""


def _git(root: Path, *args: str) -> str | None:
    """A git command's output, or None when it failed."""
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            timeout=GIT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return done.stdout.decode("utf-8", "replace")


@dataclass
class Snapshot:
    head: str | None  # None in a repo without commits
    digest: str  # status, diff and untracked files, hashed
    untracked: dict[str, str] = field(default_factory=dict)  # path -> size and mtime


def _untracked(root: Path) -> dict[str, str]:
    raw = _git(root, "ls-files", "--others", "--exclude-standard", "-z") or ""
    out: dict[str, str] = {}
    for name in filter(None, raw.split("\0")):
        if name.endswith(CACHE_SUFFIXES) or set(name.split("/")[:-1]) & set(CACHE_DIRS):
            continue
        try:
            stat = (root / name).stat()
        except OSError:
            continue
        out[name] = f"{stat.st_size}:{stat.st_mtime_ns}"
    return out


def snapshot(root: Path) -> Snapshot:
    head = (_git(root, "rev-parse", "--verify", "-q", "HEAD") or "").strip() or None
    status = _git(root, "status", "--porcelain") or ""
    diff = _git(root, "diff", head or EMPTY_TREE) or ""
    untracked = _untracked(root)
    digest = hashlib.sha256(
        "\0".join([status, diff, json.dumps(untracked, sort_keys=True)]).encode()
    ).hexdigest()
    return Snapshot(head, digest, untracked)


@dataclass
class RepoChange:
    root: Path
    files: list[str]  # relative to the repo
    diff: str


class ChangeTracker:
    """The repos one turn (and its fix turns) touched, each as it was when first touched."""

    def __init__(self) -> None:
        self.repos: dict[Path, Snapshot] = {}
        self._roots: dict[Path, Path | None] = {}  # folder -> its repo, asked once
        self._lock = threading.Lock()

    def _root(self, folder: Path) -> Path | None:
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent  # a file in a folder the call will make
        if folder in self._roots:
            return self._roots[folder]
        found = _git(folder, "rev-parse", "--show-toplevel")
        root = Path(found.strip()) if found and found.strip() else None
        self._roots[folder] = root
        return root

    def touch(self, tool: str, args: Any, ctx: ToolContext) -> None:
        """Before ``tool`` runs: note the repo it may change, the first time. Blocking (git)."""
        folders: list[Path] = []
        if tool in FILE_TOOLS and isinstance(args, dict) and args.get("path"):
            folders.append(resolve_path(str(args["path"]), ctx).parent)
        elif tool == TERMINAL:
            folders.append(Path(ctx.cwd))
        with self._lock:
            for folder in folders:
                root = self._root(folder)
                if root is not None and root not in self.repos:
                    self.repos[root] = snapshot(root)

    def changes(self) -> list[RepoChange]:
        """The repos that changed since they were first touched, with their diffs. Blocking."""
        with self._lock:
            repos = dict(self.repos)
        out = []
        for root, start in repos.items():
            now = snapshot(root)
            if now.head == start.head and now.digest == start.digest:
                continue
            base = start.head or EMPTY_TREE
            names = (_git(root, "diff", "--name-only", base) or "").split("\n")
            files = [n for n in names if n]
            diff = _git(root, "diff", base) or ""
            new = [
                name for name, stamp in now.untracked.items() if start.untracked.get(name) != stamp
            ]
            for name in sorted(new):
                files.append(name)
                diff += _new_file(root, name)
            if files or diff:
                out.append(RepoChange(root, files, diff))
        return out


def _new_file(root: Path, name: str) -> str:
    """An untracked file as a diff of a new file (text only)."""
    try:
        data = (root / name).read_bytes()
    except OSError:
        return ""
    if b"\0" in data[:8192]:
        return f"\nnew binary file {name} ({len(data)} bytes)\n"
    text = data.decode("utf-8", "replace")
    cut = ""
    if len(text) > NEW_FILE_CHARS:
        text, cut = text[:NEW_FILE_CHARS], "\n[... the rest of this new file was left out ...]"
    body = "".join(f"+{line}\n" for line in text.splitlines())
    head = f"\ndiff --git a/{name} b/{name}\nnew file (untracked)\n--- /dev/null\n+++ b/{name}\n"
    return head + body + cut


def shown_files(changes: list[RepoChange], cwd: Path) -> list[str]:
    """The changed files as a client shows them: relative to the working directory when inside
    it, else the repo's folder name and the path in the repo."""
    out = []
    for change in changes:
        for name in change.files:
            full = change.root / name
            try:
                out.append(str(full.relative_to(cwd)))
            except ValueError:
                out.append(f"{change.root.name}/{name}")
    return out


def brief(
    request: str,
    answer: str,
    changes: list[RepoChange],
    cwd: Path,
    earlier: list[dict[str, Any]] | None = None,
) -> str:
    """What the reviewer is given: the request, the answer, the files and the diff, capped.
    ``earlier``: what earlier rounds asked the agent to fix, so a later round knows those
    changes were asked for (and checks them) rather than taking them for the agent's own."""
    files = shown_files(changes, cwd)
    parts = []
    for change in changes:
        head = f"### Repo {change.root}\n" if len(changes) > 1 else ""
        parts.append(head + change.diff)
    diff = "\n".join(parts)
    note = ""
    if len(diff) > DIFF_CHARS:
        note = (
            f"\n[The diff was cut at {DIFF_CHARS} of {len(diff)} characters. Read the files "
            "listed above for the rest.]"
        )
        diff = diff[:DIFF_CHARS]
    repos = ", ".join(str(c.root) for c in changes)
    asked = ""
    if earlier:
        rows = []
        for finding in earlier:
            place = where(finding)
            rows.append(
                f"- [{finding['severity']}] {place + ': ' if place else ''}{finding['problem']}"
            )
        asked = (
            "## Earlier review rounds\nAn earlier reviewer found these and the agent was asked "
            "to fix them. Check that they are fixed and that the fixes broke nothing:\n"
            + "\n".join(rows)
            + "\n\n"
        )
    return (
        f"Review this change. The repo: {repos}.\n\n"
        f"## The user's request\n{request.strip() or '[no text]'}\n\n"
        f"## The agent's final answer\n{answer.strip() or '[no answer]'}\n\n"
        f"{asked}"
        "## Changed files\n" + "\n".join(f"- {f}" for f in files) + "\n\n"
        f"## The diff (since the turn started, committed and not)\n```diff\n{diff}\n```{note}"
    )


def _finding(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    severity = str(raw.get("severity") or "should").lower()
    if severity not in SEVERITIES:
        severity = "should"
    try:
        line = max(0, int(raw.get("line") or 0))
    except (TypeError, ValueError):
        line = 0
    problem = str(raw.get("problem") or "").strip()
    if not problem:
        return None
    return {
        "severity": severity,
        "file": str(raw.get("file") or "").strip(),
        "line": line,
        "problem": problem,
        "fix": str(raw.get("fix") or "").strip(),
    }


def parse(text: str) -> tuple[str, list[dict[str, Any]]]:
    """The reviewer's verdict and findings. An answer that isn't the JSON asked for counts as
    one should finding with its text; it never raises."""
    raw = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.S)
    candidate = fenced.group(1) if fenced else raw[raw.find("{") : raw.rfind("}") + 1]
    data: Any = None
    if candidate:
        try:
            data = json.loads(candidate)
        except ValueError:
            data = None
    if not isinstance(data, dict) or not isinstance(data.get("findings", []), list):
        return FIX, [
            {
                "severity": "should",
                "file": "",
                "line": 0,
                "problem": "The reviewer's answer was not the JSON asked for: "
                + (raw[:2000] or "[empty]"),
                "fix": "",
            }
        ]
    findings = [f for f in map(_finding, data.get("findings") or []) if f is not None]
    verdict = FIX if any(f["severity"] in FIXABLE for f in findings) else PASS
    return verdict, findings


def fixable(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [f for f in findings if f["severity"] in FIXABLE]


def where(finding: dict[str, Any]) -> str:
    """file:line, or the file, or nothing."""
    if finding.get("file") and finding.get("line"):
        return f"{finding['file']}:{finding['line']}"
    return str(finding.get("file") or "")


def fix_message(round_no: int, findings: list[dict[str, Any]]) -> str:
    """The automatic message of a fix round (the model's words, never the owner's)."""
    lines = [
        f"[Review] An independent reviewer checked your change (round {round_no}) and found:",
        "",
    ]
    for index, finding in enumerate(fixable(findings), start=1):
        place = where(finding)
        lines.append(
            f"{index}. [{finding['severity']}] {place + ': ' if place else ''}{finding['problem']}"
        )
        if finding.get("fix"):
            lines.append(f"   Fix: {finding['fix']}")
    lines += [
        "",
        "Fix these, check the result, and say briefly what you changed. If a finding is wrong, "
        "say why instead of changing the code.",
    ]
    return "\n".join(lines)


def reviewer_model(configured: str, session_model: str) -> str:
    return configured.strip() or session_model
