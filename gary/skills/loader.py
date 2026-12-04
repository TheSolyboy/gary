"""Skills in the same layout Hermes Agent uses, so existing skills can be copied straight in.

A skill is a directory with a ``SKILL.md``: YAML front matter with at least ``name`` and
``description``, then the instructions. Other files in the directory (templates, references,
scripts) belong to the skill. Skills live in ``~/.gary/skills/``, directly or one category
directory down.

Only the name and one line of description go into the system prompt. The model reads the rest
with the ``skill_view`` tool when it needs it; the name and parameters of that tool match
Hermes, because skills refer to it in their own text.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from gary.sandbox import readable, refuse
from gary.tools.base import Tool, ToolContext, ToolResult, in_thread, truncate

MAX_DEPTH = 3  # skills/<category>/<skill>/SKILL.md, with one level to spare
DESCRIPTION_CHARS = 200
MAX_LISTED_FILES = 60
_SKIP = frozenset({".git", "node_modules", "__pycache__", ".venv"})
_PLATFORM = {"linux": "linux", "darwin": "macos", "win32": "windows"}


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    directory: Path
    builtin: bool = False  # shipped with Gary (gary/skills/builtin), not in the owner's folder
    requires: str = ""  # a tool name: the skill is listed only while that tool is there

    @property
    def file(self) -> Path:
        return self.directory / "SKILL.md"


_ESCAPES = {"n": "\n", "t": "\t"}


def _scalar(value: str) -> str:
    """One YAML value as text: quoted (anything after the closing quote is a comment) or plain."""
    value = value.strip()
    quote = value[:1]
    if quote in ("'", '"'):
        out: list[str] = []
        index = 1
        while index < len(value):
            char = value[index]
            following = value[index + 1 : index + 2]
            if quote == "'" and char == "'" and following == "'":
                out.append("'")
                index += 2
            elif quote == '"' and char == "\\" and following:
                out.append(_ESCAPES.get(following, following))
                index += 2
            elif char == quote:
                break
            else:
                out.append(char)
                index += 1
        return "".join(out)
    if " #" in value:  # a trailing comment on an unquoted value
        value = value.split(" #", 1)[0].rstrip()
    return value


def parse_front_matter(text: str) -> tuple[dict[str, Any], str]:
    """The front matter as a dict, and the body after it.

    This reads the subset of YAML that skill files use: ``key: value`` at the top level, quoted
    values, block scalars (``>`` and ``|``), values continued on indented lines, and lists
    written inline or with dashes. Nested maps are skipped.
    """
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, text
    body = "\n".join(lines[end + 1 :]).lstrip("\n")

    data: dict[str, Any] = {}
    index = 1
    while index < end:
        line = lines[index]
        index += 1
        if not line.strip() or line.lstrip().startswith("#") or line[0] in " \t-":
            continue
        key, sep, rest = line.partition(":")
        if not sep:
            continue
        key, rest = key.strip(), rest.strip()

        block: list[str] = []
        while index < end and (not lines[index].strip() or lines[index][0] in " \t"):
            block.append(lines[index])
            index += 1
        indented = [b.strip() for b in block if b.strip()]

        if rest[:1] in (">", "|"):
            joiner = " " if rest[0] == ">" else "\n"
            data[key] = joiner.join(indented)
        elif rest.startswith("[") and rest.endswith("]"):
            data[key] = [_scalar(item) for item in rest[1:-1].split(",") if item.strip()]
        elif not rest and indented and all(item.startswith("- ") for item in indented):
            data[key] = [_scalar(item[2:]) for item in indented]
        elif not rest and indented and ":" in indented[0]:
            continue  # a nested map, such as metadata
        else:
            data[key] = _scalar(" ".join([rest, *indented]) if indented else rest)
    return data, body


def _first_line(body: str) -> str:
    for line in body.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return ""


def _shorten(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= DESCRIPTION_CHARS:
        return text
    return text[: DESCRIPTION_CHARS - 3].rstrip() + "..."


def _runs_here(platforms: Any) -> bool:
    if not platforms:
        return True
    wanted = {str(p).lower() for p in (platforms if isinstance(platforms, list) else [platforms])}
    return _PLATFORM.get(sys.platform, sys.platform) in wanted


def own_file(path: Path, folder: Path) -> bool:
    """Whether ``path`` is a regular file that really is in ``folder`` (links followed) and
    not one of Gary's protected files: a SKILL.md may not be a link out of its skill."""
    try:
        inside = path.resolve().is_relative_to(folder.resolve())
    except OSError:
        return False
    return inside and readable(path)


