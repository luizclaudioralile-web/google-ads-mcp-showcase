"""
Testes de regressão do renderer de dashboard.

Cobre: snapshot diff, chart rendering, html-block passthrough, tipos desconhecidos,
validação de placeholders, omissão de abas vazias, resolução de variant do alert-box.
"""
from __future__ import annotations
import json
import sys
import re
from pathlib import Path

import pytest

# Garantir que dashboard_generator é importável
_MCP_DIR = Path(__file__).resolve().parents[1]
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

from dashboard_generator import (  # noqa: E402
    render_dashboard,
    _render_block,
    _render_chart,
    _resolve_alert_variants,
    _omit_empty_tabs,
    _validate_no_placeholders,
)

FIXTURES = Path(__file__).parent / "fixtures"
TEMPLATES = _MCP_DIR / "skills" / "dashboard" / "templates"


def _mini_spec(blocks):
    """Helper: spec mínimo com uma aba contendo os blocos dados."""
    return {
        "client_name": "T", "password": "TBrandGuard", "title": "T",
        "period_label": "x", "generated_at": "x",
        "branding": {
            "primary": "#000", "primary_light": "#000", "primary_dark": "#000",
            "client_logo": {"type": "letter", "letter": "T", "bg": "#000"},
        },
        "tabs": [{"id": "a", "label": "A", "icon": "fa", "blocks": blocks}],
        "footer_text": "f",
    }


def _normalize(html: str) -> str:
    """Remove timestamps e IDs dependentes de ordem antes do diff."""
    # Campo generated_at fica entre "Gerado em " e próximo delimitador
    html = re.sub(r"Gerado em [^<·]+", "Gerado em FIXED_TIMESTAMP", html)
    # IDs de tabela vêm de um contador global (dependem da ordem dos testes na sessão)
    html = re.sub(r"tbl_\d+", "tbl_N", html)
    return html


# ---- 1. Snapshot ---------------------------------------------------------

def test_snapshot_matches_fixture(tmp_path):
    spec = json.loads((FIXTURES / "dashboard_spec.json").read_text(encoding="utf-8"))
    output = tmp_path / "candidate.html"
    render_dashboard(spec, TEMPLATES, output)

    candidate = _normalize(output.read_text(encoding="utf-8"))
    expected = _normalize((FIXTURES / "dashboard_expected.html").read_text(encoding="utf-8"))

    assert candidate == expected, (
        "Snapshot divergiu. Se a mudança é intencional, rode:\n"
        "  python dashboard_generator.py "
        "--spec-file tests/fixtures/dashboard_spec.json "
        "--templates-dir skills/dashboard/templates "
        "--output tests/fixtures/dashboard_expected.html"
    )


# ---- 2. _render_chart ----------------------------------------------------

def test_render_chart_emits_canvas_and_init():
    block = {
        "type": "chart-line",
        "id": "my_chart",
        "title": "Meu Chart",
        "config": {"type": "line", "data": {"labels": [], "datasets": []}},
    }
    html_out, inits = _render_chart(block)
    assert 'id="my_chart"' in html_out
    assert "<canvas" in html_out
    assert len(inits) == 1
    assert "new Chart(" in inits[0]
    assert "my_chart" in inits[0]


# ---- 3. html-block passthrough -------------------------------------------

def test_html_block_is_passthrough():
    block = {"type": "html-block", "html": "<div class='raw'>literal</div>"}
    html_out, inits = _render_block(block, TEMPLATES)
    assert html_out == "<div class='raw'>literal</div>"
    assert inits == []


# ---- 4. Tipo desconhecido ------------------------------------------------

def test_unknown_block_type_raises():
    with pytest.raises(ValueError, match=r"desconhecido.*foo"):
        _render_block({"type": "foo"}, TEMPLATES)


# ---- 5. _validate_no_placeholders ----------------------------------------

def test_validate_no_placeholders_passes_clean_html():
    _validate_no_placeholders("<html><body>limpo</body></html>")


def test_validate_no_placeholders_fails_on_leftover():
    with pytest.raises(ValueError, match=r"\{\{FOO\}\}"):
        _validate_no_placeholders("<div>{{FOO}} sobrou</div>")


# ---- 6. _omit_empty_tabs -------------------------------------------------

