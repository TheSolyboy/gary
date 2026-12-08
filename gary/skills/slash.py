"""``/skillname`` at the start of a message loads that skill before the message.

It is worked out in the agent's turn, so the terminal, the web, the desktop app, the iPhone app
and ``gary -p`` all behave alike: the skill's SKILL.md goes in front of what was typed, the turn
says which skill it loaded, and a ``/word`` that names nothing is an error instead of a message
the model has to guess at.
"""

from __future__ import annotations

import re
from typing import Any

from gary.skills.loader import Skill

# "/graphify", "/weekly-review the last sprint". A path ("/etc/hosts") is not a command.
_WORD = re.compile(r"/([A-Za-z0-9][\w.:-]*)(?=\s|$)")


def command_word(text: str) -> str | None:
    """The name after the slash when a message starts with ``/name``, or None."""
    found = _WORD.match(text.lstrip())
    return found.group(1) if found else None


def find(skills: Any, name: str) -> Skill | None:
    """The skill a typed name stands for: exactly, or else whatever the capitals. Skills can be
    added while Gary runs, so the folder is read again before giving up."""
    for attempt in range(2):
        known: dict[str, Skill] = skills.skills
        skill = known.get(name)
        if skill is None:
            low = name.lower()
            skill = next((s for n, s in known.items() if n.lower() == low), None)
        if skill is not None or attempt:
            return skill
        skills.reload()
    return None


def block(skill: Skill) -> str | None:
    """The text that goes before the message, or None when the skill's file can't be read."""
    try:
        text = skill.file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return (
        f'[The owner typed /{skill.name}: the skill "{skill.name}" is loaded. Its SKILL.md '
        f"follows. Follow it for this message.]\n\n{text.rstrip()}\n\n"
        f'[End of the skill "{skill.name}". The message follows.]'
    )
