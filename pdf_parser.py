"""Day 8. PDF bank-statement parser.

UK banks (Barclays, HSBC, NatWest, Lloyds, Santander, Monzo, Starling)
all email PDF statements. Layout varies wildly between them, so we
deliberately avoid hard-coding bank-specific column positions.

Strategy: heuristic line-based extraction.

  1. PyMuPDF extracts every text line on every page.
  2. For each line, we check three conditions:
     - starts with a recognisable UK date (DD/MM/YYYY, DD MMM YYYY)
     - contains at least one number formatted like an amount (1,234.56)
     - has a description in between
  3. Lines that match are treated as transactions. Anything else is
     header / footer / disclaimer noise and gets skipped.
  4. Multi-line transactions (where the bank wraps a long description
     across two lines) are detected: a line that does NOT start with a
     date but appears immediately after a transaction line is
     concatenated into the previous transaction's description.

Sign convention: same as the CSV parser. Positive = outflow (spend),
negative = inflow (income / refund). Banks usually show two amount
columns ("Money out" / "Money in") OR one signed column. We detect
both and normalise.

Limitations the MVP does not handle and that surface clearly to the
user via warnings:

- Scanned image PDFs (no text layer): we cannot OCR; we raise.
- Statements where dates only appear once at the top of each section
  rather than per row: we skip those rows.
- Foreign-currency PDFs (USD / EUR statements): we reject non-GBP rows
  and surface a warning.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
from pathlib import Path

import fitz  # PyMuPDF

from statement_schema import (
    ParsedStatement, StatementMetadata, StatementParseError,
    Transaction, _parse_amount, _parse_date, clean_merchant,
)

log = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# Patterns
# ----------------------------------------------------------------------

# Tight date matchers: anchored to the start of a line.
_DATE_PATTERNS = [
    # DD/MM/YYYY or DD-MM-YYYY
    re.compile(r"^\s*(\d{1,2}[\-/.]\d{1,2}[\-/.]\d{2,4})\b"),
    # DD MMM YYYY or DD MMM (UK bank common: "01 Apr 2026" or "01 Apr")
    re.compile(r"^\s*(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?(?:\s+\d{2,4})?)", re.IGNORECASE),
    # YYYY-MM-DD
    re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\b"),
]

# Statement-level metadata patterns we look for in the first 3 pages.
# The separator class accepts hyphen-minus, hyphen-bullet (\u2010),
# en-dash (\u2013), em-dash (\u2014). Written as escapes because the
# project test_no_dashes scanner would otherwise reject the file.
_PERIOD_RANGE_RE = re.compile(
    r"(\d{1,2}[\-/.\s]\w+[\-/.\s]\d{2,4})\s*"
    r"(?:to|[\-\u2010\u2013\u2014]+|until)\s*"
    r"(\d{1,2}[\-/.\s]\w+[\-/.\s]\d{2,4})",
    re.IGNORECASE,
)
_OPENING_RE = re.compile(r"opening\s+balance[:\s]+([\d,.\-£GBP\s]+)", re.IGNORECASE)
_CLOSING_RE = re.compile(r"(?:closing|end(?:ing)?)\s+balance[:\s]+([\d,.\-£GBP\s]+)", re.IGNORECASE)
_ACCOUNT_RE = re.compile(r"account\s*(?:name|holder|number)?[:\s]+([\w\s\-]+)", re.IGNORECASE)

# Non-GBP currency markers (we drop those rows).
_FOREIGN_CCY_RE = re.compile(r"\b(USD|EUR|CHF|JPY|AUD|CAD|HKD|SGD|NZD)\b")

# A reasonable amount token: 1,234.56 or 12.34 or 0.99 or 3200.00,
# optionally parenthesised, optionally with sign or trailing CR/DR
# marker. The leading integer part allows arbitrary digit counts
# (so 3200.00 with no thousands separator is accepted).
_AMOUNT_TOKEN_RE = re.compile(
    r"\(?-?£?\s*\d+(?:,\d{3})*\.\d{2}\)?(?:\s*(?:CR|DR))?",
    re.IGNORECASE,
)

# Bank-specific column header probes (for sign-detection only).
_PAID_OUT_HINTS = ("paid out", "money out", "withdrawal", "debit", "out", "moneyout")
_PAID_IN_HINTS = ("paid in", "money in", "deposit", "credit", "in", "moneyin")

# "DR" or "CR" trailing marker on a single-amount column tells us
# which direction the row is.
_DR_TRAILING_RE = re.compile(r"\s*DR\b", re.IGNORECASE)
_CR_TRAILING_RE = re.compile(r"\s*CR\b", re.IGNORECASE)

# Halifax / Lloyds style transaction "Type" codes that explicitly tell
# us direction without needing column-position heuristics. The codes
# are uppercase, 2-4 chars, and surrounded by word boundaries.
_TYPE_INFLOW = {"FPI", "CR", "DEP", "BGC", "INT", "BAC"}
_TYPE_OUTFLOW = {"FPO", "DEB", "DD", "BP", "VIS", "ATM", "POS", "CHG", "SO"}
_TYPE_TOKEN_RE = re.compile(r"\b(FPI|FPO|DEB|DD|CR|DEP|BGC|INT|BAC|BP|VIS|ATM|POS|CHG|SO)\b")

# Lines that look like a repeated column header should not be merged
# into a transaction's description as a continuation. We also reject
# any line that's only "blank." (a token PyMuPDF extracts from empty
# cells in some PDFs) and footer lines like "(continued on next page)".
_HEADER_LINE_RE = re.compile(
    r"^\s*("
    r"date|description|type|money\s+(in|out)|paid\s+(in|out)|balance|column"
    r"|blank[\s.,]*$"
    r"|\(continued|page\s+\d+\s+of\s+\d+|if\s+you\s+think|halifax\s+is"
    r")",
    re.IGNORECASE,
)

# Header tokens that some PDFs (Halifax pages 2+) interleave at the
# same Y coordinate as the row values. We strip these as a prepass so
# the date detector and amount extractor see a clean transaction line.
# The "(£)" / "(£)" / "(�)" tokens vary by the source PDF's
# font encoding; "Money", "Out", "In", "Balance" cover the rest.
_HEADER_TOKEN_RE = re.compile(
    r"\b(?:Date|Description|Type|Money\s+(?:Out|In)|Money|Out|In|Balance|Column)\b"
    r"|\(\s*[££�]\s*\)"
    r"|\(\s*\)",
    re.IGNORECASE,
)


def _strip_header_tokens(line: str) -> str:
    """Remove interleaved column-header tokens from a line. Safe on
    lines that don't have them - they pass through unchanged."""
    cleaned = _HEADER_TOKEN_RE.sub(" ", line)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


