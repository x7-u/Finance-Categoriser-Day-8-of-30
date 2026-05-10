"""Day 8. Tests for the multi-bank CSV parser."""
from __future__ import annotations

import datetime as dt

import pytest
from statement_schema import (
    StatementParseError,
    _parse_amount,
    _parse_date,
    clean_merchant,
    parse_csv,
)

# ---- amount parsing -------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("12.50", 12.50),
    ("-12.50", -12.50),
    ("1,234.56", 1234.56),
    ("(123.45)", -123.45),
    ("£12.99", 12.99),
    ("GBP 5.50", 5.50),
    ("0", 0.0),
    ("", None),
    (None, None),
    ("not a number", None),
    ("1.234,56", 1234.56),  # european format
])
def test_parse_amount(raw, expected) -> None:
    assert _parse_amount(raw) == expected


# ---- date parsing ---------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("01/04/2026", dt.date(2026, 4, 1)),
    ("01-04-2026", dt.date(2026, 4, 1)),
    ("2026-04-01", dt.date(2026, 4, 1)),
    ("01/04/26", dt.date(2026, 4, 1)),
    ("2026-04-01T12:34:56", dt.date(2026, 4, 1)),
    ("01 Apr 2026", dt.date(2026, 4, 1)),
    ("", None),
    ("garbage", None),
])
def test_parse_date_uk_first(raw, expected) -> None:
    assert _parse_date(raw) == expected


# ---- merchant cleaning ----------------------------------------------

def test_clean_merchant_strips_dates() -> None:
    s = clean_merchant("TESCO STORES 4321 ON 14/04/2026")
    assert "14/04" not in s
    assert "TESCO" in s


def test_clean_merchant_strips_ref_numbers() -> None:
    s = clean_merchant("AMAZON RETAIL REF: 1234567890")
    assert "REF" not in s
    assert "AMAZON" in s


def test_clean_merchant_uppercase() -> None:
    assert clean_merchant("netflix.com") == "NETFLIX.COM"


def test_clean_merchant_truncates() -> None:
    long = "A" * 100
    cleaned = clean_merchant(long)
    assert len(cleaned) <= 60


# ---- generic / Santander format -------------------------------------

GENERIC_CSV = (
    "Date,Description,Amount,Balance\r\n"
    "01/04/2026,EMPLOYER LTD SALARY APR 2026,3200.00,5050.00\r\n"
    "02/04/2026,TESCO STORES 4321,-45.00,5005.00\r\n"
    "03/04/2026,NETFLIX.COM,-15.99,4989.01\r\n"
)


def test_parse_generic_basic() -> None:
    parsed = parse_csv(GENERIC_CSV.encode("utf-8"))
    assert parsed.metadata.transaction_count == 3
    assert parsed.metadata.currency == "GBP"
    # Bank detection picks the most-specific match. Generic 4-col layout
    # matches Santander's profile.
    assert parsed.metadata.bank in ("santander", "generic")
    # Amount sign convention: positive=outflow, negative=inflow.
    assert parsed.transactions[0].amount == -3200.0  # salary inflow
    assert parsed.transactions[1].amount == 45.00     # tesco outflow
    assert parsed.transactions[2].amount == 15.99     # netflix outflow


def test_parse_rejects_empty() -> None:
    with pytest.raises(StatementParseError):
        parse_csv(b"")


def test_parse_rejects_no_header() -> None:
    with pytest.raises(StatementParseError):
        parse_csv(b"foo,bar,baz\n1,2,3\n")


def test_parse_skips_blank_lines() -> None:
    csv = (
        "Date,Description,Amount,Balance\r\n"
        "01/04/2026,TEST,-10,90\r\n"
        "\r\n"
        "02/04/2026,TEST2,-20,70\r\n"
    )
    parsed = parse_csv(csv.encode("utf-8"))
    assert parsed.metadata.transaction_count == 2


# ---- HSBC format (separate Paid Out / Paid In columns) -------------

