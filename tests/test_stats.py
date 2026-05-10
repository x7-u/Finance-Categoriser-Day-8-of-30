"""Day 8. Tests for the stats engine."""
from __future__ import annotations

import datetime as dt

import pytest
from merchant_dict import (
    FOOD,
    HOUSING,
    INCOME,
    SAVINGS,
    SUBSCRIPTIONS,
    TRANSFERS,
)
from statement_schema import Transaction
from stats import (
    category_buckets,
    detect_recurring,
    headline,
    monthly_trend,
    top_outflows,
)


def _txn(merchant: str, amount: float, *, day_offset: int = 0,
         category: str = "Uncategorised", description: str | None = None) -> Transaction:
    return Transaction(
        date=dt.date(2026, 4, 1) + dt.timedelta(days=day_offset),
        description=description or merchant,
        merchant=merchant.upper(),
        amount=amount,
        category=category,
        category_source="rule",
        confidence=0.95,
    )


# ---- category buckets ---------------------------------------------

def test_category_buckets_aggregate_correctly() -> None:
    txns = [
        _txn("TESCO", 30.0, category=FOOD),
        _txn("SAINSBURYS", 50.0, category=FOOD),
        _txn("RENT", 1000.0, category=HOUSING),
        _txn("SALARY", -3000.0, category=INCOME),
    ]
    buckets = category_buckets(txns)
    food = next(b for b in buckets if b.category == FOOD)
    housing = next(b for b in buckets if b.category == HOUSING)
    income = next(b for b in buckets if b.category == INCOME)
    assert food.transaction_count == 2
    assert food.outflow_total == 80.0
    assert housing.outflow_total == 1000.0
    assert income.inflow_total == 3000.0


def test_category_buckets_drops_empty() -> None:
    txns = [_txn("TESCO", 30.0, category=FOOD)]
    buckets = category_buckets(txns)
    cats_present = {b.category for b in buckets}
    assert FOOD in cats_present
    # Empty categories are excluded
    assert "Travel" not in cats_present


# ---- monthly trend ------------------------------------------------

def test_monthly_trend_one_row_per_month() -> None:
    # Span Mar to May
    txns = [
        _txn("A", 100.0, day_offset=-30, category=FOOD),  # March
        _txn("B", 200.0, day_offset=0, category=FOOD),    # April
        _txn("C", 150.0, day_offset=35, category=FOOD),   # May
    ]
    rows = monthly_trend(txns)
    assert len(rows) == 3
    assert [r.month for r in rows] == [3, 4, 5]


def test_monthly_trend_carries_per_category() -> None:
    txns = [
        _txn("RENT", 1000.0, category=HOUSING),
        _txn("TESCO", 50.0, category=FOOD),
    ]
    rows = monthly_trend(txns)
    assert len(rows) == 1
    assert rows[0].by_category[HOUSING] == 1000.0
    assert rows[0].by_category[FOOD] == 50.0


# ---- recurring detector --------------------------------------------

def test_recurring_detects_monthly_subscription() -> None:
    txns = [
        _txn("NETFLIX", 15.99, day_offset=0, category=SUBSCRIPTIONS),
        _txn("NETFLIX", 15.99, day_offset=30, category=SUBSCRIPTIONS),
        _txn("NETFLIX", 15.99, day_offset=60, category=SUBSCRIPTIONS),
    ]
    flags = detect_recurring(txns)
    assert len(flags) == 1
    assert flags[0].merchant == "NETFLIX"
    assert flags[0].occurrences == 3


def test_recurring_ignores_one_offs() -> None:
    txns = [
        _txn("NETFLIX", 15.99, day_offset=0, category=SUBSCRIPTIONS),
    ]
    assert detect_recurring(txns) == []


def test_recurring_ignores_irregular_amounts() -> None:
    txns = [
        _txn("AMAZON", 35.0, day_offset=0),
        _txn("AMAZON", 90.0, day_offset=30),  # 35 vs 90 too far apart
        _txn("AMAZON", 12.0, day_offset=60),
    ]
    assert detect_recurring(txns) == []


def test_recurring_ignores_savings_and_transfers() -> None:
    txns = [
        _txn("TRANSFER TO ISA", 500.0, day_offset=0, category=SAVINGS),
        _txn("TRANSFER TO ISA", 500.0, day_offset=30, category=SAVINGS),
    ]
    assert detect_recurring(txns) == []


# ---- headline -------------------------------------------------------

def test_headline_basic_aggregates() -> None:
    txns = [
        _txn("SALARY", -3000.0, category=INCOME),
        _txn("RENT", 1000.0, category=HOUSING),
        _txn("TESCO", 50.0, category=FOOD),
    ]
    h = headline(txns)
    assert h.total_outflow == 1050.0
    assert h.total_inflow == 3000.0
    assert h.net == -1950.0
    assert h.transaction_count == 3
    assert h.distinct_merchants == 3


def test_headline_savings_rate_excludes_savings_transfers() -> None:
    """Savings rate should NOT count ISA / pension transfers as spending."""
    txns = [
        _txn("SALARY", -3000.0, category=INCOME),
        _txn("RENT", 1000.0, category=HOUSING),
        _txn("VANGUARD ISA", 500.0, category=SAVINGS),
    ]
    h = headline(txns)
    # True spending = 1000 (rent only), savings rate = (3000 - 1000) / 3000
    # The implementation rounds to 4dp so we allow a ~1e-4 tolerance.
    assert abs(h.savings_rate - (2000 / 3000)) < 1e-4


def test_headline_savings_rate_none_when_no_income() -> None:
    txns = [_txn("RENT", 1000.0, category=HOUSING)]
    h = headline(txns)
    assert h.savings_rate is None


def test_headline_biggest_category_excludes_income() -> None:
    txns = [
        _txn("SALARY", -10_000.0, category=INCOME),  # biggest by abs
        _txn("RENT", 1000.0, category=HOUSING),
        _txn("TESCO", 50.0, category=FOOD),
    ]
    h = headline(txns)
    assert h.biggest_category == HOUSING


def test_top_outflows_orders_descending() -> None:
    txns = [
        _txn("A", 10.0),
        _txn("B", 100.0),
        _txn("C", 50.0),
        _txn("D", -200.0),  # inflow excluded
    ]
    top = top_outflows(txns, n=10)
    assert [t.merchant for t in top] == ["B", "C", "A"]


def test_headline_empty_raises() -> None:
    with pytest.raises(ValueError):
        headline([])
