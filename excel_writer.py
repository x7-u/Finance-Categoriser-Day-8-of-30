"""Day 8. Excel writer.

Five sheets:
  1. Summary       headline KPIs, embedded pie chart PNG.
  2. Categories    per-category buckets, with a stripe of GBP totals.
  3. Transactions  every row, with category and confidence.
  4. Recurring     subscription / direct-debit detector output.
  5. Inputs        parsed metadata + raw CSV header echoed for audit.

PNG embed trick: ``BytesIO`` so the file isn't held open at save time
(matters on Windows). Currency cells use the GBP format string from
the Day 3+ pattern.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

from chart import CATEGORY_COLOURS
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Font, PatternFill
from statement_schema import ParsedStatement, Transaction
from stats import CategoryBucket, HeadlineStats, MonthlyRow, RecurringFlag

NAVY_FILL    = PatternFill("solid", fgColor="0A1628")
ORANGE_FILL  = PatternFill("solid", fgColor="FF6B00")
PANEL_FILL   = PatternFill("solid", fgColor="F4F1EA")
GREEN_FILL   = PatternFill("solid", fgColor="D1FAE5")
AMBER_FILL   = PatternFill("solid", fgColor="FEF3C7")
RED_FILL     = PatternFill("solid", fgColor="FEE2E2")

HEADER_FONT = Font(bold=True, color="F4F1EA", size=11)
LABEL_FONT  = Font(bold=True, color="0A1628", size=10)
TITLE_FONT  = Font(bold=True, color="0A1628", size=14)

GBP_FMT     = '"£"#,##0.00;[Red]-"£"#,##0.00'
PCT_FMT     = "0.0%"
DATE_FMT    = "yyyy-mm-dd"


def write_workbook(
    statement: ParsedStatement,
    headline: HeadlineStats,
    buckets: list[CategoryBucket],
    monthly: list[MonthlyRow],
    recurring: list[RecurringFlag],
    out_path: Path,
    *,
    pie_png: bytes | None = None,
    trend_png: bytes | None = None,
) -> Path:
    wb = Workbook()
    _write_summary(wb.active, statement, headline, pie_png, trend_png)
    wb.active.title = "Summary"
    _write_categories(wb.create_sheet("Categories"), buckets)
    _write_transactions(wb.create_sheet("Transactions"), statement.transactions)
    _write_recurring(wb.create_sheet("Recurring"), recurring)
    _write_monthly(wb.create_sheet("Monthly"), monthly)
    _write_inputs(wb.create_sheet("Inputs"), statement)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path


# ----------------------------------------------------------------------
# Sheets
# ----------------------------------------------------------------------

def _write_summary(
    ws,
    stmt: ParsedStatement,
    h: HeadlineStats,
    pie_png: bytes | None,
    trend_png: bytes | None,
) -> None:
    md = stmt.metadata
    ws["A1"] = f"Personal Finance Categoriser   |   {md.account_label}   |   {md.bank.title()}"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:F1")

    rows = [
        ("Period", f"{md.period_start.isoformat()}  to  {md.period_end.isoformat()}"),
        ("Days covered", h.period_days),
        ("Transactions", h.transaction_count),
        ("Distinct merchants", h.distinct_merchants),
        ("Total outflow (GBP)", h.total_outflow),
        ("Total inflow (GBP)", h.total_inflow),
        ("Net (out minus in)", h.net),
        ("Savings rate", h.savings_rate if h.savings_rate is not None else "n/a"),
        ("Biggest spend category", f"{h.biggest_category}    GBP {h.biggest_category_amount:,.2f}"),
        ("Largest single outflow", h.largest_single_outflow),
        ("Largest single inflow", h.largest_single_inflow),
        ("Recurring subscriptions detected", h.recurring_count),
    ]
    for i, (label, value) in enumerate(rows, start=3):
        ws.cell(row=i, column=1, value=label).font = LABEL_FONT
        cell = ws.cell(row=i, column=2, value=value)
        if isinstance(value, float):
            if label == "Savings rate":
                cell.number_format = PCT_FMT
            else:
                cell.number_format = GBP_FMT

    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 32

    if pie_png:
        try:
            img = XLImage(BytesIO(pie_png))
            img.width, img.height = 640, 360
            ws.add_image(img, "D3")
        except Exception:
            pass
    if trend_png:
        try:
            img = XLImage(BytesIO(trend_png))
            img.width, img.height = 640, 280
            ws.add_image(img, "D24")
        except Exception:
            pass


def _write_categories(ws, buckets: list[CategoryBucket]) -> None:
    headers = ["Category", "Transactions", "Outflow (GBP)", "Inflow (GBP)", "Net (GBP)"]
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = HEADER_FONT
        c.fill = NAVY_FILL
        c.alignment = Alignment(horizontal="left")
    buckets_sorted = sorted(buckets, key=lambda b: b.outflow_total, reverse=True)
    for r, b in enumerate(buckets_sorted, start=2):
        ws.cell(row=r, column=1, value=b.category)
        ws.cell(row=r, column=2, value=b.transaction_count)
        ws.cell(row=r, column=3, value=b.outflow_total).number_format = GBP_FMT
        ws.cell(row=r, column=4, value=b.inflow_total).number_format = GBP_FMT
        ws.cell(row=r, column=5, value=b.net).number_format = GBP_FMT
        # Tint the row faintly with the category colour for readability.
        hex_ = CATEGORY_COLOURS.get(b.category, "#FFFFFF").lstrip("#")
        ws.cell(row=r, column=1).fill = PatternFill("solid", fgColor="EFEFEF" if r % 2 == 0 else "FFFFFF")
    for col_letter, width in zip("ABCDE", (20, 14, 16, 16, 16)):
        ws.column_dimensions[col_letter].width = width
    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "A2"


def _write_transactions(ws, txns: list[Transaction]) -> None:
    headers = ["Date", "Description", "Merchant", "Amount (GBP)",
               "Category", "Source", "Confidence", "Notes"]
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = HEADER_FONT
        c.fill = NAVY_FILL
    for r, t in enumerate(txns, start=2):
        ws.cell(row=r, column=1, value=t.date).number_format = DATE_FMT
        ws.cell(row=r, column=2, value=t.description)
        ws.cell(row=r, column=3, value=t.merchant)
        amt_cell = ws.cell(row=r, column=4, value=t.amount)
        amt_cell.number_format = GBP_FMT
        ws.cell(row=r, column=5, value=t.category)
        ws.cell(row=r, column=6, value=t.category_source)
        conf_cell = ws.cell(row=r, column=7, value=t.confidence)
        conf_cell.number_format = "0.00"
        ws.cell(row=r, column=8, value=t.notes)
        # Low-confidence rows get an amber tint so the user can find them.
        if t.category_source == "ai" and t.confidence < 0.6:
            for col in range(1, 9):
                ws.cell(row=r, column=col).fill = AMBER_FILL
    for col_letter, width in zip("ABCDEFGH", (12, 36, 28, 14, 16, 10, 11, 30)):
        ws.column_dimensions[col_letter].width = width
    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "A2"


def _write_recurring(ws, recurring: list[RecurringFlag]) -> None:
    headers = ["Merchant", "Category", "Typical amount (GBP)",
               "Occurrences", "Avg gap (days)", "Last seen"]
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = HEADER_FONT
        c.fill = NAVY_FILL
    for r, f in enumerate(recurring, start=2):
        ws.cell(row=r, column=1, value=f.merchant)
        ws.cell(row=r, column=2, value=f.category)
        ws.cell(row=r, column=3, value=f.typical_amount).number_format = GBP_FMT
        ws.cell(row=r, column=4, value=f.occurrences)
        ws.cell(row=r, column=5, value=f.avg_gap_days)
        ws.cell(row=r, column=6, value=f.last_seen).number_format = DATE_FMT
    for col_letter, width in zip("ABCDEF", (32, 18, 18, 12, 14, 14)):
        ws.column_dimensions[col_letter].width = width
    if recurring:
        ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "A2"


def _write_monthly(ws, rows: list[MonthlyRow]) -> None:
    headers = ["Month", "Outflow (GBP)", "Inflow (GBP)", "Net (GBP)"]
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = HEADER_FONT
        c.fill = NAVY_FILL
    for r, mr in enumerate(rows, start=2):
        ws.cell(row=r, column=1, value=mr.iso_label)
        ws.cell(row=r, column=2, value=mr.outflow).number_format = GBP_FMT
        ws.cell(row=r, column=3, value=mr.inflow).number_format = GBP_FMT
        ws.cell(row=r, column=4, value=mr.net).number_format = GBP_FMT
    for col_letter, width in zip("ABCD", (12, 16, 16, 16)):
        ws.column_dimensions[col_letter].width = width
    ws.freeze_panes = "A2"


def _write_inputs(ws, stmt: ParsedStatement) -> None:
    md = stmt.metadata
    rows = [
        ("Account label", md.account_label),
        ("Currency", md.currency),
        ("Bank format detected", md.bank),
        ("Period", f"{md.period_start.isoformat()}  to  {md.period_end.isoformat()}"),
        ("Transactions parsed", md.transaction_count),
        ("Opening balance", "" if md.opening_balance is None else md.opening_balance),
        ("Closing balance", "" if md.closing_balance is None else md.closing_balance),
    ]
    for i, (label, value) in enumerate(rows, start=1):
        ws.cell(row=i, column=1, value=label).font = LABEL_FONT
        cell = ws.cell(row=i, column=2, value=value)
        if isinstance(value, float):
            cell.number_format = GBP_FMT

    if stmt.warnings:
        ws.cell(row=len(rows) + 2, column=1, value="Parser warnings").font = LABEL_FONT
        for j, w in enumerate(stmt.warnings, start=len(rows) + 3):
            ws.cell(row=j, column=2, value=w)
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 60
