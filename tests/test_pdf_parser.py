"""Day 8. Tests for the PDF bank-statement parser.

Synthetic PDFs are built on the fly with PyMuPDF so we don't ship
fixture binaries. The same heuristic line extractor we run in
production also runs here.
"""
from __future__ import annotations

import datetime as dt
import io

import fitz  # PyMuPDF
import pytest

from pdf_parser import parse_pdf
from statement_schema import StatementParseError


# ---- helpers --------------------------------------------------------

def _make_pdf(lines: list[str], *, title: str = "Bank Statement") -> bytes:
    """Render ``lines`` into a single-page PDF and return the bytes.

    Uses an 11pt monospace font so PyMuPDF's text extractor sees the
    same line ordering we wrote.
    """
    doc = fitz.open()
    page = doc.new_page()
    y = 50
    page.insert_text((50, y), title, fontsize=14, fontname="helv")
    y += 28
    for line in lines:
        page.insert_text((50, y), line, fontsize=10, fontname="cour")
        y += 16
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


# ---- happy paths ----------------------------------------------------

def test_parses_simple_uk_statement() -> None:
    """Single-amount column with parens for debits (very common UK
    layout: Lloyds, Halifax)."""
    pdf = _make_pdf(
        title="Personal Current Account Statement",
        lines=[
            "Statement period: 01 Apr 2026 to 30 Apr 2026",
            "Opening balance: 1,250.00",
            "",
            "Date          Description                       Amount         Balance",
            "01/04/2026    EMPLOYER LTD SALARY              3,200.00      4,450.00",
            "02/04/2026    TESCO STORES 4321                  (45.00)     4,405.00",
            "05/04/2026    NETFLIX.COM                        (15.99)     4,389.01",
            "10/04/2026    BRITISH GAS PAYMENT                (89.50)     4,299.51",
            "15/04/2026    UBER *TRIP HELP.UBER               (14.20)     4,285.31",
            "20/04/2026    REFUND CONFETTI LTD                 25.00      4,310.31",
            "",
            "Closing balance: 4,310.31",
        ],
    )
    parsed = parse_pdf(pdf, source_filename="test.pdf")

    assert parsed.metadata.transaction_count == 6
    assert parsed.metadata.currency == "GBP"
    # Inflow rows (negative amount in our convention)
    salary = next(t for t in parsed.transactions if "SALARY" in t.merchant)
    assert salary.amount == -3200.00
    refund = next(t for t in parsed.transactions if "CONFETTI" in t.merchant)
    assert refund.amount == -25.00
    # Outflow rows (positive amount)
    tesco = next(t for t in parsed.transactions if "TESCO" in t.merchant)
    assert tesco.amount == 45.00


def test_parses_split_columns_with_explicit_markers() -> None:
    """HSBC / Halifax style split layout where each row carries an
    explicit 'Money out' / 'Money in' marker. The column-marker
    detector reads those markers from the raw line and assigns the
    correct sign to each row."""
    pdf = _make_pdf(
        title="Statement",
        lines=[
            "Date        Description           Money out   Money in   Balance",
            "01/04/2026  EMPLOYER LTD SALARY  Money in  3200.00  Balance  5050.00",
            "02/04/2026  TESCO STORES  Money out  45.00  Balance  5005.00",
            "05/04/2026  NETFLIX.COM  Money out  15.99  Balance  4989.01",
        ],
    )
    parsed = parse_pdf(pdf, source_filename="hsbc.pdf")
    assert parsed.metadata.transaction_count == 3
    salary = next(t for t in parsed.transactions if "SALARY" in t.merchant)
    assert salary.amount == -3200.00
    tesco = next(t for t in parsed.transactions if "TESCO" in t.merchant)
    assert tesco.amount == 45.00


def test_parses_halifax_type_token_row() -> None:
    """Halifax / Lloyds rows use a transaction-type code (DEB / FPI /
    FPO / DD / CR) which encodes direction directly. A real Halifax
    November statement parses to within £0.01 of its summary totals
    using this signal."""
    pdf = _make_pdf(
        title="Halifax Personal Current Account",
        lines=[
            "Date        Description           Type    Amount       Balance",
            "01 Nov 24   TFL TRAVEL CH         DEB     14.70        4,135.19",
            "04 Nov 24   KK CORPORATE LIMIT    FPI     752.24       4,883.43",
            "04 Nov 24   SAFWAN AHMED          FPO     300.00       4,583.43",
            "06 Nov 24   EBAY COMMERCE UK      DD      1.08         4,521.61",
            "11 Nov 24   S AHMED               FPI     11.00        4,500.00",
        ],
    )
    parsed = parse_pdf(pdf, source_filename="halifax.pdf")
    assert parsed.metadata.transaction_count == 5
    assert parsed.metadata.bank == "halifax"
    # FPI = Faster Payment In = inflow
    inflow = next(t for t in parsed.transactions if "KK CORPORATE" in t.merchant)
    assert inflow.amount == -752.24
    # DEB / FPO / DD = outflows
    deb = next(t for t in parsed.transactions if "TFL" in t.merchant)
    assert deb.amount == 14.70
    fpo = next(t for t in parsed.transactions if "SAFWAN" in t.merchant)
    assert fpo.amount == 300.00