def test_omit_empty_tabs_removes_blocks_empty():
    tabs = [
        {"id": "a", "label": "A", "blocks": [{"type": "alert-box", "bullets": []}]},
        {"id": "b", "label": "B", "blocks": []},
        {"id": "c", "label": "C", "blocks": [{"type": "html-block", "html": "x"}]},
    ]
    result = _omit_empty_tabs(tabs)
    assert [t["id"] for t in result] == ["a", "c"]


def test_omit_empty_tabs_preserves_order_when_no_empties():
    tabs = [
        {"id": "a", "label": "A", "blocks": [{"type": "html-block", "html": "1"}]},
        {"id": "b", "label": "B", "blocks": [{"type": "html-block", "html": "2"}]},
    ]
    result = _omit_empty_tabs(tabs)
    assert [t["id"] for t in result] == ["a", "b"]


# ---- 7. _resolve_alert_variants ------------------------------------------

def test_resolve_alert_variants_first_auto_becomes_dark():
    tabs = [
        {"blocks": [
            {"type": "alert-box", "variant": "auto", "bullets": []},
            {"type": "alert-box", "variant": "auto", "bullets": []},
        ]},
        {"blocks": [
            {"type": "alert-box", "variant": "auto", "bullets": []},
        ]},
    ]
    _resolve_alert_variants(tabs)
    assert tabs[0]["blocks"][0]["variant"] == "dark"
    assert tabs[0]["blocks"][1]["variant"] == "light"
    assert tabs[1]["blocks"][0]["variant"] == "light"


def test_resolve_alert_variants_explicit_are_preserved():
    tabs = [{"blocks": [
        {"type": "alert-box", "variant": "dark", "bullets": []},
        {"type": "alert-box", "variant": "auto", "bullets": []},  # primeiro auto → light (já há dark explícito antes? não: regra é primeiro *auto*)
        {"type": "alert-box", "variant": "light", "bullets": []},
    ]}]
    _resolve_alert_variants(tabs)
    assert tabs[0]["blocks"][0]["variant"] == "dark"    # explícito preservado
    assert tabs[0]["blocks"][1]["variant"] == "dark"    # primeiro auto → dark
    assert tabs[0]["blocks"][2]["variant"] == "light"   # explícito preservado


def test_resolve_alert_variants_no_alerts_no_crash():
    tabs = [{"blocks": [{"type": "html-block", "html": "x"}]}]
    _resolve_alert_variants(tabs)  # não deve levantar


# ---- 8. Snapshot Example Co (regressão de caso real) --------------------

def test_example_co_snapshot_matches(tmp_path):
    spec = json.loads((FIXTURES / "example_co_spec.json").read_text(encoding="utf-8"))
    output = tmp_path / "example_co_candidate.html"
    render_dashboard(spec, TEMPLATES, output)

    candidate = _normalize(output.read_text(encoding="utf-8"))
    expected = _normalize((FIXTURES / "example_co_expected.html").read_text(encoding="utf-8"))

    assert candidate == expected, (
        "Snapshot Example Co divergiu. Se a mudança é intencional, rode:\n"
        "  python dashboard_generator.py "
        "--spec-file tests/fixtures/example_co_spec.json "
        "--templates-dir skills/dashboard/templates "
        "--output tests/fixtures/example_co_expected.html"
    )


# ---- 9. Navegação — onclick nos botões do nav ---------------------------

def test_nav_buttons_have_onclick(tmp_path):
    spec = {
        "client_name": "T", "password": "TBrandGuard", "title": "T",
        "period_label": "x", "generated_at": "x",
        "branding": {"primary": "#000", "primary_light": "#000", "primary_dark": "#000",
                     "client_logo": {"type": "letter", "letter": "T", "bg": "#000"}},
        "tabs": [
            {"id": "a", "label": "A", "icon": "fa", "blocks": [{"type": "html-block", "html": "1"}]},
            {"id": "b", "label": "B", "icon": "fa", "blocks": [{"type": "html-block", "html": "2"}]},
        ],
        "footer_text": "f",
    }
    output = tmp_path / "nav.html"
    render_dashboard(spec, TEMPLATES, output)
    html_out = output.read_text(encoding="utf-8")
    assert 'onclick="showSection(\'a\')"' in html_out
    assert 'onclick="showSection(\'b\')"' in html_out


