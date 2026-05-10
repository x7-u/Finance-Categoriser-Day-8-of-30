"""Day 8. Tests for the UK merchant dictionary."""
from __future__ import annotations

import pytest
from merchant_dict import (
    BILLS,
    CASH,
    CATEGORIES,
    FOOD,
    HOUSING,
    INCOME,
    SAVINGS,
    SHOPPING,
    SUBSCRIPTIONS,
    TRANSPORT,
    UNCATEGORISED,
    all_rules,
    category_for,
    match_rule,
)

# ---- enum integrity ----------------------------------------------

def test_categories_unique() -> None:
    assert len(CATEGORIES) == len(set(CATEGORIES))


def test_uncategorised_is_last_logical() -> None:
    assert UNCATEGORISED in CATEGORIES
    # Sanity: 16 buckets total
    assert len(CATEGORIES) == 16


# ---- rule matching ------------------------------------------------

@pytest.mark.parametrize("merchant, expected", [
    ("TESCO STORES 4321", FOOD),
    ("SAINSBURYS S/MKT", FOOD),
    ("NETFLIX.COM", SUBSCRIPTIONS),
    ("SPOTIFY UK LTD", SUBSCRIPTIONS),
    ("AMZN MKTP UK*RTY12", SHOPPING),
    ("AMAZON.CO.UK", SHOPPING),
    ("UBER *TRIP HELP.UBER", TRANSPORT),
    ("TFL TRAVEL CHARGE", TRANSPORT),
    ("BRITISH GAS PAYMENT", BILLS),
    ("VIRGIN MEDIA BROADBAND", BILLS),
    ("EE LIMITED MOBILE", BILLS),
    ("EMPLOYER LTD SALARY APR 2026", INCOME),
    ("TRANSFER TO VANGUARD ISA", SAVINGS),  # ISA fires before TRANSFER TO
    ("LINK ATM CARDTRONICS", CASH),
    ("ACME LETTING RENT APRIL", HOUSING),
])
def test_known_merchants(merchant, expected) -> None:
    assert category_for(merchant) == expected


def test_unknown_returns_uncategorised() -> None:
    assert category_for("WEIRD COMPANY 9XYZ") == UNCATEGORISED


def test_match_rule_returns_none_for_unknown() -> None:
    assert match_rule("UNKNOWN MERCHANT XYZ") is None


def test_match_rule_returns_none_for_blank() -> None:
    assert match_rule("") is None


# ---- order matters: more specific patterns win --------------------

def test_amazon_prime_is_subscription_not_shopping() -> None:
    """AMAZON PRIME UK should be SUBSCRIPTIONS, not SHOPPING."""
    assert category_for("AMAZON PRIME UK") == SUBSCRIPTIONS


def test_isa_transfer_is_savings_not_transfer() -> None:
    """A transfer TO an ISA is Savings, not generic Transfers."""
    # The ISA rule fires before TRANSFER TO in the rule list.
    assert category_for("ISA TRANSFER TO VANGUARD") == SAVINGS


# ---- rule list integrity -----------------------------------------

def test_every_rule_uses_known_category() -> None:
    for rule in all_rules():
        assert rule.category in CATEGORIES, f"Rule {rule.pattern!r} uses unknown category {rule.category!r}"


def test_no_duplicate_patterns() -> None:
    seen: dict[str, str] = {}
    for rule in all_rules():
        if rule.pattern in seen:
            pytest.fail(
                f"Duplicate pattern {rule.pattern!r}: "
                f"first as {seen[rule.pattern]}, then as {rule.category}"
            )
        seen[rule.pattern] = rule.category
