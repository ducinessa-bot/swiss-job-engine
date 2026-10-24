"""Pure helpers for the Milestone 0 post-mortem: outcome timing, bucketing, cross-tabs."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Iterable

FAST_DAYS = 5  # ≤ this many calendar days = fast (automated / knockout) response


def to_datetime(value: str | date | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def days_between(start, end) -> float | None:
    s, e = to_datetime(start), to_datetime(end)
    if s is None or e is None:
        return None
    return round((e - s).total_seconds() / 86400, 1)


def business_days_between(start, end) -> int | None:
    """Whole Mon–Fri days elapsed between two timestamps (start day excluded)."""
    s, e = to_datetime(start), to_datetime(end)
    if s is None or e is None:
        return None
    n, d = 0, s.date()
    while d < e.date():
        d = date.fromordinal(d.toordinal() + 1)
        if d.weekday() < 5:
            n += 1
    return n


def speed_bucket(outcome: str, days: float | None) -> str:
    if outcome != "rejected" or days is None:
        return "no_response" if outcome == "silent" else outcome
    if days <= FAST_DAYS:
        return "fast"
    if days <= 15:
        return "medium"
    return "slow"


def crosstab(rows: Iterable[dict], row_key: str, col_key: str) -> dict[str, dict[str, int]]:
    table: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        table[str(r.get(row_key))][str(r.get(col_key))] += 1
    return {k: dict(v) for k, v in table.items()}


def markdown_crosstab(table: dict[str, dict[str, int]], row_label: str, col_order: list[str] | None = None) -> str:
    cols = col_order or sorted({c for v in table.values() for c in v})
    header = f"| {row_label} | " + " | ".join(cols) + " | n |"
    sep = "|" + "---|" * (len(cols) + 2)
    lines = [header, sep]
    for row in sorted(table):
        counts = [table[row].get(c, 0) for c in cols]
        lines.append(f"| {row} | " + " | ".join(str(c) for c in counts) + f" | {sum(counts)} |")
    return "\n".join(lines)


def prob_zero_successes(n: int, p: float) -> float:
    """P(0 screening calls in n independent applications | true rate p)."""
    return (1 - p) ** n
