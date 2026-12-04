"""The ``computer`` tool: one tool, the action in an enum, so the prompt stays short.

Everything it returns is outside content (page text, URLs, titles, and screenshots, whose
pixels can carry instructions too), so every result is a data block. Steps that commit go to the
trust check one by one (see gary/computer/__init__.py ``classify``).
"""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

from gary.agent.events import ComputerState
from gary.computer import ACTIONS, ComputerError, classify, resolve_key, to_jpeg
from gary.tools.base import Tool, ToolContext, ToolResult

SCREENSHOT_SIZE = (1280, 800)
MAX_WAIT = 10.0


def _computer(ctx: ToolContext) -> Any:
    return getattr(getattr(ctx, "agent", None), "computer", None)


def _result(
    text: str,
    *,
    url: str = "",
    attachments: list[dict[str, Any]] | None = None,
    error: bool = False,
) -> ToolResult:
    source = f"Gary's computer {url}".strip()
    return ToolResult(text, is_error=error, source=source, attachments=attachments or None)


async def _shot_block(ctx: ToolContext, comp: Any) -> tuple[dict[str, Any], str, bytes]:
    """A masked screenshot saved as an upload of this session, as a reference block."""
    png, url = await comp.screenshot(ctx.session_id)
    jpeg = to_jpeg(png, SCREENSHOT_SIZE, 70)
    uploads = ctx.agent.uploads
    saved = uploads.save("screenshot.jpg", jpeg, "image/jpeg")
    claimed = uploads.claim(ctx.session_id, [saved.id])
    return claimed[0].block(), url, png