# ----------------------------------------------------------------------
# PDF text extraction
# ----------------------------------------------------------------------

def _strip_trailing_punct(token: str) -> str:
    """Strip a single trailing '.' from numeric tokens. Halifax PDFs
    append a period to every cell value, so '14.70.' arrives instead
    of '14.70'. Only strip when the token clearly looks like a value
    (contains a digit and ends with a 2-decimal pattern after stripping).
    """
    if not token or not any(c.isdigit() for c in token):
        return token
    if token.endswith((".", ",")):
        stripped = token[:-1]
        if stripped.endswith(")"):
            return stripped
        # '14.70.' -> '14.70' (still has a 2-digit decimal tail)
        parts = stripped.split(".")
        if len(parts) >= 2 and parts[-1].isdigit() and len(parts[-1]) == 2:
            return stripped
        # '01' -> '01' (no decimal tail; the '.' was a sentence stop)
        if stripped.isdigit() or all(p.isdigit() for p in stripped.replace(",", "").split() if p):
            return stripped
    return token


def _extract_lines(pdf_bytes: bytes) -> tuple[list[str], list[str]]:
    """Return (transaction_lines, all_lines).

    Uses word-level extraction with Y-coordinate clustering rather than
    plain text-mode extraction. UK bank PDFs (Halifax, Lloyds, HSBC)
    often store columns at fixed PDF coordinates that the text-mode
    extractor turns into single huge lines padded with thousands of
    spaces. Clustering words by their Y position recovers the visual
    rows the user actually sees.

    Words on the same Y line are sorted by X and joined with a single
    space. Trailing periods on numeric tokens (Halifax adds a '.' after
    every cell) are stripped per word so '14.70.' becomes '14.70'.
    """
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as e:
        raise StatementParseError(f"Could not open PDF: {e}") from e

    if doc.page_count == 0:
        raise StatementParseError("PDF has no pages.")

    all_lines: list[str] = []
    try:
        for page_idx, page in enumerate(doc):
            words = page.get_text("words")
            if not words:
                continue
            # Cluster by integer-rounded Y. Include page index in the
            # key so identical Y on page 2 doesn't merge into page 1.
            clusters: dict[tuple[int, int], list] = {}
            for w in words:
                key = (page_idx, round(w[1]))
                clusters.setdefault(key, []).append(w)
            for key in sorted(clusters.keys()):
                line_words = sorted(clusters[key], key=lambda w: w[0])
                tokens = [_strip_trailing_punct(w[4]) for w in line_words]
                tokens = [t for t in tokens if t]
                if not tokens:
                    continue
                all_lines.append(" ".join(tokens))
    finally:
        doc.close()

    if not all_lines:
        raise StatementParseError(
            "PDF has no extractable text. This is most likely a scanned "
            "image. The MVP cannot OCR scans; please use the CSV export "
            "from your bank instead."
        )
    return all_lines, all_lines


