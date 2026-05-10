"""Day 8. UK merchant dictionary.

A curated set of substring patterns that map to category labels. The
matcher walks the dictionary in order; the first matching pattern wins.
This is the rule-based first pass that catches the obvious 80%, so the
expensive AI call only runs against the genuinely ambiguous merchants.

Pattern matching is case-insensitive substring on the cleaned merchant
key produced by ``statement_schema.clean_merchant``.

Categories (16 in total):
- Housing
- Bills (utilities, mobile, broadband)
- Food (groceries + eating out subdivided downstream)
- Transport
- Entertainment
- Subscriptions
- Shopping
- Savings
- Income
- Health
- Travel
- Personal Care
- Cash
- Fees
- Transfers (internal between own accounts)
- Uncategorised (default)
"""
from __future__ import annotations

from dataclasses import dataclass

# Stable enum-like constants. Keep these strings exactly as written so
# the chart palette and Excel writer can map them by direct comparison.
HOUSING = "Housing"
BILLS = "Bills"
FOOD = "Food"
TRANSPORT = "Transport"
ENTERTAINMENT = "Entertainment"
SUBSCRIPTIONS = "Subscriptions"
SHOPPING = "Shopping"
SAVINGS = "Savings"
INCOME = "Income"
HEALTH = "Health"
TRAVEL = "Travel"
PERSONAL_CARE = "Personal Care"
CASH = "Cash"
FEES = "Fees"
TRANSFERS = "Transfers"
UNCATEGORISED = "Uncategorised"

CATEGORIES: tuple[str, ...] = (
    HOUSING, BILLS, FOOD, TRANSPORT, ENTERTAINMENT, SUBSCRIPTIONS,
    SHOPPING, SAVINGS, INCOME, HEALTH, TRAVEL, PERSONAL_CARE,
    CASH, FEES, TRANSFERS, UNCATEGORISED,
)


@dataclass(frozen=True)
class Rule:
    pattern: str          # uppercase substring to match against merchant
    category: str
    note: str = ""        # optional explainer (used in test failures)


