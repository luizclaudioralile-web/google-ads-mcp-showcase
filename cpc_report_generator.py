"""
Gerador de relatório .docx para Análise de Variação de CPC.
Segue o mesmo padrão visual do template BrandGuard (report_generator.py).

Uso:
    python cpc_report_generator.py --client Example Client --data '{"variations": [...], ...}'

Ou como módulo:
    from cpc_report_generator import generate_cpc_report
    path = generate_cpc_report(client_name, data_dict)
"""

import argparse
import json
import os
import sys
from datetime import datetime

from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH

from report_generator import (
    _set_cell_bg, _cell_text, _add_heading, _add_body, _add_recorte,
    _add_table, _color_cell_by_severity, _fmt_brl, _fmt_pct, _fmt_num,
    COLOR_HEADER_BG, COLOR_HEADER_TEXT, COLOR_ALT_ROW, COLOR_TOTAL_ROW,
    COLOR_BRAND_BLUE,
    FONT_NAME, FONT_SIZE_BODY, FONT_SIZE_TITLE,
)


def generate_cpc_report(client_name: str, data: dict, output_dir: str = None) -> str:
    """
    Gera o .docx da Análise de Variação de CPC.

    data esperado:
    {
      "period_current": "01/03/2026 a 31/03/2026",
      "period_previous": "01/02/2026 a 28/02/2026",
      "brand_keywords": ["termo1", "termo2"],
      "thresholds": {"cpc": 20, "is": 10, "cost_conv": 20},
      "executive_summary": ["bullet1", "bullet2"],
      "variations": [
        {"keyword": "...", "metric": "CPC", "current": 1.50, "previous": 1.00,
         "var_pct": 50.0, "severity": "CRÍTICA"}
      ],
      "daily_timeline": [
        {"keyword": "...", "days": [
          {"date": "2026-03-15", "cpc": 1.50, "impressions": 100, "clicks": 10,
           "is": 85.5, "is_inflection": true}
        ]}
      ],
      "config_issues": [
        {"campaign": "...", "issue": "...", "detail": "...", "severity": "ALTA"}
      ],
      "cannibalization": [
        {"term": "...", "campaign_type": "PERFORMANCE_MAX", "cost": 500,
         "impressions": 1000, "campaign_name": "..."}
      ],
      "search_term_variations": [
        {"term": "...", "cpc_current": 1.2, "cpc_previous": 0.8, "var_pct": 50.0}
      ],
      "correlation_matrix": [
        {"variation": "CPC +50%", "probable_cause": "...", "evidence": "...",
         "action": "..."}
      ],
      "opportunities": ["[CRÍTICA] ...", "[ALTA] ..."],
      "manual_checks": ["Verificar Informações de Leilão..."]
    }
    """
    doc = Document()

    for section in doc.sections:
        section.top_margin = Cm(2)
        section.bottom_margin = Cm(2)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(2.5)

    period_current = data.get("period_current", "últimos 30 dias")
    period_previous = data.get("period_previous", "mês anterior")
    brand_kws = ", ".join(data.get("brand_keywords", []))
    thresholds = data.get("thresholds", {"cpc": 20, "is": 10, "cost_conv": 20})

    # ── Título ──────────────────────────────────────────────────────────────
    _add_heading(doc, f"Análise de Variação de CPC — {client_name}",
                 color_hex=COLOR_BRAND_BLUE, space_before_pt=0)
    doc.add_paragraph()
    _add_body(doc, (
        f"Investigação de variações de CPC, Impression Share, Custo/Conversão e CTR "
        f"das campanhas institucionais. Período atual: {period_current} vs {period_previous}. "
        f"Keywords monitoradas: {brand_kws}. "
        f"Thresholds: CPC {thresholds['cpc']}%, IS {thresholds['is']}%, "
        f"Custo/Conv {thresholds['cost_conv']}%."
    ))
    doc.add_paragraph()

    # ── Resumo Executivo ────────────────────────────────────────────────────
    _add_heading(doc, "Resumo Executivo", color_hex=COLOR_BRAND_BLUE, space_before_pt=8)
    doc.add_paragraph()

    for bullet in data.get("executive_summary", []):
        p = doc.add_paragraph(style="List Bullet")
        run = p.add_run(bullet)
        run.font.name = FONT_NAME
        run.font.size = Pt(FONT_SIZE_BODY)

    doc.add_paragraph()

    # ── Tabela 1: Variações Detectadas ──────────────────────────────────────
    variations = data.get("variations", [])
    if variations:
        _add_heading(doc, "1. Variações Detectadas",
                     color_hex=COLOR_BRAND_BLUE, space_before_pt=8)
        doc.add_paragraph()
        _add_body(doc, (
            "Palavras-chave e métricas com variações significativas entre os "
            "períodos analisados, ordenadas por severidade."
        ))
        _add_recorte(doc, f"{period_current} vs {period_previous}")
        doc.add_paragraph()

        headers = ["Palavra-chave", "Métrica", "Anterior", "Atual", "Variação %", "Severidade"]
        rows = []
        for v in variations:
            metric = v.get("metric", "")
            prev_val = v.get("previous", 0)
            curr_val = v.get("current", 0)

            if metric in ("CPC", "Custo/Conversão"):
                prev_fmt = _fmt_brl(prev_val)
                curr_fmt = _fmt_brl(curr_val)
            elif metric in ("IS", "Impression Share", "CTR"):
                prev_fmt = _fmt_pct(prev_val)
                curr_fmt = _fmt_pct(curr_val)
            else:
                prev_fmt = _fmt_num(prev_val, decimals=2)
                curr_fmt = _fmt_num(curr_val, decimals=2)

            var_pct = v.get("var_pct", 0)
            sign = "+" if var_pct > 0 else ""
            rows.append([
                v.get("keyword", ""),
                metric,
                prev_fmt,
                curr_fmt,
                f"{sign}{_fmt_pct(var_pct)}",
                v.get("severity", ""),
            ])
        tbl = _add_table(doc, headers, rows)
        for i, row in enumerate(tbl.rows):
            if i == 0:
                continue
            _color_cell_by_severity(row.cells[5], variations[i - 1].get("severity", ""))

    # ── Tabela 2: Timeline Diário de CPC ────────────────────────────────────
    daily_timeline = data.get("daily_timeline", [])
    if daily_timeline:
        _add_heading(doc, "2. Investigação Diária — Datas de Inflexão",
                     color_hex=COLOR_BRAND_BLUE, space_before_pt=8)
        doc.add_paragraph()
        _add_body(doc, (
            "Detalhamento diário do CPC das palavras-chave com maiores variações. "
            "Datas marcadas com ● indicam pontos de inflexão onde a métrica "
            "variou significativamente em relação à média móvel de 7 dias."
        ))
        doc.add_paragraph()

        for entry in daily_timeline:
            keyword = entry.get("keyword", "")
            days = entry.get("days", [])
            if not days:
                continue

            _add_body(doc, f"Palavra-chave: {keyword}")

            headers = ["Data", "CPC", "Impressões", "Cliques", "IS", "Inflexão?"]
            rows = []
            for d in days:
                is_inflection = d.get("is_inflection", False)
                marker = "●" if is_inflection else ""
                rows.append([
                    d.get("date", ""),
                    _fmt_brl(d.get("cpc", 0)),
                    _fmt_num(d.get("impressions", 0)),
                    _fmt_num(d.get("clicks", 0)),
                    _fmt_pct(d.get("is", 0)) if d.get("is") else "N/A",
                    marker,
                ])
            _add_table(doc, headers, rows)

    # ── Tabela 3: Diagnóstico de Configuração ──────────────────────────────
    config_issues = data.get("config_issues", [])
    if config_issues:
        _add_heading(doc, "3. Diagnóstico de Configuração de Campanhas",
                     color_hex=COLOR_BRAND_BLUE, space_before_pt=8)
        doc.add_paragraph()
        _add_body(doc, (
            "Problemas identificados nas configurações das campanhas institucionais "
            "que podem estar contribuindo para as variações de métricas."
        ))
        doc.add_paragraph()

        headers = ["Campanha", "Problema", "Detalhe", "Severidade"]
        rows = [[
            ci.get("campaign", ""),
            ci.get("issue", ""),
            ci.get("detail", ""),
            ci.get("severity", ""),
        ] for ci in config_issues]
        tbl = _add_table(doc, headers, rows)
        for i, row in enumerate(tbl.rows):
            if i == 0:
                continue
            _color_cell_by_severity(row.cells[3], config_issues[i - 1].get("severity", ""))

    # ── Tabela 4: Canibalização / PMax ──────────────────────────────────────
    cannibalization = data.get("cannibalization", [])
    if cannibalization:
        _add_heading(doc, "4. Canibalização de Termos Institucionais",
                     color_hex=COLOR_BRAND_BLUE, space_before_pt=8)
        doc.add_paragraph()
        _add_body(doc, (
            "Termos de marca identificados em campanhas que não deveriam veiculá-los "
            "(campanhas genéricas ou Performance Max sem exclusão de marca)."
        ))
        _add_recorte(doc, period_current)
        doc.add_paragraph()

        headers = ["Termo de Pesquisa", "Tipo de Campanha", "Campanha", "Custo", "Impressões"]
        rows = [[
            c.get("term", ""),
            c.get("campaign_type", ""),
            c.get("campaign_name", ""),
            _fmt_brl(c.get("cost", 0)),
            _fmt_num(c.get("impressions", 0)),
        ] for c in cannibalization]

        total_cost = sum(c.get("cost", 0) for c in cannibalization)
        total_imp = sum(c.get("impressions", 0) for c in cannibalization)
        rows.append(["Total", "", "", _fmt_brl(total_cost), _fmt_num(total_imp)])
        _add_table(doc, headers, rows)

    # ── Tabela 5: Variação de Search Terms ──────────────────────────────────
    st_variations = data.get("search_term_variations", [])
    if st_variations:
        _add_heading(doc, "5. Variação de Métricas nos Termos de Pesquisa",
                     color_hex=COLOR_BRAND_BLUE, space_before_pt=8)
        doc.add_paragraph()
        _add_body(doc, (
            "Termos de pesquisa institucionais com maiores variações de CPC "
            "entre os períodos analisados."
        ))
        _add_recorte(doc, f"{period_current} vs {period_previous}")
        doc.add_paragraph()

        headers = ["Termo de Pesquisa", "CPC Anterior", "CPC Atual", "Variação %",
                   "Custo Atual", "Cliques Atual"]
        rows = []
        for st in st_variations:
            var = st.get("var_pct", 0)
            sign = "+" if var > 0 else ""
            rows.append([
                st.get("term", ""),
                _fmt_brl(st.get("cpc_previous", 0)),
                _fmt_brl(st.get("cpc_current", 0)),
                f"{sign}{_fmt_pct(var)}",
                _fmt_brl(st.get("cost_current", 0)),
                _fmt_num(st.get("clicks_current", 0)),
            ])
        _add_table(doc, headers, rows)

    # ── Tabela 6: Matriz de Correlação ──────────────────────────────────────
    correlation = data.get("correlation_matrix", [])
    if correlation:
        _add_heading(doc, "6. Matriz de Correlação — Evidências e Recomendações",
                     color_hex=COLOR_BRAND_BLUE, space_before_pt=8)
        doc.add_paragraph()
        _add_body(doc, (
            "Correlação entre as variações detectadas, suas causas prováveis "
            "baseadas nas evidências coletadas e ações recomendadas."
        ))
        doc.add_paragraph()

        headers = ["Variação", "Causa Provável", "Evidência", "Ação Recomendada"]
        rows = [[
            c.get("variation", ""),
            c.get("probable_cause", ""),
            c.get("evidence", ""),
            c.get("action", ""),
        ] for c in correlation]
        _add_table(doc, headers, rows)

    # ── Oportunidades ───────────────────────────────────────────────────────
    opportunities = data.get("opportunities", [])
    if opportunities:
        _add_heading(doc, "Oportunidades e Recomendações",
                     color_hex=COLOR_BRAND_BLUE, space_before_pt=8)
        doc.add_paragraph()

        for opp in opportunities:
            p = doc.add_paragraph(style="List Bullet")
            run = p.add_run(opp)
            run.font.name = FONT_NAME
            run.font.size = Pt(FONT_SIZE_BODY)

        doc.add_paragraph()

    # ── Verificações Manuais Recomendadas ───────────────────────────────────
    manual_checks = data.get("manual_checks", [])
    if manual_checks:
        _add_heading(doc, "Verificações Manuais Recomendadas",
                     color_hex=COLOR_BRAND_BLUE, space_before_pt=8)
        doc.add_paragraph()
        _add_body(doc, (
            "Os seguintes itens não puderam ser verificados automaticamente via API "
            "e devem ser conferidos diretamente na interface do Google Ads."
        ))
        doc.add_paragraph()

        for check in manual_checks:
            p = doc.add_paragraph(style="List Bullet")
            run = p.add_run(check)
            run.font.name = FONT_NAME
            run.font.size = Pt(FONT_SIZE_BODY)

    # ── Salvar ──────────────────────────────────────────────────────────────
    if output_dir is None:
        output_dir = os.path.dirname(os.path.abspath(__file__))

    date_str = datetime.now().strftime("%d_%m_%Y")
    filename = f"Análise CPC - {client_name} - {date_str}.docx"
    out_path = os.path.join(output_dir, filename)
    doc.save(out_path)
    return out_path


# ─── CLI ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Gera relatório de Análise de CPC em .docx")
    parser.add_argument("--client", required=True, help="Nome do cliente")
    parser.add_argument("--data", required=True, help="JSON com dados da análise")
    parser.add_argument("--output-dir", default=None, help="Diretório de saída")
    args = parser.parse_args()

    data = json.loads(args.data)
    path = generate_cpc_report(args.client, data, args.output_dir)
    print(f"Relatório gerado: {path}")