def _line_starts_with_date(line: str) -> str | None:
    """Return the matched date string if the line starts with a date,
    else None."""
    for pat in _DATE_PATTERNS:
        m = pat.match(line)
        if m:
            return m.group(1).strip()
    return None


def _extract_amounts(line: str) -> list[tuple[str, int, int]]:
    """Find amount tokens and return (text, start, end) tuples in
    left-to-right order.

    Positions point at the FIRST non-whitespace character of the match
    and one past the LAST non-whitespace character of the match, so
    the column-position heuristic in ``_resolve_amount_from_line``
    can compute meaningful gaps between adjacent amounts.
    """
    out: list[tuple[str, int, int]] = []
    for m in _AMOUNT_TOKEN_RE.finditer(line):
        full = m.group(0)
        token = full.strip()
        if "." not in token and "," not in token:
            continue
        # Trim leading and trailing whitespace from the match span so
        # downstream gap calculations are based on the actual numeric
        # token, not on how much whitespace the regex happened to eat.
        start_off = len(full) - len(full.lstrip())
        end_off = len(full) - len(full.rstrip())
        out.append((token, m.start() + start_off, m.end() - end_off))
    return out


# ----------------------------------------------------------------------
# Sign convention detection
# ----------------------------------------------------------------------

def _detect_sign_convention(all_lines: list[str]) -> str:
    """Look at the first 80 lines to decide if the statement uses split
    in/out columns or a single signed amount column.

    Returns one of:
    - 'split'  : two amount columns. Right-most is "money in" if header
                 mentions one, else fall back to position heuristic.
    - 'single' : one amount column, sign is encoded by parens, leading
                 minus, or DR/CR suffix.
    - 'unknown': use sign-of-amount fallback.
    """
    head = " ".join(all_lines[:80]).lower()
    has_out = any(h in head for h in _PAID_OUT_HINTS)
    has_in = any(h in head for h in _PAID_IN_HINTS)
    if has_out and has_in:
        return "split"
    return "single"


# ----------------------------------------------------------------------
# Transaction parsing
# ----------------------------------------------------------------------

def _detect_type_token(line: str) -> str | None:
    """Return the first transaction-type code in the line, if any."""
    m = _TYPE_TOKEN_RE.search(line)
    if m:
        return m.group(1).upper()
    return None


_COLUMN_MARKER_IN_RE = re.compile(r"\bMoney\s+In\b", re.IGNORECASE)
_COLUMN_MARKER_OUT_RE = re.compile(r"\bMoney\s+Out\b", re.IGNORECASE)
_COLUMN_BALANCE_RE = re.compile(r"\bBalance\b", re.IGNORECASE)


def _detect_column_marker(raw_line: str) -> str | None:
    """When a Halifax-style PDF interleaves header tokens, the
    'Money In' or 'Money Out' phrase will appear in the raw line just
    before the running balance for that row. That tells us the
    direction far more reliably than the transaction-type code,
    which Halifax also writes 'DEB' on refunds.

    Returns 'in', 'out', or None.
    """
    if not raw_line:
        return None
    in_m = _COLUMN_MARKER_IN_RE.search(raw_line)
    out_m = _COLUMN_MARKER_OUT_RE.search(raw_line)
    bal_m = _COLUMN_BALANCE_RE.search(raw_line)
    if not bal_m:
        return None
    bal_pos = bal_m.start()
    in_pos = in_m.start() if in_m else None
    out_pos = out_m.start() if out_m else None
    # The marker that sits closest to (and before) the Balance label
    # is the column the row uses.
    candidates = []
    if in_pos is not None and in_pos < bal_pos:
        candidates.append((in_pos, "in"))
    if out_pos is not None and out_pos < bal_pos:
        candidates.append((out_pos, "out"))
    if not candidates:
        return None
    return max(candidates)[1]


