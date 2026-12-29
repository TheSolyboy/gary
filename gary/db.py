"""SQLite connection and schema migrations.

One database file holds sessions, messages and usage (and jobs later). WAL mode lets the CLI,
the daemon and scheduled jobs read while another process writes.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS: list[str] = [
    # 1: sessions, messages, full-text search and usage
    """
    CREATE TABLE sessions (
        id          TEXT PRIMARY KEY,
        profile     TEXT NOT NULL DEFAULT 'default',
        title       TEXT NOT NULL DEFAULT '',
        model       TEXT NOT NULL,
        cwd         TEXT NOT NULL DEFAULT '',
        created_at  REAL NOT NULL,
        updated_at  REAL NOT NULL
    );
    CREATE INDEX sessions_updated ON sessions (updated_at DESC);

    CREATE TABLE messages (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id  TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
        role        TEXT NOT NULL,
        content     TEXT NOT NULL,
        created_at  REAL NOT NULL
    );
    CREATE INDEX messages_session ON messages (session_id, id);

    CREATE VIRTUAL TABLE messages_fts USING fts5 (
        body,
        session_id UNINDEXED,
        message_id UNINDEXED,
        tokenize = 'unicode61 remove_diacritics 0'
    );

    CREATE TABLE usage (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id          TEXT REFERENCES sessions (id) ON DELETE SET NULL,
        ts                  REAL NOT NULL,
        model               TEXT NOT NULL,
        input_tokens        INTEGER NOT NULL DEFAULT 0,
        output_tokens       INTEGER NOT NULL DEFAULT 0,
        cache_read_tokens   INTEGER NOT NULL DEFAULT 0,
        cache_write_tokens  INTEGER NOT NULL DEFAULT 0,
        first_token_ms      INTEGER,
        total_ms            INTEGER
    );
    CREATE INDEX usage_ts ON usage (ts);
    CREATE INDEX usage_session ON usage (session_id);
    """,
    # 2: compaction of long sessions. The original messages are never changed or removed.
    # `context` holds what is sent to the model when that differs from `content` (a shortened
    # tool result, thinking removed), and a compaction row says which stretch of messages its
    # summary stands in for.
    """
    ALTER TABLE messages ADD COLUMN context TEXT;

    CREATE TABLE compactions (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id     TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
        created_at     REAL NOT NULL,
        head_last_id   INTEGER NOT NULL,
        tail_first_id  INTEGER NOT NULL,
        summary        TEXT,
        tokens_before  INTEGER NOT NULL DEFAULT 0,
        tokens_after   INTEGER NOT NULL DEFAULT 0,
        attempts       INTEGER NOT NULL DEFAULT 0,
        reason         TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX compactions_session ON compactions (session_id, id);
    """,
    # 3: the system prompt a session was started with, reused word for word on every request
    """
    ALTER TABLE sessions ADD COLUMN system_prompt TEXT;
    """,
    # 4: scheduled jobs and their runs
    """
    CREATE TABLE jobs (
        id           TEXT PRIMARY KEY,
        name         TEXT NOT NULL,
        schedule     TEXT NOT NULL,
        prompt       TEXT NOT NULL,
        model        TEXT,
        cwd          TEXT NOT NULL DEFAULT '',
        enabled      INTEGER NOT NULL DEFAULT 1,
        created_at   REAL NOT NULL,
        next_run_at  REAL,
        last_run_at  REAL
    );

    CREATE TABLE job_runs (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id       TEXT NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
        session_id   TEXT,
        started_at   REAL NOT NULL,
        finished_at  REAL,
        status       TEXT NOT NULL,
        output       TEXT NOT NULL DEFAULT '',
        error        TEXT
    );
    CREATE INDEX job_runs_job ON job_runs (job_id, id);
    """,
    # 5: how long memory recall took before each turn, so the cost of it can be shown
    """
    CREATE TABLE recalls (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id  TEXT REFERENCES sessions (id) ON DELETE SET NULL,
        ts          REAL NOT NULL,
        ms          INTEGER NOT NULL,
        results     INTEGER NOT NULL DEFAULT 0,
        outcome     TEXT NOT NULL
    );
    CREATE INDEX recalls_ts ON recalls (ts);
    """,
    # 6: the reasoning effort chosen for a session with /effort. NULL means the config's.
    """
    ALTER TABLE sessions ADD COLUMN effort TEXT;
    """,
    # 7: the session's task list (the todo tool) and the project instruction files read into
    # it, both as JSON. NULL means none.
    """
    ALTER TABLE sessions ADD COLUMN todos TEXT;
    ALTER TABLE sessions ADD COLUMN context_files TEXT;
    """,
    # 8: subagents (a child session points at its parent and the delegate call that made it,
    # and says how its run went) and the skills a session created or changed, as JSON.
    """
    ALTER TABLE sessions ADD COLUMN parent_id TEXT;
    ALTER TABLE sessions ADD COLUMN parent_call TEXT;
    ALTER TABLE sessions ADD COLUMN run_state TEXT;
    ALTER TABLE sessions ADD COLUMN skill_changes TEXT;
    CREATE INDEX sessions_parent ON sessions (parent_id);
    """,
    # 9: learning (docs/design/learning.md): lessons, the learning log, dreams, and on a session
    # its kind (NULL for a chat, 'dream' for a dream's own session) and the lessons in its prompt.
    """
    CREATE TABLE lessons (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        agent         TEXT NOT NULL,
        text          TEXT NOT NULL,
        kind          TEXT NOT NULL DEFAULT 'rule',
        source        TEXT NOT NULL,
        session_id    TEXT,
        message_id    INTEGER,
        evidence      TEXT,
        created_at    REAL NOT NULL,
        updated_at    REAL NOT NULL,
        times_shown   INTEGER NOT NULL DEFAULT 0,
        times_used    INTEGER NOT NULL DEFAULT 0,
        last_used_at  REAL,
        status        TEXT NOT NULL DEFAULT 'active',
        locked        INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX lessons_agent ON lessons (agent, status);

    CREATE TABLE learning_log (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        at          REAL NOT NULL,
        agent       TEXT NOT NULL,
        source      TEXT NOT NULL,
        action      TEXT NOT NULL,
        target      TEXT NOT NULL DEFAULT '',
        before      TEXT,
        after       TEXT,
        session_id  TEXT,
        dream_id    INTEGER,
        note        TEXT NOT NULL DEFAULT '',
        undo        TEXT NOT NULL DEFAULT 'yes',
        undone_at   REAL,
        undone_by   INTEGER
    );
    CREATE INDEX learning_log_agent ON learning_log (agent, id);

    CREATE TABLE dreams (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        agent        TEXT NOT NULL,
        started_at   REAL NOT NULL,
        finished_at  REAL,
        status       TEXT NOT NULL,
        since        REAL NOT NULL DEFAULT 0,
        until        REAL NOT NULL DEFAULT 0,
        sessions     INTEGER NOT NULL DEFAULT 0,
        requests     INTEGER NOT NULL DEFAULT 0,
        tokens       INTEGER NOT NULL DEFAULT 0,
        session_id   TEXT,
        summary      TEXT NOT NULL DEFAULT '',
        error        TEXT
    );
    CREATE INDEX dreams_agent ON dreams (agent, id);

    ALTER TABLE sessions ADD COLUMN kind TEXT;
    ALTER TABLE sessions ADD COLUMN lessons TEXT;
    """,
    # 10: what recall put into a session's context (an estimate in tokens), and whether it was
    # the automatic recall before a turn or the model's memory_recall
    """
    ALTER TABLE recalls ADD COLUMN tokens INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE recalls ADD COLUMN source TEXT NOT NULL DEFAULT 'auto';
    CREATE INDEX recalls_session ON recalls (session_id);
    """,
    # 11: a session pinned to the top of the lists, and when (NULL: not pinned)
    """
    ALTER TABLE sessions ADD COLUMN pinned_at REAL;
    """,
    # 12: who said what (docs/design/security.md). `speaker` is set only on a message a human
    # typed (owner, channel:<platform>:<user>, job:<id>) and `said` holds exactly that text,
    # nothing Gary added; everything else is NULL and the trust check never counts it. Jobs
    # remember who created them, and every trust decision is logged.
    """
    ALTER TABLE messages ADD COLUMN speaker TEXT;
    ALTER TABLE messages ADD COLUMN said TEXT;
    CREATE INDEX messages_speaker ON messages (session_id, id) WHERE speaker IS NOT NULL;
    ALTER TABLE jobs ADD COLUMN created_by TEXT NOT NULL DEFAULT 'owner';

    CREATE TABLE trust_log (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        ts          REAL NOT NULL,
        session_id  TEXT REFERENCES sessions (id) ON DELETE SET NULL,
        call_id     TEXT NOT NULL,
        tool        TEXT NOT NULL,
        action      TEXT NOT NULL,
        decision    TEXT NOT NULL,
        reason      TEXT NOT NULL DEFAULT '',
        quotes      TEXT NOT NULL DEFAULT '[]',
        model       TEXT NOT NULL DEFAULT '',
        ms          INTEGER,
        outcome     TEXT
    );
    CREATE INDEX trust_log_ts ON trust_log (ts DESC);
    CREATE INDEX trust_log_session ON trust_log (session_id, id);
    """,
    # 13: the Vault (gary/vault): items with their secret sealed under the vault key, and one
    # row per use (a fill, a command's secret, a reveal), claimed before it runs so an
    # interrupted use is never repeated
    """
    CREATE TABLE vault_items (
        id                  TEXT PRIMARY KEY,
        type                TEXT NOT NULL,
        name                TEXT NOT NULL,
        origin              TEXT NOT NULL DEFAULT '',
        hint                TEXT NOT NULL DEFAULT '',
        meta                TEXT NOT NULL DEFAULT '{}',
        secret              BLOB NOT NULL,
        created_at          REAL NOT NULL,
        updated_at          REAL NOT NULL,
        last_used_at        REAL,
        last_used_session   TEXT
    );
    CREATE TABLE vault_use (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id     TEXT,
        item_name   TEXT NOT NULL,
        ts          REAL NOT NULL,
        session_id  TEXT,
        kind        TEXT NOT NULL,
        state       TEXT NOT NULL,
        detail      TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX vault_use_ts ON vault_use (id DESC);
    """,
    # 14: Gary's computer: one row per step, with small before/after pictures in
    # $GARY_HOME/computer/log/<id>-before.jpg and -after.jpg
    """
    CREATE TABLE computer_log (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        ts          REAL NOT NULL,
        session_id  TEXT,
        action      TEXT NOT NULL,
        decision    TEXT NOT NULL,
        url         TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX computer_log_session ON computer_log (session_id, id);
    """,
    # 15: artifacts (gary/artifacts.py): a page, an SVG, a document or a code file Gary made,
    # and every version of it. No foreign key to sessions: an artifact outlives its chat.
    """
    CREATE TABLE artifacts (
        id          TEXT PRIMARY KEY,
        session_id  TEXT,
        agent       TEXT NOT NULL DEFAULT 'gary',
        title       TEXT NOT NULL,
        kind        TEXT NOT NULL,
        language    TEXT NOT NULL DEFAULT '',
        created_at  REAL NOT NULL,
        updated_at  REAL NOT NULL,
        pinned_at   REAL
    );
    CREATE INDEX artifacts_updated ON artifacts (updated_at DESC);
    CREATE INDEX artifacts_session ON artifacts (session_id);

    CREATE TABLE artifact_versions (
        artifact_id  TEXT NOT NULL REFERENCES artifacts (id) ON DELETE CASCADE,
        version      INTEGER NOT NULL,
        content      TEXT NOT NULL,
        size         INTEGER NOT NULL,
        created_at   REAL NOT NULL,
        PRIMARY KEY (artifact_id, version)
    );
    """,
    # 16: the recall gate's decisions (gary/memory/gate.py): one row per later message it was
    # asked about, with the start of the message so the log can be read, kept 30 days. The
    # rows of a deleted chat go with it.
    """
    CREATE TABLE recall_gates (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        ts          REAL NOT NULL,
        session_id  TEXT,
        excerpt     TEXT NOT NULL DEFAULT '',
        decision    TEXT NOT NULL,
        score       REAL,
        ms          INTEGER NOT NULL DEFAULT 0,
        provider    TEXT NOT NULL DEFAULT '',
        error       TEXT
    );
    CREATE INDEX recall_gates_ts ON recall_gates (ts);
    CREATE INDEX recall_gates_session ON recall_gates (session_id);
    """,
    # 17: jobs at Hermes parity (gary/jobs): the job's kind (agent, script, gate, watch), its
    # script and whether that runs outside the sandbox, its agent, timeout, env file, time
    # zone, one-time run, skills, effort, where it delivers (inbox or silent) and whether a
    # delivery pushes to the phone, the one session a `continue` job appends to, what a watch
    # job saw last, and where an imported job came from. A job's chat is a session with
    # kind 'job' and job_id; it is in the Inbox (the lists' Jobs group) once a run delivered
    # into it (delivered_at), and unread until the owner opened it after that (seen_at).
    """
    ALTER TABLE jobs ADD COLUMN kind TEXT NOT NULL DEFAULT 'agent';
    ALTER TABLE jobs ADD COLUMN script TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN trusted INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE jobs ADD COLUMN agent TEXT;
    ALTER TABLE jobs ADD COLUMN timeout INTEGER;
    ALTER TABLE jobs ADD COLUMN env_file TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN timezone TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN once_at REAL;
    ALTER TABLE jobs ADD COLUMN skills TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE jobs ADD COLUMN effort TEXT;
    ALTER TABLE jobs ADD COLUMN deliver TEXT NOT NULL DEFAULT 'inbox';
    ALTER TABLE jobs ADD COLUMN push INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE jobs ADD COLUMN continue_session INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE jobs ADD COLUMN session_id TEXT;
    ALTER TABLE jobs ADD COLUMN watch_hash TEXT;
    ALTER TABLE jobs ADD COLUMN watch_output TEXT;
    ALTER TABLE jobs ADD COLUMN source TEXT NOT NULL DEFAULT '';

    ALTER TABLE job_runs ADD COLUMN delivered INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE job_runs ADD COLUMN note TEXT NOT NULL DEFAULT '';

    ALTER TABLE sessions ADD COLUMN job_id TEXT;
    ALTER TABLE sessions ADD COLUMN delivered_at REAL;
    ALTER TABLE sessions ADD COLUMN seen_at REAL;
    CREATE INDEX sessions_job ON sessions (job_id);
    """,
    # 18: what a client shows of a message besides its content (never sent to the model): the
    # label of a next-step button the owner tapped, a review's automatic message, the review
    # cards and next-step buttons that came after an answer.
    """
    ALTER TABLE messages ADD COLUMN meta TEXT;
    """,
    # 19: a usage row of a request beside the conversation (the trust check, a summary) is
    # marked `side`, so the session's context size is read from its own requests only.
    """
    ALTER TABLE usage ADD COLUMN side INTEGER NOT NULL DEFAULT 0;
    """,
    # 20: a compaction inside a long turn keeps the user's message that opened the turn, word
    # for word, although it lies in the stretch the summary stands in for. In a table of its own,
    # not a column of `compactions`: an older Gary reads that table with SELECT * into a fixed set
    # of fields, so a new column there would break every compacted chat after a rollback.
    """
    CREATE TABLE compaction_kept (
        compaction_id INTEGER PRIMARY KEY REFERENCES compactions (id) ON DELETE CASCADE,
        kept_id       INTEGER NOT NULL
    );
    """,
    # 21: forks (docs/design/fork.md): where a forked chat came from. A table of its own, for the
    # same reason as 20: no new column on a table an older Gary reads with SELECT *. The
    # original's id stays when the original is deleted (no foreign key on it).
    """
    CREATE TABLE session_forks (
        session_id      TEXT PRIMARY KEY REFERENCES sessions (id) ON DELETE CASCADE,
        source_id       TEXT NOT NULL,
        source_message  INTEGER NOT NULL,
        created_at      REAL NOT NULL,
        -- how full the original's context was at that answer, the fork's own count until its
        -- first request (usage is not copied: no tokens were spent by forking)
        context_tokens  INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX session_forks_source ON session_forks (source_id);

    -- what a compaction's overrides replaced in `messages.context` (NULL: the content was sent
    -- as stored), so a fork from before that compaction sends what the original sent then
    CREATE TABLE compaction_undo (
        compaction_id  INTEGER NOT NULL REFERENCES compactions (id) ON DELETE CASCADE,
        message_id     INTEGER NOT NULL,
        context        TEXT,
        PRIMARY KEY (compaction_id, message_id)
    );
    """,
    # 22: delegation in the background (docs/design/agentic.md): a delegate call whose children
    # run after its turn ended, until their result turn is given. A table of its own (no new
    # column on a table an older Gary reads with SELECT *). A row left open when Gary stops is
    # work a restart interrupted: the next start says so in that chat.
    """
    CREATE TABLE delegate_runs (
        call_id     TEXT PRIMARY KEY,
        session_id  TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
        started_at  REAL NOT NULL,
        ended_at    REAL
    );
    CREATE INDEX delegate_runs_open ON delegate_runs (ended_at);
    """,
    # 23: the orchestrator (docs/design/orchestrator.md): which chat it is (at most one), when a
    # person last used it and how far it was compacted while idle; which jobs deliver into it;
    # and the deliveries that wait for it to be idle. Tables of their own (no new column on a
    # table an older Gary reads with SELECT *): to an older Gary the chat is an ordinary one and
    # those jobs deliver to the Inbox.
    """
    CREATE TABLE orchestrator (
        one                INTEGER PRIMARY KEY CHECK (one = 1),
        session_id         TEXT NOT NULL UNIQUE REFERENCES sessions (id) ON DELETE CASCADE,
        created_at         REAL NOT NULL,
        used_at            REAL NOT NULL,
        -- the newest message when it was last compacted while idle: never twice for the same
        compacted_through  INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE orchestrator_jobs (
        job_id  TEXT PRIMARY KEY REFERENCES jobs (id) ON DELETE CASCADE
    );
    CREATE TABLE orchestrator_queue (
        run_id  INTEGER PRIMARY KEY REFERENCES job_runs (id) ON DELETE CASCADE
    );
    """,
    # 24: the orchestrator works through sessions (docs/design/orchestrator.md): the sessions it
    # made, the messages it sent that wait behind a running turn there, and what came back from
    # them that it has not been told yet. Tables of their own (no new column on a table an older
    # Gary reads with SELECT *): to an older Gary they are ordinary chats, and its messages in
    # them (marked in `messages.meta`, which every Gary already has) are the user's.
    """
    CREATE TABLE orchestrator_sessions (
        session_id  TEXT PRIMARY KEY REFERENCES sessions (id) ON DELETE CASCADE,
        made_by     TEXT NOT NULL DEFAULT 'orchestrator',
        created_at  REAL NOT NULL
    );
    CREATE TABLE orchestrator_outbox (
        id          INTEGER PRIMARY KEY,
        session_id  TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
        text        TEXT NOT NULL,
        tainted     INTEGER NOT NULL DEFAULT 0,
        created_at  REAL NOT NULL
    );
    CREATE INDEX orchestrator_outbox_session ON orchestrator_outbox (session_id, id);
    -- kind: ended (a turn there ended), waits (it waits on the owner), restarted (a restart
    -- cut its turn off); by: who wrote the message that turn answered (orchestrator, owner,
    -- gary: the session itself, a background process or its subagents); after and until: the
    -- last message before that turn and the last one of it
    CREATE TABLE orchestrator_reports (
        id          INTEGER PRIMARY KEY,
        session_id  TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
        kind        TEXT NOT NULL,
        by          TEXT NOT NULL DEFAULT '',
        state       TEXT NOT NULL DEFAULT '',
        after       INTEGER NOT NULL DEFAULT 0,
        until       INTEGER NOT NULL DEFAULT 0,
        detail      TEXT NOT NULL DEFAULT '',
        created_at  REAL NOT NULL
    );
    """,
    # 25: finished, not seen yet, in every chat: when the last turn there ended that the owner did
    # not stop (error: with an error), and when he last stopped one. Unread is ended_at after
    # sessions.seen_at. A table of its own (no new column on a table an older Gary reads with
    # SELECT *), empty at first, so no chat from before is unread.
    """
    CREATE TABLE session_ends (
        session_id  TEXT PRIMARY KEY REFERENCES sessions (id) ON DELETE CASCADE,
        ended_at    REAL NOT NULL DEFAULT 0,
        error       INTEGER NOT NULL DEFAULT 0,
        stopped_at  REAL NOT NULL DEFAULT 0
    );
    """,
    # 26: many orchestrators (docs/design/orchestrator.md): each is a session with a row here (its
    # name, settings and state), the sessions each one made with whether they are resolved, and
    # which one a job delivers to. Tables of their own: `orchestrator`, `orchestrator_sessions` and
    # `orchestrator_jobs` stay as an older Gary knows them, so after a rollback it finds its one
    # orchestrator (the first), its sessions and its jobs. Sessions whose orchestrator the owner
    # had deleted belong to nobody: ordinary chats.
    """
    -- why a turn failed, for the line on a failed session (no SELECT * reads session_ends)
    ALTER TABLE session_ends ADD COLUMN why TEXT NOT NULL DEFAULT '';
    CREATE TABLE orchestrators (
        session_id         TEXT PRIMARY KEY REFERENCES sessions (id) ON DELETE CASCADE,
        name               TEXT NOT NULL,
        instructions       TEXT NOT NULL DEFAULT '',
        folder             TEXT,
        session_model      TEXT,
        session_effort     TEXT,
        created_at         REAL NOT NULL,
        used_at            REAL NOT NULL,
        compacted_through  INTEGER NOT NULL DEFAULT 0,
        archived_at        REAL
    );
    CREATE TABLE orchestrator_members (
        session_id       TEXT PRIMARY KEY REFERENCES sessions (id) ON DELETE CASCADE,
        orchestrator_id  TEXT NOT NULL REFERENCES orchestrators (session_id) ON DELETE CASCADE,
        resolved_at      REAL,
        -- owner or orchestrator; one that is resolved by time alone has neither
        resolved_by      TEXT,
        -- when the owner opened a resolved one again: the 7 days count from there
        reopened_at      REAL NOT NULL DEFAULT 0
    );
    CREATE INDEX orchestrator_members_of ON orchestrator_members (orchestrator_id);
    CREATE TABLE orchestrator_targets (
        job_id           TEXT PRIMARY KEY REFERENCES jobs (id) ON DELETE CASCADE,
        orchestrator_id  TEXT NOT NULL REFERENCES orchestrators (session_id) ON DELETE CASCADE
    );
    INSERT INTO orchestrators (session_id, name, created_at, used_at, compacted_through)
        SELECT o.session_id, COALESCE(NULLIF(TRIM(s.title), ''), 'Gary'), o.created_at, o.used_at,
               o.compacted_through
        FROM orchestrator o JOIN sessions s ON s.id = o.session_id;
    INSERT INTO orchestrator_members (session_id, orchestrator_id)
        SELECT m.session_id, o.session_id FROM orchestrator_sessions m, orchestrators o
        WHERE m.session_id != o.session_id;
    INSERT INTO orchestrator_targets (job_id, orchestrator_id)
        SELECT j.job_id, o.session_id FROM orchestrator_jobs j, orchestrators o;
    DELETE FROM orchestrator_sessions
        WHERE session_id NOT IN (SELECT session_id FROM orchestrator_members);
    DELETE FROM orchestrator_jobs WHERE job_id NOT IN (SELECT job_id FROM orchestrator_targets);
    """,
    # 27: a job may deliver to a session, and may have a condition for telling at all
    # (docs/design/orchestrator.md, "Jobs"). Tables of their own, so to an older Gary such a job
    # delivers to the Inbox. A deleted session keeps its row in job_sessions (no foreign key): a
    # run then goes to the orchestrator the session belonged to, else the Inbox, and says why.
    # job_deliveries: the runs that wait for a chat (that session, or the orchestrator instead of
    # it) to be idle.
    """
    CREATE TABLE job_sessions (
        job_id           TEXT PRIMARY KEY REFERENCES jobs (id) ON DELETE CASCADE,
        session_id       TEXT NOT NULL,
        title            TEXT NOT NULL DEFAULT '',
        orchestrator_id  TEXT
    );
    CREATE TABLE job_conditions (
        job_id   TEXT PRIMARY KEY REFERENCES jobs (id) ON DELETE CASCADE,
        only_if  TEXT NOT NULL
    );
    CREATE TABLE job_deliveries (
        run_id      INTEGER PRIMARY KEY REFERENCES job_runs (id) ON DELETE CASCADE,
        session_id  TEXT NOT NULL
    );
    """,
]


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    # what is deleted is overwritten in the file, whatever this SQLite was built to do
    conn.execute("PRAGMA secure_delete = ON")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS, start=1):
        if number <= version:
            continue
        conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;")
