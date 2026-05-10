"""Day 8. Tests for the categorisation engine.

The AI batch call is mocked so tests never hit the real API.
"""
from __future__ import annotations

import datetime as dt
from unittest.mock import patch

import pytest
from categoriser import (
    apply_rules,
    apply_user_override,
    build_categorise_prompt,
    categorise_with_ai,
    collect_unknown_merchants,
)
from merchant_dict import (
    FOOD,
    INCOME,
    SAVINGS,
    SHOPPING,
    SUBSCRIPTIONS,
    UNCATEGORISED,
)
from statement_schema import Transaction


def _txn(merchant: str, amount: float, date_offset: int = 0, description: str | None = None) -> Transaction:
    return Transaction(
        date=dt.date(2026, 4, 1) + dt.timedelta(days=date_offset),
        description=description or merchant,
        merchant=merchant.upper(),
        amount=amount,
    )


# ---- rule pass ----------------------------------------------------

def test_apply_rules_known_merchants_get_label() -> None:
    txns = [
        _txn("TESCO STORES 4321", 45.00),
        _txn("NETFLIX.COM", 15.99),
        _txn("AMZN MKTP UK*RTY", 34.99),
    ]
    out, hits, income = apply_rules(txns)
    assert hits == 3
    assert income == 0
    assert out[0].category == FOOD
    assert out[1].category == SUBSCRIPTIONS
    assert out[2].category == SHOPPING
    assert all(t.confidence == 0.95 for t in out)


def test_apply_rules_inflows_default_to_income() -> None:
    txns = [
        _txn("WEIRD INFLOW", -1500.00),  # negative = inflow
    ]
    out, hits, income = apply_rules(txns)
    assert hits == 0
    assert income == 1
    assert out[0].category == INCOME
    assert out[0].category_source == "default"


def test_apply_rules_outflow_unknown_stays_uncategorised() -> None:
    txns = [
        _txn("WEIRD OUTFLOW", 50.00),
    ]
    out, hits, income = apply_rules(txns)
    assert hits == 0
    assert income == 0
    assert out[0].category == UNCATEGORISED
    assert out[0].category_source == "pending"


# ---- collect_unknown ----------------------------------------------

def test_collect_unknown_orders_by_spend() -> None:
    txns = [
        _txn("CHEAP MERCHANT", 5.00),
        _txn("EXPENSIVE MERCHANT", 200.00),
        _txn("MEDIUM MERCHANT", 50.00),
    ]
    # mark all as uncategorised
    for t in txns:
        t.category = UNCATEGORISED
    ranked = collect_unknown_merchants(txns)
    assert ranked[0] == "EXPENSIVE MERCHANT"
    assert ranked[1] == "MEDIUM MERCHANT"
    assert ranked[2] == "CHEAP MERCHANT"


def test_collect_unknown_respects_cap() -> None:
    txns = [_txn(f"M{i}", float(i)) for i in range(100)]
    for t in txns:
        t.category = UNCATEGORISED
    ranked = collect_unknown_merchants(txns, cap=10)
    assert len(ranked) == 10


def test_collect_unknown_ignores_already_labelled() -> None:
    a = _txn("TESCO", 50.00)
    a.category = FOOD
    b = _txn("UNKNOWN MERCHANT", 25.00)
    b.category = UNCATEGORISED
    ranked = collect_unknown_merchants([a, b])
    assert "TESCO" not in ranked
    assert "UNKNOWN MERCHANT" in ranked


# ---- batch prompt --------------------------------------------------

def test_build_prompt_contains_merchants_and_examples() -> None:
    p = build_categorise_prompt(
        ["MERCHANT A", "MERCHANT B"],
        examples={"MERCHANT A": [10.0, 12.0]},
    )
    assert "MERCHANT A" in p
    assert "MERCHANT B" in p
    assert "GBP 10.00" in p


# ---- AI fallback (mocked) -----------------------------------------

def _fake_call(parsed: dict, *, cost: float = 0.001, model: str = "deepseek-chat"):
    """Build a fake (parsed_json, CallResult) pair the way the real
    DeepSeek client does, for use as the patched return value."""
    from shared.deepseek_client import CallResult
    cr = CallResult(
        text="mock", input_tokens=100, output_tokens=50,
        cache_hit_tokens=0, cache_miss_tokens=100, cost_usd=cost,
        model=model, latency_ms=120,
    )
    return parsed, cr


