"""Day 8. Charts.

Two PNGs per analysis, written to ``outputs/charts/<run_id>/``:

1. ``pie.png``: spend distribution by category. Excludes Income,
   Transfers, and Savings since those are not really 'spend'. Labels
   in tabular form to the side; the pie itself stays visually clean.
2. ``trend.png``: monthly outflow stacked by category. Hidden when
   the period is shorter than 60 days (a one-month statement has
   nothing to trend).

Server thread has no display, so we set the Agg backend before any
pyplot import. ``shared.chart_styles.apply_style`` runs once.
"""
from __future__ import annotations

import io
import logging
from collections.abc import Iterable
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from merchant_dict import (
    CATEGORIES,
    INCOME,
    SAVINGS,
    TRANSFERS,
)
from stats import CategoryBucket, MonthlyRow

from shared.chart_styles import apply_style  # noqa: E402

log = logging.getLogger(__name__)


# Stable per-category colour map so the pie and the trend agree on
# which colour means which category. Includes a soft grey for the
# Uncategorised slice.
CATEGORY_COLOURS: dict[str, str] = {
    "Housing":        "#1F4E79",
    "Bills":          "#2E5F8A",
    "Food":           "#2E8540",
    "Transport":      "#7BA05B",
    "Entertainment":  "#F0A030",
    "Subscriptions":  "#C8723A",
    "Shopping":       "#C62828",
    "Savings":        "#5B5B5B",
    "Income":         "#3B7A57",
    "Health":         "#7B68A6",
    "Travel":         "#48A9A6",
    "Personal Care":  "#D67BA6",
    "Cash":           "#9E9E9E",
    "Fees":           "#7C2929",
    "Transfers":      "#A4A4A4",
    "Uncategorised":  "#CECECE",
}


_styled = False


def _ensure_style() -> None:
    global _styled
    if not _styled:
        apply_style()
        _styled = True


# ----------------------------------------------------------------------
# Pie chart
# ----------------------------------------------------------------------

EXCLUDE_FROM_PIE = (INCOME, TRANSFERS, SAVINGS)


def render_pie_png(buckets: Iterable[CategoryBucket], out_path: Path | None = None, *, title: str = "Where it went") -> bytes:
    """Render a pie chart of spend by category.

    Returns the PNG bytes. If ``out_path`` is provided, also writes the
    file. The smallest slice is collapsed into 'Other' if it would be
    less than 1% of total spend, so the legend stays readable.
    """
    _ensure_style()

    spend = [
        b for b in buckets
        if b.category not in EXCLUDE_FROM_PIE and b.outflow_total > 0
    ]
    if not spend:
        return _placeholder_png("No spend rows to chart yet.")

    spend.sort(key=lambda b: b.outflow_total, reverse=True)
    total = sum(b.outflow_total for b in spend)
    threshold = total * 0.015  # 1.5% threshold
    big = [b for b in spend if b.outflow_total >= threshold]
    small = [b for b in spend if b.outflow_total < threshold]

    labels = [b.category for b in big]
    values = [b.outflow_total for b in big]
    colours = [CATEGORY_COLOURS.get(b.category, "#999999") for b in big]
    if small:
        labels.append("Other")
        values.append(round(sum(b.outflow_total for b in small), 2))
        colours.append("#BFBFBF")

    fig, ax = plt.subplots(figsize=(6.6, 4.2))
    wedges, _ = ax.pie(
        values,
        colors=colours,
        startangle=90,
        counterclock=False,
        wedgeprops={"edgecolor": "white", "linewidth": 1.2},
    )
    ax.set_title(title)
    ax.set_aspect("equal")

    # Hand-rolled legend with GBP totals so the user can read the
    # numbers without hovering.
    legend_labels = [
        f"{lab}    GBP {val:,.0f}    ({val / total * 100:.0f}%)"
        for lab, val in zip(labels, values)
    ]
    ax.legend(
        wedges,
        legend_labels,
        loc="center left",
        bbox_to_anchor=(1.02, 0.5),
        frameon=False,
        fontsize=9,
    )

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=150)
    plt.close(fig)
    data = buf.getvalue()
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
    return data


# ----------------------------------------------------------------------
# Trend chart
# ----------------------------------------------------------------------

def render_trend_png(rows: list[MonthlyRow], out_path: Path | None = None, *, title: str = "Monthly outflow") -> bytes:
    """Render a stacked-bar chart of monthly outflow by category."""
    _ensure_style()

    if not rows or len(rows) < 2:
        return _placeholder_png("Trend chart needs at least 2 months of data.")

    months = [r.iso_label for r in rows]
    cat_keys = [c for c in CATEGORIES if c not in EXCLUDE_FROM_PIE]

    fig, ax = plt.subplots(figsize=(8.0, 4.4))

    bottoms = [0.0] * len(rows)
    for cat in cat_keys:
        vals = [r.by_category.get(cat, 0.0) for r in rows]
        if not any(v > 0 for v in vals):
            continue
        ax.bar(
            months,
            vals,
            bottom=bottoms,
            label=cat,
            color=CATEGORY_COLOURS.get(cat, "#999999"),
            edgecolor="white",
            linewidth=0.4,
        )
        bottoms = [b + v for b, v in zip(bottoms, vals)]

    ax.set_title(title)
    ax.set_ylabel("GBP outflow")
    ax.set_xlabel("Month")
    ax.legend(loc="upper left", bbox_to_anchor=(1.02, 1.0), frameon=False, fontsize=9)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=150)
    plt.close(fig)
    data = buf.getvalue()
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
    return data


# ----------------------------------------------------------------------
# Placeholder
# ----------------------------------------------------------------------

def _placeholder_png(text: str) -> bytes:
    _ensure_style()
    fig, ax = plt.subplots(figsize=(5.2, 2.2))
    ax.axis("off")
    ax.text(0.5, 0.5, text, ha="center", va="center", fontsize=11, color="#5B5B5B")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=150)
    plt.close(fig)
    return buf.getvalue()
