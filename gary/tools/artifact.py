"""The ``artifact`` tool: one tool, the action in an enum (create, update, list, read).

Create and update answer with the id, the version and one line, never the content: the owner
sees it in the panel, and the model already has what it wrote. ``read`` gives the content back
as data (an untrusted block), since an artifact can hold text from a web page or a file.
The built-in skill gary/skills/builtin/artifacts/SKILL.md says when to make one.
"""

from __future__ import annotations

from typing import Any

from gary.artifacts import (
    KINDS,
    ArtifactError,
    ArtifactStore,
    event,
    excerpt,
    summary_line,
)
from gary.tools.base import Tool, ToolContext, ToolResult

ARTIFACT_TOOL = "artifact"
ACTIONS = ("create", "update", "list", "read")
LIST_LIMIT = 20


def _store(ctx: ToolContext) -> ArtifactStore | None:
    store = getattr(ctx, "store", None)
    return ArtifactStore(store.conn) if store is not None else None


def _agent(ctx: ToolContext) -> str:
    agent = getattr(ctx, "agent", None)
    return str(getattr(agent, "agent_id", None) or "gary")


async def run_artifact(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = _store(ctx)
    if store is None:
        return ToolResult("Artifacts are not available here.", is_error=True)
    action = str(args.get("action") or "")
    try:
        if action == "create":
            made = store.create(
                title=args.get("title", ""),
                kind=args.get("kind", ""),
                language=args.get("language", ""),
                content=str(args.get("content") or ""),
                session_id=ctx.session_id or None,
                agent=_agent(ctx),
            )
            return ToolResult(
                f"Created artifact {summary_line(made)}. The owner sees it in the panel next to "
                "the chat; don't paste the content into your answer.",
                artifact=event(made, "create", str(args.get("content") or "")),
            )
        if action == "update":
            artifact_id = str(args.get("id") or "")
            if not artifact_id:
                return ToolResult("update needs the artifact's id.", is_error=True)
            changed = store.update(
                artifact_id,
                content=args.get("content") if "content" in args else None,
                edits=args.get("edits") if "edits" in args else None,
                title=args.get("title") if args.get("title") else None,
            )
            return ToolResult(
                f"Updated artifact {summary_line(changed)}. The panel shows the new version.",
                artifact=event(changed, "update", store.content(changed.id)[1]),
            )
        if action == "list":
            found = store.list(query=str(args.get("query") or ""), limit=LIST_LIMIT)
            if not found:
                return ToolResult("No artifacts found.")
            lines = [f"- {summary_line(a)}" for a in found]
            return ToolResult("\n".join(lines))
        if action == "read":
            artifact_id = str(args.get("id") or "")
            if not artifact_id:
                return ToolResult("read needs the artifact's id.", is_error=True)
            version = args.get("version")
            if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
                return ToolResult("version must be a whole number.", is_error=True)
            artifact = store.get(artifact_id)
            number, content = store.content(artifact_id, version)
            head = (
                f"Artifact {artifact.id}, version {number} of {artifact.version}: "
                f'"{artifact.title}" ({artifact.kind}'
                + (f", {artifact.language}" if artifact.language else "")
                + ")\n\n"
            )
            return ToolResult(head + content, source=f"artifact {artifact.id} v{number}")
    except ArtifactError as exc:
        return ToolResult(str(exc), is_error=True)
    return ToolResult(f"Unknown action {action}. Use one of: {', '.join(ACTIONS)}.", True)


def summarize(args: dict[str, Any]) -> str:
    action = str(args.get("action") or "")
    if action == "create":
        what = args.get("language") or args.get("kind") or ""
        return f"create {what}: {args.get('title', '')}".strip()
    if action == "update":
        how = f"{len(args['edits'])} edits" if isinstance(args.get("edits"), list) else "rewrite"
        return f"update {args.get('id', '')} ({how})"
    if action == "read":
        version = f" v{args['version']}" if args.get("version") else ""
        return f"read {args.get('id', '')}{version}"
    if action == "list":
        return f"list {args.get('query', '')}".strip()
    return action


ARTIFACT = Tool(
    name=ARTIFACT_TOOL,
    description=(
        "Make or change an artifact: a page, app, SVG, document or code file the owner keeps, "
        "shown in a panel next to the chat. create (title, kind, language for code, content); "
        "update (id, full content or edits old->new) makes a new version; list; read. Read the "
        "artifacts skill first."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "id": {"type": "string", "description": "update, read: the artifact's id"},
            "title": {"type": "string", "description": "create; update renames"},
            "kind": {"type": "string", "enum": list(KINDS)},
            "language": {"type": "string", "description": "code: python, bash, typescript..."},
            "content": {"type": "string", "description": "create; update: the whole new text"},
            "edits": {
                "type": "array",
                "description": "update: exact, unique replacements in the current version",
                "items": {
                    "type": "object",
                    "properties": {"old": {"type": "string"}, "new": {"type": "string"}},
                    "required": ["old", "new"],
                },
            },
            "query": {"type": "string", "description": "list: words in the title or content"},
            "version": {"type": "integer", "description": "read: an older version"},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
    run=run_artifact,
    summarize=summarize,
    read_only=lambda args: args.get("action") in ("list", "read"),
)

__all__ = ["ARTIFACT", "ARTIFACT_TOOL", "excerpt"]
