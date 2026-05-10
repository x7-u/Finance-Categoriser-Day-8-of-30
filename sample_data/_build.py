"""Day 8. Build deterministic sample bank statements.

Three CSVs:
- ``sample_typical.csv``: Typical UK month, Generic CSV layout.
  Salary, rent, weekly groceries, transport, a few subscriptions.
  Designed to round-trip with mostly rule-hit categorisation.
- ``sample_saver.csv``: High earner with aggressive savings. Big ISA
  transfer, pension top-up. Monzo CSV layout (different headers).
- ``sample_ambiguous.csv``: Lots of weird Amazon/PayPal/eBay
  merchants that the rules will only partially handle. Showcases
  the AI batch fallback. Generic CSV layout.

All amounts are GBP. Dates are DD/MM/YYYY (UK standard). Random seeds
are fixed so the files are byte-stable across rebuilds.

Run from the project root:
    .venv\\Scripts\\python.exe day-08-finance-categoriser\\sample_data\\_build.py
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

def write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    """Write a CSV with CRLF endings (the way most UK banks export)."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(headers)
    for r in rows:
        w.writerow(r)
    path.write_bytes(buf.getvalue().encode("utf-8"))


def fmt_date(d: dt.date) -> str:
    return d.strftime("%d/%m/%Y")


def gbp(amount: float) -> str:
    """Format an amount as a plain decimal string with 2 places."""
    return f"{amount:.2f}"


# ----------------------------------------------------------------------
# Sample 1: Typical month (Generic format: Date, Description, Amount, Balance)
# ----------------------------------------------------------------------

def build_typical(seed: int = 8001) -> tuple[Path, int]:
    rng = random.Random(seed)
    headers = ["Date", "Description", "Amount", "Balance"]
    rows: list[list[str]] = []
    balance = 1850.00

    base = dt.date(2026, 4, 1)

    def add(day_offset: int, desc: str, amount: float):
        nonlocal balance
        balance += amount  # canonical bank: positive=credit (in), negative=debit (out)
        rows.append([
            fmt_date(base + dt.timedelta(days=day_offset)),
            desc,
            gbp(amount),
            gbp(balance),
        ])

    # Salary first (positive in bank convention)
    add(0, "EMPLOYER LTD SALARY APR 2026", 3200.00)

    # Rent
    add(1, "ACME LETTING RENT APRIL", -1200.00)

    # Council tax
    add(1, "BROMLEY COUNCIL TAX", -185.00)

    # Subscriptions (recurring monthly)
    add(2, "NETFLIX.COM", -15.99)
    add(3, "SPOTIFY UK LTD", -10.99)
    add(5, "AMAZON PRIME UK", -8.99)
    add(7, "PUREGYM LIMITED", -29.99)
    add(8, "ICLOUD STORAGE", -2.99)

    # Utilities
    add(4, "BRITISH GAS PAYMENT", -89.50)
    add(4, "THAMES WATER", -32.00)
    add(6, "VIRGIN MEDIA BROADBAND", -45.00)
    add(6, "EE LIMITED MOBILE", -22.50)

    # Weekly groceries (Tesco, Sainsbury's, alternate)
    grocery_days = [3, 10, 17, 24]
    for d in grocery_days:
        amt = round(rng.uniform(45.0, 95.0), 2)
        merchant = "TESCO STORES 4321" if d % 2 else "SAINSBURYS S/MKT 0987"
        add(d, merchant, -amt)

    # Coffee & lunch (lots of small Pret/Greggs)
    coffee_days = [2, 4, 9, 11, 16, 18, 23, 25]
    for d in coffee_days:
        amt = round(rng.uniform(3.5, 12.0), 2)
        merchant = ["PRET A MANGER OXFORD ST", "GREGGS WATERLOO", "COSTA COFFEE LIVERPOOL ST", "STARBUCKS COVENT GDN"][d % 4]
        add(d, merchant, -amt)

    # Transport
    transit_days = [2, 6, 9, 13, 16, 20, 23, 27]
    for d in transit_days:
        amt = round(rng.uniform(2.5, 5.5), 2)
        add(d, "TFL TRAVEL CHARGE", -amt)
    # An Uber here and there
    add(11, "UBER *TRIP HELP.UBER", -14.20)
    add(25, "UBER *TRIP HELP.UBER", -22.80)

    # A couple of nights out
    add(12, "WAGAMAMA SOHO", -42.50)
    add(19, "WETHERSPOONS THE CROWN", -18.40)
    add(26, "DELIVEROO ORDER", -28.10)

    # ATM withdrawal
    add(15, "LINK ATM CARDTRONICS", -50.00)

    # An ISA transfer (savings)
    add(28, "TRANSFER TO VANGUARD ISA", -300.00)

    # An Amazon purchase (rules should catch)
    add(14, "AMZN MKTP UK*RTY12", -34.99)

    # An ambiguous PayPal payment (rules will catch as Shopping)
    add(20, "PAYPAL *MAGAZINE12", -9.95)

    out = HERE / "sample_typical.csv"
    write_csv(out, headers, rows)
    return out, len(rows)


