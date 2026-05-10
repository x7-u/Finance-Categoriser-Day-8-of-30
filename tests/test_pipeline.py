"""Day 8. End-to-end pipeline tests using the bundled samples.

The AI is mocked so tests stay deterministic and free.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from pipeline import analyse

HERE = Path(__file__).resolve().parent
SAMPLES = HERE.parent / "sample_data"


@pytest.fixture
def tmp_outputs(tmp_path: Path) -> Path:
    return tmp_path / "out"


def _read(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


# ---- typical sample (mostly rule-categorised) ---------------------

def test_typical_sample_rule_only_no_ai_call(tmp_outputs: Path) -> None:
    """Typical sample should fully categorise on rules alone."""
    raw = _read("sample_typical.csv")
    result = analyse(raw, source_filename="sample_typical.csv",
                     skip_ai=True, out_dir=tmp_outputs)
    assert result.statement.metadata.transaction_count > 30
    # Most transactions get a rule hit
    assert result.categorise.rule_count >= 30
    assert result.categorise.ai_count == 0
    assert result.headline.total_outflow > 0
    assert result.headline.total_inflow > 0


# ---- saver sample (Monzo format detection) ------------------------

def test_saver_sample_detects_monzo(tmp_outputs: Path) -> None:
    raw = _read("sample_saver.csv")
    result = analyse(raw, source_filename="sample_saver.csv",
                     skip_ai=True, out_dir=tmp_outputs)
    assert result.statement.metadata.bank == "monzo"
    # Savings rate should be positive and meaningful (saver puts a lot away)
    assert result.headline.savings_rate is not None
    assert result.headline.savings_rate > 0.10


# ---- ambiguous sample (heavy AI use case) --------------------------

def test_ambiguous_sample_has_unknown_merchants(tmp_outputs: Path) -> None:
    """Without AI, the ambiguous sample leaves many merchants
    uncategorised - exactly the case AI is designed to handle."""
    raw = _read("sample_ambiguous.csv")
    result = analyse(raw, source_filename="sample_ambiguous.csv",
                     skip_ai=True, out_dir=tmp_outputs)
    # Lots of weird merchants left over
    assert result.categorise.uncategorised_count >= 10
    # AI fallback would catch them; without AI they remain.


def test_ambiguous_sample_with_mocked_ai(tmp_outputs: Path) -> None:
    """When AI is mocked, the unknown merchants do get labelled."""
    raw = _read("sample_ambiguous.csv")
    # Build a fake response that maps every weird merchant to Shopping.
    from shared.deepseek_client import CallResult
    fake_call = CallResult(
        text="mock", input_tokens=200, output_tokens=120,
        cache_hit_tokens=0, cache_miss_tokens=200, cost_usd=0.0008,
        model="deepseek-chat", latency_ms=200,
    )

    def _fake(prompt: str, **kwargs):
        # Extract merchants from the prompt and label them all "Shopping"
        import re
        merchants = re.findall(r"-\s*([A-Z][^\n[]+?)(?:\s+\[|$)", prompt)
        return ({
            "categorisations": [
                {"merchant": m.strip(), "category": "Shopping",
                 "confidence": 0.85, "reason": "fake test label"}
                for m in merchants
            ]
        }, fake_call)

    with patch("shared.deepseek_client.ask_deepseek_json_with_stats",
               side_effect=_fake):
        result = analyse(raw, source_filename="sample_ambiguous.csv",
                         skip_ai=False, out_dir=tmp_outputs)
    assert result.categorise.ai_count > 0
    # uncategorised should be zero or close to it
    assert result.categorise.uncategorised_count <= 2


# ---- output files exist -------------------------------------------

def test_pipeline_writes_all_expected_outputs(tmp_outputs: Path) -> None:
    raw = _read("sample_typical.csv")
    result = analyse(raw, source_filename="sample_typical.csv",
                     skip_ai=True, out_dir=tmp_outputs)
    assert result.xlsx_path.exists()
    assert result.transactions_csv.exists()
    assert result.categories_csv.exists()
    assert result.pie_path is None or result.pie_path.exists()
