"""Day 8. Categorisation engine. Two passes:

1. **Rules pass.** Walk every transaction, look up the cleaned merchant
   in ``merchant_dict``. Whatever matches gets a label and a confidence
   of 0.95. This is free, deterministic, and fast.

2. **AI pass (optional).** Collect every distinct merchant the rules
   could not categorise, batch them into a single DeepSeek V4 call, and
   distribute the labels back to the transactions that share that
   merchant string. One call covers a whole bank statement, regardless
   of size, so the cost stays around $0.001 per analysis.

The pipeline never lets the AI mutate amounts, dates, or descriptions.
The AI's only job is to pick a category from a fixed enum for each
unknown merchant, optionally with a confidence and a one-line reason.

Income is detected by sign convention rather than rule matching:
any inflow row (negative ``amount`` after sign-normalisation in
``statement_schema``) is forced to ``Income`` unless a more specific
rule fires. This avoids the AI accidentally labelling a salary
deposit as 'Bills'.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

from merchant_dict import (
    CATEGORIES,
    INCOME,
    UNCATEGORISED,
    match_rule,
)
from statement_schema import Transaction

log = logging.getLogger(__name__)

CATEGORY_ENUM = ", ".join(CATEGORIES)


CATEGORISE_SYSTEM = (
    "You are a careful UK personal finance analyst. You categorise UK "
    "bank transactions into a fixed taxonomy. Respond with ONLY a JSON "
    "object whose top-level key is 'categorisations'. The value is an "
    "array; one entry per merchant we ask about. Each entry has: "
    '{"merchant": "<original string>", "category": "<one of the enum>", '
    '"confidence": <float 0..1>, "reason": "<short one-line>"}. '
    f"Allowed category values: {CATEGORY_ENUM}. "
    "If genuinely ambiguous, pick the most likely category and set "
    "confidence below 0.6 so a human reviewer can revisit."
)


@dataclass
class CategoryStats:
    """Counts and money totals for one category in the result."""
    category: str
    transaction_count: int = 0
    outflow_total: float = 0.0
    inflow_total: float = 0.0


@dataclass
class CategoriseResult:
    """The output of ``categorise_transactions``."""
    categorised: list[Transaction]
    rule_count: int                         # rows hit by the rule dict
    ai_count: int                           # rows labelled via the AI fallback
    income_count: int                       # rows forced to Income by sign
    uncategorised_count: int                # rows still unlabelled
    ai_unique_merchants: int = 0            # how many distinct merchants went to AI
    ai_cost_usd: float = 0.0                # cost of the single batched call
    ai_model: str = ""
    ai_input_tokens: int = 0
    ai_output_tokens: int = 0
    ai_clarifications: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------
# Rule pass
# ----------------------------------------------------------------------

def apply_rules(txns: Iterable[Transaction]) -> tuple[list[Transaction], int, int]:
    """Run the merchant dictionary against every transaction.

    Returns ``(annotated_txns, rule_hits, income_forced)``.
    """
    rule_hits = 0
    income_forced = 0
    out: list[Transaction] = []
    for t in txns:
        # Inflows always default to Income unless a more specific rule fires.
        rule = match_rule(t.merchant)
        if rule is not None:
            t.category = rule.category
            t.category_source = "rule"
            t.confidence = 0.95
            rule_hits += 1
        elif t.amount < 0:
            # Inflow with no rule match. Most likely a salary, refund, or
            # interest payment that the dictionary does not recognise.
            t.category = INCOME
            t.category_source = "default"
            t.confidence = 0.7
            income_forced += 1
        else:
            t.category = UNCATEGORISED
            t.category_source = "pending"
            t.confidence = 0.0
        out.append(t)
    return out, rule_hits, income_forced


# ----------------------------------------------------------------------
# AI batch pass
# ----------------------------------------------------------------------

def collect_unknown_merchants(txns: Iterable[Transaction], cap: int = 60) -> list[str]:
    """Pull the distinct uncategorised merchants from the transaction
    list, sorted by total outflow value descending so the top spend
    items get categorised first when we hit the cap.

    ``cap`` is a hard upper bound on the number of merchants we ask the
    AI about in one call. 60 fits comfortably inside DeepSeek's context
    and keeps the call under ~$0.002.
    """
    spend: dict[str, float] = {}
    seen_categories: dict[str, str] = {}
    for t in txns:
        if t.category != UNCATEGORISED:
            continue
        key = t.merchant or "(blank)"
        spend[key] = spend.get(key, 0.0) + max(t.amount, 0.0)
        seen_categories.setdefault(key, t.category)
    ordered = sorted(spend.items(), key=lambda kv: kv[1], reverse=True)
    return [m for m, _ in ordered[:cap]]


def build_categorise_prompt(merchants: list[str], examples: dict[str, list[float]] | None = None) -> str:
    """Build the user-facing prompt for the AI batch call.

    The merchant strings are passed verbatim (already truncated to 60
    chars). Optional ``examples`` is a {merchant: [amount1, amount2]}
    mapping that gives the AI the typical spend pattern (e.g. a single
    50 GBP charge versus a recurring 9.99 GBP charge) without leaking
    full descriptions or counterparty names beyond what the merchant
    string already shows.
    """
    lines = [
        "Categorise these UK personal finance merchants. Each is a "
        "cleaned merchant string from a UK bank statement.",
        "",
        "Merchants:",
    ]
    for m in merchants:
        if examples and m in examples:
            sample = examples[m][:3]
            sample_str = ", ".join(f"GBP {a:.2f}" for a in sample)
            lines.append(f"- {m}    [example amounts: {sample_str}]")
        else:
            lines.append(f"- {m}")
    lines.append("")
    lines.append(
        "Return a JSON object: {\"categorisations\": [{\"merchant\": ..., "
        "\"category\": ..., \"confidence\": ..., \"reason\": ...}, ...]}"
    )
    return "\n".join(lines)


def categorise_with_ai(
    txns: list[Transaction],
    *,
    model: str | None = None,
    timeout: float = 30.0,
    skip: bool = False,
    cap: int = 60,
) -> CategoriseResult:
    """Run rules first, then a single AI batch call for what is left.

    Set ``skip=True`` to short-circuit the AI call entirely (used in
    tests and the 'rules only' UI toggle).
    """
    annotated, rule_hits, income_forced = apply_rules(txns)
    unknown = collect_unknown_merchants(annotated, cap=cap)

    result = CategoriseResult(
        categorised=annotated,
        rule_count=rule_hits,
        ai_count=0,
        income_count=income_forced,
        uncategorised_count=sum(1 for t in annotated if t.category == UNCATEGORISED),
        ai_unique_merchants=len(unknown),
    )

    if skip or not unknown:
        return result

    # Build amount-example map for the AI. Only top-3 amounts so we
    # don't bloat the token count.
    examples: dict[str, list[float]] = {}
    for t in annotated:
        if t.category != UNCATEGORISED:
            continue
        if t.merchant in unknown:
            examples.setdefault(t.merchant, []).append(round(abs(t.amount), 2))

    try:
        from shared.deepseek_client import ask_deepseek_json_with_stats
        prompt = build_categorise_prompt(unknown, examples=examples)
        parsed, call = ask_deepseek_json_with_stats(
            prompt,
            system=CATEGORISE_SYSTEM,
            max_tokens=1500,
            model=model,
        )
    except Exception as exc:  # API outage, missing key, JSON parse fail
        log.exception("AI categorisation failed")
        result.warnings.append(
            f"AI categorisation skipped: {_scrub_error(exc)}. Falling back to rules only."
        )
        return result

    items = parsed.get("categorisations") or []
    label_map: dict[str, tuple[str, float, str]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        m = (item.get("merchant") or "").strip()
        cat = (item.get("category") or "").strip()
        try:
            conf = float(item.get("confidence") or 0.5)
        except (TypeError, ValueError):
            conf = 0.5
        reason = (item.get("reason") or "").strip()
        if cat not in CATEGORIES:
            cat = UNCATEGORISED
            conf = min(conf, 0.4)
        if m:
            label_map[m] = (cat, conf, reason)

    # Apply labels back to the transactions
    ai_applied = 0
    for t in annotated:
        if t.category != UNCATEGORISED:
            continue
        hit = label_map.get(t.merchant)
        if hit is None:
            continue
        cat, conf, reason = hit
        t.category = cat
        t.category_source = "ai"
        t.confidence = conf
        if reason:
            t.notes = reason[:120]
        ai_applied += 1

    result.ai_count = ai_applied
    result.uncategorised_count = sum(1 for t in annotated if t.category == UNCATEGORISED)
    result.ai_cost_usd = round(call.cost_usd, 6)
    result.ai_model = call.model
    result.ai_input_tokens = call.input_tokens
    result.ai_output_tokens = call.output_tokens
    # Surface low-confidence labels so the UI can flag them for review.
    result.ai_clarifications = [
        {
            "merchant": m,
            "category": cat,
            "confidence": conf,
            "reason": reason,
        }
        for m, (cat, conf, reason) in label_map.items()
        if conf < 0.6
    ]
    return result


def _scrub_error(exc: Exception) -> str:
    """Strip secrets and absolute paths from exception text before
    surfacing to the UI."""
    raw = f"{type(exc).__name__}: {exc}"
    raw = raw.replace("\\", "/")
    # Drop anything that looks like an api key or a file path.
    import re
    raw = re.sub(r"sk-[a-zA-Z0-9_\-]{8,}", "sk-[redacted]", raw)
    raw = re.sub(r"[A-Za-z]:/[^\s]+", "[path]", raw)
    return raw[:200]


# ----------------------------------------------------------------------
# Manual override (used by the UI to fix mistakes)
# ----------------------------------------------------------------------

def apply_user_override(txns: list[Transaction], merchant: str, category: str) -> int:
    """Force every transaction matching ``merchant`` into ``category``.

    Returns the number of rows updated. The category must be one of
    the canonical labels; anything else is ignored.
    """
    if category not in CATEGORIES:
        return 0
    n = 0
    for t in txns:
        if t.merchant == merchant:
            t.category = category
            t.category_source = "user"
            t.confidence = 1.0
            n += 1
    return n
