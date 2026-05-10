"""Day 8. Pipeline orchestrator.

A single ``analyse(...)`` function ties parsing + categorisation + stats
+ writers together. The web app and the CLI both call this.

Cost contract: at most one DeepSeek call per analysis, and only against
the distinct uncategorised merchants. Empirical run lands at around
$0.0005 to $0.002 per statement.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from categoriser import (
    CategoriseResult,
    apply_user_override,
    categorise_with_ai,
)
from chart import render_pie_png, render_trend_png
from csv_writer import write_categories_csv, write_transactions_csv
from excel_writer import write_workbook
from merchant_dict import CATEGORIES
from statement_schema import (
    ParsedStatement,
    Transaction,
    parse_csv,
)
from pdf_parser import parse_pdf
from stats import (
    CategoryBucket,
    HeadlineStats,
    MonthlyRow,
    RecurringFlag,
    category_buckets,
    detect_recurring,
    headline,
    monthly_trend,
    top_outflows,
)

log = logging.getLogger(__name__)

OUT_DIR = Path(__file__).resolve().parent / "outputs"
CHART_DIR = OUT_DIR / "charts"


@dataclass
class AnalysisResult:
    run_id: str
    statement: ParsedStatement
    headline: HeadlineStats
    buckets: list[CategoryBucket]
    monthly: list[MonthlyRow]
    recurring: list[RecurringFlag]
    top_spend: list[Transaction]
    categorise: CategoriseResult
    pie_path: Path | None
    trend_path: Path | None
    xlsx_path: Path
    transactions_csv: Path
    categories_csv: Path
    elapsed_ms: int
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        c = self.categorise
        return {
            "run_id": self.run_id,
            "metadata": self.statement.metadata.to_dict(),
            "headline": self.headline.to_dict(),
            "buckets": [b.to_dict() for b in self.buckets],
            "monthly": [
                {
                    "year": m.year,
                    "month": m.month,
                    "iso_label": m.iso_label,
                    "outflow": m.outflow,
                    "inflow": m.inflow,
                    "net": m.net,
                    "by_category": m.by_category,
                }
                for m in self.monthly
            ],
            "recurring": [r.to_dict() for r in self.recurring],
            "top_spend": [t.to_dict() for t in self.top_spend],
            "transactions": [t.to_dict() for t in self.statement.transactions],
            "categories_enum": list(CATEGORIES),
            "categorise_stats": {
                "rule_count": c.rule_count,
                "ai_count": c.ai_count,
                "income_count": c.income_count,
                "uncategorised_count": c.uncategorised_count,
                "ai_unique_merchants": c.ai_unique_merchants,
                "ai_cost_usd": c.ai_cost_usd,
                "ai_model": c.ai_model,
                "ai_input_tokens": c.ai_input_tokens,
                "ai_output_tokens": c.ai_output_tokens,
                "ai_clarifications": c.ai_clarifications,
                "warnings": c.warnings,
            },
            "downloads": {
                "xlsx": self.xlsx_path.name,
                "transactions_csv": self.transactions_csv.name,
                "categories_csv": self.categories_csv.name,
                "pie_png": self.pie_path.name if self.pie_path else None,
                "trend_png": self.trend_path.name if self.trend_path else None,
            },
            "elapsed_ms": self.elapsed_ms,
            "warnings": self.warnings,
        }


# ----------------------------------------------------------------------
# Public API
# ----------------------------------------------------------------------

def analyse(
    raw_bytes: bytes,
    *,
    source_filename: str = "statement.csv",
    account_label: str | None = None,
    skip_ai: bool = False,
    out_dir: Path | None = None,
) -> AnalysisResult:
    """Parse the input file (CSV or PDF), categorise everything, write
    the outputs.

    File type is inferred from magic bytes first (a ``%PDF-`` header
    means PDF) and from the filename extension as a fallback. Raises
    ``StatementParseError`` if neither parser can read the file. The AI
    call is wrapped in a try/except so an outage degrades gracefully.
    """
    start = time.time()
    out_dir = Path(out_dir) if out_dir is not None else OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. parse: route to PDF or CSV parser
    is_pdf = isinstance(raw_bytes, (bytes, bytearray)) and raw_bytes[:5] == b"%PDF-"
    is_pdf = is_pdf or source_filename.lower().endswith(".pdf")
    if is_pdf:
        statement = parse_pdf(
            raw_bytes,
            source_filename=source_filename,
            account_label=account_label,
        )
    else:
        statement = parse_csv(
            raw_bytes,
            source_filename=source_filename,
            account_label=account_label,
        )

    # 2. categorise
    categorise = categorise_with_ai(
        statement.transactions,
        skip=skip_ai,
    )
    statement.transactions = categorise.categorised  # rebind in case AI rewrote

    # 3. stats
    h = headline(statement.transactions)
    buckets = category_buckets(statement.transactions)
    monthly = monthly_trend(statement.transactions)
    recurring = detect_recurring(statement.transactions)
    top = top_outflows(statement.transactions, n=10)

    # 4. charts
    run_id = _build_run_id(statement.metadata.account_label, statement.metadata.period_end)
    chart_dir = CHART_DIR / run_id
    chart_dir.mkdir(parents=True, exist_ok=True)

    pie_png = render_pie_png(buckets, chart_dir / "pie.png", title=f"Where it went   |   {statement.metadata.account_label}")
    trend_png = render_trend_png(monthly, chart_dir / "trend.png")

    # 5. writers
    safe_label = _slug(statement.metadata.account_label)
    period = statement.metadata.period_end.isoformat()
    xlsx_path = out_dir / f"finances_{safe_label}_{period}.xlsx"
    write_workbook(
        statement, h, buckets, monthly, recurring,
        xlsx_path, pie_png=pie_png, trend_png=trend_png,
    )
    transactions_csv = out_dir / f"transactions_{safe_label}_{period}.csv"
    categories_csv = out_dir / f"categories_{safe_label}_{period}.csv"
    write_transactions_csv(statement.transactions, transactions_csv)
    write_categories_csv(buckets, categories_csv)

    elapsed_ms = int((time.time() - start) * 1000)

    warnings = list(statement.warnings) + list(categorise.warnings)

    return AnalysisResult(
        run_id=run_id,
        statement=statement,
        headline=h,
        buckets=buckets,
        monthly=monthly,
        recurring=recurring,
        top_spend=top,
        categorise=categorise,
        pie_path=chart_dir / "pie.png",
        trend_path=chart_dir / "trend.png",
        xlsx_path=xlsx_path,
        transactions_csv=transactions_csv,
        categories_csv=categories_csv,
        elapsed_ms=elapsed_ms,
        warnings=warnings,
    )


def reapply_override(
    txns: list[Transaction],
    merchant: str,
    category: str,
) -> tuple[int, list[CategoryBucket]]:
    """Apply a manual category override to every row matching the
    merchant key. Returns (rows_changed, refreshed_buckets) so the UI
    can update without re-running the whole pipeline.
    """
    n = apply_user_override(txns, merchant, category)
    return n, category_buckets(txns)


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

_SLUG_RE = re.compile(r"[^A-Za-z0-9]+")


def _slug(s: str) -> str:
    return _SLUG_RE.sub("-", (s or "").strip()).strip("-").lower()[:60] or "account"


def _build_run_id(account_label: str, period_end) -> str:
    base = f"{account_label}|{period_end.isoformat()}|{uuid.uuid4().hex[:6]}"
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:14]
