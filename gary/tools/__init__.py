"""Built-in tools: terminal and background processes, files, file search, web, the task list,
questions to the user, subagents and the scheduled jobs."""

from __future__ import annotations

from gary.agent.delegate import DELEGATE
from gary.tools.base import Tool, ToolContext, ToolRegistry, ToolResult
from gary.tools.clarify import CLARIFY
from gary.tools.files import PATCH_FILE, READ_FILE, WRITE_FILE
from gary.tools.jobs_tool import JOBS
from gary.tools.process import PROCESS
from gary.tools.search import SEARCH_FILES
from gary.tools.send_file import SEND_FILE
from gary.tools.terminal import TERMINAL
from gary.tools.todo import TODO
from gary.tools.vault_tool import VAULT_LIST
from gary.tools.web import WEB_FETCH, WEB_SEARCH

BUILTIN_TOOLS: tuple[Tool, ...] = (
    TERMINAL,
    READ_FILE,
    WRITE_FILE,
    PATCH_FILE,
    SEND_FILE,
    SEARCH_FILES,
    WEB_SEARCH,
    WEB_FETCH,
    TODO,
    PROCESS,
    CLARIFY,
    DELEGATE,
    VAULT_LIST,
    JOBS,
)


def builtin_registry() -> ToolRegistry:
    return ToolRegistry(list(BUILTIN_TOOLS))


__all__ = ["BUILTIN_TOOLS", "Tool", "ToolContext", "ToolRegistry", "ToolResult", "builtin_registry"]
