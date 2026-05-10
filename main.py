"""Day 8. CLI entry.

Run a categorisation against a CSV file, print the headline summary,
and write the Excel + CSV outputs to ``outputs/``.

Examples:
    .venv\\Scripts\\python.exe day-08-finance-categoriser\\main.py sample_data\\sample_typical.csv
    .venv\\Scripts\\python.exe day-08-finance-categoriser\\main.py my_statement.csv --skip-ai
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from pipeline import analyse  # noqa: E402
from statement_schema import StatementParseError  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Day 8 personal finance categoriser CLI")
    p.add_argument("csv_path", help="Path to the bank statement CSV")
    p.add_argument("--account-label", default=None, help="Override the account label")
    p.add_argument("--skip-ai", action="store_true", help="Rules-only run; no DeepSeek call")
    args = p.parse_args(argv)

    path = Path(args.csv_path)
    if not path.is_file():
        print(f"File not found: {path}", file=sys.stderr)
        return 2
    raw = path.read_bytes()

    try:
        result = analyse(
            raw,
            source_filename=path.name,
            account_label=args.account_label,
            skip_ai=args.skip_ai,
        )
    except StatementParseError as e:
        print(f"Parse error: {e}", file=sys.stderr)
        return 1

    h = result.headline
    md = result.statement.metadata
    c = result.categorise

    print(f"\nAccount: {md.account_label}   Bank: {md.bank}   {md.period_start.isoformat()} to {md.period_end.isoformat()}")
    print(f"  Transactions: {h.transaction_count}    Distinct merchants: {h.distinct_merchants}")
    print(f"  Total outflow: GBP {h.total_outflow:,.2f}    Total inflow: GBP {h.total_inflow:,.2f}    Net: GBP {h.net:,.2f}")
    if h.savings_rate is not None:
        print(f"  Savings rate: {h.savings_rate * 100:.1f}%")
    print(f"  Biggest spend category: {h.biggest_category}    GBP {h.biggest_category_amount:,.2f}")
    print(f"  Recurring detected: {h.recurring_count}")
    print("\nCategorisation:")
    print(f"  Rule hits:       {c.rule_count}")
    print(f"  AI categorised:  {c.ai_count}    (cost USD {c.ai_cost_usd:.5f}, model {c.ai_model or 'n/a'})")
    print(f"  Income default:  {c.income_count}")
    print(f"  Uncategorised:   {c.uncategorised_count}")

    print("\nWritten:")
    print(f"  {result.xlsx_path}")
    print(f"  {result.transactions_csv}")
    print(f"  {result.categories_csv}")
    if result.pie_path:
        print(f"  {result.pie_path}")
    if result.trend_path and result.trend_path.exists():
        print(f"  {result.trend_path}")

    if result.warnings:
        print("\nWarnings:")
        for w in result.warnings:
            print(f"  - {w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