# ---- 10. Block title opcional (Fix D) -----------------------------------

def test_block_title_emits_heading(tmp_path):
    spec = {
        "client_name": "T", "password": "TBrandGuard", "title": "T",
        "period_label": "x", "generated_at": "x",
        "branding": {"primary": "#000", "primary_light": "#000", "primary_dark": "#000",
                     "client_logo": {"type": "letter", "letter": "T", "bg": "#000"}},
        "tabs": [{"id": "a", "label": "A", "icon": "fa", "blocks": [
            {"type": "kpi-cards", "title": "Contexto", "icon": "fas fa-cog",
             "items": [{"label": "X", "value": "1", "sub": "y"}]}
        ]}],
        "footer_text": "f",
    }
    output = tmp_path / "heading.html"
    render_dashboard(spec, TEMPLATES, output)
    html_out = output.read_text(encoding="utf-8")
    assert '<h3 class="block-heading">' in html_out
    assert 'Contexto' in html_out
    assert 'fas fa-cog' in html_out


def test_kpi_card_text_value_size(tmp_path):
    spec = _mini_spec([{"type": "kpi-cards", "items": [
        {"label": "Campanha", "value": "C01_Long", "sub": "x", "value_size": "text"}
    ]}])
    out = tmp_path / "o.html"
    render_dashboard(spec, TEMPLATES, out)
    assert 'kpi-card--text' in out.read_text(encoding="utf-8")


def test_kpi_sub_badge_style(tmp_path):
    spec = _mini_spec([{"type": "kpi-cards", "items": [
        {"label": "L", "value": "v", "sub": "▲ +64%", "sub_style": "badge-red"}
    ]}])
    out = tmp_path / "o.html"
    render_dashboard(spec, TEMPLATES, out)
    assert 'class="kpi-sub badge-red"' in out.read_text(encoding="utf-8")


def test_issue_cards_severity_class(tmp_path):
    spec = _mini_spec([{"type": "issue-cards", "items": [
        {"campaign": "C01", "severity": "ALTA", "problem": "X", "detail": "Y"},
        {"campaign": "C02", "severity": "MÉDIA", "problem": "X2", "detail": "Y2"},
    ]}])
    out = tmp_path / "o.html"
    render_dashboard(spec, TEMPLATES, out)
    html_out = out.read_text(encoding="utf-8")
    assert 'severity-alta' in html_out
    assert 'severity-media' in html_out
    assert '>ALTA</span>' in html_out


def test_correlation_table_trend_icon(tmp_path):
    spec = _mini_spec([{"type": "correlation-table", "rows": [
        {"trend": "up", "variacao": "CPC +39%", "causa": "c", "evidencia": "e", "acao": "a"},
    ]}])
    out = tmp_path / "o.html"
    render_dashboard(spec, TEMPLATES, out)
    html_out = out.read_text(encoding="utf-8")
    assert 'trend-icon up' in html_out
    assert '▲' in html_out


def test_chart_inflection_colors_points(tmp_path):
    spec = _mini_spec([{
        "type": "chart-line", "id": "c1", "title": "X",
        "inflection_dates": ["26/03"],
        "config": {"type": "line", "data": {
            "labels": ["25/03", "26/03", "27/03"],
            "datasets": [{"label": "CPC", "data": [1, 2, 3], "borderColor": "#2563EB"}]
        }}
    }])
    out = tmp_path / "o.html"
    render_dashboard(spec, TEMPLATES, out)
    html_out = out.read_text(encoding="utf-8")
    assert '#E74C3C' in html_out  # cor da inflexão aplicada ao ponto
    assert 'pointBackgroundColor' in html_out


def test_chart_reference_line_annotation(tmp_path):
    spec = _mini_spec([{
        "type": "chart-line", "id": "c2", "title": "X",
        "reference_line": {"value": 0.53, "label": "CPC anterior"},
        "config": {"type": "line", "data": {"labels": ["a"], "datasets": [{"label": "y", "data": [1]}]}}
    }])
    out = tmp_path / "o.html"
    render_dashboard(spec, TEMPLATES, out)
    html_out = out.read_text(encoding="utf-8")
    assert '"annotation"' in html_out
    assert 'CPC anterior' in html_out


