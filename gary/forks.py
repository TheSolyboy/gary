"""Forking a chat (docs/design/fork.md): a new, independent chat with a copy of an existing one
up to and including a chosen answer. The original is left as it was.

The daemon's ``POST /v1/sessions/{id}/fork`` and the terminal's ``/fork`` both come here.
"""

from __future__ import annotations

from typing import Any

from gary.attachments import AttachmentError, Uploads
from gary.store import Session, Store
from gary.tools.todo import TODO_TOOL, check_items

FORK_MARK = " (fork)"
TITLE_LIMIT = 200  # what a rename allows


class ForkError(Exception):
    """A fork that cannot be made; ``status`` is the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def is_answer(message: dict[str, Any]) -> bool:
    """A message a fork can be made from: Gary's, with no tool call in it (it ends a step of
    the conversation, so the copy has no call without its result)."""
    content = message.get("content")
    if message.get("role") != "assistant" or not isinstance(content, list):
        return False
    return not any(isinstance(b, dict) and b.get("type") == "tool_use" for b in content)


def answer_back(messages: list[dict[str, Any]], back: int = 0) -> int | None:
    """The index of the last answer in ``messages`` (``back`` = 0), or of the one ``back``
    answers before it; None when there is none that far back (the terminal's ``/fork N``)."""
    answers = [i for i, m in enumerate(messages) if is_answer(m)]
    if back < 0 or back >= len(answers):
        return None
    return answers[-1 - back]


def fork_title(title: str) -> str:
    """The original's title with `` (fork)`` after it (once, however often it is forked)."""
    base = title.strip()
    while base.endswith(FORK_MARK):
        base = base[: -len(FORK_MARK)].rstrip()
    if not base:
        return "Fork"
    return base[: TITLE_LIMIT - len(FORK_MARK)].rstrip() + FORK_MARK


def todos_at(messages: list[dict[str, Any]]) -> list[dict[str, str]] | None:
    """The task list as it stood after ``messages``: that of the last todo call in them."""
    for message in reversed(messages):
        for block in reversed(message.get("content") or []):
            if (
                isinstance(block, dict)
                and block.get("type") == "tool_use"
                and block.get("name") == TODO_TOOL
            ):
                items = check_items((block.get("input") or {}).get("todos"))
                if isinstance(items, str):
                    continue  # a refused call: the list did not change
                return items or None
    return None


def attachment_ids(messages: list[dict[str, Any]]) -> list[str]:
    """The ids of the files the messages refer to (attachment blocks, at any depth)."""
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if value.get("type") == "attachment" and isinstance(value.get("id"), str):
                found.append(value["id"])
            for inner in value.values():
                walk(inner)
        elif isinstance(value, list):
            for inner in value:
                walk(inner)

    walk([m.get("content") for m in messages])
    return list(dict.fromkeys(found))


def fork(
    store: Store,
    uploads: Uploads | None,
    session: Session,
    message: int | None = None,
    *,
    running: bool = False,
) -> Session:
    """Fork ``session`` from the answer at index ``message`` of its messages (None: the last
    answer). ``running``: a turn runs in it now. Raises ForkError when it cannot be done."""
    if session.parent_id is not None:
        raise ForkError("a subagent's session cannot be forked; fork the chat it belongs to")
    if session.kind not in (None, "job"):
        raise ForkError("this session cannot be forked")
    messages = store.messages(session.id)
    ids = store.message_ids(session.id)
    if message is None:
        if running:
            raise ForkError(
                "a turn is running in this chat; wait for it to end or fork from an earlier answer",
                409,
            )
        index = next((i for i in range(len(messages) - 1, -1, -1) if is_answer(messages[i])), -1)
        if index < 0:
            raise ForkError("there is no answer in this chat to fork from")
    else:
        if isinstance(message, float) and message.is_integer():
            message = int(message)  # a client whose JSON has only one kind of number
        if isinstance(message, bool) or not isinstance(message, int):
            raise ForkError("message is the index of an answer in the chat's messages")
        if not 0 <= message < len(messages):
            raise ForkError("there is no such message in this chat")
        if not is_answer(messages[message]):
            raise ForkError("a fork is made from one of Gary's answers")
        index = message
    copied = messages[: index + 1]
    forked = store.fork_session(
        session.id, ids[index], title=fork_title(session.title), todos=todos_at(copied)
    )
    if store.is_orchestrator(session.id) or store.member(session.id) is not None:
        # a fork of an orchestrator, or of a session one made, is an ordinary chat: it writes a
        # system prompt of its own
        store.set_system_prompt(forked.id, None)
        store.strip_thinking(forked.id)
    if uploads is not None:
        files = attachment_ids(copied)
        if files:
            try:
                uploads.copy_to(session.id, forked.id, files)
            except (AttachmentError, OSError) as exc:
                store.delete_session(forked.id)
                uploads.remove_session(forked.id)
                raise ForkError(f"the chat's files could not be copied: {exc}", 500) from exc
    return forked
