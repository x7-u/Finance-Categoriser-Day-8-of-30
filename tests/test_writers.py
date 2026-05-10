"""Day 8. Tests for CSV + Excel + chart writers."""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

import pytest
from chart import render_pie_png, render_trend_png
from csv_writer import write_categories_csv, write_transactions_csv
from excel_writer import write_workbook
from merchant_dict import FOOD, HOUSING, INCOME, SUBSCRIPTIONS
from openpyxl import load_workbook
from statement_schema import (
    ParsedStatement,
    StatementMetadata,
    Transaction,
)
from stats import (
    category_buckets,
    detect_recurring,
    headline,
    monthly_trend,
)


def _stmt(txns: list[Transaction]) -> ParsedStatement:
    md = StatementMetadata(
        account_label="Test",
        currency="GBP",
        period_start=min(t.date for t in txns),
        period_end=max(t.date for t in txns),
        bank="generic",
        transaction_count=len(txns),
        opening_balance=None,
        closing_balance=None,
    )
    return ParsedStatement(metadata=md, transactions=txns, warnings=[])


def _txn(merchant: str, amount: float, *, day_offset: int = 0, category: str = "Uncategorised") -> Transaction:
    return Transaction(
        date=dt.date(2026, 4, 1) + dt.timedelta(days=day_offset),
        description=merchant,
        merchant=merchant.upper(),
        amount=amount,
        category=category,
        category_source="rule",
        confidence=0.95,
    )


# ---- transactions CSV ---------------------------------------------

def test_transactions_csv_round_trip(tmp_path: Path) -> None:
    txns = [
        _txn("TESCO", 45.0, category=FOOD),
        _txn("RENT", 1000.0, day_offset=1, category=HOUSING),
    ]
    out = tmp_path / "transactions.csv"
    write_transactions_csv(txns, out)
    assert out.exists()
    raw = out.read_text(encoding="utf-8-sig")
    rows = list(csv.reader(raw.splitlines()))
    assert rows[0][0] == "date"
    assert rows[1][2] == "TESCO"
    assert rows[1][3] == "45.00"
    assert rows[1][5] == "Food"


def test_csv_injection_blocked(tmp_path: Path) -> None:
    """Description starting with = / + / - / @ must be neutralised."""
    txns = [_txn("=HYPERLINK(\"evil\")", 50.0, category=FOOD)]
    txns[0].description = '=HYPERLINK("https://evil.example/")'
    out = tmp_path / "tx.csv"
    write_transactions_csv(txns, out)
    raw = out.read_text(encoding="utf-8-sig")
    # The leading apostrophe defangs the formula.
    assert "'=HYPERLINK" in raw


def test_categories_csv_columns(tmp_path: Path) -> None:
    txns = [
        _txn("TESCO", 45.0, category=FOOD),
        _txn("RENT", 1000.0, category=HOUSING),
    ]
    buckets = category_buckets(txns)
    out = tmp_path / "cats.csv"
    write_categories_csv(buckets, out)
    rows = list(csv.reader(out.read_text(encoding="utf-8-sig").splitlines()))
    assert rows[0] == ["category", "transaction_count", "outflow_total", "inflow_total", "net"]
    # Categories present in the body
    body_cats = {r[0] for r in rows[1:]}
    assert FOOD in body_cats
    assert HOUSING in body_cats


# ---- chart writer --------------------------------------------------

def test_render_pie_png_returns_bytes() -> None:
    txns = [
        _txn("RENT", 1000.0, category=HOUSING),
        _txn("TESCO", 100.0, category=FOOD),
        _txn("NETFLIX", 16.0, category=SUBSCRIPTIONS),
    ]
    buckets = category_buckets(txns)
    png = render_pie_png(buckets)
    # PNG magic header
    assert png.startswith(b"\x89PNG")


def test_render_pie_png_handles_no_spend() -> None:
    """All inflows: should still produce a placeholder PNG, not crash."""
    txns = [_txn("SALARY", -3000.0, category=INCOME)]
    buckets = category_buckets(txns)
    png = render_pie_png(buckets)
    assert png.startswith(b"\x89PNG")


def test_render_trend_png_short_period_placeholder() -> None:
    txns = [_txn("RENT", 1000.0, category=HOUSING)]
    rows = monthly_trend(txns)
    png = render_trend_png(rows)
    # Single-month statement falls back to the placeholder
    assert png.startswith(b"\x89PNG")


def test_render_trend_png_multi_month() -> None:
    txns = [
        _txn("RENT MAR", 1000.0, day_offset=-30, category=HOUSING),
        _txn("RENT APR", 1000.0, day_offset=0, category=HOUSING),
    ]
    rows = monthly_trend(txns)
    png = render_trend_png(rows)
    assert png.startswith(b"\x89PNG")


# ---- Excel workbook ------------------------------------------------

def test_excel_workbook_sheets(tmp_path: Path) -> None:
    txns = [
        _txn("SALARY", -3000.0, category=INCOME),
        _txn("RENT", 1000.0, category=HOUSING),
        _txn("TESCO", 50.0, category=FOOD),
    ]
    stmt = _stmt(txns)
    h = headline(txns)
    buckets = category_buckets(txns)
    monthly = monthly_trend(txns)
    recurring = detect_recurring(txns)

    out = tmp_path / "test.xlsx"
    write_workbook(stmt, h, buckets, monthly, recurring, out,
                   pie_png=render_pie_png(buckets))
    assert out.exists()

    wb = load_workbook(out)
    assert wb.sheetnames == ["Summary", "Categories", "Transactions",
                             "Recurring", "Monthly", "Inputs"]
    cats_sheet = wb["Categories"]
    # Header row
    assert cats_sheet.cell(row=1, column=1).value == "Category"
    # Has the expected category rows
    body_cats = {cats_sheet.cell(row=r, column=1).value for r in range(2, cats_sheet.max_row + 1)}
    assert HOUSING in body_cats


def test_excel_currency_format_applied(tmp_path: Path) -> None:
    txns = [_txn("RENT", 1000.0, category=HOUSING)]
    stmt = _stmt(txns)
    h = headline(txns)
    buckets = category_buckets(txns)
    out = tmp_path / "fmt.xlsx"
    write_workbook(stmt, h, buckets, [], [], out, pie_png=render_pie_png(buckets))
    wb = load_workbook(out)
    cats = wb["Categories"]
    # GBP format string
    assert cats.cell(row=2, column=3).number_format.startswith('"£"')
