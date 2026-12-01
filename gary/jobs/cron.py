"""Cron expressions: the five classic fields, in local time.

``minute hour day-of-month month day-of-week``, with ``*``, lists (``1,15``), ranges (``1-5``),
steps (``*/10``, ``8-18/2``), month and weekday names, and the shortcuts ``@hourly``, ``@daily``,
``@weekly``, ``@monthly`` and ``@yearly``. As in cron, when both day fields are restricted a day
matches if either of them does.

Hermes' intervals (``every 10m``, ``30m``, ``every 6h``, ``1d``) are turned into the cron line
that does the same when the interval divides the hour or the day (``normalize``). A job may pin
its schedule to a time zone (``next_run(..., zone="Europe/Oslo")``); without one it is the
machine's local time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SHORTCUTS = {
    "@hourly": "0 * * * *",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@weekly": "0 0 * * 0",
    "@monthly": "0 0 1 * *",
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
}
_MONTHS = {
    name: number
    for number, name in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}
_WEEKDAYS = {
    name: number for number, name in enumerate(("sun", "mon", "tue", "wed", "thu", "fri", "sat"))
}
_FIELDS = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _WEEKDAYS),
)
MAX_YEARS_AHEAD = 5


@dataclass(frozen=True)
class Schedule:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 is Sunday
    any_day: bool
    any_weekday: bool


def _number(text: str, names: dict[str, int], label: str) -> int:
    lowered = text.lower()
    if lowered in names:
        return names[lowered]
    if not text.isdigit():
        raise ValueError(f"'{text}' is not a valid {label}")
    return int(text)


def _field(text: str, label: str, low: int, high: int, names: dict[str, int]) -> frozenset[int]:
    values: set[int] = set()
    for part in text.split(","):
        span, _, step_text = part.partition("/")
        step = 1
        if step_text:
            if not step_text.isdigit() or int(step_text) < 1:
                raise ValueError(f"'{part}' has an invalid step in the {label} field")
            step = int(step_text)
        if span == "*":
            start, end = low, high
        elif "-" in span:
            first, _, last = span.partition("-")
            start, end = _number(first, names, label), _number(last, names, label)
        else:
            start = _number(span, names, label)
            end = high if step_text else start
        if not (low <= start <= high and low <= end <= high and start <= end):
            raise ValueError(f"'{part}' is out of range for the {label} field ({low}-{high})")
        values.update(range(start, end + 1, step))
    return frozenset(values)


def parse(expression: str) -> Schedule:
    """Parse a cron expression. Raises ValueError with a message that says what is wrong."""
    text = SHORTCUTS.get(expression.strip().lower(), expression.strip())
    parts = text.split()
    if len(parts) != 5:
        raise ValueError(
            "a schedule has five fields: minute hour day-of-month month day-of-week "
            f"(got {len(parts)})"
        )
    sets = [
        _field(part, label, low, high, names)
        for part, (label, low, high, names) in zip(parts, _FIELDS, strict=True)
    ]
    weekdays = frozenset(day % 7 for day in sets[4])  # 7 is Sunday too
    return Schedule(sets[0], sets[1], sets[2], sets[3], weekdays, parts[2] == "*", parts[4] == "*")


def _day_matches(schedule: Schedule, moment: datetime) -> bool:
    in_month = moment.day in schedule.days
    in_week = (moment.weekday() + 1) % 7 in schedule.weekdays
    if schedule.any_day or schedule.any_weekday:
        return in_month and in_week
    return in_month or in_week


def next_run(schedule: Schedule, after: datetime) -> datetime:
    """The first minute after ``after`` that the schedule matches."""
    moment = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = after + timedelta(days=366 * MAX_YEARS_AHEAD)
    while moment <= limit:
        if moment.month not in schedule.months:
            year, month = (
                (moment.year + 1, 1) if moment.month == 12 else (moment.year, moment.month + 1)
            )
            moment = moment.replace(year=year, month=month, day=1, hour=0, minute=0)
        elif not _day_matches(schedule, moment):
            moment = (moment + timedelta(days=1)).replace(hour=0, minute=0)
        elif moment.hour not in schedule.hours:
            moment = (moment + timedelta(hours=1)).replace(minute=0)
        elif moment.minute not in schedule.minutes:
            moment += timedelta(minutes=1)
        else:
            return moment
    raise ValueError("the schedule never matches a real date")


_INTERVAL = re.compile(r"^(?:every\s+)?(\d+)\s*(m|min|mins|minutes?|h|hours?|d|days?)$")


def normalize(expression: str) -> str:
    """A schedule as Gary stores it: a cron line. ``every 10m``, ``15m``, ``every 6h`` and
    ``1d`` become ``*/10 * * * *``, ``*/15 * * * *``, ``0 */6 * * *`` and ``0 0 * * *``. An
    interval that does not divide the hour (minutes) or the day (hours) is refused, because a
    cron line can't say it. Anything else is returned as it was (``parse`` checks it)."""
    text = expression.strip()
    match = _INTERVAL.match(text.lower())
    if not match:
        return text
    count, unit = int(match.group(1)), match.group(2)[0]
    if count < 1:
        raise ValueError("an interval must be at least 1")
    if unit == "m" and count % 60 == 0:
        count, unit = count // 60, "h"
    if unit == "h" and count % 24 == 0:
        count, unit = count // 24, "d"
    if unit == "m":
        if 60 % count:
            raise ValueError(f"every {count} minutes does not divide the hour; use a cron line")
        return "* * * * *" if count == 1 else f"*/{count} * * * *"
    if unit == "h":
        if 24 % count:
            raise ValueError(f"every {count} hours does not divide the day; use a cron line")
        return "0 * * * *" if count == 1 else f"0 */{count} * * *"
    if count == 1:
        return "0 0 * * *"
    raise ValueError(f"every {count} days can't be said in cron; use a cron line")


def zone(name: str) -> ZoneInfo | None:
    """The time zone a job pins its schedule to, or None for the machine's local time."""
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown time zone '{name}'") from exc


def next_in_zone(schedule: Schedule, after: datetime, zone_name: str = "") -> datetime:
    """``next_run`` with the schedule read on the wall clock of ``zone_name``; the answer is in
    local time like ``after`` (both naive)."""
    where = zone(zone_name)
    if where is None:
        return next_run(schedule, after)
    there = after.astimezone(where).replace(tzinfo=None)
    found = next_run(schedule, there).replace(tzinfo=where)
    return found.astimezone().replace(tzinfo=None)
