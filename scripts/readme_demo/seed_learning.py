"""Made-up lessons and two dreams for the demo, so the Learning screen has something to show.
Writes straight into the demo database (the daemon may run). Times sit among the demo's chats."""

import sqlite3
import sys

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else ".")
from gary.learning.store import LearningStore  # noqa: E402

DB = "/tmp/gary-demo/home/.gary/gary.db"
conn = sqlite3.connect(DB, isolation_level=None)
conn.row_factory = sqlite3.Row
store = LearningStore(conn)

sessions = {
    row["title"]: row["id"]
    for row in conn.execute("SELECT id, title FROM sessions WHERE parent_id IS NULL")
}
newest = conn.execute("SELECT max(updated_at) FROM sessions").fetchone()[0]


def sid(start: str) -> str | None:
    return next((i for t, i in sessions.items() if t and t.startswith(start)), None)


LIVE = [
    ("Dates in notes and messages are written 12 March, never 03/12.", sid("Draft the onboarding")),
    (
        "Alex wants the plan first and the details only when asked: keep answers short.",
        sid("Ideas for Sam"),
    ),
    (
        "Before deleting anything on the server, say how much space it frees and ask first.",
        sid("The server is almost"),
    ),
    (
        "Release notes for Priya are plain English, one line per change, no ticket numbers.",
        sid("Draft the onboarding"),
    ),
]
DREAMT = [
    (
        "The homelab's backups go to the NAS at 03:00; check logs/backup.log first when one fails.",
        sid("The nightly backup"),
    ),
    ("Runs are logged in kilometres and pace per km, never miles.", sid("Make me a page")),
    (
        "Travel plans (Lisbon, 12 to 17 March) live in memory: "
        "recall them before asking Alex again.",
        sid("What did we decide"),
    ),
]

if store.lessons("gary"):
    print("lessons already there")
    raise SystemExit

day = 86400
for i, (text, session) in enumerate(LIVE):
    lesson, _ = store.add("gary", text, source="live", session_id=session)
    at = newest - (6 - i) * day + 3600 * i
    conn.execute(
        "UPDATE lessons SET created_at = ?, updated_at = ?, times_shown = ?, times_used = ? "
        "WHERE id = ?",
        (at, at, 9 - i, 3 - i % 3, lesson.id),
    )
    conn.execute("UPDATE learning_log SET at = ? WHERE target = ?", (at, f"#{lesson.id}"))

for n, start in enumerate((newest - 2 * day, newest - day)):
    night = start - (start % day) + 3.5 * 3600  # 03:30 the night after
    dream = store.start_dream("gary", since=night - day, until=night, status="running")
    picked = DREAMT[:2] if n == 0 else DREAMT[2:]
    for text, session in picked:
        lesson, _ = store.add(
            "gary", text, source="dreaming", session_id=session, dream_id=dream.id
        )
        conn.execute(
            "UPDATE lessons SET created_at = ?, updated_at = ?, times_shown = 2 WHERE id = ?",
            (night + 60, night + 60, lesson.id),
        )
        conn.execute(
            "UPDATE learning_log SET at = ? WHERE target = ?", (night + 60, f"#{lesson.id}")
        )
    store.update_dream(
        dream.id,
        started_at=night,
        finished_at=night + 94,
        status="done",
        sessions=4 if n == 0 else 3,
        requests=11 if n == 0 else 7,
        tokens=48210 if n == 0 else 31544,
        summary=(
            "Went through 4 chats. Two new rules: where backups go and how runs are logged. "
            "Refreshed 6 memories about the homelab."
            if n == 0
            else "Went through 3 chats. One new rule about the Lisbon trip; "
            "nothing else worth keeping."
        ),
    )
print("seeded", len(store.lessons("gary")), "lessons")