def test_chart_explanation_rendered(tmp_path):
    spec = _mini_spec([{
        "type": "chart-line", "id": "c3", "title": "X",
        "explanation": "Legenda de teste",
        "config": {"type": "line", "data": {"labels": ["a"], "datasets": [{"label": "y", "data": [1]}]}}
    }])
    out = tmp_path / "o.html"
    render_dashboard(spec, TEMPLATES, out)
    assert '<p class="chart-explanation">Legenda de teste</p>' in out.read_text(encoding="utf-8")


def test_block_title_absent_no_heading(tmp_path):
    spec = {
        "client_name": "T", "password": "TBrandGuard", "title": "T",
        "period_label": "x", "generated_at": "x",
        "branding": {"primary": "#000", "primary_light": "#000", "primary_dark": "#000",
                     "client_logo": {"type": "letter", "letter": "T", "bg": "#000"}},
        "tabs": [{"id": "a", "label": "A", "icon": "fa", "blocks": [
            {"type": "kpi-cards", "items": [{"label": "X", "value": "1", "sub": "y"}]}
        ]}],
        "footer_text": "f",
    }
    output = tmp_path / "no_heading.html"
    render_dashboard(spec, TEMPLATES, output)
    html_out = output.read_text(encoding="utf-8")
    assert '<h3 class="block-heading">' not in html_out


# ---- table-sortable — ambos shapes -------------------------------------

def test_table_sortable_array_shape(tmp_path):
    """Shape canônico: headers (list[str]) + rows (list[list])."""
    spec = _mini_spec([{
        "type": "table-sortable",
        "title": "Top termos",
        "headers": ["Termo", "CPC"],
        "rows": [["brand example", "R$ 0,29"], ["example brand", "R$ 0,85"]],
    }])
    out = tmp_path / "o.html"
    render_dashboard(spec, TEMPLATES, out)
    html_out = out.read_text(encoding="utf-8")
    assert "<th>Termo</th>" in html_out
    assert "<th>CPC</th>" in html_out
    assert "brand example" in html_out
    assert "R$ 0,29" in html_out


def test_table_sortable_object_shape_with_formatters(tmp_path):
    """Shape novo: columns (list[dict]) + rows (list[dict]) com formatters."""
    spec = _mini_spec([{
        "type": "table-sortable",
        "title": "Top termos",
        "columns": [
            {"key": "term", "label": "Termo"},
            {"key": "cpc", "label": "CPC", "format": "brl"},
            {"key": "var", "label": "Δ%", "format": "pct_signed"},
            {"key": "clicks", "label": "Cliques", "format": "int"},
        ],
        "rows": [
            {"term": "brand example", "cpc": 0.29, "var": 7.0, "clicks": 14996},
            {"term": "example brand", "cpc": 0.85, "var": -12.5, "clicks": 2365},
        ],
    }])
    out = tmp_path / "o.html"
    render_dashboard(spec, TEMPLATES, out)
    html_out = out.read_text(encoding="utf-8")
    # labels viram <th>
    assert "<th>Termo</th>" in html_out
    assert "<th>Δ%</th>" in html_out
    # valores formatados
    assert "R$ 0,29" in html_out
    assert "R$ 0,85" in html_out
    assert "+7,0%" in html_out
    assert "-12,5%" in html_out
    assert "14.996" in html_out
    # corpo da tabela tem 2 linhas
    assert html_out.count("<tr>") >= 2


def test_table_sortable_missing_both_shapes_raises(tmp_path):
    """Bloco sem headers e sem columns → ValueError em build-time."""
    spec = _mini_spec([{
        "type": "table-sortable",
        "title": "Vazia",
        "rows": [{"a": 1}],
    }])
    out = tmp_path / "o.html"
    with pytest.raises(ValueError, match="table-sortable"):
        render_dashboard(spec, TEMPLATES, out)


def test_table_sortable_object_shape_wrong_row_type_raises(tmp_path):
    """columns presente mas rows como lista → ValueError."""
    spec = _mini_spec([{
        "type": "table-sortable",
        "columns": [{"key": "a", "label": "A"}],
        "rows": [["x"]],
    }])
    out = tmp_path / "o.html"
    with pytest.raises(ValueError, match="list\\[dict\\]"):
        render_dashboard(spec, TEMPLATES, out)