def test_ai_skip_only_runs_rules() -> None:
    txns = [_txn("TESCO", 30.00), _txn("UNKNOWN", 25.00)]
    res = categorise_with_ai(txns, skip=True)
    assert res.rule_count == 1
    assert res.ai_count == 0
    assert res.uncategorised_count == 1
    assert res.ai_cost_usd == 0.0


def test_ai_categorises_unknown_merchants() -> None:
    txns = [
        _txn("TESCO", 30.00),
        _txn("UNKNOWN ARTISAN COFFEE", 8.00),
    ]
    fake_parsed = {
        "categorisations": [
            {"merchant": "UNKNOWN ARTISAN COFFEE", "category": "Food",
             "confidence": 0.85, "reason": "small coffee charge"},
        ]
    }
    with patch("categoriser.ask_deepseek_json_with_stats" if False else
               "shared.deepseek_client.ask_deepseek_json_with_stats",
               return_value=_fake_call(fake_parsed)):
        res = categorise_with_ai(txns)
    assert res.rule_count == 1
    assert res.ai_count == 1
    assert res.uncategorised_count == 0
    # Verify the AI label landed on the right transaction
    target = [t for t in res.categorised if t.merchant == "UNKNOWN ARTISAN COFFEE"][0]
    assert target.category == "Food"
    assert target.category_source == "ai"
    assert target.confidence == 0.85


def test_ai_failure_gracefully_falls_back() -> None:
    txns = [_txn("TESCO", 30.00), _txn("WEIRD MERCHANT", 25.00)]
    with patch("shared.deepseek_client.ask_deepseek_json_with_stats",
               side_effect=RuntimeError("simulated outage")):
        res = categorise_with_ai(txns)
    # Rules still ran fine, AI just did nothing
    assert res.rule_count == 1
    assert res.ai_count == 0
    assert res.uncategorised_count == 1
    assert any("simulated outage" in w or "skipped" in w for w in res.warnings)


def test_ai_invalid_category_falls_to_uncategorised() -> None:
    txns = [_txn("MYSTERY MERCHANT", 50.00)]
    fake_parsed = {
        "categorisations": [
            {"merchant": "MYSTERY MERCHANT", "category": "NotARealCategory",
             "confidence": 0.9, "reason": ""},
        ]
    }
    with patch("shared.deepseek_client.ask_deepseek_json_with_stats",
               return_value=_fake_call(fake_parsed)):
        res = categorise_with_ai(txns)
    target = res.categorised[0]
    assert target.category == "Uncategorised"
    # Confidence got clamped down because the category was rejected.
    assert target.confidence < 0.5


def test_ai_low_confidence_surfaces_clarification() -> None:
    txns = [_txn("AMBIGUOUS MERCHANT", 22.00)]
    fake_parsed = {
        "categorisations": [
            {"merchant": "AMBIGUOUS MERCHANT", "category": "Food",
             "confidence": 0.45, "reason": "could be groceries or shopping"},
        ]
    }
    with patch("shared.deepseek_client.ask_deepseek_json_with_stats",
               return_value=_fake_call(fake_parsed)):
        res = categorise_with_ai(txns)
    assert res.ai_clarifications
    assert res.ai_clarifications[0]["merchant"] == "AMBIGUOUS MERCHANT"
    assert res.ai_clarifications[0]["category"] == "Food"


# ---- user override -------------------------------------------------

def test_user_override_relabels_all_matching_rows() -> None:
    txns = [
        _txn("APPLE STORE", 899.00),
        _txn("APPLE STORE", 99.00, date_offset=2),
        _txn("TESCO", 45.00),
    ]
    txns[0].category = "Subscriptions"
    txns[1].category = "Subscriptions"
    txns[2].category = "Food"
    n = apply_user_override(txns, "APPLE STORE", "Shopping")
    assert n == 2
    assert txns[0].category == "Shopping"
    assert txns[0].category_source == "user"
    assert txns[1].category == "Shopping"
    assert txns[2].category == "Food"  # unchanged


def test_user_override_rejects_invalid_category() -> None:
    txns = [_txn("TESCO", 45.00)]
    n = apply_user_override(txns, "TESCO", "NotARealCategory")
    assert n == 0
