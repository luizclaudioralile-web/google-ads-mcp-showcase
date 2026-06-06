"""Testes para dashboard_generator.py — formatadores (pt-BR) e humanização."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_fmt_brl_formats_brazilian_real():
    from dashboard_generator import _fmt_brl
    assert _fmt_brl(1234.56) == "R$ 1.234,56"
    assert _fmt_brl(0) == "R$ 0,00"
    assert _fmt_brl(1.5) == "R$ 1,50"


def test_fmt_pct_formats_percentage():
    from dashboard_generator import _fmt_pct
    assert _fmt_pct(29.7) == "29,7%"
    assert _fmt_pct(0) == "0,0%"
    assert _fmt_pct(100.0) == "100,0%"


def test_humanize_converts_screaming_snake():
    from dashboard_generator import _humanize
    assert _humanize("MAXIMIZE_CLICKS") == "Maximize Clicks"
    assert _humanize("MAXIMIZE_CONVERSION_VALUE") == "Maximize Conversion Value"
    assert _humanize("normal text") == "normal text"
    assert _humanize("SINGLE") == "SINGLE"


def test_clean_keyword_removes_classification():
    from dashboard_generator import _clean_keyword
    assert _clean_keyword("brandx (pura)") == "brandx"
    assert _clean_keyword("brandx (composta)") == "brandx"
    assert _clean_keyword("brandx") == "brandx"
    assert _clean_keyword("  espaço  ") == "espaço"
