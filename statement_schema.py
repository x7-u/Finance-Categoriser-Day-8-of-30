"""Day 8. Bank statement CSV parser.

UK banks all export bank statements as CSV but every one of them picks a
different column layout, sign convention, and date format. This module
auto-detects the layout and normalises the rows into a canonical
``Transaction`` dataclass: positive ``amount`` means spending (outflow);
negative means income (inflow). All amounts are GBP. All dates are
``datetime.date`` objects parsed UK-first (DD/MM/YYYY).

Supported banks (heuristic match on headers):
- Barclays
- HSBC
- NatWest / RBS
- Lloyds
- Santander
- Monzo
- Starling
- Generic (best effort; the most flexible adapter)

The parser refuses non-GBP rows. It also surfaces a list of
``warnings`` so the UI can show what the parser was unsure about
without the user having to dig through JSON.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

# ----------------------------------------------------------------------
# Data model
# ----------------------------------------------------------------------

@dataclass
class Transaction:
    """A single normalised bank-statement row.

    ``amount`` is signed: positive = outflow (spending), negative =
    inflow (income or refund). This matches how a financial controller
    thinks about expense, not how a bank reports it.
    """
    date: dt.date
    description: str
    merchant: str
    amount: float
    balance: float | None = None
    category: str = ""
    category_source: str = "pending"  # "rule" | "ai" | "default" | "user" | "pending"
    confidence: float = 0.0
    notes: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["date"] = self.date.isoformat()
        return d


@dataclass
class StatementMetadata:
    account_label: str
    currency: str
    period_start: dt.date
    period_end: dt.date
    bank: str
    transaction_count: int
    opening_balance: float | None
    closing_balance: float | None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["period_start"] = self.period_start.isoformat()
        d["period_end"] = self.period_end.isoformat()
        return d


@dataclass
class ParsedStatement:
    metadata: StatementMetadata
    transactions: list[Transaction]
    warnings: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------
# Encoding fallback
# ----------------------------------------------------------------------

_ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin-1")


def _decode_bytes(data: bytes) -> tuple[str, str]:
    """Try common UK bank encodings in order. Returns (text, encoding)."""
    last_err: Exception | None = None
    for enc in _ENCODINGS:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError as e:
            last_err = e
            continue
    # Final fallback: lossy decode so we never crash the upload.
    return data.decode("utf-8", errors="replace"), "utf-8 (lossy)"


# ----------------------------------------------------------------------
# Header normalisation and bank detection
# ----------------------------------------------------------------------

def _norm_header(h: str) -> str:
    """Lowercase, strip non-alphanumerics. ``Paid Out`` -> ``paidout``."""
    return re.sub(r"[^a-z0-9]+", "", (h or "").strip().lower())


# Each bank profile names the canonical fields it expects to find. The
# right-hand side of each tuple is the order of preference: first match
# wins. ``None`` entries mean the bank does not have that column.
#
# Detection order matters: profiles with the MOST distinctive headers
# are listed first. Generic ``Date / Description / Amount / Balance``
# layouts (the default for many banks) can match Santander's profile
# too, so anything more specific (Monzo's emoji column, Starling's
# counterparty column, Lloyds' explicit transactiondate header) must
# come earlier in the iteration order.
#
_BANK_PROFILES: dict[str, dict] = {
    "monzo": {
        "match_all": ["date", "amount"],
        "match_any": ["emoji", "localamount", "localcurrency", "notesandtags"],
        "date": ["date"],
        "description": ["name", "description"],
        "amount": ["amount"],
        "debit": [],
        "credit": [],
        "balance": [],
    },
    "starling": {
        "match_all": ["date", "counterparty"],
        "match_any": ["amountgbp", "amount", "balancegbp"],
        "date": ["date"],
        "description": ["counterparty", "reference"],
        "amount": ["amountgbp", "amount"],
        "debit": [],
        "credit": [],
        "balance": ["balancegbp", "balance"],
    },
    "lloyds": {
        "match_all": ["transactiondate", "transactiondescription"],
        "match_any": ["debitamount", "creditamount"],
        "date": ["transactiondate"],
        "description": ["transactiondescription"],
        "amount": [],
        "debit": ["debitamount"],
        "credit": ["creditamount"],
        "balance": ["balance"],
    },
    "hsbc": {
        "match_all": ["date", "description"],
        "match_any": ["paidout", "paidin"],
        "date": ["date"],
        "description": ["description"],
        "amount": [],
        "debit": ["paidout"],
        "credit": ["paidin"],
        "balance": ["balance"],
    },
    "natwest": {
        "match_all": ["date", "description", "value"],
        "match_any": ["type", "balance"],
        "date": ["date"],
        "description": ["description"],
        "amount": ["value"],
        "debit": [],
        "credit": [],
        "balance": ["balance"],
    },
    "barclays": {
        "match_all": ["date", "amount"],
        "match_any": ["memo", "subcategory", "accountnumber"],
        "date": ["date"],
        "description": ["memo", "description", "subcategory"],
        "amount": ["amount"],
        "debit": [],
        "credit": [],
        "balance": ["balance"],
    },
    "santander": {
        # Santander's export is the simplest possible: Date / Description /
        # Amount / Balance. This is also the canonical 'generic' shape, so
        # it sits last among the named banks.
        "match_all": ["date", "amount", "description", "balance"],
        "match_any": [],
        "date": ["date"],
        "description": ["description"],
        "amount": ["amount"],
        "debit": [],
        "credit": [],
        "balance": ["balance"],
    },
    "generic": {
        "match_all": [],
        "match_any": [],
        "date": ["date", "transactiondate", "postingdate", "valuedate"],
        "description": ["description", "memo", "narrative", "details", "transactiondescription", "name", "counterparty"],
        "amount": ["amount", "value", "transactionamount", "amountgbp"],
        "debit": ["debit", "debitamount", "paidout", "moneyout", "withdrawal"],
        "credit": ["credit", "creditamount", "paidin", "moneyin", "deposit"],
        "balance": ["balance", "runningbalance", "balancegbp"],
    },
}


def _detect_bank(headers: list[str]) -> str:
    """Pick the bank profile whose required headers are all present.

    Each profile has ``match_all`` headers (every one must appear) and
    ``match_any`` (at least one must appear). The first profile that
    satisfies both is returned. Falls back to ``generic`` if nothing
    matches.
    """
    norm = {_norm_header(h) for h in headers}
    for name, prof in _BANK_PROFILES.items():
        if name == "generic":
            continue
        if not all(h in norm for h in prof["match_all"]):
            continue
        if prof["match_any"] and not any(h in norm for h in prof["match_any"]):
            continue
        return name
    return "generic"


def _pick(headers_norm: dict[str, str], names: list[str]) -> str | None:
    for n in names:
        if n in headers_norm:
            return headers_norm[n]
    return None


# ----------------------------------------------------------------------
# Date and amount parsing
# ----------------------------------------------------------------------

_DATE_FORMATS = (
    "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
    "%Y-%m-%d", "%Y/%m/%d",
    "%d/%m/%y", "%d-%m-%y",
    "%d %b %Y", "%d %B %Y",
    "%d %b %y", "%d %B %y",   # Halifax style: '01 Nov 24'
    "%b %d %Y", "%B %d %Y",
    "%d-%b-%Y", "%d-%b-%y",   # NatWest hyphenated: '01-Nov-24'
)


def _parse_date(s: str) -> dt.date | None:
    s = (s or "").strip()
    if not s:
        return None
    # Strip a trailing time component if the bank exported a full ISO
    # timestamp (e.g. '2026-04-01T12:34:56' or '2026-04-01 12:34:56').
    # We must NOT strip on the first space unconditionally because dates
    # like '01 Apr 2026' use spaces as the separator.
    if "T" in s:
        s = s.split("T", 1)[0]
    elif re.match(r"^\d{4}-\d{2}-\d{2} \d", s):
        s = s.split(" ", 1)[0]
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


_AMOUNT_RE = re.compile(r"[^0-9\-\.,()]")


def _parse_amount(s: str) -> float | None:
    """Parse '1,234.56', '(123.45)', '-1.23', GBP signs, etc.

    Returns ``None`` for blank / unparseable values. Handles both UK
    (1,234.56) and European (1.234,56) thousands / decimal conventions.
    """
    if s is None:
        return None
    raw = str(s).strip()
    if not raw:
        return None
    # Drop currency symbols and stray characters.
    raw = _AMOUNT_RE.sub("", raw)
    if not raw or raw == "-":
        return None
    neg = raw.startswith("(") and raw.endswith(")")
    if neg:
        raw = raw[1:-1]
    has_dot = "." in raw
    has_comma = "," in raw
    if has_dot and has_comma:
        # Pick the rightmost separator as the decimal mark and strip
        # the other one as thousands separator.
        last_dot = raw.rfind(".")
        last_comma = raw.rfind(",")
        if last_comma > last_dot:
            # European 1.234,56 -> drop dots, swap comma for dot
            raw = raw.replace(".", "").replace(",", ".")
        else:
            # UK 1,234.56 -> drop commas
            raw = raw.replace(",", "")
    elif has_comma and not has_dot:
        # Single comma and short trailing fraction -> European decimal.
        if raw.count(",") == 1 and len(raw.split(",")[1]) <= 2:
            raw = raw.replace(",", ".")
        else:
            raw = raw.replace(",", "")
    # has_dot and not has_comma: leave alone.
    try:
        v = float(raw)
    except ValueError:
        return None
    return -v if neg else v


# ----------------------------------------------------------------------
# Merchant cleaning
# ----------------------------------------------------------------------

_MERCHANT_NOISE = re.compile(
    r"(?:"
    r"\bon\s+\d{1,2}[\-/ ]\w+|"
    r"\b\d{2}[\-/]\d{2}[\-/]\d{2,4}\b|"
    r"\bref\s*[:#]?\s*[\w\-]+|"
    r"\bcall\s+ref\s*[:#]?\s*[\w\-]+|"
    r"\b\d{16,}\b|"
    r"\bcontactless\b|\bchip\s+card\b|\bcd[\-_]\d+\b|"
    r"\bgbp\b|"
    r"\b\d+\.\d{2}\s+[a-z]{3}\b"
    r")",
    re.IGNORECASE,
)


def clean_merchant(description: str) -> str:
    """Strip dates, ref numbers, contactless markers, GBP sign etc.

    Returns an upper-case, whitespace-collapsed merchant key suitable
    for dictionary lookup. Truncated at 60 chars.
    """
    s = (description or "").strip()
    s = _MERCHANT_NOISE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.upper()[:60]
    return s


# ----------------------------------------------------------------------
# Public parser
# ----------------------------------------------------------------------

class StatementParseError(ValueError):
    """Raised when the CSV cannot be parsed at all."""


def parse_csv(
    raw: bytes | str,
    *,
    source_filename: str = "statement.csv",
    account_label: str | None = None,
) -> ParsedStatement:
    """Parse a bank statement CSV blob into a ``ParsedStatement``.

    Steps:
    1. Decode bytes (UTF-8 first, then UK-typical fallbacks).
    2. Sniff the dialect (delimiter, quoting).
    3. Detect the bank profile from headers.
    4. Walk rows, normalise each into a ``Transaction``.
    5. Reject the workbook if no usable rows survive.
    """
    if isinstance(raw, bytes):
        text, encoding = _decode_bytes(raw)
    else:
        text, encoding = raw, "str"

    if not text.strip():
        raise StatementParseError("CSV is empty.")

    # Skip any garbage lines before the first one that looks like a
    # CSV header. Some banks prepend a couple of metadata lines.
    lines = text.splitlines()
    header_idx = _find_header_line(lines)
    if header_idx is None:
        raise StatementParseError(
            "Could not find a header row with at least a date and an "
            "amount or description column."
        )
    cleaned = "\n".join(lines[header_idx:])

    try:
        dialect = csv.Sniffer().sniff(cleaned[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel

    reader = csv.reader(io.StringIO(cleaned), dialect)
    try:
        headers = [h.strip().lstrip("﻿") for h in next(reader)]
    except StopIteration:
        raise StatementParseError("CSV has no rows.") from None

    if not headers:
        raise StatementParseError("CSV header row is blank.")

    headers_norm = {_norm_header(h): h for h in headers}
    bank = _detect_bank(headers)
    profile = _BANK_PROFILES[bank]

    date_col = _pick(headers_norm, profile["date"])
    desc_col = _pick(headers_norm, profile["description"])
    amount_col = _pick(headers_norm, profile["amount"])
    debit_col = _pick(headers_norm, profile["debit"])
    credit_col = _pick(headers_norm, profile["credit"])
    balance_col = _pick(headers_norm, profile["balance"])

    if not date_col:
        raise StatementParseError(
            f"Detected bank '{bank}' but no date column. Headers: {headers}"
        )
    if not desc_col:
        raise StatementParseError(
            f"Detected bank '{bank}' but no description column. Headers: {headers}"
        )
    if not amount_col and not (debit_col or credit_col):
        raise StatementParseError(
            f"Detected bank '{bank}' but neither an amount column nor a "
            f"debit/credit pair. Headers: {headers}"
        )

    txns: list[Transaction] = []
    warnings: list[str] = []

    if encoding != "str" and encoding != "utf-8-sig":
        warnings.append(f"CSV decoded with {encoding}; may have lost characters.")

    seen_currencies: set[str] = set()

    for line_no, row in enumerate(reader, start=2):
        if not row or all(not (c or "").strip() for c in row):
            continue
        # Pad short rows.
        if len(row) < len(headers):
            row = row + [""] * (len(headers) - len(row))
        rowmap = dict(zip(headers, row))

        # Currency check (Monzo, Starling include a currency column).
        ccy = (
            rowmap.get(headers_norm.get("currency", ""), "")
            or rowmap.get(headers_norm.get("ccy", ""), "")
        ).strip().upper()
        if ccy:
            seen_currencies.add(ccy)
            if ccy != "GBP":
                # Drop non-GBP rows but keep parsing the rest.
                warnings.append(f"Skipped {ccy} row at line {line_no} (MVP is GBP only).")
                continue

        date = _parse_date(rowmap.get(date_col, ""))
        if date is None:
            warnings.append(f"Unparseable date at line {line_no}: {rowmap.get(date_col, '')!r}")
            continue

        description = (rowmap.get(desc_col, "") or "").strip()
        if not description:
            description = "(no description)"

        amount = _resolve_amount(rowmap, amount_col, debit_col, credit_col, bank)
        if amount is None:
            warnings.append(f"Unparseable amount at line {line_no}.")
            continue

        balance: float | None = None
        if balance_col:
            balance = _parse_amount(rowmap.get(balance_col, ""))

        txns.append(
            Transaction(
                date=date,
                description=description,
                merchant=clean_merchant(description),
                amount=round(float(amount), 2),
                balance=balance,
            )
        )

    if not txns:
        raise StatementParseError(
            "No usable transactions found in the CSV. Check the file is "
            "a UK bank statement export and the columns are present."
        )

    if len(txns) < 5:
        warnings.append(
            f"Only {len(txns)} transactions parsed. Categorisation works "
            "best on a full month or more."
        )

    if seen_currencies and any(c != "GBP" for c in seen_currencies):
        warnings.append(
            "CSV contained non-GBP rows; those were skipped. The MVP "
            "supports GBP only."
        )

    txns.sort(key=lambda t: t.date)
    period_start = txns[0].date
    period_end = txns[-1].date

    label = account_label or _infer_label(source_filename)
    opening = txns[0].balance if balance_col else None
    closing = txns[-1].balance if balance_col else None
    if opening is not None and len(txns) > 0:
        # The opening balance is the balance BEFORE the first transaction.
        # Most banks report the running balance AFTER each transaction,
        # so we have to back it out.
        first_amount = txns[0].amount  # outflow positive
        # If amount is positive (outflow), balance decreased: opening = closing + amount
        # If amount is negative (inflow), balance increased: opening = closing + amount (still works)
        opening = round((opening + first_amount), 2)

    metadata = StatementMetadata(
        account_label=label,
        currency="GBP",
        period_start=period_start,
        period_end=period_end,
        bank=bank,
        transaction_count=len(txns),
        opening_balance=opening,
        closing_balance=closing,
    )

    return ParsedStatement(metadata=metadata, transactions=txns, warnings=warnings)


def _resolve_amount(
    rowmap: dict[str, str],
    amount_col: str | None,
    debit_col: str | None,
    credit_col: str | None,
    bank: str,
) -> float | None:
    """Convert per-bank sign convention into our canonical convention.

    Canonical: positive = outflow (spending). Negative = inflow.

    - HSBC, Lloyds: separate Paid Out / Paid In columns, both reported
      as positive numbers. We negate Paid In.
    - Most others: a single Amount column where positive = credit and
      negative = debit. We invert the sign.
    """
    if amount_col:
        v = _parse_amount(rowmap.get(amount_col, ""))
        if v is None:
            return None
        # Banks that use a single Amount column almost always use
        # positive = credit (money in) and negative = debit (money out).
        # Flip so outflow is positive.
        return -v

    debit = _parse_amount(rowmap.get(debit_col, "")) if debit_col else None
    credit = _parse_amount(rowmap.get(credit_col, "")) if credit_col else None
    if debit is None and credit is None:
        return None
    if debit and credit:
        # Both populated should not happen, but pick the larger one and
        # apply the appropriate sign.
        if abs(debit) >= abs(credit):
            return abs(debit)
        return -abs(credit)
    if debit:
        return abs(debit)
    if credit:
        return -abs(credit)
    return 0.0


def _find_header_line(lines: list[str]) -> int | None:
    """Skip preamble metadata lines until we hit something that looks
    like a CSV header (has 'date' and one of description/amount/value).
    """
    for i, line in enumerate(lines[:30]):
        norm = re.sub(r"[^a-z0-9,]", "", line.lower())
        if "date" in norm and any(k in norm for k in ("description", "amount", "value", "memo", "paidout", "paidin", "debit", "credit", "counterparty")):
            return i
    return 0 if lines else None


def _infer_label(filename: str) -> str:
    stem = Path(filename).stem
    cleaned = re.sub(r"[^A-Za-z0-9]+", " ", stem).strip()
    return cleaned[:60] or "statement"


# ----------------------------------------------------------------------
# Iterator helpers (used by stats and writers)
# ----------------------------------------------------------------------

def merchants_with_counts(txns: Iterable[Transaction]) -> dict[str, int]:
    """Return a {merchant: count} mapping for every distinct merchant."""
    counts: dict[str, int] = {}
    for t in txns:
        counts[t.merchant] = counts.get(t.merchant, 0) + 1
    return counts
