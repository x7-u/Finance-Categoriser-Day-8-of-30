"""Day 8. Flat CSV exports.

Two CSVs per analysis:

- ``transactions_<account>_<period>.csv``: every row with its category.
  Columns: date, description, merchant, amount, balance, category,
  category_source, confidence, notes.
- ``categories_<account>_<period>.csv``: one row per category bucket.
  Columns: category, transaction_count, outflow_total, inflow_total,
  net.

Encoding: utf-8-sig so Excel auto-detects UTF-8 on open.

CSV injection defence: any text field that starts with =, +, -, @ is
prefixed with a leading apostrophe (this is the OWASP recommendation).
This avoids someone smuggling a formula in a payee description and
having it execute when the CSV is opened in Excel.
"""
from __future__ import annotations

import csv
from collections.abc import Iterable
from pathlib import Path

from statement_schema import Transaction
from stats import CategoryBucket

_TX_COLUMNS = [
    "date", "description", "merchant", "amount", "balance",
    "category", "category_source", "confidence", "notes",
]


_CAT_COLUMNS = [
    "category", "transaction_count", "outflow_total", "inflow_total", "net",
]


def _safe(value) -> str:
    """Block CSV-injection vectors. Returns the value as a string;
    if it begins with =, +, -, @, prefix with a single apostrophe so
    Excel treats it as text."""
    if value is None:
        return ""
    s = str(value)
    if s and s[0] in ("=", "+", "-", "@"):
        return "'" + s
    return s


def write_transactions_csv(
    txns: Iterable[Transaction],
    out_path: Path,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(_TX_COLUMNS)
        for t in txns:
            w.writerow([
                t.date.isoformat(),
                _safe(t.description),
                _safe(t.merchant),
                f"{t.amount:.2f}",
                "" if t.balance is None else f"{t.balance:.2f}",
                _safe(t.category),
                t.category_source,
                f"{t.confidence:.2f}",
                _safe(t.notes),
            ])
    return out_path


def write_categories_csv(
    buckets: Iterable[CategoryBucket],
    out_path: Path,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(_CAT_COLUMNS)
        for b in buckets:
            w.writerow([
                _safe(b.category),
                b.transaction_count,
                f"{b.outflow_total:.2f}",
                f"{b.inflow_total:.2f}",
                f"{b.net:.2f}",
            ])
    return out_path
