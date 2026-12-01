"""``vault_list``: the names of the Vault's items, never a value."""

from __future__ import annotations

import json
from typing import Any

from gary.tools.base import Tool, ToolContext, ToolResult


async def _vault_list(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from gary.vault.use import vault_enabled

    vault = getattr(getattr(ctx, "agent", None), "vault", None)
    if vault is None or not vault_enabled(ctx):
        return ToolResult("The Vault is off or isn't available here.", is_error=True)
    status = vault.status()
    if status["state"] == "absent":
        return ToolResult("The Vault isn't set up. The owner can set it up in the app.")
    items = [item.for_model() for item in vault.items()]
    wanted = str(args.get("type") or "")
    if wanted:
        items = [i for i in items if i["type"] == wanted]
    head = f"The Vault is {status['state']}. {len(items)} items."
    if not items:
        return ToolResult(head)
    return ToolResult(head + "\n" + json.dumps(items, ensure_ascii=False, indent=1))


VAULT_LIST = Tool(
    name="vault_list",
    description=(
        "List the owner's Vault items by name (logins, cards, secrets): name, type, website, "
        "the first letters of a username, a card's last four digits. Never a value. Use a "
        "secret's name in terminal's secrets."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": ["login", "card", "secret"]},
        },
        "required": [],
        "additionalProperties": False,
    },
    run=_vault_list,
    summarize=lambda args: str(args.get("type") or "all"),
    read_only=True,
)
