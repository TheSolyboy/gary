"""The ``skill_manage`` tool: the model keeps a procedure it worked out as a skill.

It can create a skill, patch it and add files to its folder, all inside the skills folder of
this Gary home and nowhere else. SKILL.md must stay a valid skill (front matter with a name
that matches the folder and a description) after every change, so a change that would break
it is refused before anything is written.
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any

from gary.agent.events import SkillChanged
from gary.skills.loader import SkillSet, discover, parse_front_matter
from gary.tools.base import Tool, ToolContext, ToolResult

SKILL_MANAGE_TOOL = "skill_manage"
ACTIONS = ("create", "patch", "write_file")
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
MAX_FILE_BYTES = 100_000
MAX_DESCRIPTION = 1024


class Refused(Exception):
    pass


def check_skill_md(text: str, name: str) -> None:
    """Refuse a SKILL.md that would not load as the skill ``name``."""
    if len(text.encode()) > MAX_FILE_BYTES:
        raise Refused(f"SKILL.md is over {MAX_FILE_BYTES // 1000} kB")
    if not text.startswith("---"):
        raise Refused("SKILL.md must start with front matter: ---, name:, description:, ---")
    meta, body = parse_front_matter(text)
    if not meta:
        raise Refused("the front matter of SKILL.md could not be read (close it with ---)")
    if str(meta.get("name") or "").strip() != name:
        raise Refused(f"the front matter must say name: {name} (the skill's folder name)")
    description = meta.get("description")
    if not isinstance(description, str) or not description.strip():
        raise Refused("the front matter must have a description: one line on when to use it")
    if len(description) > MAX_DESCRIPTION:
        raise Refused(f"the description is over {MAX_DESCRIPTION} characters")
    if not body.strip():
        raise Refused("SKILL.md has no instructions after the front matter")


class SkillWriter:
    def __init__(self, skills: SkillSet) -> None:
        self.skills = skills
        # Called after every change with (ctx, change, before, after), where before and after
        # are the file's text (None when it was not there): the runtime writes it to the
        # learning log.
        self.on_change: Any = None

    @property
    def root(self) -> Path:
        return self.skills.root

    def _inside(self, path: Path, folder: Path) -> Path:
        """``path`` resolved, if it stays in ``folder`` (links followed); refused otherwise."""
        resolved = path.resolve()
        if not resolved.is_relative_to(folder.resolve()):
            raise Refused("that path leaves the skill's folder")
        return resolved

    def _folder(self, name: str) -> Path:
        """Where a new skill goes: always ``skills/<name>``. No sub folders: a model given a
        "category" picks a word like "files", and the skill lands where nobody looks."""
        if not NAME.match(name):
            raise Refused("a skill name is lower case letters, digits, '.', '_' or '-'")
        return self._inside(self.root / name, self.root)

    def _existing(self, name: str) -> Path:
        found = {s.name: s for s in discover(self.root)}
        if name not in found:
            raise Refused(f"there is no skill named '{name}' in {self.root}")
        return self._inside(found[name].directory, self.root)

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            message, change, before, after = await asyncio.to_thread(self._change, args)
        except Refused as exc:
            return ToolResult(f"Not saved: {exc}.", True)
        except OSError as exc:
            return ToolResult(f"Not saved: {exc.strerror or exc}.", True)
        self.skills.reload()
        if ctx.store is not None and ctx.session_id:
            ctx.store.add_skill_change(ctx.session_id, change)
        if self.on_change is not None:
            self.on_change(ctx, change, before, after)
        ctx.send(SkillChanged(change["name"], change["action"], change["file"]))
        return ToolResult(message)

    def _change(self, args: dict[str, Any]) -> tuple[str, dict[str, str], str | None, str]:
        action = str(args.get("action"))
        name = str(args.get("name") or "").strip()
        builtin = self.skills.skills.get(name)
        if builtin is not None and builtin.builtin:
            raise Refused(f"'{name}' comes with Gary and can't be changed or shadowed")
        if action == "create":
            content = str(args.get("content") or "")
            if name in {s.name: s for s in discover(self.root)}:
                raise Refused(f"'{name}' exists already; change it with patch")
            folder = self._folder(name)
            target = folder / "SKILL.md"
            if target.exists():
                raise Refused(f"'{name}' exists already; change it with patch")
            check_skill_md(content, name)
            folder.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return (
                f"Created the skill '{name}' in {folder}. skill_view loads it now; new "
                "sessions list it.",
                {"name": name, "action": "create", "file": "SKILL.md"},
                None,
                content,
            )
        folder = self._existing(name)
        relative = str(args.get("file") or "SKILL.md").strip()
        if Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise Refused("give a path inside the skill's folder, such as references/notes.md")
        target = self._inside(folder / relative, folder)
        is_skill_md = target == (folder / "SKILL.md").resolve()
        if action == "patch":
            old, new = str(args.get("old") or ""), str(args.get("new") or "")
            if not old:
                raise Refused("give the exact text to replace in old")
            if not target.is_file():
                raise Refused(f"the skill has no file {relative}")
            text = target.read_text(encoding="utf-8")
            count = text.count(old)
            if count != 1:
                found = "is not in" if not count else f"is {count} times in"
                raise Refused(f"old {found} {relative}; it must match exactly once")
            changed = text.replace(old, new, 1)
            if is_skill_md:
                check_skill_md(changed, name)
            elif len(changed.encode()) > MAX_FILE_BYTES:
                raise Refused(f"{relative} would be over {MAX_FILE_BYTES // 1000} kB")
            target.write_text(changed, encoding="utf-8")
            change = {"name": name, "action": "patch", "file": relative}
            return f"Patched {relative} of '{name}'.", change, text, changed
        if action == "write_file":
            if is_skill_md:
                raise Refused("SKILL.md is changed with patch, not write_file")
            content = str(args.get("content") or "")
            if len(content.encode()) > MAX_FILE_BYTES:
                raise Refused(f"the file is over {MAX_FILE_BYTES // 1000} kB")
            target.parent.mkdir(parents=True, exist_ok=True)
            self._inside(target.parent, folder)
            before = target.read_text(encoding="utf-8") if target.is_file() else None
            target.write_text(content, encoding="utf-8")
            if relative.startswith("scripts/"):
                os.chmod(target, 0o755)
            change = {"name": name, "action": "write_file", "file": relative}
            return f"Wrote {relative} in '{name}'.", change, before, content
        raise Refused(f"unknown action '{action}'")

    def tool(self) -> Tool:
        return Tool(
            name=SKILL_MANAGE_TOOL,
            description=(
                "Save a procedure you worked out as a skill that later sessions load with "
                "skill_view. create: a whole SKILL.md (front matter with name, the same as the "
                "skill name, and description: when to use it; then the steps and pitfalls). "
                "patch: replace one exact text (old, new) in SKILL.md or a file. write_file: "
                "add a file such as references/x.md. Not for facts or one-off details."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "name": {"type": "string", "description": "The skill, like deploy-preview."},
                    "content": {
                        "type": "string",
                        "description": "create: the whole SKILL.md. write_file: the file.",
                    },
                    "file": {
                        "type": "string",
                        "description": "patch and write_file: a path in the skill's folder.",
                    },
                    "old": {"type": "string", "description": "patch: the exact text to replace."},
                    "new": {"type": "string", "description": "patch: what replaces it."},
                },
                "required": ["action", "name"],
                "additionalProperties": False,
            },
            run=self.run,
            summarize=lambda args: " ".join(
                str(v) for v in (args.get("action"), args.get("name"), args.get("file")) if v
            ),
        )
