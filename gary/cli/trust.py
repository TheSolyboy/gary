"""``gary trust log``: the trust check's decisions, newest first. Read from the database; a
page the owner opens, never a notification."""

from __future__ import annotations

import argparse
import json
from datetime import datetime

from gary.config import load_config
from gary.store import Store
from gary.strings import t


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gary trust", description="The trust check's log.")
    sub = parser.add_subparsers(dest="action", required=True)
    log = sub.add_parser("log", help="decisions, newest first")
    log.add_argument("-n", "--limit", type=int, default=30)
    log.add_argument("--session", help="only this session (id)")
    log.add_argument("--json", action="store_true", help="one JSON object per line")
    return parser


def trust_command(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    config = load_config()
    store = Store(config.db_path)
    try:
        session = None
        if args.session:
            found = store.resolve_session(args.session)
            session = found.id if found else args.session
        entries = store.trust_log(session_id=session, limit=max(1, min(args.limit, 500)))
    finally:
        store.close()
    if args.json:
        for entry in entries:
            print(json.dumps(entry, ensure_ascii=False))
        return 0
    if not entries:
        print(t("trust.log_empty"))
        return 0
    for entry in entries:
        when = datetime.fromtimestamp(float(entry["ts"])).strftime("%Y-%m-%d %H:%M:%S")
        outcome = entry.get("outcome") or ""
        ms = f"{entry['ms']} ms" if entry.get("ms") is not None else ""
        decision = entry["decision"] + (f"/{outcome}" if outcome else "")
        session = (entry["session_id"] or "-")[:8]
        print(f"{when}  {decision:<16} {entry['tool']:<10} {ms:>8}  {session}")
        print(f"    {entry['action'][:200]}")
        if entry["quotes"]:
            said = ", ".join(f"'{q.get('quote')}'" for q in entry["quotes"])
            print(f"    {t('trust.because', quotes=said)}")
        elif entry.get("reason"):
            print(f"    {entry['reason']}")
    return 0
