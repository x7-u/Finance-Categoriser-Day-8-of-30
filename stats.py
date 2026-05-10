"""Day 8. Stats engine.

Pure functions. No IO. Computes:

- Per-category outflow + inflow totals.
- Monthly trend (one row per (year, month) per category).
- Top-N largest outflows (for "where did your money go" view).
- Recurring subscription detector (flags repeating-amount,
  near-monthly-cadence entries even when the rule dictionary missed).
- Headline summary (totals, savings rate, biggest categories).
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field

from merchant_dict import (
    CATEGORIES,
    INCOME,
    SAVINGS,
    TRANSFERS,
)
from statement_schema import Transaction


@dataclass
class CategoryBucket:
    category: str
    transaction_count: int = 0
    outflow_total: float = 0.0           # sum of positive amounts
    inflow_total: float = 0.0            # sum of negative amounts (as positive number)
    net: float = 0.0                     # outflow - inflow

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MonthlyRow:
    year: int
    month: int
    iso_label: str                       # "2026-04"
    outflow: float
    inflow: float
    net: float                           # outflow - inflow
    by_category: dict[str, float] = field(default_factory=dict)


@dataclass
class HeadlineStats:
    total_outflow: float
    total_inflow: float
    net: float
    savings_rate: float | None           # (inflow - outflow) / inflow, None if no income
    transaction_count: int
    distinct_merchants: int
    period_start: dt.date
    period_end: dt.date
    period_days: int
    biggest_category: str
    biggest_category_amount: float
    largest_single_outflow: float
    largest_single_inflow: float
    recurring_count: int

    def to_dict(self) -> dict:
        d = asdict(self)
        d["period_start"] = self.period_start.isoformat()
        d["period_end"] = self.period_end.isoformat()
        return d


@dataclass
class RecurringFlag:
    merchant: str
    category: str
    typical_amount: float
    occurrences: int
    avg_gap_days: float
    last_seen: dt.date

    def to_dict(self) -> dict:
        d = asdict(self)
        d["last_seen"] = self.last_seen.isoformat()
        return d


# ----------------------------------------------------------------------
# Aggregations
# ----------------------------------------------------------------------

def category_buckets(txns: Iterable[Transaction]) -> list[CategoryBucket]:
    """One bucket per category, in canonical category order."""
    by_cat: dict[str, CategoryBucket] = {c: CategoryBucket(category=c) for c in CATEGORIES}
    for t in txns:
        cat = t.category if t.category in by_cat else "Uncategorised"
        b = by_cat[cat]
        b.transaction_count += 1
        if t.amount > 0:
            b.outflow_total += t.amount
        elif t.amount < 0:
            b.inflow_total += -t.amount
    for b in by_cat.values():
        b.outflow_total = round(b.outflow_total, 2)
        b.inflow_total = round(b.inflow_total, 2)
        b.net = round(b.outflow_total - b.inflow_total, 2)
    # Drop zero buckets so the UI is not cluttered.
    return [b for b in by_cat.values() if b.transaction_count > 0]


def monthly_trend(txns: Iterable[Transaction]) -> list[MonthlyRow]:
    """One row per (year, month) covering the period.

    Uses calendar months. If the statement spans 4 months, the result
    has 4 rows. Each row carries an outflow, inflow, and a per-category
    breakdown so the UI can stack the chart.
    """
    bucket: dict[tuple[int, int], MonthlyRow] = {}
    for t in txns:
        key = (t.date.year, t.date.month)
        if key not in bucket:
            bucket[key] = MonthlyRow(
                year=key[0],
                month=key[1],
                iso_label=f"{key[0]:04d}-{key[1]:02d}",
                outflow=0.0,
                inflow=0.0,
                net=0.0,
            )
        row = bucket[key]
        if t.amount > 0:
            row.outflow += t.amount
        else:
            row.inflow += -t.amount
        row.by_category[t.category] = round(row.by_category.get(t.category, 0.0) + max(t.amount, 0.0), 2)

    rows = sorted(bucket.values(), key=lambda r: (r.year, r.month))
    for r in rows:
        r.outflow = round(r.outflow, 2)
        r.inflow = round(r.inflow, 2)
        r.net = round(r.outflow - r.inflow, 2)
    return rows


# ----------------------------------------------------------------------
# Recurring detector
# ----------------------------------------------------------------------

def detect_recurring(
    txns: Iterable[Transaction],
    *,
    min_occurrences: int = 2,
    amount_tolerance_pct: float = 0.10,
    cadence_days: tuple[int, int] = (25, 35),
) -> list[RecurringFlag]:
    """Flag merchants that look like a recurring subscription or bill.

    Heuristic: same merchant, similar amount across at least N
    occurrences, with mean gap inside the cadence window (default 25-35
    days = monthly).
    """
    by_merchant: dict[str, list[Transaction]] = defaultdict(list)
    for t in txns:
        if t.amount <= 0:
            continue
        if t.category in (INCOME, TRANSFERS, SAVINGS):
            continue
        if not t.merchant:
            continue
        by_merchant[t.merchant].append(t)

    flags: list[RecurringFlag] = []
    for merchant, items in by_merchant.items():
        if len(items) < min_occurrences:
            continue
        items.sort(key=lambda t: t.date)
        amounts = [t.amount for t in items]
        median = sorted(amounts)[len(amounts) // 2]
        if median <= 0:
            continue
        # Filter to amounts close to the median.
        close = [t for t in items if abs(t.amount - median) <= median * amount_tolerance_pct + 0.01]
        if len(close) < min_occurrences:
            continue
        gaps = [
            (close[i + 1].date - close[i].date).days
            for i in range(len(close) - 1)
        ]
        if not gaps:
            continue
        avg_gap = sum(gaps) / len(gaps)
        if not (cadence_days[0] <= avg_gap <= cadence_days[1]):
            continue
        flags.append(
            RecurringFlag(
                merchant=merchant,
                category=close[-1].category,
                typical_amount=round(median, 2),
                occurrences=len(close),
                avg_gap_days=round(avg_gap, 1),
                last_seen=close[-1].date,
            )
        )
    flags.sort(key=lambda f: (f.typical_amount * f.occurrences), reverse=True)
    return flags


# ----------------------------------------------------------------------
# Headline summary
# ----------------------------------------------------------------------

def headline(txns: list[Transaction]) -> HeadlineStats:
    if not txns:
        raise ValueError("Cannot compute headline stats from an empty transaction list.")

    outflow = sum(t.amount for t in txns if t.amount > 0)
    inflow = sum(-t.amount for t in txns if t.amount < 0)
    net = outflow - inflow

    # Personal-finance savings rate: (income - true_spending) / income.
    # True spending excludes Savings (ISA, pension, brokerage transfers)
    # and Transfers (between own accounts). Money sent to a Vanguard ISA
    # is still YOUR money, so it counts as savings, not consumption.
    if inflow > 0:
        savings_outflow = sum(
            t.amount for t in txns
            if t.amount > 0 and t.category in (SAVINGS, TRANSFERS)
        )
        true_spending = outflow - savings_outflow
        savings_rate = round((inflow - true_spending) / inflow, 4)
    else:
        savings_rate = None

    distinct = len({t.merchant for t in txns if t.merchant})

    cats = category_buckets(txns)
    spend_only = [c for c in cats if c.category not in (INCOME, TRANSFERS, SAVINGS)]
    if spend_only:
        biggest = max(spend_only, key=lambda c: c.outflow_total)
    else:
        biggest = CategoryBucket(category="Uncategorised")

    largest_out = max((t.amount for t in txns if t.amount > 0), default=0.0)
    largest_in = max((-t.amount for t in txns if t.amount < 0), default=0.0)

    recurring = detect_recurring(txns)

    period_start = min(t.date for t in txns)
    period_end = max(t.date for t in txns)
    period_days = (period_end - period_start).days + 1

    return HeadlineStats(
        total_outflow=round(outflow, 2),
        total_inflow=round(inflow, 2),
        net=round(net, 2),
        savings_rate=savings_rate,
        transaction_count=len(txns),
        distinct_merchants=distinct,
        period_start=period_start,
        period_end=period_end,
        period_days=period_days,
        biggest_category=biggest.category,
        biggest_category_amount=round(biggest.outflow_total, 2),
        largest_single_outflow=round(largest_out, 2),
        largest_single_inflow=round(largest_in, 2),
        recurring_count=len(recurring),
    )


def top_outflows(txns: Iterable[Transaction], n: int = 10) -> list[Transaction]:
    """Top N largest single outflow transactions (for the spend table)."""
    spend = [t for t in txns if t.amount > 0]
    spend.sort(key=lambda t: t.amount, reverse=True)
    return spend[:n]