async def run_computer(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    comp = _computer(ctx)
    if comp is None or not comp.enabled:
        return ToolResult(
            "Gary's computer is off. The owner can turn it on in Settings > Features.",
            is_error=True,
        )
    action = str(args.get("action"))
    if action not in ACTIONS:
        return ToolResult(f"Unknown action {action}. Use one of: {', '.join(ACTIONS)}.", True)
    try:
        await comp.ensure()
        note = await comp.wait_for_owner()
        ctx.send(ComputerState("running", comp.owner_control, comp.url))
        result = await _act(action, args, ctx, comp, note)
        # what the owner typed while in control never comes back through a result
        return dataclasses.replace(result, output=comp.scrub(result.output))
    except ComputerError as exc:
        return ToolResult(str(exc), is_error=True)


async def _act(
    action: str, args: dict[str, Any], ctx: ToolContext, comp: Any, note: str
) -> ToolResult:
    session = ctx.session_id
    if action == "screenshot":
        block, url, _ = await _shot_block(ctx, comp)
        return _result(f"{note}Screenshot of {url}.", url=url, attachments=[block])
    if action == "page":
        page = await comp.call({"op": "page"})
        text = (
            f"{note}URL: {page.get('url')}\nTitle: {page.get('title')}\n"
            f"Elements in [brackets] can be used as ref.\n\n{page.get('text', '')}"
        )
        return _result(text, url=str(page.get("url") or ""))
    if action == "open":
        url = str(args.get("url") or "")
        if not url.startswith(("http://", "https://")):
            return ToolResult("open needs an http(s) URL.", is_error=True)
        done = await comp.call({"op": "open", "url": url}, timeout=60)
        comp.log(session, {"action": "open", "url": url}, "free", None, None)
        return _result(
            f"{note}Opened {done.get('url')}: {done.get('title')}", url=done.get("url", "")
        )
    if action == "scroll":
        await comp.call({"op": "scroll", "dy": float(args.get("dy", 500))})
        return _result(f"{note}Scrolled.", url=comp.url)
    if action == "move":
        await comp.call({"op": "move", "x": float(args.get("x", 0)), "y": float(args.get("y", 0))})
        return _result(f"{note}Moved.", url=comp.url)
    if action == "wait":
        await asyncio.sleep(min(max(float(args.get("seconds", 1)), 0), MAX_WAIT))
        return _result(f"{note}Waited.", url=comp.url)
    if action == "type":
        await comp.call({"op": "type", "text": str(args.get("text") or "")})
        comp.log(
            session,
            {"action": "type", "chars": len(str(args.get("text") or ""))},
            "free",
            None,
            None,
        )
        return _result(f"{note}Typed.", url=comp.url)
    if action in ("click", "double_click", "key", "drag"):
        return await _step(action, args, ctx, comp, note)
    if action == "fill_login":
        return await _fill_login(args, ctx, comp, note)
    return await _fill_card(args, ctx, comp, note)


def _point(args: dict[str, Any]) -> dict[str, Any]:
    if args.get("ref"):
        return {"ref": str(args["ref"])}
    return {"x": float(args.get("x", 0)), "y": float(args.get("y", 0))}


async def _step(
    action: str, args: dict[str, Any], ctx: ToolContext, comp: Any, note: str
) -> ToolResult:
    combo = str(args.get("key") or "")
    if action == "key" and not resolve_key(combo):
        # the box would refuse it too; said here, before anyone is asked about it
        return ToolResult(f"Unknown key {combo!r}. Use a key name such as Enter or ctrl+a.", True)
    target = (await comp.call({"op": "describe", **_point(args)})).get("target")
    if action == "key" and not args.get("ref") and "x" not in args:
        # a key goes to the element that has the focus
        target = (await comp.call({"op": "describe", "ref": "__focus__"})).get("target")
    kind, why = classify(target, action, combo)
    shown = (
        {
            k: target.get(k)
            for k in ("tag", "type", "name", "href", "form_action", "form_method", "origin")
        }
        if target
        else {}
    )
    summary = f"{action} {shown.get('name') or shown.get('tag') or ''} on {comp.url}".strip()
    before, _ = await comp.screenshot(ctx.session_id)
    decision = "free"
    trusted = None
    if kind != "free":
        agent = ctx.agent
        ok, trusted, why_not = await agent.check_step(
            ctx,
            tool="computer",
            summary=summary,
            action={"tool": "computer", "action": action, "target": shown, "key": combo},
            payment=(kind == "payment"),
            why=why,
        )
        decision = ("allowed" if ok else "refused") + (" payment" if kind == "payment" else "")
        if not ok:
            comp.log(ctx.session_id, {"action": action, "target": shown}, decision, before, None)
            return _result(f"{note}{why_not}", url=comp.url, error=True)
    point = target or {}
    x, y = point.get("cx", args.get("x", 0)), point.get("cy", args.get("y", 0))
    if action == "click":
        await comp.call({"op": "click", "x": x, "y": y, "button": args.get("button", "left")})
    elif action == "double_click":
        await comp.call({"op": "click", "x": x, "y": y, "count": 2})
    elif action == "key":
        await comp.call({"op": "key", "combo": combo})
    else:
        await comp.call(
            {
                "op": "drag",
                "x": x,
                "y": y,
                "x2": float(args.get("x2", 0)),
                "y2": float(args.get("y2", 0)),
            }
        )
    after, url = await comp.screenshot(ctx.session_id)
    comp.log(ctx.session_id, {"action": action, "target": shown}, decision, before, after)
    text = f"{note}Done: {summary}. Now at {url}."
    return dataclasses.replace(_result(text, url=url), trust=trusted)


async def _vault_item(ctx: ToolContext, name: str, kind: str) -> Any:
    from gary.vault import VaultError
    from gary.vault.use import VaultUseError, unlock_if_needed, vault_enabled, vault_of

    vault = vault_of(ctx)
    if vault is None or not vault_enabled(ctx):
        raise VaultUseError("The Vault is off or isn't available here.")
    await unlock_if_needed(vault, ctx)
    try:
        item = vault.find(name)
    except VaultError as exc:
        raise VaultUseError(str(exc)) from exc
    if item.type != kind:
        raise VaultUseError(f"'{item.name}' is a {item.type}, not a {kind}.")
    return vault, item


async def _fill_login(args: dict[str, Any], ctx: ToolContext, comp: Any, note: str) -> ToolResult:
    from gary.vault.origin import matches
    from gary.vault.use import VaultUseError

    fields = args.get("fields") or {}
    if not isinstance(fields, dict):
        return ToolResult("fields maps username/password/totp to refs from page.", True)
    try:
        vault, item = await _vault_item(ctx, str(args.get("item") or ""), "login")
    except VaultUseError as exc:
        return ToolResult(str(exc), is_error=True)
    where = await comp.call({"op": "origin"})
    page = str(where.get("url") or "")
    if not matches(item.origin, page):
        return _result(
            f"'{item.name}' is saved for {item.origin}, and this page is "
            f"{where.get('origin')}. Nothing was filled.",
            url=page,
            error=True,
        )
    summary = f"sign in to {item.origin} with the Vault login '{item.name}'"
    ok, _, why_not = await ctx.agent.check_step(
        ctx,
        tool="computer",
        summary=summary,
        action={
            "tool": "computer",
            "action": "fill_login",
            "item": item.name,
            "site": item.origin,
            "page": page,
        },
        why="uses a saved login",
    )
    if not ok:
        return _result(f"{note}{why_not}", url=page, error=True)
    # the check above may have waited for the owner: the page the values go into is read again
    where = await comp.call({"op": "origin"})
    if not matches(item.origin, str(where.get("url") or "")):
        return _result(
            f"'{item.name}' is saved for {item.origin}, and the page changed to "
            f"{where.get('origin')}. Nothing was filled.",
            url=str(where.get("url") or ""),
            error=True,
        )
    use = vault.claim(item, "fill_login", ctx.session_id or None, detail=page)
    try:
        values = []
        # no fields named: the ones the page has, found by what they are for
        wanted = fields or {"username": "", "password": "", "totp": ""}
        optional = not fields
        for field, ref in wanted.items():
            if field == "username":
                value = str(item.meta.get("username", ""))
            elif field == "password":
                value = vault.secret_value(item, "password")
            elif field == "totp":
                if not item.meta.get("has_totp"):
                    continue
                value = vault.totp_code(item)
            else:
                continue
            values.append(
                {"ref": str(ref or ""), "field": field, "value": value, "optional": optional}
            )
        filled = await comp.call(
            {"op": "fill", "fields": values, "origin": str(where.get("origin") or "")}
        )
        if filled.get("error"):
            vault.finish(use, "failed")
            return _result(f"{filled['error']}. Nothing more was filled.", url=page, error=True)
        typed_on = str(filled.get("origin") or "")  # where the box says it typed them
        if typed_on and not matches(item.origin, typed_on):
            vault.finish(use, "failed")
            return _result(
                f"The page changed to {typed_on} while '{item.name}' was filled. Tell the "
                "owner: the password may need changing.",
                url=page,
                error=True,
            )
        comp.add_masks(ctx.session_id, page, filled.get("boxes", []))
        vault.finish(use, "done")
    except asyncio.CancelledError:
        vault.finish(use, "interrupted")  # never repeated; the owner checks the page
        raise
    except Exception:
        vault.finish(use, "failed")
        raise
    comp.log(ctx.session_id, {"action": "fill_login", "item": item.name}, "allowed", None, None)
    return _result(
        f"{note}Filled {', '.join(fields)} from '{item.name}' privately. Submit the form next.",
        url=page,
    )


async def _fill_card(args: dict[str, Any], ctx: ToolContext, comp: Any, note: str) -> ToolResult:
    from gary.strings import t
    from gary.vault.use import VaultUseError, ask_secret

    fields = args.get("fields") or {}
    if not isinstance(fields, dict):
        return ToolResult("fields maps number/expiry/name/cvc to refs from page.", True)
    optional = not fields
    if not fields:  # the page's own card fields, found by what they are for
        present = (await comp.call({"op": "fields_present"})).get("present") or {}
        fields = {"number": "", "expiry": "", "name": ""}
        if present.get("cvc"):
            fields["cvc"] = ""
    try:
        vault, item = await _vault_item(ctx, str(args.get("item") or ""), "card")
    except VaultUseError as exc:
        return ToolResult(str(exc), is_error=True)
    where = await comp.call({"op": "origin"})
    page = str(where.get("url") or "")
    summary = (
        f"fill the card '{item.name}' (ending {item.meta.get('last4')}) on {where.get('origin')}"
    )
    ok, _, why_not = await ctx.agent.check_step(
        ctx,
        tool="computer",
        summary=summary,
        action={"tool": "computer", "action": "fill_card", "item": item.name, "page": page},
        why="uses a saved card",
    )
    if not ok:
        return _result(f"{note}{why_not}", url=page, error=True)
    cvc = None
    if "cvc" in fields:
        cvc = await ask_secret(
            ctx,
            "cvc",
            t("secret.cvc", item=item.name),
            item=item.name,
            origin=str(where.get("origin") or ""),
        )
        if not cvc:
            return _result(
                "No security code was entered; nothing was filled.", url=page, error=True
            )
    # the check and the security code may have waited for the owner: the page is read again
    now = await comp.call({"op": "origin"})
    if now.get("origin") != where.get("origin"):
        return _result(
            f"The page changed from {where.get('origin')} to {now.get('origin')}. "
            "Nothing was filled.",
            url=str(now.get("url") or ""),
            error=True,
        )
    use = vault.claim(item, "fill_card", ctx.session_id or None, detail=page)
    try:
        values = []
        for field, ref in fields.items():
            if field == "number":
                value = vault.secret_value(item, "number")
            elif field == "expiry":
                value = str(item.meta.get("expiry", ""))
            elif field == "name":
                value = str(item.meta.get("cardholder", ""))
            elif field == "cvc" and cvc:
                value = cvc
            else:
                continue
            values.append(
                {
                    "ref": str(ref or ""),
                    "field": field,
                    "value": value,
                    "optional": optional and field != "number",
                }
            )
        filled = await comp.call(
            {"op": "fill", "fields": values, "origin": str(where.get("origin") or "")}
        )
        cvc = None  # used once; never kept
        if filled.get("error"):
            vault.finish(use, "failed")
            return _result(f"{filled['error']}. Check the page.", url=page, error=True)
        comp.add_masks(ctx.session_id, page, filled.get("boxes", []))
        vault.finish(use, "done")
    except asyncio.CancelledError:
        vault.finish(use, "interrupted")
        raise
    comp.log(ctx.session_id, {"action": "fill_card", "item": item.name}, "allowed", None, None)
    entered = " The security code was entered by the owner." if "cvc" in fields else ""
    return _result(
        f"{note}Filled the card '{item.name}' privately.{entered} Paying still needs "
        "the owner's yes.",
        url=page,
    )


COMPUTER = Tool(
    name="computer",
    description=(
        "Gary's own browser in a sandbox (not the owner's PC). Actions: open(url), page (text "
        "with [ref] numbers), screenshot, click/double_click (ref or x,y), type(text), "
        "key(key: Enter, Tab, ctrl+a...), scroll(dy), move, drag(x,y,x2,y2), wait(seconds), "
        "fill_login(item), fill_card(item): the server types Vault values into the page's own "
        "fields (fields: optional {username|password|totp|number|expiry|name|cvc: ref}), only on "
        "the exact site the item is saved for; nobody can override that, so never offer to. "
        "Steps that send, buy or change things are checked; payments ask the owner."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "url": {"type": "string"},
            "ref": {"type": "string", "description": "An element from page, like 12."},
            "x": {"type": "number"},
            "y": {"type": "number"},
            "x2": {"type": "number"},
            "y2": {"type": "number"},
            "dy": {"type": "number"},
            "button": {"type": "string", "enum": ["left", "right", "middle"]},
            "text": {"type": "string"},
            "key": {"type": "string"},
            "seconds": {"type": "number"},
            "item": {"type": "string", "description": "A Vault item's name (vault_list)."},
            "fields": {
                "type": "object",
                "description": "fill_login: {username, password, totp} -> ref; fill_card: "
                "{number, expiry, name, cvc} -> ref.",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
    run=run_computer,
    summarize=lambda a: " ".join(
        str(v)
        for v in (
            a.get("action"),
            a.get("url") or a.get("ref") or a.get("item") or "",
            a.get("key") or "",
        )
        if v
    ),
)
