"""``gary sessions retitle``: titles for the chats no model could name when they were new.

Only a chat whose title is exactly what Gary made of its first message is a candidate, and that
is checked again in the moment the title is set. So a name the owner gave, also one he gives while
this runs in another window, always stays.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from pathlib import Path

from gary.agent import titles
from gary.config import Config
from gary.store import Store
from gary.strings import t

STOP_AFTER = 3  # chats in a row without a title: something is wrong, asking on is a waste


def retitle(
    config: Config,
    store: Store,
    *,
    apply: bool = False,
    limit: int = 0,
    undo: str | None = None,
    model: str = "",
    pause: float = 0.0,
    quiet: bool = False,
) -> int:
    """``model``: ask only that one. Else the titles model and what stands in for it."""
    if undo:
        return _undo(store, Path(undo).expanduser())
    if not config.titles.model and not model:
        print(t("retitle.off"), file=sys.stderr)
        return 1
    chats = store.unnamed_chats()
    if limit > 0:
        chats = chats[:limit]
    if not chats:
        print(t("retitle.none"))
        return 0
    if not apply:
        first = [model] if model else titles.routes(config, "")
        print(t("retitle.count", count=len(chats), models=", ".join(first)))
        return 0
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    return asyncio.run(_name(config, store, chats, model, pause, quiet))


async def _name(
    config: Config, store: Store, chats: list, model: str, pause: float, quiet: bool
) -> int:
    from gary.providers.registry import ProviderRegistry

    folder = config.home / "retitled"
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    providers = ProviderRegistry(config)
    done = missed = 0
    try:
        with path.open("w", encoding="utf-8") as kept:
            path.chmod(0o600)
            for number, (session, message, said) in enumerate(chats):
                if number and pause:
                    await asyncio.sleep(pause)
                answer: asyncio.Future[str] = asyncio.get_running_loop().create_future()
                answer.set_result(said)
                title = await titles.name_session(
                    store=store,
                    providers=providers,
                    specs=[model] if model else titles.routes(config, session.model),
                    session_id=session.id,
                    message=message,
                    auto_title=session.title,
                    answer=answer,
                    skip_first=True,
                )
                if title is None:
                    missed += 1
                    if missed >= STOP_AFTER:
                        print(t("retitle.stopped", count=missed), file=sys.stderr)
                        break
                    continue
                missed = 0
                done += 1
                row = {"id": session.id, "old": session.title, "new": title}
                kept.write(json.dumps(row, ensure_ascii=False) + "\n")
                kept.flush()
                if not quiet:
                    print(t("retitle.row", id=session.id, title=title))
    finally:
        await providers.aclose()
    print(t("retitle.done", done=done, count=len(chats), path=path))
    return 0 if done or not chats else 1


def _undo(store: Store, path: Path) -> int:
    try:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        pairs = [(str(r["id"]), str(r["old"]), str(r["new"])) for r in rows]
    except (OSError, ValueError, KeyError, TypeError):
        print(t("retitle.bad_file", path=path), file=sys.stderr)
        return 1
    done = sum(store.replace_title(sid, new, old) for sid, old, new in pairs)
    print(t("retitle.undone", done=done, count=len(pairs)))
    return 0
