"""Decide which tool calls need a yes from the user before they run.

A rule is a regular expression matched against the one-line summary of a tool call (for the
terminal that is the command itself). The defaults cover the usual ways to lose data or touch
production; ``[approval]`` in the config adds rules, or replaces the defaults with
``defaults = false``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from gary.config import Config, ConfigError, RuleConfig
from gary.strings import t

ASK = "ask"
DENY = "deny"
ALLOW = "allow"

ANY_TOOL = "*"
TERMINAL = "terminal"
PC_RUN = "pc_run"


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern[str]
    reason: str
    tools: tuple[str, ...] = ("terminal",)

    def applies_to(self, tool: str) -> bool:
        if tool == PC_RUN and TERMINAL in self.tools:
            return True  # a command on the owner's PC is a command (gary/tools/pc.py)
        return ANY_TOOL in self.tools or tool in self.tools


def _rule(pattern: str, reason_key: str, tools: tuple[str, ...] = ("terminal",)) -> Rule:
    return Rule(re.compile(pattern, re.IGNORECASE), t(reason_key), tools)


# A short or long flag cluster containing the given letters, e.g. -rf, -fr, -R, --force.
_RM_FLAGS = r"(?:-[a-z]*[rf][a-z]*|--recursive|--force)"

DEFAULT_RULES: tuple[Rule, ...] = (
    _rule(rf"\brm\s+(?:\S+\s+)*?{_RM_FLAGS}(?:\s|$)", "approval.rm"),
    _rule(r"\b(?:rmdir\s+/s|del\s+/[sqf]|Remove-Item\b.*-Recurse)", "approval.rm"),
    _rule(r"\bfind\b.*\s-delete\b", "approval.rm"),
    _rule(
        r"\bgit\s+push\b.*(?:--force(?:-with-lease)?\b|\s-[a-z]*f[a-z]*\b|\s\+[\w./-]+)",
        "approval.force_push",
    ),
    _rule(
        r"\bgit\s+(?:reset\s+--hard|clean\s+-[a-z]*f|branch\s+-D\b|checkout\s+--\s|restore\s)",
        "approval.git_discard",
    ),
    _rule(
        r"\b(?:drop\s+(?:table|database|schema|index|view)|truncate\s+(?:table\s+)?\w+|"
        r"delete\s+from)\b",
        "approval.sql",
        (ANY_TOOL,),
    ),
    _rule(r"\b(?:dropdb|redis-cli\b.*\bflush(?:all|db))\b", "approval.sql"),
    _rule(r"\bsupabase\s+db\s+(?:reset|push)\b", "approval.sql"),
    _rule(
        r"\bdocker\s+(?:compose\s+.*\bdown\b.*(?:\s-v\b|--volumes)|system\s+prune|"
        r"volume\s+(?:rm|prune))",
        "approval.docker",
    ),
    _rule(r"\b(?:kubectl|helm)\s+(?:delete|uninstall)\b", "approval.infra"),
    _rule(r"\bterraform\s+(?:destroy|apply)\b", "approval.infra"),
    _rule(
        r"(?:\b(?:deploy|release|publish|promote)\b.*\bprod(?:uction)?\b|--prod(?:uction)?\b)",
        "approval.prod",
    ),
    _rule(
        r"\b(?:npm|pnpm|yarn)\s+publish\b|\bcargo\s+publish\b|\btwine\s+upload\b",
        "approval.publish",
    ),
    _rule(
        r"\b(?:mkfs(?:\.\w+)?|shutdown|reboot|poweroff|halt)\b|\bdd\s+.*\bof=/dev/|>\s*/dev/sd",
        "approval.system",
    ),
    _rule(r"\b(?:curl|wget)\b[^|;&]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", "approval.pipe_shell"),
    _rule(
        r"api\.stripe\.com|\bstripe\s+\w+\s+(?:create|capture|confirm)\b|"
        r"\b(?:vipps|paypal|klarna)\b.*\b(?:payment|capture|charge|refund)",
        "approval.payment",
        (ANY_TOOL,),
    ),
)


def is_payment(reason: str | None) -> bool:
    """Whether an approval reason is the payment rule's: payments always ask, whatever the
    trust check says (docs/design/security.md)."""
    return reason is not None and reason == t("approval.payment")


class ApprovalPolicy:
    def __init__(self, mode: str = ASK, rules: tuple[Rule, ...] = DEFAULT_RULES) -> None:
        self.mode = mode
        self.rules = rules

    @classmethod
    def from_config(cls, config: Config) -> ApprovalPolicy:
        rules = list(DEFAULT_RULES) if config.approval_defaults else []
        rules += [compile_rule(rule) for rule in config.approval_rules]
        return cls(config.approval_mode, tuple(rules))

    def check(self, tool: str, summary: str) -> str | None:
        """The reason this call needs approval, or None when it can run right away."""
        for rule in self.rules:
            if rule.applies_to(tool) and rule.pattern.search(summary):
                # Allow means nothing asks, except a payment: that always does.
                if self.mode == ALLOW and not is_payment(rule.reason):
                    continue
                return rule.reason
        return None


def compile_rule(rule: RuleConfig) -> Rule:
    try:
        return Rule(re.compile(rule.pattern, re.IGNORECASE), rule.reason, rule.tools)
    except re.error as exc:
        raise ConfigError(f"approval rule '{rule.pattern}' is not a valid pattern: {exc}") from exc
