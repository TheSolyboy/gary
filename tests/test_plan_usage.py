"""The Claude plan's windows: parsing Anthropic's answer, the cache, and how it is shown."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from gary import plan_usage
from gary.cli import theme
from gary.cli.chat import plan_status, plan_text

ANSWER = {
    "five_hour": {"utilization": 34.0, "resets_at": "2026-11-24T21:00:00+00:00"},
    "seven_day": {"utilization": 12.0, "resets_at": "2026-11-28T08:00:00+00:00"},
    "seven_day_opus": None,
    "seven_day_sonnet": {"utilization": 3.0, "resets_at": None},
    "extra_usage": {"is_enabled": False},
}


@pytest.fixture(autouse=True)
def _fresh_cache():
    plan_usage.reset_cache()
    yield
    plan_usage.reset_cache()


def test_parse_keeps_the_windows_that_have_numbers_in_order():
    usage = plan_usage.parse(ANSWER, now=1.0)
    assert [w.key for w in usage.windows] == ["five_hour", "seven_day", "seven_day_sonnet"]
    first = usage.to_json()["windows"][0]
    assert first["percent"] == 34.0 and first["left"] == 66.0 and first["label"] == "5h"


def test_fetch_caches_and_a_failure_keeps_the_last_answer(monkeypatch):
    calls = []

    def answer():
        calls.append(1)
        if len(calls) > 1:
            raise OSError("down")
        return ANSWER

    monkeypatch.setattr(plan_usage, "_request", answer)
    first = plan_usage.fetch()
    assert plan_usage.fetch() is first and len(calls) == 1  # cached
    assert plan_usage.fetch(fresh=0) is first and len(calls) == 2  # failed, last answer kept
    assert (
        plan_usage.fetch(fresh=0) is first and len(calls) == 2
    )  # and it waits before asking again


def test_fetch_without_a_login_is_none(monkeypatch):
    def fail():
        raise RuntimeError("no credentials")

    monkeypatch.setattr(plan_usage, "_request", fail)
    assert plan_usage.fetch() is None


def test_status_line_shows_the_plan_instead_of_the_weeks_tokens():
    shown = plan_status(plan_usage.parse(ANSWER).to_json())
    assert shown == [("5h", 34.0), ("week", 12.0)]
    row = theme.status(120, [("ready", "")], week=1234567, plan=shown)
    text = row.text() if hasattr(row, "text") else "".join(f[1] for f in row.fragments())
    assert "5h" in text and "34 %" in text and "12 %" in text and "1.2M" not in text
    assert plan_status(None) is None


def test_usage_text_says_used_left_and_when_it_resets():
    soon = (datetime.now(UTC) + timedelta(hours=2, minutes=5)).isoformat()
    data = plan_usage.parse({"five_hour": {"utilization": 80, "resets_at": soon}}).to_json()
    text = plan_text(data)
    assert "5-hour window: 80 % used, 20 % left, resets in 2 h" in text
    assert plan_text({"windows": []}).startswith("Claude plan: could not")