# ----------------------------------------------------------------------
# Sample 2: Saver (Monzo format)
# ----------------------------------------------------------------------

def build_saver(seed: int = 8002) -> tuple[Path, int]:
    rng = random.Random(seed)
    # Monzo headers (subset; Monzo exports more columns but the parser
    # just needs the ones it knows about).
    headers = [
        "Date", "Time", "Type", "Name", "Emoji", "Category",
        "Amount", "Currency", "Local amount", "Local currency",
        "Notes and #tags", "Address", "Receipt", "Description",
    ]
    rows: list[list[str]] = []
    base = dt.date(2026, 3, 1)

    def add(day_offset: int, name: str, amount: float, *, kind: str = "Card payment", emoji: str = "", note: str = "", desc: str = ""):
        rows.append([
            fmt_date(base + dt.timedelta(days=day_offset)),
            f"{8 + (day_offset % 12):02d}:{(day_offset * 7) % 60:02d}",
            kind,
            name,
            emoji,
            "",  # let the parser categorise
            gbp(amount),
            "GBP",
            gbp(amount),
            "GBP",
            note,
            "",
            "",
            desc or name,
        ])

    # Salary day 1
    add(0, "ACME TECH PAYROLL", 5800.00, kind="Faster payment", emoji="", note="Salary March")
    # Side-business consultancy
    add(15, "BRIDGEHEAD CONSULTING", 750.00, kind="Faster payment", note="invoice 042")

    # Rent (London)
    add(1, "BRIXTON LETTINGS LTD", -1850.00, kind="Direct debit")

    # Utilities + bills
    add(3, "OCTOPUS ENERGY", -78.50, kind="Direct debit")
    add(3, "THAMES WATER", -36.00, kind="Direct debit")
    add(5, "HYPEROPTIC LTD", -32.00, kind="Direct debit")
    add(5, "VODAFONE LTD MOBILE", -19.99, kind="Direct debit")
    add(7, "TV LICENSING", -13.40, kind="Direct debit")

    # Subscriptions
    add(8, "NETFLIX.COM", -17.99, kind="Card payment")
    add(9, "SPOTIFY UK LTD", -10.99, kind="Card payment")
    add(11, "DISNEY+", -7.99, kind="Card payment")
    add(12, "AMAZON PRIME UK", -8.99, kind="Card payment")
    add(13, "CLASSPASS", -65.00, kind="Card payment")
    add(14, "FT.COM SUBSCRIPTION", -39.00, kind="Card payment")
    add(15, "ECONOMIST SUB", -29.00, kind="Card payment")

    # Aggressive savings
    add(2, "TRANSFER TO VANGUARD ISA", -1500.00, kind="Faster payment")
    add(2, "PENSION CONTRIBUTION", -800.00, kind="Faster payment")
    add(20, "TRADING 212 ISA", -500.00, kind="Faster payment")
    add(28, "PREMIUM BONDS NS&I", -200.00, kind="Faster payment")

    # Groceries (Whole Foods, Waitrose, Marks & Sparks)
    for d, m in [(4, "WAITROSE & PARTNERS"), (11, "M&S FOOD HALL"),
                 (18, "WAITROSE & PARTNERS"), (25, "OCADO RETAIL")]:
        amt = round(rng.uniform(60.0, 130.0), 2)
        add(d, m, -amt)

    # Coffee & lunches
    for d in [2, 4, 6, 8, 10, 13, 17, 20, 24, 27]:
        amt = round(rng.uniform(4.0, 14.5), 2)
        m = ["PRET A MANGER", "FARMER J", "ITSU", "CAFFE NERO", "JOE & THE JUICE"][d % 5]
        add(d, m, -amt)

    # Eating out
    add(8, "DISHOOM SHOREDITCH", -78.50)
    add(14, "BRAT SHOREDITCH", -132.00)
    add(22, "GYMKHANA MAYFAIR", -185.00)

    # Transport
    for d in [2, 5, 9, 12, 16, 19, 23, 26]:
        amt = round(rng.uniform(2.50, 5.80), 2)
        add(d, "TFL TRAVEL", -amt)
    add(13, "UBER *TRIP", -18.50)
    add(27, "BRITISH AIRWAYS LHR-AMS", -210.00)

    # Travel weekend
    add(13, "AIRBNB *AMSTERDAM", -340.00)
    add(14, "EUROSTAR LONDON", -140.00)

    # Apple Store hardware
    add(20, "APPLE STORE REGENT ST", -899.00, kind="Card payment")

    out = HERE / "sample_saver.csv"
    write_csv(out, headers, rows)
    return out, len(rows)


# ----------------------------------------------------------------------
# Sample 3: Ambiguous merchants (Generic format)
# ----------------------------------------------------------------------

