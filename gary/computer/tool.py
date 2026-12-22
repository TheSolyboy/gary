"""The ``computer`` tool: one tool, the action in an enum, so the prompt stays short.

Everything it returns is outside content (page text, URLs, titles, and screenshots, whose
pixels can carry instructions too), so every result is a data block. Steps that commit go to the
trust check one by one (see gary/computer/__init__.py ``classify``).
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
from typing import Any

from gary.agent.events import ComputerState
from gary.computer import ACTIONS, ComputerError, ComputerStopped, classify, to_jpeg
from gary.tools.base import Tool, ToolContext, ToolResult

SCREENSHOT_SIZE = (1280, 800)
MAX_WAIT = 10.0
MAX_WAIT_FOR_TEXT = 20.0
# how much of the page a step gives by itself; `page` gives all of it
NEW_PAGE_CHARS = 4000
CHANGE_CHARS = 2000
BARE_HOST = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+([:/?#].*)?$", re.IGNORECASE)
CLICKS = {"click": 1, "double_click": 2, "triple_click": 3}
# steps that only look or load a page: done again by themselves after the box came back
AGAIN = ("screenshot", "page", "open", "wait")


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
        for turn in range(2):
            try:
                await comp.ensure(ctx.session_id, reopen=action != "open")
                note = await comp.wait_for_owner()
                ctx.send(ComputerState("running", comp.owner_control, comp.url))
                result = await _act(action, args, ctx, comp, note)
                break
            except ComputerStopped:
                if turn:
                    raise
                if action not in AGAIN:
                    await comp.ensure(ctx.session_id, reopen=True)
                    raise ComputerError(
                        "This step was not finished, and may or may not have gone through. Read "
                        "the page and find out before you try it again."
                    ) from None
    except ComputerError as exc:
        result = _result(str(exc), url=comp.url, error=True)
    # what the owner typed while in control never comes back through a result
    return dataclasses.replace(result, output=comp.scrub(comp.take_notes() + result.output))


def _came_of(done: dict[str, Any]) -> str:
    """What the page shows after a step, so the model needn't look again to find out."""
    if done.get("asking") or "text" not in done:
        return ""
    text = str(done["text"])
    if done.get("new_page"):
        head, most = f"Page: {done.get('title') or 'no title'}\n", NEW_PAGE_CHARS
        rest = "[{n} more characters: page gives the whole text]"
    elif text:
        head, most, rest = "New on the page:\n", CHANGE_CHARS, "[and {n} more characters]"
    else:
        return "\nNothing new on the page."
    if len(text) > most:
        cut = text.rfind("\n", 0, most)
        cut = cut if cut > most // 2 else most
        text = text[:cut] + "\n" + rest.format(n=len(text) - cut)
    return f"\n{head}{text}"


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
        url = str(args.get("url") or "").strip()
        if BARE_HOST.match(url):
            url = f"https://{url}"
        if not url.startswith(("http://", "https://")):
            return ToolResult(
                "open needs a web address in url, like https://example.com/page. Files and "
                "browser pages (file:, about:, chrome:) can't be opened.",
                is_error=True,
            )
        done = await comp.call({"op": "open", "url": url, "report": True}, timeout=40)
        comp.log(session, {"action": "open", "url": url}, "free", None, None)
        if done.get("failed"):
            return _result(f"{note}The page didn't open.", url=comp.url, error=True)
        return _result(f"{note}Opened {done.get('url')}.{_came_of(done)}", url=done.get("url", ""))
    if action == "scroll":
        done = await comp.call({"op": "scroll", "dy": float(args.get("dy") or 500), "report": True})
        top, height, whole = (int(v or 0) for v in done.get("at") or (0, 0, 0))
        where = f" The window shows {top} to {top + height} of {whole} pixels." if whole else ""
        return _result(f"{note}Scrolled.{where}{_came_of(done)}", url=comp.url)
    if action == "move":
        await comp.call({"op": "move", "x": float(args.get("x", 0)), "y": float(args.get("y", 0))})
        return _result(f"{note}Moved.", url=comp.url)
    if action == "wait":
        text = str(args.get("text") or "")
        most = MAX_WAIT_FOR_TEXT if text else MAX_WAIT
        seconds = min(max(float(args.get("seconds") or (most if text else 1)), 0), most)
        done = await comp.call(
            {"op": "wait", "seconds": seconds, "text": text}, timeout=seconds + 30
        )
        found = f" '{text}' is {'' if done['found'] else 'not '}there." if "found" in done else ""
        return _result(f"{note}Waited {done.get('waited')} s.{found}{_came_of(done)}", url=comp.url)
    if action == "type":
        text = str(args.get("text") or "")
        done = await comp.call(
            {"op": "type", "text": text, "ref": str(args.get("ref") or ""), "report": True}
        )
        comp.log(session, {"action": "type", "chars": len(text)}, "free", None, None)
        return _result(f"{note}Typed.{_came_of(done)}", url=comp.url)
    if action in (*CLICKS, "key", "drag"):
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
    target = (await comp.call({"op": "describe", **_point(args)})).get("target")
    if action == "key" and not args.get("ref") and "x" not in args:
        # a key goes to the element that has the focus
        target = (await comp.call({"op": "describe", "ref": "__focus__"})).get("target")
    if target and target.get("missing"):
        return _result(
            f"{note}[{args.get('ref')}] isn't on the page now. Nothing was done. Read the page "
            "again for its [ref] numbers.",
            url=comp.url,
            error=True,
        )
    if target and target.get("covers") and action in CLICKS:
        # the click would land on something else than the model means
        top = " ".join(x for x in (target.get("tag"), target.get("name")) if x)
        return _result(
            f"{note}[{args.get('ref')}] '{target['covers']}' is under something else: {top}. "
            "Nothing was clicked. Close or answer what is on top first (often a cookie or sign-up "
            f"box), or click the spot as it is with x={target.get('cx'):.0f}, "
            f"y={target.get('cy'):.0f}.",
            url=comp.url,
            error=True,
        )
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
    before = await comp.picture(ctx.session_id)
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
    step: dict[str, Any] = {"x": x, "y": y, "report": True}
    if kind != "free":
        step["expect"] = target or {}  # only what was checked is acted on
    if action in CLICKS:
        step |= {"op": "click", "count": CLICKS[action], "ref": str(args.get("ref") or "")}
        step["button"] = args.get("button", "left")
    elif action == "key":
        step |= {"op": "key", "combo": combo}
    else:
        step |= {"op": "drag", "x2": float(args.get("x2", 0)), "y2": float(args.get("y2", 0))}
    done = await comp.call(step)
    after = await comp.picture(ctx.session_id)
    comp.log(ctx.session_id, {"action": action, "target": shown}, decision, before, after)
    text = f"{note}Done: {summary}. Now at {comp.url}.{_came_of(done)}"
    return dataclasses.replace(_result(text, url=comp.url), trust=trusted)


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
        filled = await comp.call({"op": "fill", "fields": values})
        if filled.get("error"):
            vault.finish(use, "failed")
            return _result(f"{filled['error']}. Nothing more was filled.", url=page, error=True)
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
        filled = await comp.call({"op": "fill", "fields": values})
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
        "Gary's own browser in a sandbox (not the owner's PC). Actions: open(url), page (the whole "
        "text with [ref] numbers), screenshot (only when the looks matter), click/double_click/"
        "triple_click (ref or x,y), type(text; with ref it replaces that field's text), "
        "key(key: Enter, Tab, ctrl+a...), scroll(dy), move, drag(x,y,x2,y2), wait(seconds, or "
        "text to wait for). Every step waits for the page and returns what is new on it, so don't "
        "add a wait, page or screenshot after it to check. "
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