HSBC_CSV = (
    "Date,Type,Description,Paid Out,Paid In,Balance\r\n"
    "01/04/2026,DEP,SALARY,,3200.00,5050.00\r\n"
    "02/04/2026,DEB,TESCO,45.00,,5005.00\r\n"
)


def test_parse_hsbc_split_columns() -> None:
    parsed = parse_csv(HSBC_CSV.encode("utf-8"))
    assert parsed.metadata.bank == "hsbc"
    assert parsed.transactions[0].amount == -3200.0  # paid in becomes inflow
    assert parsed.transactions[1].amount == 45.0     # paid out stays outflow


# ---- Lloyds format --------------------------------------------------

LLOYDS_CSV = (
    "Transaction Date,Transaction Type,Sort Code,Account Number,"
    "Transaction Description,Debit Amount,Credit Amount,Balance\r\n"
    "01/04/2026,FPI,12-34-56,1234,SALARY,,3200.00,5050.00\r\n"
    "02/04/2026,DEB,12-34-56,1234,TESCO,45.00,,5005.00\r\n"
)


def test_parse_lloyds() -> None:
    parsed = parse_csv(LLOYDS_CSV.encode("utf-8"))
    assert parsed.metadata.bank == "lloyds"
    assert parsed.transactions[0].amount == -3200.0
    assert parsed.transactions[1].amount == 45.0


# ---- Monzo format (with currency column) ----------------------------

MONZO_CSV = (
    "Date,Time,Type,Name,Emoji,Category,Amount,Currency,"
    "Local amount,Local currency,Notes and #tags,Address,Receipt,Description\r\n"
    "01/04/2026,09:00,Faster payment,EMPLOYER LTD,,,3200.00,GBP,3200.00,GBP,Salary,,,EMPLOYER LTD\r\n"
    "02/04/2026,12:30,Card payment,TESCO,,,-45.00,GBP,-45.00,GBP,,Liverpool St,,TESCO\r\n"
)


def test_parse_monzo() -> None:
    parsed = parse_csv(MONZO_CSV.encode("utf-8"))
    assert parsed.metadata.bank == "monzo"
    assert parsed.metadata.transaction_count == 2
    assert parsed.transactions[0].amount == -3200.0
    assert parsed.transactions[1].amount == 45.0


def test_parse_monzo_skips_non_gbp_rows() -> None:
    monzo_with_eur = MONZO_CSV + (
        "03/04/2026,18:00,Card payment,GERMAN CAFE,,,15.50,EUR,15.50,EUR,,,,GERMAN CAFE\r\n"
    )
    parsed = parse_csv(monzo_with_eur.encode("utf-8"))
    # The EUR row is skipped; we still have 2 transactions
    assert parsed.metadata.transaction_count == 2
    assert any("EUR" in w for w in parsed.warnings)


# ---- Encoding fallback ----------------------------------------------

def test_parse_cp1252_fallback() -> None:
    # Pound sign encoded as cp1252 byte 0xA3
    csv_bytes = (
        b"Date,Description,Amount,Balance\r\n"
        b"01/04/2026,TEST \xa3 sign,-10.00,90.00\r\n"
    )
    parsed = parse_csv(csv_bytes)
    assert parsed.metadata.transaction_count == 1
    assert "£" in parsed.transactions[0].description or "?" in parsed.transactions[0].description


def test_parse_utf8_bom() -> None:
    csv_bytes = "﻿" + GENERIC_CSV
    parsed = parse_csv(csv_bytes.encode("utf-8-sig"))
    assert parsed.metadata.transaction_count == 3


# ---- Sort order -----------------------------------------------------

def test_transactions_sorted_by_date() -> None:
    csv = (
        "Date,Description,Amount,Balance\r\n"
        "10/04/2026,LATER,-10,100\r\n"
        "01/04/2026,EARLIER,-5,110\r\n"
    )
    parsed = parse_csv(csv.encode("utf-8"))
    assert parsed.transactions[0].date < parsed.transactions[1].date
    assert parsed.metadata.period_start == dt.date(2026, 4, 1)
    assert parsed.metadata.period_end == dt.date(2026, 4, 10)