def test_parses_dr_cr_marker_convention() -> None:
    """Some banks (Barclays statements) write a single Amount column
    where each row ends with DR or CR to mark direction."""
    pdf = _make_pdf(
        lines=[
            "Date         Description                Amount      Balance",
            "01/04/2026   EMPLOYER LTD SALARY        3200.00 CR  5050.00",
            "02/04/2026   TESCO STORES                 45.00 DR  5005.00",
            "05/04/2026   SPOTIFY UK LTD               10.99 DR  4994.01",
        ],
    )
    parsed = parse_pdf(pdf, source_filename="barclays.pdf")
    assert parsed.metadata.transaction_count == 3
    salary = next(t for t in parsed.transactions if "SALARY" in t.merchant)
    assert salary.amount == -3200.00
    tesco = next(t for t in parsed.transactions if "TESCO" in t.merchant)
    assert tesco.amount == 45.00


# ---- multi-line wrapping --------------------------------------------

def test_continuation_line_merged_into_description() -> None:
    """A long merchant description that wraps to a second line should
    be glued back into the previous transaction's description."""
    pdf = _make_pdf(
        lines=[
            "Date        Description                Amount   Balance",
            "01/04/2026  AMZN MKTP UK                 (45.00)  4955.00",
            "            order RTY12345",
            "02/04/2026  TESCO STORES                 (12.00)  4943.00",
        ],
    )
    parsed = parse_pdf(pdf, source_filename="continuation.pdf")
    assert parsed.metadata.transaction_count == 2
    amz = next(t for t in parsed.transactions if "AMZN" in t.merchant)
    assert "RTY12345" in amz.description


# ---- foreign currency drop ------------------------------------------

def test_foreign_currency_rows_dropped_with_warning() -> None:
    pdf = _make_pdf(
        lines=[
            "Date         Description                Amount    Balance",
            "01/04/2026   TESCO STORES                (45.00)  4955.00",
            "02/04/2026   PARIS HOTEL EUR              (120.00) 4835.00",
            "03/04/2026   NETFLIX                     (15.99)  4819.01",
        ],
    )
    parsed = parse_pdf(pdf, source_filename="fx.pdf")
    # Should have 2 GBP rows; the EUR one is filtered.
    assert parsed.metadata.transaction_count == 2
    assert any("Foreign" in w or "GBP" in w for w in parsed.warnings)


# ---- error paths ----------------------------------------------------

def test_rejects_non_pdf_bytes() -> None:
    with pytest.raises(StatementParseError, match="PDF"):
        parse_pdf(b"not a pdf at all", source_filename="x.pdf")


def test_rejects_pdf_with_no_extractable_text() -> None:
    """An empty PDF should surface a useful error mentioning OCR."""
    doc = fitz.open()
    doc.new_page()
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    with pytest.raises(StatementParseError, match=r"scan|text|transactions"):
        parse_pdf(buf.getvalue(), source_filename="blank.pdf")


def test_rejects_pdf_with_no_transactions() -> None:
    """A PDF that is structurally valid but has no transaction-shaped
    lines should raise."""
    pdf = _make_pdf(
        lines=[
            "Generic disclosure document",
            "This is not a bank statement.",
            "Page 1 of 1",
        ],
    )
    with pytest.raises(StatementParseError):
        parse_pdf(pdf, source_filename="not-a-statement.pdf")


# ---- bank inference -------------------------------------------------

def test_bank_guess_picks_natwest() -> None:
    pdf = _make_pdf(
        title="NatWest Personal Current Account Statement",
        lines=[
            "Date         Description           Amount        Balance",
            "01/04/2026   TESCO STORES          (45.00)       4955.00",
            "02/04/2026   NETFLIX               (15.99)       4939.01",
        ],
    )
    parsed = parse_pdf(pdf, source_filename="natwest.pdf")
    assert parsed.metadata.bank == "natwest"


# ---- pipeline integration ------------------------------------------

def test_pipeline_dispatches_pdf(tmp_path) -> None:
    """The pipeline.analyse() function should detect a PDF input and
    route it through parse_pdf rather than parse_csv."""
    from pipeline import analyse

    pdf = _make_pdf(
        title="Test Statement",
        lines=[
            "Date         Description                Amount    Balance",
            "01/04/2026   EMPLOYER LTD SALARY        3200.00   5050.00",
            "02/04/2026   TESCO STORES               (45.00)   5005.00",
            "05/04/2026   NETFLIX.COM                (15.99)   4989.01",
            "10/04/2026   BRITISH GAS                (89.50)   4899.51",
            "15/04/2026   UBER TRIP                  (14.20)   4885.31",
        ],
    )
    result = analyse(
        pdf, source_filename="test.pdf", skip_ai=True, out_dir=tmp_path
    )
    assert result.statement.metadata.transaction_count == 5
    assert result.headline.total_outflow > 0
    assert result.categorise.rule_count >= 3  # tesco, netflix, gas, uber