# Order matters. Place the most specific patterns first. Within a
# category, patterns are sorted alphabetically for clarity.
_RULES: tuple[Rule, ...] = (
    # --- Income (must run first; flips sign convention checks) -------
    Rule("SALARY", INCOME, "wages"),
    Rule("PAYROLL", INCOME),
    Rule("WAGES", INCOME),
    Rule("HMRC PAYE", INCOME, "PAYE refund or rebate"),
    Rule("HMRC TAX", INCOME),
    Rule("REFUND", INCOME),
    Rule("INTEREST", INCOME, "savings interest"),
    Rule("DIVIDEND", INCOME),
    Rule("REMITTANCE", INCOME),

    # --- Savings / investments ---------------------------------------
    Rule("ISA", SAVINGS),
    Rule("VANGUARD", SAVINGS),
    Rule("FREETRADE", SAVINGS),
    Rule("HARGREAVES", SAVINGS),
    Rule("MOONPIG", SHOPPING),  # disambiguate above HARGREAVES catching anything
    Rule("AJ BELL", SAVINGS),
    Rule("INTERACTIVE INVESTOR", SAVINGS),
    Rule("PENSION", SAVINGS),
    Rule("NUTMEG", SAVINGS),
    Rule("WEALTHIFY", SAVINGS),
    Rule("MOOTLEY", SAVINGS),
    Rule("TRADING 212", SAVINGS),
    Rule("ROBINHOOD", SAVINGS),
    Rule("ETORO", SAVINGS),
    Rule("PREMIUM BONDS", SAVINGS),
    Rule("NS&I", SAVINGS),

    # --- Transfers (internal) ----------------------------------------
    Rule("TRANSFER TO", TRANSFERS),
    Rule("TRANSFER FROM", TRANSFERS),
    Rule("TFR TO", TRANSFERS),
    Rule("TFR FROM", TRANSFERS),
    Rule("INTERNAL TRANSFER", TRANSFERS),
    Rule("MONZO POT", TRANSFERS, "Monzo pot allocation"),
    Rule("STARLING SPACE", TRANSFERS, "Starling space allocation"),

    # --- Housing -----------------------------------------------------
    Rule("RENT", HOUSING),
    Rule("MORTGAGE", HOUSING),
    Rule("COUNCIL TAX", HOUSING),
    Rule("LANDLORD", HOUSING),
    Rule("LETTING", HOUSING),
    Rule("HOMELET", HOUSING),
    Rule("BUILDING SOC", HOUSING),
    Rule("HALIFAX MORTGAGE", HOUSING),
    Rule("NATIONWIDE BS", HOUSING),
    Rule("SERVICE CHARGE", HOUSING),

    # --- Bills (utilities, mobile, broadband, insurance) -------------
    Rule("BRITISH GAS", BILLS),
    Rule("OCTOPUS ENERGY", BILLS),
    Rule("OVO ENERGY", BILLS),
    Rule("EDF ENERGY", BILLS),
    Rule("E.ON", BILLS),
    Rule("EON NEXT", BILLS),
    Rule("SHELL ENERGY", BILLS),
    Rule("BULB", BILLS),
    Rule("THAMES WATER", BILLS),
    Rule("ANGLIAN WATER", BILLS),
    Rule("YORKSHIRE WATER", BILLS),
    Rule("SEVERN TRENT", BILLS),
    Rule("UNITED UTILITIES", BILLS),
    Rule("VIRGIN MEDIA", BILLS),
    Rule("BT GROUP", BILLS),
    Rule("BT.COM", BILLS),
    Rule("SKY DIGITAL", BILLS),
    Rule("SKY UK LIMITED", BILLS),
    Rule("HYPEROPTIC", BILLS),
    Rule("COMMUNITY FIBRE", BILLS),
    Rule("PLUSNET", BILLS),
    Rule("EE LIMITED", BILLS),
    Rule("EE MOBILE", BILLS),
    Rule("VODAFONE LTD", BILLS),
    Rule("VODAFONE UK", BILLS),
    Rule("THREE UK", BILLS),
    Rule("O2 UK", BILLS),
    Rule("GIFFGAFF", BILLS),
    Rule("LEBARA", BILLS),
    Rule("TV LICENCE", BILLS),
    Rule("TV LICENSING", BILLS),
    Rule("DIRECT LINE", BILLS, "insurance"),
    Rule("ADMIRAL", BILLS, "insurance"),
    Rule("AVIVA", BILLS, "insurance"),
    Rule("LV=", BILLS, "insurance"),
    Rule("CHURCHILL INS", BILLS),

    # --- Food (groceries + eating out) -------------------------------
    Rule("TESCO", FOOD),
    Rule("SAINSBURY", FOOD),
    Rule("ASDA", FOOD),
    Rule("MORRISONS", FOOD),
    Rule("ALDI", FOOD),
    Rule("LIDL", FOOD),
    Rule("WAITROSE", FOOD),
    Rule("M&S FOOD", FOOD),
    Rule("MARKS&SPENCER FOOD", FOOD),
    Rule("MARKS AND SPENCER FOOD", FOOD),
    Rule("CO-OP FOOD", FOOD),
    Rule("ICELAND", FOOD),
    Rule("OCADO", FOOD),
    Rule("GREGGS", FOOD),
    Rule("PRET A MANGER", FOOD),
    Rule("STARBUCKS", FOOD),
    Rule("COSTA COFFEE", FOOD),
    Rule("CAFFE NERO", FOOD),
    Rule("MCDONALD", FOOD),
    Rule("KFC", FOOD),
    Rule("BURGER KING", FOOD),
    Rule("SUBWAY", FOOD),
    Rule("NANDOS", FOOD),
    Rule("WAGAMAMA", FOOD),
    Rule("ITSU", FOOD),
    Rule("LEON", FOOD),
    Rule("DOMINO", FOOD),
    Rule("DELIVEROO", FOOD),
    Rule("UBER EATS", FOOD),
    Rule("JUST EAT", FOOD),
    Rule("WETHERSPOON", FOOD),
    Rule("FIVE GUYS", FOOD),
    Rule("PIZZA EXPRESS", FOOD),
    Rule("PIZZA HUT", FOOD),
    Rule("SHAKE SHACK", FOOD),
    Rule("HONEST BURGERS", FOOD),

    # --- Transport ---------------------------------------------------
    Rule("TFL", TRANSPORT, "Transport for London"),
    Rule("TFL.GOV", TRANSPORT),
    Rule("OYSTER", TRANSPORT),
    Rule("UBER", TRANSPORT),
    Rule("BOLT.EU", TRANSPORT),
    Rule("ADDISON LEE", TRANSPORT),
    Rule("FREE NOW", TRANSPORT),
    Rule("LNER", TRANSPORT),
    Rule("AVANTI WEST", TRANSPORT),
    Rule("GWR ", TRANSPORT),
    Rule("SOUTHERN RAILWAY", TRANSPORT),
    Rule("THAMESLINK", TRANSPORT),
    Rule("CROSSCOUNTRY", TRANSPORT),
    Rule("TRAINLINE", TRANSPORT),
    Rule("NATIONAL RAIL", TRANSPORT),
    Rule("STAGECOACH", TRANSPORT),
    Rule("ARRIVA BUS", TRANSPORT),
    Rule("SHELL FUEL", TRANSPORT),
    Rule("SHELL PETROL", TRANSPORT),
    Rule("BP PETROL", TRANSPORT),
    Rule("ESSO", TRANSPORT),
    Rule("APCOA", TRANSPORT, "parking"),
    Rule("RINGGO", TRANSPORT, "parking"),
    Rule("PARKMOBILE", TRANSPORT, "parking"),
    Rule("CONGESTION CHARGE", TRANSPORT),
    Rule("DARTFORD CROSSING", TRANSPORT),
    Rule("DVLA", TRANSPORT),

    # --- Subscriptions (recurring digital services) ------------------
    Rule("NETFLIX", SUBSCRIPTIONS),
    Rule("SPOTIFY", SUBSCRIPTIONS),
    Rule("APPLE.COM/BILL", SUBSCRIPTIONS),
    Rule("APPLE STORE BILL", SUBSCRIPTIONS),
    Rule("GOOGLE *YOUTUBE", SUBSCRIPTIONS),
    Rule("YOUTUBE PREMIUM", SUBSCRIPTIONS),
    Rule("AMAZON PRIME", SUBSCRIPTIONS),
    Rule("PRIME VIDEO", SUBSCRIPTIONS),
    Rule("DISNEY+", SUBSCRIPTIONS),
    Rule("DISNEY PLUS", SUBSCRIPTIONS),
    Rule("APPLE TV", SUBSCRIPTIONS),
    Rule("NOW TV", SUBSCRIPTIONS),
    Rule("HULU", SUBSCRIPTIONS),
    Rule("PARAMOUNT+", SUBSCRIPTIONS),
    Rule("DROPBOX", SUBSCRIPTIONS),
    Rule("ICLOUD", SUBSCRIPTIONS),
    Rule("MICROSOFT 365", SUBSCRIPTIONS),
    Rule("MICROSOFT*OFFICE", SUBSCRIPTIONS),
    Rule("OFFICE 365", SUBSCRIPTIONS),
    Rule("ADOBE", SUBSCRIPTIONS),
    Rule("CANVA", SUBSCRIPTIONS),
    Rule("FIGMA", SUBSCRIPTIONS),
    Rule("NOTION", SUBSCRIPTIONS),
    Rule("LINKEDIN PREMIUM", SUBSCRIPTIONS),
    Rule("DUOLINGO", SUBSCRIPTIONS),
    Rule("AUDIBLE", SUBSCRIPTIONS),
    Rule("KINDLE UNLIMITED", SUBSCRIPTIONS),
    Rule("PEACOCK", SUBSCRIPTIONS),
    Rule("FT.COM", SUBSCRIPTIONS),
    Rule("ECONOMIST", SUBSCRIPTIONS),
    Rule("TIMES SUBSCRIPTION", SUBSCRIPTIONS),
    Rule("THE GUARDIAN", SUBSCRIPTIONS),
    Rule("NEW YORK TIMES", SUBSCRIPTIONS),
    Rule("PURE GYM", SUBSCRIPTIONS),
    Rule("PUREGYM", SUBSCRIPTIONS),
    Rule("THE GYM", SUBSCRIPTIONS),
    Rule("VIRGIN ACTIVE", SUBSCRIPTIONS),
    Rule("DAVID LLOYD", SUBSCRIPTIONS),
    Rule("ANYTIME FITNESS", SUBSCRIPTIONS),
    Rule("CLASSPASS", SUBSCRIPTIONS),

    # --- Shopping ----------------------------------------------------
    Rule("AMZN MKTP", SHOPPING),
    Rule("AMAZON.CO.UK", SHOPPING),
    Rule("AMAZON UK MARKE", SHOPPING),
    Rule("AMAZON DIGITAL", SUBSCRIPTIONS),  # Kindle / Audible book buys often
    Rule("AMAZON RETAIL", SHOPPING),
    Rule("AMAZON PAYMENTS", SHOPPING),
    Rule("AMAZON ", SHOPPING),  # catch the rest
    Rule("EBAY", SHOPPING),
    Rule("ASOS", SHOPPING),
    Rule("ZARA", SHOPPING),
    Rule("H&M", SHOPPING),
    Rule("UNIQLO", SHOPPING),
    Rule("PRIMARK", SHOPPING),
    Rule("NEXT RETAIL", SHOPPING),
    Rule("JOHN LEWIS", SHOPPING),
    Rule("ARGOS", SHOPPING),
    Rule("CURRYS", SHOPPING),
    Rule("IKEA", SHOPPING),
    Rule("APPLE STORE", SHOPPING),  # different to Apple.com/Bill
    Rule("PAYPAL", SHOPPING, "many merchants route via PayPal"),
    Rule("ETSY", SHOPPING),
    Rule("ALIEXPRESS", SHOPPING),
    Rule("TEMU", SHOPPING),
    Rule("SHEIN", SHOPPING),
    Rule("SPORTS DIRECT", SHOPPING),
    Rule("DECATHLON", SHOPPING),
    Rule("BOOTS RETAIL", SHOPPING),  # different from Boots Pharmacy
    Rule("WILKO", SHOPPING),
    Rule("B&Q", SHOPPING),
    Rule("HOMEBASE", SHOPPING),
    Rule("WICKES", SHOPPING),

    # --- Health ------------------------------------------------------
    Rule("BOOTS THE CHEMIST", HEALTH),
    Rule("BOOTS PHARMACY", HEALTH),
    Rule("LLOYDSPHARMACY", HEALTH),
    Rule("SUPERDRUG", HEALTH),
    Rule("PHARMACY", HEALTH),
    Rule("NHS", HEALTH),
    Rule("BUPA", HEALTH),
    Rule("VITALITY", HEALTH),
    Rule("DENTIST", HEALTH),
    Rule("OPTICAL", HEALTH),
    Rule("SPECSAVERS", HEALTH),
    Rule("VISION EXPRESS", HEALTH),

    # --- Travel ------------------------------------------------------
    Rule("BRITISH AIRWAYS", TRAVEL),
    Rule("EASYJET", TRAVEL),
    Rule("RYANAIR", TRAVEL),
    Rule("WIZZAIR", TRAVEL),
    Rule("JET2", TRAVEL),
    Rule("EUROSTAR", TRAVEL),
    Rule("AIRBNB", TRAVEL),
    Rule("BOOKING.COM", TRAVEL),
    Rule("EXPEDIA", TRAVEL),
    Rule("HOTELS.COM", TRAVEL),
    Rule("HILTON", TRAVEL),
    Rule("MARRIOTT", TRAVEL),
    Rule("PREMIER INN", TRAVEL),
    Rule("TRAVELODGE", TRAVEL),
    Rule("HOLIDAY INN", TRAVEL),
    Rule("TRIVAGO", TRAVEL),

    # --- Entertainment -----------------------------------------------
    Rule("VUE CINEMA", ENTERTAINMENT),
    Rule("ODEON", ENTERTAINMENT),
    Rule("CINEWORLD", ENTERTAINMENT),
    Rule("EVERYMAN", ENTERTAINMENT),
    Rule("PICTUREHOUSE", ENTERTAINMENT),
    Rule("THEATRE", ENTERTAINMENT),
    Rule("TICKETMASTER", ENTERTAINMENT),
    Rule("SEE TICKETS", ENTERTAINMENT),
    Rule("DICE FM", ENTERTAINMENT),
    Rule("EVENTBRITE", ENTERTAINMENT),
    Rule("STUBHUB", ENTERTAINMENT),
    Rule("SKIDDLE", ENTERTAINMENT),
    Rule("STEAM", ENTERTAINMENT, "games"),
    Rule("PLAYSTATION", ENTERTAINMENT),
    Rule("XBOX", ENTERTAINMENT),
    Rule("NINTENDO", ENTERTAINMENT),

    # --- Personal Care -----------------------------------------------
    Rule("BARBER", PERSONAL_CARE),
    Rule("HAIR ", PERSONAL_CARE),
    Rule("SALON", PERSONAL_CARE),
    Rule("SPA ", PERSONAL_CARE),
    Rule("MASSAGE", PERSONAL_CARE),
    Rule("BEAUTY", PERSONAL_CARE),

    # --- Cash --------------------------------------------------------
    Rule("ATM", CASH),
    Rule("CASH MACHINE", CASH),
    Rule("CASH WITHDRAWAL", CASH),
    Rule("LINK ATM", CASH),
    Rule("CARDTRONICS", CASH),

    # --- Fees and charges --------------------------------------------
    Rule("OVERDRAFT FEE", FEES),
    Rule("ARRANGEMENT FEE", FEES),
    Rule("ACCOUNT FEE", FEES),
    Rule("INT CHRG", FEES),
    Rule("INTEREST CHARGE", FEES),
    Rule("UNARRANGED OD", FEES),
    Rule("RETURNED DD", FEES),
    Rule("CHARGES", FEES),
    Rule("STAMP DUTY", FEES),
)


