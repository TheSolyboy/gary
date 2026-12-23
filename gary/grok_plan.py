"""How much of the Grok subscription is used, as xAI counts it.

xAI gives a paid plan one pool of usage for a week (some plans: a month), shared by all of Grok.
A chat that runs on Grok learns the number on its way; the apps ask for it here, and Gary then
starts the CLI for a moment, at most every five minutes.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from gary.config import Config, ProviderConfig
from gary.plan_usage import Window
from gary.strings import t

FRESH_SECONDS = 300.0
FAILED_SECONDS = 300.0


@dataclass(frozen=True)
class GrokPlan:
    windows: tuple[Window, ...]
    tier: str | None
    fetched_at: float

    @property
    def spent(self) -> bool:
        """Used up, and the window it was counted in has not ended since."""
        return any(w.percent >= 100 and not _over(w.resets_at) for w in self.windows)

    def resets_text(self) -> str:
        when = _when(self.windows[0].resets_at) if self.windows else None
        return t("grok.resets", when=when.astimezone().strftime("%d.%m %H:%M")) if when else ""

    def to_json(self) -> dict[str, Any]:
        return {
            "windows": [
                {
                    "key": w.key,
                    "label": w.label,
                    "percent": w.percent,
                    "left": w.left,
                    "resets_at": w.resets_at,
                }
                for w in self.windows
            ],
            "tier": self.tier,
            "fetched_at": self.fetched_at,
        }


def _when(iso: str | None) -> datetime | None:
    try:
        when = datetime.fromisoformat(iso) if iso else None
    except ValueError:
        return None
    return when if when is not None and when.tzinfo is not None else None


def _over(iso: str | None) -> bool:
    when = _when(iso)
    return when is not None and when.timestamp() <= time.time()


def parse(data: dict[str, Any], now: float | None = None) -> GrokPlan | None:
    config = data.get("config")
    if not isinstance(config, dict) or not isinstance(
        config.get("creditUsagePercent"), (int, float)
    ):
        return None
    period = config.get("currentPeriod") if isinstance(config.get("currentPeriod"), dict) else {}
    month = "MONTH" in str(period.get("type") or "").upper()
    window = Window(
        "grok_month" if month else "grok_week",
        "month" if month else "week",
        float(config["creditUsagePercent"]),
        period.get("end") or config.get("billingPeriodEnd") or None,
    )
    tier = data.get("subscription_tier")
    return GrokPlan((window,), str(tier) if tier else None, time.time() if now is None else now)


_lock = threading.Lock()
_asking = threading.Lock()
_last: GrokPlan | None = None
_failed_at = 0.0


def keep(data: dict[str, Any]) -> None:
    """Remember an answer from xAI. One without numbers changes nothing."""
    global _last
    plan = parse(data)
    if plan is not None:
        with _lock:
            _last = plan


def last() -> GrokPlan | None:
    with _lock:
        return _last


def reset() -> None:
    """Forget the numbers: signed out, or signed in as somebody else."""
    global _last, _failed_at
    with _lock:
        _last, _failed_at = None, 0.0


def provider(config: Config) -> ProviderConfig | None:
    return next((p for p in config.providers.values() if p.type == "grok"), None)


def fetch(config: Config) -> GrokPlan | None:
    """The newest numbers, or None. Blocks while it asks; call it from a thread."""
    global _failed_at
    from gary.providers import grok_cli

    entry = provider(config)
    if entry is None or not grok_cli.signed_in():
        return None
    with _asking:  # two apps asking at once start one process
        plan, now = last(), time.time()
        if plan is not None and now - plan.fetched_at < FRESH_SECONDS:
            return plan
        if now - _failed_at < FAILED_SECONDS:
            return plan
        try:
            keep(grok_cli.ask_billing(entry))
        except Exception:  # noqa: BLE001  numbers are a help, never a reason to fail
            _failed_at = now
        return last()
