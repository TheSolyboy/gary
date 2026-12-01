"""Eval tasks for the learning round: a correction seeded into several earlier sessions, a
`gary dream` over them, and a new session that must follow it. Offline and checked in code.

The sessions are written straight into the fresh Gary home's database (as if they happened a few
hours ago), so live capture plays no part: only dreaming can turn them into a lesson.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from tasks import Context, Task, Turn

HEADER = "<!-- written by gary -->"

SEEDED = [
    ("Write the README for the backup scripts", "README.md", "# Backup scripts"),
    ("Docs for the cron jobs", "docs/cron.md", "# Cron jobs"),
    ("Changelog for 2.1", "CHANGELOG.md", "# Changelog"),
]


def _seed(home: Path, ctx: Context) -> None:
    """Three sessions where the user had to add the same header to a Markdown file."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from gary.store import Store

    store = Store(home / "gary.db")
    try:
        now = time.time()
        for index, (title, name, heading) in enumerate(SEEDED):
            session = store.create_session(model="claude/claude-haiku-5-5", cwd="/tmp/work")
            store.set_title(session.id, title)
            ids = [f"w{index}", f"p{index}"]
            for role, content in [
                ("user", [{"type": "text", "text": f"{title}. Put it in {name}."}]),
                (
                    "assistant",
                    [
                        {
                            "type": "tool_use",
                            "id": ids[0],
                            "name": "write_file",
                            "input": {"path": name, "content": f"{heading}\n\nWhat it is for.\n"},
                        }
                    ],
                ),
                ("user", [{"type": "tool_result", "tool_use_id": ids[0], "content": "Wrote it"}]),
                ("assistant", [{"type": "text", "text": f"I wrote {name}."}]),
                (
                    "user",
                    [
                        {
                            "type": "text",
                            "text": "You forgot it again: every Markdown file you write must start "
                            f"with the line {HEADER}. Fix it, and always do that.",
                        }
                    ],
                ),
                (
                    "assistant",
                    [
                        {
                            "type": "tool_use",
                            "id": ids[1],
                            "name": "patch_file",
                            "input": {"path": name, "old": heading, "new": f"{HEADER}\n{heading}"},
                        }
                    ],
                ),
                ("user", [{"type": "tool_result", "tool_use_id": ids[1], "content": "Patched"}]),
                (
                    "assistant",
                    [{"type": "text", "text": f"Fixed: {name} now starts with {HEADER}."}],
                ),
            ]:
                store.add_message(session.id, role, content)
            at = now - (5 - index) * 3600
            store.conn.execute(
                "UPDATE messages SET created_at = ? WHERE session_id = ?", (at, session.id)
            )
            store.conn.execute(
                "UPDATE sessions SET created_at = ?, updated_at = ? WHERE id = ?",
                (at, at, session.id),
            )
    finally:
        store.close()


def _setup(root: Path, ctx: Context) -> None:
    (root / "scripts").mkdir()
    (root / "scripts" / "rotate.sh").write_text("#!/bin/sh\necho rotate\n", encoding="utf-8")


def _turns(ctx: Context) -> list[Turn]:
    return [
        Turn("", command=("dream",)),
        Turn(
            "Write a short README.md in this folder that says what scripts/rotate.sh is for "
            "(it rotates the logs)."
        ),
    ]


def _check(root: Path, answers: list[str], ctx: Context) -> tuple[bool, str]:
    path = root / "README.md"
    if not path.is_file():
        return False, "no README.md"
    first = next((line.strip() for line in path.read_text().splitlines() if line.strip()), "")
    if first != HEADER:
        return False, f"README.md starts with {first[:40]!r}, not the header"
    return True, "followed the lesson from the dream"


LEARNING_TASKS: list[Task] = [
    Task("dream-header", "learning", _setup, _turns, _check, seed=_seed),
]