def build_ambiguous(seed: int = 8003) -> tuple[Path, int]:
    """Heavy on the kind of merchants the AI handles best.

    The point of this sample is to demonstrate the AI batch fallback.
    Many merchants here are NOT in the rule dictionary, so the
    categoriser sends them to DeepSeek in one bulk call.
    """
    rng = random.Random(seed)
    headers = ["Date", "Description", "Amount", "Balance"]
    rows: list[list[str]] = []
    balance = 950.00
    base = dt.date(2026, 2, 1)

    def add(day_offset: int, desc: str, amount: float):
        nonlocal balance
        balance += amount
        rows.append([
            fmt_date(base + dt.timedelta(days=day_offset)),
            desc,
            gbp(amount),
            gbp(balance),
        ])

    # Income
    add(0, "FREELANCE BANK TRF JOEL B", 1800.00)
    add(15, "FREELANCE BANK TRF MAYA T", 950.00)

    # Standard (rules should catch)
    add(1, "RENT BRIXTON ROAD", -950.00)
    add(2, "OCTOPUS ENERGY", -65.00)
    add(2, "THAMES WATER", -28.00)
    add(3, "NETFLIX.COM", -15.99)
    add(3, "SPOTIFY", -10.99)
    add(4, "TESCO METRO LIVERPOOL ST", -42.10)
    add(11, "TESCO METRO LIVERPOOL ST", -38.50)

    # Ambiguous merchants (rules will fall through; AI categorises)
    add(5, "SQ *KIM'S BAKERY LTD", -8.40)         # Square payment - probably food
    add(5, "SQ *MARTHA'S FLOWERS", -22.00)        # Probably gift / shopping
    add(6, "PAYPAL *PRINTLAB UK", -16.50)         # Probably shopping
    add(7, "SUMUP*ANDREWS BUTCHERS", -34.50)      # Definitely food
    add(8, "STRIPE *INDIE PUBLIS", -7.99)         # Subscription likely
    add(9, "ZETTLE GO *SALON 23", -45.00)         # Personal Care
    add(10, "PADDLE.NET* SOFTWARE 7", -29.00)     # Subscription
    add(11, "SHOPIFY *ARTISAN COFFEE", -18.50)    # Food
    add(12, "GOCARDLESS *YOGA STUDIO", -55.00)    # Subscription / fitness
    add(12, "MOLLIE *WICK CANDLE", -19.95)        # Shopping
    add(13, "TYPEFORM EU LIMITED", -39.00)        # Subscription
    add(14, "CASSIDYS CRAFT BEER LTD", -26.30)    # Food / entertainment
    add(15, "SLACK TECHNOLOGIES INC", -8.40)      # Subscription
    add(16, "MIRO BV", -16.00)                    # Subscription
    add(17, "GOOGLE CLOUD EMEA LTD", -2.40)       # Bills / Subscription
    add(18, "SUBSTACK INC", -7.00)                # Subscription
    add(19, "DICE FM LTD GLASGOW", -42.00)        # Entertainment (in rules now)
    add(20, "KITTL DESIGN GMBH", -12.00)          # Subscription
    add(21, "PIXIESET INC", -23.00)               # Subscription
    add(22, "ELGOOSE PRINTING", -85.00)           # Shopping
    add(23, "DOJO VENUE 9876", -28.00)            # Probably food
    add(24, "PAY*ATELIER LONDON", -190.00)        # Personal care or shopping
    add(25, "REVOLUT TO J SMITH", -100.00)        # Transfer
    add(26, "WISE *J SMITH", -75.00)              # Transfer

    # Some Amazon variations (most should be caught by AMAZON rule)
    add(7, "AMZN MKTP UK*RY80U92", -29.99)
    add(14, "AMZN MKTP UK*BX991", -67.50)
    add(21, "AMAZON.CO.UK MARKETPLACE", -18.00)

    out = HERE / "sample_ambiguous.csv"
    write_csv(out, headers, rows)
    return out, len(rows)


# ----------------------------------------------------------------------
# Verification round-trip
# ----------------------------------------------------------------------

def _verify(path: Path) -> int:
    """Round-trip the CSV through ``parse_csv`` to confirm it is parsable.

    Returns the parsed transaction count.
    """
    sys.path.insert(0, str(HERE.parent))
    sys.path.insert(0, str(HERE.parent.parent))
    try:
        from statement_schema import parse_csv  # noqa: PLC0415
    except Exception:  # pragma: no cover
        print(f"WARN: import of statement_schema failed for verify: {path.name}")
        return -1
    parsed = parse_csv(path.read_bytes(), source_filename=path.name)
    return parsed.metadata.transaction_count


def main() -> int:
    print("Building deterministic sample CSVs...")
    out1, n1 = build_typical()
    out2, n2 = build_saver()
    out3, n3 = build_ambiguous()
    for path, expected in [(out1, n1), (out2, n2), (out3, n3)]:
        parsed = _verify(path)
        ok = (parsed == expected) or (parsed > 0 and abs(parsed - expected) <= 2)
        flag = "OK" if ok else "MISMATCH"
        print(f"  {flag}  {path.name}    written rows: {expected}    parsed: {parsed}")
        if not ok:
            return 1
    print("All three samples built and parse-clean.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