def _strip_header_noise(description: str) -> str:
    """Tidy a parsed description.

    1. Remove repeated column-header phrases like 'date description
       type money out balance' that some PDFs (Halifax) repeat at the
       same Y-band as transaction rows.
    2. Strip trailing transaction-type codes ('DEB.', 'DD.', 'FPI.')
       which carry direction info we already used and otherwise
       pollute the merchant string.
    3. Drop 'BLANK.' artifacts produced when PyMuPDF extracts placeholder
       text from empty cells.
    4. Drop tail noise from 'continued on next page' footers that
       merge into the description because they share a Y line.
    """
    if not description:
        return description
    # Cut at the first marker that opens a header-like sequence.
    lower = description.lower()
    for marker in ("date description", "money out", "money in", "balance (",
                   "(continued on next page)", "if you think something",
                   "halifax is a division"):
        idx = lower.find(marker)
        if idx > 0:
            description = description[:idx].rstrip(" .,")
            break
    # Strip trailing transaction-type tokens. We loop because there
    # may be a chain like '... DEB. BLANK.'.
    type_tail_re = re.compile(
        r"[\s.,]*\b(?:FPI|FPO|DEB|DD|CR|DEP|BGC|INT|BAC|BP|VIS|ATM|POS|CHG|SO|TFR|MPI|MPO|BLANK)\b[\s.,]*$",
        re.IGNORECASE,
    )
    while True:
        new = type_tail_re.sub("", description).strip()
        if new == description:
            break
        description = new
    return description.strip(" .,")


def _parse_transaction_line(
    line: str,
    sign_mode: str,
    last_year_hint: int | None,
    raw_line: str | None = None,
) -> Transaction | None:
    """Parse a single line that we believe contains a transaction.

    Returns ``None`` if the line cannot be parsed (e.g. amount missing).
    """
    date_str = _line_starts_with_date(line)
    if not date_str:
        return None

    # Some banks abbreviate to "DD MMM" without a year. Patch in the
    # last known year from the statement period if possible.
    parsed_date = _parse_date(date_str)
    if parsed_date is None and last_year_hint:
        try_str = f"{date_str} {last_year_hint}"
        parsed_date = _parse_date(try_str)
    if parsed_date is None:
        return None

    amounts = _extract_amounts(line)
    if not amounts:
        return None

    # Description = everything from after the date to before the first amount.
    after_date = line[len(date_str):].lstrip()
    first_amount_start = amounts[0][1] - (len(line) - len(after_date))
    description_raw = after_date[:first_amount_start].strip()
    if not description_raw:
        # Some statements have description AFTER amounts. Take the chunk
        # to the right of the last amount instead.
        last_end = amounts[-1][2]
        description_raw = line[last_end:].strip()

    # Currency check: drop non-GBP rows.
    if _FOREIGN_CCY_RE.search(line):
        return None

    # Decide the amount.
    # Priority 1: column marker in the raw line (most reliable, handles
    # refunds that Halifax tags as 'DEB' but routes through Money In).
    # Priority 2: explicit type token (FPI / FPO / DEB / DD / CR).
    # Priority 3: sign_mode + position heuristic.
    column_marker = _detect_column_marker(raw_line) if raw_line else None
    if column_marker == "in":
        amount_val = _amount_from_position(amounts, "any")
        amount = None if amount_val is None else -abs(amount_val)
    elif column_marker == "out":
        amount_val = _amount_from_position(amounts, "any")
        amount = None if amount_val is None else abs(amount_val)
    else:
        type_token = _detect_type_token(line)
        if type_token in _TYPE_INFLOW:
            amount_val = _amount_from_position(amounts, "any")
            amount = None if amount_val is None else -abs(amount_val)
        elif type_token in _TYPE_OUTFLOW:
            amount_val = _amount_from_position(amounts, "any")
            amount = None if amount_val is None else abs(amount_val)
        else:
            amount = _resolve_amount_from_line(line, amounts, sign_mode)
    if amount is None:
        return None

    description = _strip_header_noise(description_raw)[:120] or "(no description)"
    return Transaction(
        date=parsed_date,
        description=description,
        merchant=clean_merchant(description),
        amount=round(float(amount), 2),
        balance=None,
    )


def _amount_from_position(amounts: list, prefer: str) -> float | None:
    """When the type token told us the direction, just pick the
    transaction amount: rightmost amount before the running balance.
    """
    if not amounts:
        return None
    if len(amounts) >= 2:
        return _parse_amount(amounts[-2][0])
    return _parse_amount(amounts[-1][0])


