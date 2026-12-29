"""Key terms: words speech to text is told to expect, sent with every clip. Names it would not
know (Gary, the agents' names, a place, a dialect word) come back right instead of as something
that sounds alike.

Two kinds: the owner's own (``[voice] key_terms``, Settings > Voice) and the names this home
already has (Gary, its agents and its MCP servers) with a few words any Gary is told (``OWN``),
which are always added after his. ElevenLabs'
limits (read 2026-12-14, docs/config.md): a term is at most 50 characters and 5 words, without
``< > { } [ ] \\``. Key terms cost 20 % more per clip, and over 100 of them a clip is billed as at
least 20 seconds, so at most ``MOST`` are sent.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gary.config import Config

MOST = 100
LONGEST = 50
WORDS = 5
# Words any Gary is told: "Grok" came back as "rock", and "subagent" as nothing like it
OWN = ("Grok", "Claude", "subagent")
FORBIDDEN = re.compile(r"[<>{}\[\]\\]")


def problem(term: object) -> str | None:
    """Why ``term`` cannot be a key term, or None when it can (said in plain words)."""
    if not isinstance(term, str) or not term.strip():
        return "a key term is a word or a few"
    text = " ".join(term.split())
    if len(text) > LONGEST:
        return f"a key term is at most {LONGEST} characters"
    if len(text.split(" ")) > WORDS:
        return f"a key term is at most {WORDS} words"
    if FORBIDDEN.search(text):
        return "a key term cannot have < > { } [ ] or \\"
    return None


def _name(text: str) -> str:
    """A name as a key term: `home-assistant` is `home assistant`; empty when it cannot
    be one."""
    words = " ".join(FORBIDDEN.sub(" ", text.replace("_", " ").replace("-", " ")).split())
    return words if problem(words) is None else ""


def automatic(config: Config) -> list[str]:
    """The names this home already has: Gary, its agents and its MCP servers, and ``OWN``."""
    names = ["Gary"]
    names += [agent.name for agent in config.agents.values()]
    names += [server.name for server in config.mcp_servers.values() if server.enabled]
    names += OWN
    return _unique(_name(n) for n in names)


def sent(config: Config) -> list[str]:
    """What goes with a clip: his own first, then this home's names, at most ``MOST``."""
    own = [" ".join(t.split()) for t in config.voice.key_terms]
    return _unique([*own, *automatic(config)])[:MOST]


def _unique(terms: object) -> list[str]:
    seen: set[str] = set()
    out = []
    for term in terms:  # type: ignore[attr-defined]
        if term and term.casefold() not in seen:
            seen.add(term.casefold())
            out.append(term)
    return out
