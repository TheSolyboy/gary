"""``gary memory``: the long-term memory and the engine process behind it.

``gary memory``                  status: installed, running, how many memories
``gary memory install``          create the engine's own environment and install it
``gary memory start`` / ``stop``
``gary memory recall TEXT``      search the memory from the terminal
``gary memory import FILE``      load a document-transfer archive into Gary's bank
``gary memory gate``             the recall gate's settings and its last decisions
``gary memory gate test TEXT``   ask the recall gate about a message now (never logged)
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from gary.config import Config, load_config
from gary.strings import t

IMPORT_POLL_SECONDS = 2.0
DONE_STATES = ("completed", "failed", "cancelled")


def memory_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="gary memory")
    sub = parser.add_subparsers(dest="action")
    sub.add_parser("status")
    install = sub.add_parser("install")
    install.add_argument("--upgrade", action="store_true")
    sub.add_parser("start")
    sub.add_parser("stop")
    recall = sub.add_parser("recall")
    recall.add_argument("query", nargs="+")
    importer = sub.add_parser("import")
    importer.add_argument("file")
    importer.add_argument("--on-conflict", choices=("skip", "replace", "new-id"), default="skip")
    importer.add_argument("--timeout", type=int, default=3600, help="seconds to wait")
    importer.add_argument(
        "--without-observations",
        action="store_true",
        help="import an archive made without include_observations=true anyway",
    )
    gate = sub.add_parser("gate")
    gate.add_argument("gate_action", nargs="?", choices=("log", "test"), default="log")
    gate.add_argument("message", nargs="*")
    gate.add_argument("--previous", default="", help="the end of Gary's last answer")
    gate.add_argument("-n", "--limit", type=int, default=20)
    args, extra = parser.parse_known_args(argv)
    if extra and args.action == "gate":
        # words after an option (`test --previous "..." ok do it`) are still the message
        args.message = [*args.message, *extra]
    elif extra:
        parser.error(f"unrecognized arguments: {' '.join(extra)}")
    config = load_config()
    if args.action == "gate":  # needs no memory engine: it asks the classifier
        try:
            return asyncio.run(gate_command(args, config))
        except KeyboardInterrupt:
            return 130

    from gary.memory.service import MemoryService, MemoryServiceError

    service = MemoryService(config)
    if args.action == "install":
        try:
            service.install(upgrade=args.upgrade)
        except MemoryServiceError as exc:
            print(t("memory.failed", error=exc), file=sys.stderr)
            return 1
        print(t("memory.installed", path=service.venv))
        return 0
    if args.action == "stop":
        print(t("memory.stopped", count=service.stop()))
        return 0
    if not service.installed:
        print(t("memory.not_installed"), file=sys.stderr if args.action else sys.stdout)
        return 1 if args.action not in (None, "status") else 0
    if args.action == "import" and not Path(args.file).is_file():
        print(t("memory.no_file", path=args.file), file=sys.stderr)
        return 1
    bare = args.action == "import" and not archive_contents(Path(args.file)).observations
    if bare and not args.without_observations:
        print(t("memory.import_no_observations"), file=sys.stderr)
        return 1
    try:
        return asyncio.run(_run(args, config))
    except KeyboardInterrupt:
        return 130


async def _run(args: argparse.Namespace, config: Config) -> int:
    from gary.memory.client import MemoryEngineError
    from gary.memory.service import MemoryService

    service = MemoryService(config)
    client = service.client()
    try:
        if args.action in (None, "status"):
            if not await service.healthy(2.0):
                if service.auth_error:
                    raise MemoryEngineError(service.auth_error)
                print(t("memory.status_stopped", url=service.base_url))
                return 0
            count = await client.memory_count()
            print(
                t(
                    "memory.status_running",
                    url=service.base_url,
                    bank=config.memory.bank,
                    count=count,
                )
            )
            return 0

        print(t("memory.starting"), file=sys.stderr)
        if not await service.ensure_running():
            if service.auth_error:
                raise MemoryEngineError(service.auth_error)
            print(t("memory.failed", error=t("memory.no_answer", log=service.log)), file=sys.stderr)
            return 1
        if args.action == "start":
            print(
                t(
                    "memory.status_running",
                    url=service.base_url,
                    bank=config.memory.bank,
                    count=await client.memory_count(),
                )
            )
            return 0
        if args.action == "recall":
            memories = await client.recall(
                " ".join(args.query),
                budget=config.memory.recall_budget,
                max_tokens=config.memory.recall_max_tokens,
            )
            print("\n".join(m.line() for m in memories) if memories else t("memory.no_hits"))
            return 0
        if args.action == "import":
            return await _import(args, client)
        return 2
    except MemoryEngineError as exc:
        print(t("memory.failed", error=exc), file=sys.stderr)
        return 1
    finally:
        await client.aclose()


@dataclass(frozen=True)
class ArchiveContents:
    documents: int
    observations: bool


def archive_contents(archive: Path) -> ArchiveContents:
    """What a Hindsight document-transfer archive holds, read from its file list."""
    try:
        with zipfile.ZipFile(archive) as zf:
            names = zf.namelist()
    except zipfile.BadZipFile:
        return ArchiveContents(0, False)
    documents = sum(1 for n in names if n.startswith("documents/") and n.endswith(".json"))
    return ArchiveContents(documents, "observations.json" in names)


async def _document_count(client) -> int:
    from gary.memory.client import MemoryEngineError

    try:
        return int((await client.stats()).get("total_documents") or 0)
    except MemoryEngineError:  # the bank does not exist until the import has created it
        return 0


async def _import(args: argparse.Namespace, client) -> int:
    archive = Path(args.file)
    total = archive_contents(archive).documents
    before = await client.memory_count()
    documents_before = await _document_count(client)
    print(t("memory.import_before", count=before))
    operation = await client.import_archive(archive, on_conflict=args.on_conflict)
    print(t("memory.import_started", operation=operation))

    deadline = time.monotonic() + args.timeout
    status = "pending"
    detail: dict = {}
    shown = -1
    while time.monotonic() < deadline:
        detail = await client.operation(operation)
        status = str(detail.get("status", ""))
        if status in DONE_STATES:
            break
        done = min(max(await _document_count(client) - documents_before, 0), total)
        if total and done != shown:
            print(t("memory.import_progress", done=done, total=total), flush=True)
            shown = done
        await asyncio.sleep(IMPORT_POLL_SECONDS)
    after = await client.memory_count()
    print(t("memory.import_after", count=after, added=after - before))
    if status != "completed":
        error = detail.get("error_message") or status or "timeout"
        print(t("memory.import_failed", status=error), file=sys.stderr)
        return 1
    print(t("memory.import_done"))
    return 0


async def gate_command(args: argparse.Namespace, config: Config) -> int:
    """``gary memory gate [log|test TEXT]``, through gary serve when it runs (the settings it
    holds and its log), else from this home."""
    from gary.cli.backend import RemoteBackend, find_daemon
    from gary.cli.chat import gate_score
    from gary.config import ConfigError

    found = await asyncio.to_thread(find_daemon, config)
    remote = RemoteBackend(config, *found) if found else None
    try:
        if args.gate_action == "test":
            message = " ".join(args.message).strip()
            if not message:
                print(t("gate.no_message"), file=sys.stderr)
                return 2
            if remote is not None:
                answer = await remote.gate_test(message, args.previous)
            else:
                from gary.memory.gate import RecallGate

                gate = RecallGate(config.memory.gate)
                try:
                    answer = (await gate.score(message, args.previous)).wire()
                finally:
                    await gate.aclose()
            print(gate_line(answer, config.memory.gate.threshold, gate_score))
            return 0 if answer.get("decision") != "error" else 1
        if remote is not None:
            state = await remote.gate_state(args.limit)
        else:
            from gary.store import Store

            store = Store(config.db_path)
            try:
                decisions = store.gate_log(limit=args.limit)
            finally:
                store.close()
            gate = config.memory.gate
            state = {
                "gate": {
                    "enabled": gate.enabled,
                    "provider": gate.provider,
                    "threshold": gate.threshold,
                    "first_message": gate.first_message,
                },
                "decisions": decisions,
            }
    except ConfigError as exc:
        print(t("memory.failed", error=exc), file=sys.stderr)
        return 1
    finally:
        if remote is not None:
            await remote.aclose()
    settings = state.get("gate") or {}
    print(
        t(
            "gate.status_on" if settings.get("enabled") else "gate.status_off",
            provider=settings.get("provider", "jev"),
            threshold=f"{float(settings.get('threshold', 0.3)):.2f}",
        )
    )
    decisions = state.get("decisions") or []
    if not decisions:
        print(t("gate.log_empty"))
    for entry in decisions:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(entry["ts"])))
        decision = str(entry["decision"])
        score = gate_score(entry.get("score"))
        print(f"{when}  {decision:<8} {score:>5} {entry.get('ms', 0):>5} ms  {entry['excerpt']}")
    return 0


def gate_line(answer: dict, threshold: float, score_text) -> str:
    """One line for a gate answer: what it would do with the message, and its score."""
    score = score_text(answer.get("score"))
    if answer.get("decision") == "skipped":
        return t("gate.would_skip", score=score, threshold=f"{threshold:.2f}", ms=answer["ms"])
    if answer.get("decision") == "searched":
        return t("gate.would_search", score=score, threshold=f"{threshold:.2f}", ms=answer["ms"])
    return t("gate.failed", error=answer.get("error") or "unknown")