def discover(root: Path) -> list[Skill]:
    """Every skill under ``root``, sorted by name. Of two with one name, the first path wins."""
    found: dict[str, Skill] = {}
    if not root.is_dir():
        return []
    for directory, subdirs, files in os.walk(root):
        depth = len(Path(directory).relative_to(root).parts)
        subdirs[:] = sorted(d for d in subdirs if d not in _SKIP and not d.startswith("."))
        if "SKILL.md" in files:
            subdirs[:] = []  # a skill's own folders are its files, not more skills
            path = Path(directory)
            if not own_file(path / "SKILL.md", path):
                continue
            try:
                meta, body = parse_front_matter((path / "SKILL.md").read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
            if not _runs_here(meta.get("platforms")):
                continue
            name = str(meta.get("name") or path.name).strip()
            description = meta.get("description")
            description = description if isinstance(description, str) else ""
            requires = meta.get("requires")
            found.setdefault(
                name,
                Skill(
                    name,
                    _shorten(description or _first_line(body)),
                    path,
                    requires=requires if isinstance(requires, str) else "",
                ),
            )
        elif depth >= MAX_DEPTH:
            subdirs[:] = []
    return sorted(found.values(), key=lambda skill: skill.name.lower())


# Skills that come with Gary: how to use its own tools (the computer, the Vault, artifacts).
# They win over an owner's skill of the same name, and skill_manage can't change them, so a
# persuaded agent can't rewrite the rules for its own security tools.
BUILTIN_ROOT = Path(__file__).with_name("builtin")


def builtin_skills() -> list[Skill]:
    return [replace(skill, builtin=True) for skill in discover(BUILTIN_ROOT)]


class SkillSet:
    def __init__(self, root: Path) -> None:
        self.root = root
        # which tools are there now: a built-in skill that needs a missing tool isn't listed
        self.has_tool: Callable[[str], bool] = lambda name: False
        self.skills = self.scan()

    def scan(self) -> dict[str, Skill]:
        found = {skill.name: skill for skill in discover(self.root)}
        for skill in builtin_skills():
            found[skill.name] = skill
        return dict(sorted(found.items(), key=lambda item: item[0].lower()))

    def reload(self) -> None:
        """Read the folder again (after a skill was changed or undone)."""
        self.skills = self.scan()

    def listed(self) -> list[Skill]:
        return [s for s in self.skills.values() if not s.requires or self.has_tool(s.requires)]

    def prompt_section(self) -> str:
        listed = self.listed()
        if not listed:
            return ""
        lines = [f"- {skill.name}: {skill.description}" for skill in listed]
        return (
            "## Skills\n"
            "A skill is a set of instructions for one kind of task. When a task matches one, "
            "load it with skill_view before you start, and follow it.\n" + "\n".join(lines)
        )

    def _files(self, skill: Skill) -> list[str]:
        files: list[str] = []
        for directory, subdirs, names in os.walk(skill.directory):
            subdirs[:] = sorted(d for d in subdirs if d not in _SKIP)
            for name in sorted(names):
                relative = (Path(directory) / name).relative_to(skill.directory).as_posix()
                if relative != "SKILL.md":
                    files.append(relative)
        return files

    def view(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        name = str(args["name"]).strip()
        skill = self.skills.get(name)
        if skill is None:
            # Skills can be added while Gary runs; look again before giving up.
            self.skills = self.scan()
            skill = self.skills.get(name)
        if skill is None:
            known = ", ".join(self.skills) or "none"
            return ToolResult(f"There is no skill named '{name}'. Skills: {known}.", is_error=True)

        wanted = args.get("file_path")
        if wanted:
            target = (skill.directory / str(wanted)).resolve()
            if not target.is_relative_to(skill.directory.resolve()) or not target.is_file():
                return ToolResult(f"Skill '{name}' has no file '{wanted}'.", is_error=True)
            if problem := refuse(target, ctx, write=False):
                return ToolResult(problem, is_error=True)
            try:
                return ToolResult(truncate(target.read_text(encoding="utf-8", errors="replace")))
            except OSError as exc:
                return ToolResult(f"Could not read {wanted}: {exc.strerror or exc}", is_error=True)

        if not own_file(skill.file, skill.directory) or refuse(skill.file, ctx, write=False):
            return ToolResult(f"Skill '{name}' has no SKILL.md of its own.", is_error=True)
        try:
            text = skill.file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return ToolResult(f"Could not read the skill: {exc.strerror or exc}", is_error=True)
        _, body = parse_front_matter(text)
        files = self._files(skill)
        footer = [f"\n\n[Skill directory: {skill.directory}]"]
        if files:
            listed = files[:MAX_LISTED_FILES]
            more = f" and {len(files) - len(listed)} more" if len(files) > len(listed) else ""
            footer.append(
                "[Files in this skill, readable with skill_view(name, file_path): "
                + ", ".join(listed)
                + more
                + "]"
            )
        return ToolResult(truncate(body.rstrip()) + "\n".join(footer))

    def gary_tools(self) -> list[Tool]:
        return [
            Tool(
                name="skill_view",
                description=(
                    "Load a skill: returns its full instructions and the files that come with "
                    "it. Give file_path to read one of those files."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "The skill's name."},
                        "file_path": {
                            "type": "string",
                            "description": "A file inside the skill, relative to its directory.",
                        },
                    },
                    "required": ["name"],
                    "additionalProperties": False,
                },
                run=in_thread(self.view),
                summarize=lambda args: " ".join(
                    str(v) for v in (args.get("name"), args.get("file_path")) if v
                ),
                read_only=True,
            )
        ]
