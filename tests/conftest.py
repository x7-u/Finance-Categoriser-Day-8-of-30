"""Day 8 test isolation. Mirrors the Day 7 pattern."""
from __future__ import annotations

import sys
from pathlib import Path

DAY_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = DAY_ROOT.parent

_CONFLICTING = {
    # Day 1 to 7 module names that may already be cached by pytest.
    "excel_writer", "pipeline", "csv_writer", "ratios", "sectors",
    "pdf_loader", "invoice_schema", "main", "server", "ledger",
    "variance", "budget_schema", "cost_log", "pptx_writer", "pdf_writer",
    "history_store", "comparison", "run_cache", "power_bi",
    "cashflow_schema", "cashflow_maths", "scenario",
    "news_schema", "aggregation", "sentiment", "chart",
    "corrections", "live_fetcher", "industries",
    "pulse_pptx", "pulse_pdf",
    "cvp_schema", "cvp_maths", "cvp_chart", "cvp_excel", "cvp_csv",
    "break_pptx", "break_pdf", "monte_carlo", "benchmarks",
    "transcript_schema", "analysis", "hedge_phrases", "claims", "edgar",
    "brief_chart",
    # Day 8 names.
    "statement_schema", "merchant_dict", "categoriser", "stats",
}


def _evict_and_set_path() -> None:
    for name in list(_CONFLICTING):
        sys.modules.pop(name, None)
    for p in (str(DAY_ROOT), str(PROJECT_ROOT)):
        if p in sys.path:
            sys.path.remove(p)
    sys.path.insert(0, str(DAY_ROOT))
    sys.path.insert(0, str(PROJECT_ROOT))


_evict_and_set_path()


def pytest_collectstart(collector):
    p = getattr(collector, "path", None) or getattr(collector, "fspath", None)
    if p is None:
        return
    if str(DAY_ROOT) in str(p):
        _evict_and_set_path()


import pytest


@pytest.fixture(autouse=True)
def _ensure_day_path():
    """Re-evict before every Day 8 test, so Day 7 (or later) pollution does
    not leak into Day 8's imports during a full-suite run."""
    _evict_and_set_path()
    yield


for p in (str(DAY_ROOT), str(PROJECT_ROOT)):
    if p in sys.path:
        sys.path.remove(p)
sys.path.insert(0, str(DAY_ROOT))
sys.path.insert(0, str(PROJECT_ROOT))