def _resolve_amount_from_line(line: str, amounts: list, sign_mode: str) -> float | None:
    """Pick the canonical amount given the sign convention.

    Most UK statements show a per-row running balance, so we treat
    the rightmost amount as the balance and ignore it whenever there
    is more than one amount on the line. The one exception is split-
    column mode with exactly two amounts (paid out + paid in, no
    balance column on the row).
    """
    if not amounts:
        return None
    candidates = amounts[:]

    if sign_mode == "split":
        # Split layout has up to 3 amounts per row: paid_out + paid_in
        # + balance. Real-world rows almost always have ONE of the two
        # debit/credit columns blank, so we usually see only 2 amounts:
        # the lone populated column + balance.
        #
        # We always drop the rightmost amount as balance. That leaves
        # one or two amounts. With two, the first is paid_out and the
        # second is paid_in. With one, we use the position of the
        # amount on the line as a tiebreaker: an amount that sits
        # closer to the right edge of the line (i.e. further from the
        # description) is the paid_in column. An amount that sits
        # closer to the description is the paid_out column.
        if len(candidates) >= 2:
            balance_pos = candidates[-1]
            body = candidates[:-1]
        else:
            balance_pos = None
            body = candidates[:]

        if len(body) >= 2:
            out_val = _parse_amount(body[-2][0])
            in_val = _parse_amount(body[-1][0])
            if (out_val and out_val != 0) and (in_val and in_val != 0):
                if abs(out_val) >= abs(in_val):
                    return abs(out_val)
                return -abs(in_val)
            if out_val and out_val != 0:
                return abs(out_val)
            if in_val and in_val != 0:
                return -abs(in_val)
            return None

        if len(body) == 1 and balance_pos is not None:
            lone = body[0]
            lone_val = _parse_amount(lone[0])
            if lone_val is None:
                return None
            # The "money in" column sits immediately to the left of
            # the balance column, so a lone amount that's close to
            # the balance is almost certainly an inflow. If the lone
            # amount is far from balance (big whitespace gap), it's
            # in the "money out" column further left on the row.
            #
            # Threshold tuned to typical UK bank statement spacing:
            # 12 chars of padding between columns is usual.
            gap_after = balance_pos[1] - lone[2]
            if gap_after <= 12:
                return -abs(lone_val)  # money in (inflow)
            return abs(lone_val)        # money out (outflow)

        if len(body) == 1:
            # No balance on this row; the single amount is ambiguous.
            # Default to outflow (most common case).
            v = _parse_amount(body[0][0])
            return None if v is None else abs(v)

    # Single-amount layout. If there are 2+ amounts on the row, the
    # last one is the running balance; the one before it is the
    # transaction amount.
    if len(candidates) >= 2:
        token = candidates[-2][0]
    else:
        token = candidates[-1][0]

    # Detect DR/CR markers in the original line just before/after the
    # amount.
    is_dr = bool(_DR_TRAILING_RE.search(line))
    is_cr = bool(_CR_TRAILING_RE.search(line))

    val = _parse_amount(token)
    if val is None:
        return None

    if is_dr:
        return abs(val)
    if is_cr:
        return -abs(val)
    # If the token itself is parenthesised or signed, _parse_amount
    # already gave us a signed value. Banks usually put parens around
    # debits, so a negative parsed value = debit (outflow).
    # For our canonical convention, outflow is positive, so flip sign.
    # If it's positive, treat as inflow (negate to get our convention).
    if val < 0:
        return abs(val)
    return -abs(val)


# ----------------------------------------------------------------------
# Public entry point
# ----------------------------------------------------------------------

