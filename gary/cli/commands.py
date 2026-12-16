"""The slash commands of the chat, and what the menu shows while one is being typed.

Everything here is plain data and functions, with no terminal in sight, so the filtering and
the model list can be tested without one. ``prompt.py`` draws the rows; ``chat.py`` runs the
commands.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from gary.config import EFFORTS
from gary.providers.catalog import (  # noqa: F401  used by the chat and the tests
    ANTHROPIC_MODELS,
    KEY,
    MISSING,
    NO_KEY,
    SUBSCRIPTION,
    ModelGroup,
    access,
    model_groups,
)
from gary.store import Session
from gary.strings import t

MODEL, SESSION, EFFORT, AGENT = "model", "session", "effort", "agent"


@dataclass(frozen=True)
class Command:
    name: str
    aliases: tuple[str, ...]
    about: str  # key in gary.strings
    argument: str = ""  # key in gary.strings, shown after the name
    picks: str = ""  # MODEL or SESSION when the argument is chosen from a list

    @property
    def names(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


COMMANDS = (
    Command("/help", (), "cmd.help"),
    Command("/new", (), "cmd.new"),
    Command("/model", (), "cmd.model", "cmd.arg_model", MODEL),
    Command("/smart", (), "cmd.smart", "cmd.arg_message"),
    Command("/fast", (), "cmd.fast", "cmd.arg_message"),
    Command("/effort", ("/reasoning",), "cmd.effort", "cmd.arg_effort", EFFORT),
    Command("/agent", ("/agents",), "cmd.agent", "cmd.arg_agent", AGENT),
    Command("/resume", (), "cmd.resume", "cmd.arg_session", SESSION),
    Command("/compress", (), "cmd.compress"),
    Command("/usage", (), "cmd.usage"),
    Command("/sessions", (), "cmd.sessions"),
    Command("/memory-view", ("/memory",), "cmd.memory_view"),
    Command("/processes", ("/ps",), "cmd.processes", "cmd.arg_processes"),
    Command("/trust", (), "cmd.trust"),
    Command("/vault", (), "cmd.vault", "cmd.arg_vault"),
    Command("/computer", (), "cmd.computer", "cmd.arg_computer"),
    Command("/artifacts", (), "cmd.artifacts"),
    Command("/exit", ("/quit",), "cmd.quit"),
)


def matches(typed: str) -> list[Command]:
    """The commands a typed start fits. Aliases count too."""
    typed = typed.lower()
    return [c for c in COMMANDS if any(name.startswith(typed) for name in c.names)]


def find(typed: str) -> Command | None:
    """The command a word stands for: its exact name, or else the first one it is a start of."""
    typed = typed.lower()
    for command in COMMANDS:
        if typed in command.names:
            return command
    found = matches(typed) if len(typed) > 1 else []
    return found[0] if found else None


def help_text() -> str:
    lines = []
    for command in COMMANDS:
        argument = t(command.argument) if command.argument else ""
        lines.append(f"{(command.name + ' ' + argument).ljust(17)}{t(command.about)}")
    return "\n".join(lines)


# the menu ----------------------------------------------------------------------------------------

COMMAND, HEADING = "command", "heading"


@dataclass(frozen=True)
class Row:
    """One line of the menu under the prompt."""

    kind: str  # COMMAND, MODEL, EFFORT, AGENT, SESSION or HEADING
    label: str
    text: str = ""  # what the input becomes when the row is chosen
    hint: str = ""  # the argument of a command
    about: str = ""
    aside: str = ""  # to the right: an alias, or when a session was last used
    typed: int = 0  # how much of the label, from its start, is what was typed
    opens: bool = False  # choosing it opens a list instead of running at once
    current: bool = False
    access: str = ""  # on headings

    @property
    def selectable(self) -> bool:
        return self.kind != HEADING


@dataclass
class MenuContext:
    """What the menu needs to know about the chat it sits in."""

    groups: list[ModelGroup] = field(default_factory=list)
    sessions: list[Session] = field(default_factory=list)
    model: str = ""  # the model in use, as provider/model
    session_id: str = ""
    effort: str = ""  # the session's own choice, or "" when it follows the config
    config_effort: str = ""  # what the config says, or "" for the model's default
    agents: list[tuple[str, str, str]] = field(default_factory=list)  # (id, name, model)
    agent: str = ""  # the id of the agent this session belongs to
    auto: bool = False  # the chat is in Auto (docs/design/auto.md)
    auto_about: str = ""  # what Auto runs on, for its row ("haiku-5-5, hands over to opus-5-5")


def _fits(words: list[str], *haystack: str) -> bool:
    text = " ".join(haystack).lower()
    return all(word in text for word in words)


def menu_kind(text: str) -> str:
    """Which list belongs under what is typed: COMMAND, MODEL, EFFORT, SESSION, or "" for none."""
    if not text.startswith("/"):
        return ""
    head, space, _ = text.partition(" ")
    if not space:
        return COMMAND
    command = find(head)
    return command.picks if command else ""


def menu(text: str, context: MenuContext) -> list[Row]:
    """The rows to show for what is typed so far. Empty when nothing fits, or when
    ``menu_kind`` says there is no list for it."""
    if not text.startswith("/"):
        return []
    head, space, argument = text.partition(" ")
    if not space:
        rows = []
        for command in matches(head):
            name = next(n for n in command.names if n.startswith(head.lower()))
            rows.append(
                Row(
                    COMMAND,
                    command.name,
                    text=command.name + (" " if command.picks else ""),
                    hint=t(command.argument) if command.argument else "",
                    about=t(command.about),
                    aside=command.aliases[0] if command.aliases else "",
                    typed=len(head) if name == command.name else 0,
                    opens=bool(command.picks),
                )
            )
        return rows

    command = find(head)
    words = argument.lower().split()
    if command is None or not command.picks:
        return []
    if command.picks == MODEL:
        rows = []
        if context.auto_about and _fits(words, "auto", context.auto_about):
            rows.append(
                Row(
                    MODEL,
                    "auto",
                    text=f"{command.name} auto",
                    about=context.auto_about,
                    current=context.auto,
                )
            )
        for group in context.groups:
            found = [m for m in group.models if _fits(words, group.provider, m)]
            if not found:
                continue
            rows.append(Row(HEADING, group.provider, access=group.access))
            for model in found:
                spec = f"{group.provider}/{model}"
                rows.append(
                    Row(
                        MODEL,
                        model,
                        text=f"{command.name} {spec}",
                        current=spec == context.model and not context.auto,
                    )
                )
        return rows
    if command.picks == EFFORT:
        return effort_rows(command.name, words, context)
    if command.picks == AGENT:
        return [
            Row(
                AGENT,
                name,
                text=f"{command.name} {agent_id}",
                about=model.partition("/")[2] or model,
                current=agent_id == context.agent,
            )
            for agent_id, name, model in context.agents
            if _fits(words, agent_id, name, model)
        ]
    rows = []
    for session in context.sessions:
        if not _fits(words, session.id, session.title or ""):
            continue
        rows.append(
            Row(
                SESSION,
                session.id[-4:],
                text=f"{command.name} {session.id}",
                about=session.title or t("sessions.untitled"),
                aside=datetime.fromtimestamp(session.updated_at).strftime("%d.%m %H:%M"),
                current=session.id == context.session_id,
            )
        )
    return rows


def effort_rows(name: str, words: list[str], context: MenuContext) -> list[Row]:
    """The effort levels, with "default" first: back to what the config (or the model) says."""
    default_about = (
        t("effort.from_config", effort=context.config_effort)
        if context.config_effort
        else t("effort.model_default")
    )
    choices = [("default", default_about, not context.effort)]
    choices += [(level, t(f"effort.{level}"), context.effort == level) for level in EFFORTS]
    return [
        Row(EFFORT, level, text=f"{name} {level}", about=about, current=current)
        for level, about, current in choices
        if _fits(words, level, about)
    ]


def first_choice(rows: list[Row]) -> int:
    """Where the cursor starts: on what is in use now, or else on the first row that can be
    chosen. -1 when there is nothing to choose."""
    for index, row in enumerate(rows):
        if row.current and row.kind in (MODEL, EFFORT, AGENT):
            return index
    return next((index for index, row in enumerate(rows) if row.selectable), -1)


def step(rows: list[Row], index: int, by: int) -> int:
    """The row ``by`` steps from ``index``, passing over headings and wrapping at the ends."""
    choices = [i for i, row in enumerate(rows) if row.selectable]
    if not choices:
        return -1
    if index not in choices:
        return choices[0] if by > 0 else choices[-1]
    return choices[(choices.index(index) + by) % len(choices)]