import re

# Patterns 3 chars or shorter use word-boundary matching to avoid
# false positives like "TFL" lighting up inside "NETFLIX". Anything
# longer is a substring match (the longer the pattern the lower the
# false-positive risk).
_SHORT_PATTERN_RE_CACHE: dict[str, re.Pattern] = {}


def _short_pattern_regex(pattern: str) -> re.Pattern:
    rgx = _SHORT_PATTERN_RE_CACHE.get(pattern)
    if rgx is None:
        rgx = re.compile(r"\b" + re.escape(pattern) + r"\b", re.IGNORECASE)
        _SHORT_PATTERN_RE_CACHE[pattern] = rgx
    return rgx


def match_rule(merchant: str) -> Rule | None:
    """Return the first rule whose ``pattern`` matches the merchant.

    Short patterns (<= 3 chars) require a word boundary so that 'TFL'
    only matches the real Transport for London tag, not the substring
    inside 'NETFLIX'. Longer patterns are substring matches because the
    false-positive risk is low.

    Both sides are upper-cased; the merchant is expected to already be
    cleaned by ``statement_schema.clean_merchant``.

    A None return means the rules can't decide and the AI gets a turn.
    """
    if not merchant:
        return None
    m = merchant.upper()
    for rule in _RULES:
        pat = rule.pattern.upper()
        if len(pat) <= 3:
            if _short_pattern_regex(pat).search(m):
                return rule
        else:
            if pat in m:
                return rule
    return None


def all_rules() -> tuple[Rule, ...]:
    """Expose the rule list for tests and debugging."""
    return _RULES


def category_for(merchant: str) -> str:
    """Convenience: returns the category label, or UNCATEGORISED."""
    r = match_rule(merchant)
    return r.category if r else UNCATEGORISED