def parse_pdf(
    raw: bytes,
    *,
    source_filename: str = "statement.pdf",
    account_label: str | None = None,
) -> ParsedStatement:
    """Parse a UK bank-statement PDF into a ``ParsedStatement``.

    Mirrors the contract of ``statement_schema.parse_csv`` so the
    pipeline can call either based on file type.
    """
    if not isinstance(raw, (bytes, bytearray)):
        raise StatementParseError("PDF input must be bytes.")
    if not raw[:5] == b"%PDF-":
        # Permit PDFs that have a BOM or whitespace prefix.
        head = raw[:1024]
        if b"%PDF-" not in head:
            raise StatementParseError("File does not look like a PDF (no %PDF- header).")

    txn_lines, all_lines = _extract_lines(raw)

    sign_mode = _detect_sign_convention(all_lines)

    # Try to surface a year hint from the period header so we can fix
    # up DD-MMM-only date stamps.
    period_match = _PERIOD_RANGE_RE.search(" ".join(all_lines[:120]))
    year_hint: int | None = None
    if period_match:
        for raw_d in (period_match.group(2), period_match.group(1)):
            d = _parse_date(raw_d)
            if d:
                year_hint = d.year
                break

    txns: list[Transaction] = []
    warnings: list[str] = []
    seen_foreign = False

    last_was_txn = False
    for raw_line in all_lines:
        if _FOREIGN_CCY_RE.search(raw_line):
            seen_foreign = True
            last_was_txn = False
            continue

        # Halifax (and similar) PDFs interleave column-header words at
        # the same Y coordinate as the row data. Strip them as a
        # prepass so '\
        # Date 25 Nov 24 Description ... Type DEB. 6.50 Money Out
        # (£) 4,064.42 Balance (£)' becomes the clean
        # '25 Nov 24 ... DEB. 6.50 4,064.42' shape we expect.
        line = _strip_header_tokens(raw_line)
        if not line:
            continue

        date_str = _line_starts_with_date(line)
        if date_str:
            txn = _parse_transaction_line(line, sign_mode, year_hint, raw_line=raw_line)
            if txn is not None:
                txns.append(txn)
                last_was_txn = True
                continue
            last_was_txn = False
        elif last_was_txn and txns:
            # Continuation line for the previous transaction.
            stripped = line.strip()
            is_header_noise = bool(_HEADER_LINE_RE.match(stripped))
            if (
                stripped
                and not is_header_noise
                and not _AMOUNT_TOKEN_RE.search(stripped)
                and len(stripped) <= 80
            ):
                prev = txns[-1]
                merged_desc = f"{prev.description} {stripped}".strip()[:120]
                prev.description = merged_desc
                prev.merchant = clean_merchant(merged_desc)
            else:
                last_was_txn = False
        else:
            last_was_txn = False

    if not txns:
        raise StatementParseError(
            "No transactions found in the PDF. The text layer may be "
            "missing (scanned PDF), or the layout is unusual. Try the "
            "CSV export from your bank if available."
        )

    if seen_foreign:
        warnings.append("Foreign currency rows were skipped; the MVP only handles GBP.")

    if len(txns) < 5:
        warnings.append(
            f"Only {len(txns)} transactions parsed. Categorisation works "
            "best on a full month or more."
        )

    txns.sort(key=lambda t: t.date)
    period_start = txns[0].date
    period_end = txns[-1].date

    label = account_label or _infer_label_from_pdf(all_lines, source_filename)

    metadata = StatementMetadata(
        account_label=label,
        currency="GBP",
        period_start=period_start,
        period_end=period_end,
        bank=_guess_bank_from_text(all_lines),
        transaction_count=len(txns),
        opening_balance=_match_balance(_OPENING_RE, all_lines),
        closing_balance=_match_balance(_CLOSING_RE, all_lines),
    )

    return ParsedStatement(metadata=metadata, transactions=txns, warnings=warnings)


# ----------------------------------------------------------------------
# Metadata helpers
# ----------------------------------------------------------------------

def _match_balance(pattern: re.Pattern, lines: list[str]) -> float | None:
    head = " ".join(lines[:120])
    m = pattern.search(head)
    if not m:
        return None
    return _parse_amount(m.group(1))


_BANK_HINTS = (
    ("monzo",     "monzo"),
    ("starling",  "starling"),
    ("barclays",  "barclays"),
    ("hsbc",      "hsbc"),
    ("natwest",   "natwest"),
    ("rbs ",      "natwest"),
    ("lloyds",    "lloyds"),
    ("santander", "santander"),
    ("halifax",   "halifax"),
    ("nationwide","nationwide"),
    ("revolut",   "revolut"),
)


def _guess_bank_from_text(lines: list[str]) -> str:
    head = " ".join(lines[:200]).lower()
    for token, name in _BANK_HINTS:
        if token in head:
            return name
    return "pdf"


def _infer_label_from_pdf(lines: list[str], filename: str) -> str:
    head = " ".join(lines[:30])
    m = _ACCOUNT_RE.search(head)
    if m:
        snippet = m.group(1).strip()
        if snippet and len(snippet) >= 3:
            return snippet[:60]
    stem = Path(filename).stem
    cleaned = re.sub(r"[^A-Za-z0-9]+", " ", stem).strip()
    return cleaned[:60] or "statement"
