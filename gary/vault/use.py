"""How a turn uses the Vault without the model ever seeing a value: secrets for one command's
environment, the passphrase when the Vault is locked, and the secret input card for values the
owner types (a security code, a one-time code).
"""

from __future__ import annotations

import asyncio
import secrets as _secrets
from typing import Any

from gary.agent.events import ApprovalNeeded, SecretDone, SecretNeeded
from gary.strings import t
from gary.vault import ABSENT, SECRET, UNLOCKED, Vault, VaultError

SECRET_TIMEOUT = 300.0  # seconds a secret input card waits before nothing is entered


class VaultUseError(Exception):
    """Said to the model as the tool's result: never a value."""


def can_ask(ctx: Any) -> bool:
    agent = getattr(ctx, "agent", None)
    return bool(ctx.interactive or getattr(agent, "parent_interactive", False)) and (
        ctx.emit is not None
    )


def vault_enabled(ctx: Any) -> bool:
    config = getattr(getattr(ctx, "agent", None), "config", None)
    security = getattr(config, "security", None)
    return bool(getattr(security, "vault", True))


def vault_of(ctx: Any) -> Vault | None:
    return getattr(getattr(ctx, "agent", None), "vault", None)


async def ask_secret(
    ctx: Any, kind: str, prompt: str, *, item: str = "", origin: str = ""
) -> str | None:
    """Ask the owner for a value through the secret input card (or the terminal's hidden
    prompt). None when nobody can answer, they cancel, or it times out."""
    if not can_ask(ctx):
        return None
    request = SecretNeeded(
        id=f"{ctx.call_id or 'call'}-{kind}-{_secrets.token_hex(3)}",
        kind=kind,
        prompt=prompt,
        item=item,
        origin=origin,
    )
    ctx.send(request)
    try:
        value = await asyncio.wait_for(request.wait(), SECRET_TIMEOUT)
    except TimeoutError:
        request.resolve(None)
        ctx.send(SecretDone(request.id, "timeout"))
        return None
    ctx.send(SecretDone(request.id, "entered" if value else "cancelled"))
    return value or None


async def unlock_if_needed(vault: Vault, ctx: Any) -> None:
    if vault.state == UNLOCKED:
        return
    if vault.state == ABSENT:
        raise VaultUseError(t("vault.absent"))
    for _ in range(3):
        passphrase = await ask_secret(ctx, "passphrase", t("secret.passphrase"))
        if not passphrase:
            raise VaultUseError("The Vault is locked, and nobody unlocked it.")
        try:
            vault.unlock(passphrase)
            return
        except VaultError as exc:
            if exc.status == 429:
                raise VaultUseError(str(exc)) from exc
    raise VaultUseError("The Vault is still locked: the passphrase was wrong three times.")


async def vault_env(names: list[Any], ctx: Any) -> dict[str, str]:
    """The environment variables for one command's ``secrets``: GARY_SECRET_<NAME> each. The
    item's terminal rule applies: never refuses, always gives it, ask (the default) needs the
    owner's yes once per session."""
    if not names:
        return {}
    vault = vault_of(ctx)
    if vault is None or not vault_enabled(ctx):
        raise VaultUseError("The Vault isn't available here (it is off or missing).")
    await unlock_if_needed(vault, ctx)
    env: dict[str, str] = {}
    for raw in names:
        name = str(raw)
        try:
            item = vault.find(name)
        except VaultError as exc:
            raise VaultUseError(str(exc)) from exc
        if item.type != SECRET:
            raise VaultUseError(
                f"'{item.name}' is a {item.type}. Only Vault secrets go to commands; a login "
                "or a card is filled into a page by the computer tool."
            )
        rule = vault.terminal_rule(item)
        if rule == "never":
            raise VaultUseError(f"'{item.name}' may not be used in commands (its rule is never).")
        if rule == "ask" and not vault.granted(ctx.session_id, item):
            if not can_ask(ctx):
                raise VaultUseError(
                    f"Using '{item.name}' in a command needs the owner's yes, and nobody is "
                    "here to give it. It was not run."
                )
            approval = ApprovalNeeded(
                ctx.call_id or "vault",
                "terminal",
                f"use the Vault secret '{item.name}' in this command",
                t("vault.ask_reason", name=item.name),
            )
            ctx.send(approval)
            if not await approval.wait():
                raise VaultUseError(f"The owner didn't let this command use '{item.name}'.")
            vault.grant(ctx.session_id, item)
        try:
            value = vault.secret_value(item, "value")
        except VaultError as exc:
            raise VaultUseError(str(exc)) from exc
        use = vault.claim(item, "terminal", ctx.session_id or None)
        vault.finish(use, "done")
        env[Vault.env_name(item.name)] = value
    return env
