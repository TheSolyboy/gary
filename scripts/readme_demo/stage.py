"""Move the demo database to a believable moment: Sunday 30 November 2026, 21:40 in Oslo.
Each session (and its messages, usage, recalls, artifacts and job runs) moves by its own delta."""

import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo

OSLO = ZoneInfo("Europe/Oslo")
T = datetime(2026, 11, 30, 21, 40, tzinfo=OSLO).timestamp()
db = sqlite3.connect("/tmp/gary-demo/home/.gary/gary.db")

PLACE = {  # title start -> minutes before T
    "The server is almost out": 1,
    "Make me a page": 7,
    "What did we decide": 26,
    "The nightly backup": 68,
    "Summarise this week": 60 * 3,
    "Is the NAS getting full": 60 * 5 + 12,
    "Draft the onboarding": 60 * 26,
    "Ideas for Sam": 60 * 49,
}
RUNS = {
    "morning-briefing": datetime(2026, 11, 30, 7, 0, tzinfo=OSLO).timestamp(),
    "backup-check": datetime(2026, 11, 30, 7, 30, tzinfo=OSLO).timestamp(),
    "weekly-review": datetime(2026, 11, 29, 19, 0, tzinfo=OSLO).timestamp(),
}


def move(session_id, old, new):
    d = new - old
    db.execute(
        "update sessions set created_at=created_at+?, updated_at=updated_at+? where id=?",
        (d, d, session_id),
    )
    db.execute("update messages set created_at=created_at+? where session_id=?", (d, session_id))
    db.execute("update usage set ts=ts+? where session_id=?", (d, session_id))
    db.execute("update recalls set ts=ts+? where session_id=?", (d, session_id))
    db.execute(
        "update artifacts set created_at=created_at+?, updated_at=updated_at+? where session_id=?",
        (d, d, session_id),
    )
    db.execute(
        "update artifact_versions set created_at=created_at+? "
        "where artifact_id in (select id from artifacts where session_id=?)",
        (d, session_id),
    )
    db.execute(
        "update job_runs set started_at=started_at+?, finished_at=finished_at+? where session_id=?",
        (d, d, session_id),
    )


# the usage that belongs to no session (the made-up month) ends where T is
newest = db.execute("select max(ts) from usage where session_id is null").fetchone()[0]
if newest and newest > T:
    db.execute("update usage set ts=ts-? where session_id is null", (newest - T + 3600,))

for sid, title, created in db.execute("select id, title, created_at from sessions").fetchall():
    for start, minutes in PLACE.items():
        if title.startswith(start):
            move(sid, created, T - minutes * 60)
for job_id, sid, started in db.execute(
    "select job_id, session_id, started_at from job_runs "
    "where id in (select max(id) from job_runs group by job_id)"
).fetchall():
    if job_id in RUNS:
        move(sid, started, RUNS[job_id])
        db.execute("update jobs set last_run_at=? where id=?", (RUNS[job_id], job_id))
db.commit()
print(
    "staged at",
    datetime.fromtimestamp(T, OSLO),
    "now is",
    datetime.fromtimestamp(time.time(), OSLO),
)
