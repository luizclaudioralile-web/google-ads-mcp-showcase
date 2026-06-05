"""
Gerador de relatório .docx para Consultoria de Marketing de Blindagem.
Replica a estrutura do template BrandGuard: títulos em negrito, tabelas com
cabeçalho azul (#0296a6), linhas alternadas e linha de total em cinza.

Uso:
    python report_generator.py --client Example Client --data '{"quarterly": {...}, ...}'

Ou como módulo:
    from report_generator import generate_shield_report
    path = generate_shield_report(client_name, data_dict)
"""

import argparse
import json
import os
import sys
from datetime import datetime

from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

# ─── Cores do template BrandGuard ─────────────────────────────────────────────
COLOR_HEADER_BG = "0296a6"       # Azul cabeçalho
COLOR_HEADER_TEXT = "FFFFFF"     # Texto branco no cabeçalho
COLOR_ALT_ROW = "F4F6F8"        # Cinza claro linhas alternadas
COLOR_TOTAL_ROW = "DFE4EC"      # Cinza total
COLOR_BODY_TEXT = "000000"      # Preto
COLOR_BRAND_BLUE = "0296a6"     # Azul BrandGuard (títulos de seção)
# Cores de severidade (fundo + texto)
COLOR_SEVERITY_CRITICA_BG = "FDDEDE"
COLOR_SEVERITY_CRITICA_FG = "C0392B"
COLOR_SEVERITY_ALTA_BG    = "FEF0E0"
COLOR_SEVERITY_ALTA_FG    = "D35400"
COLOR_SEVERITY_MEDIA_BG   = "FEFBD2"
COLOR_SEVERITY_MEDIA_FG   = "9A7D0A"
COLOR_SEVERITY_BAIXA_BG   = "EAF4EA"
COLOR_SEVERITY_BAIXA_FG   = "1E8449"
FONT_NAME = "Arial"
FONT_SIZE_TITLE = 12
FONT_SIZE_BODY = 10


# ─── Helpers de formatação ──────────────────────────────────────────────────

def _color_cell_by_severity(cell, severity_text: str):
    """Aplica fundo colorido + texto colorido a uma célula de severidade.

    Reconhece: CRÍTICA, ALTA, MÉDIA, BAIXA (case-insensitive, com/sem acento).
    Não faz nada se o valor não for reconhecido.
    """
    SEVERITY_MAP = {
        "critica":  (COLOR_SEVERITY_CRITICA_BG, COLOR_SEVERITY_CRITICA_FG),
        "crítica":  (COLOR_SEVERITY_CRITICA_BG, COLOR_SEVERITY_CRITICA_FG),
        "alta":     (COLOR_SEVERITY_ALTA_BG,    COLOR_SEVERITY_ALTA_FG),
        "media":    (COLOR_SEVERITY_MEDIA_BG,   COLOR_SEVERITY_MEDIA_FG),
        "média":    (COLOR_SEVERITY_MEDIA_BG,   COLOR_SEVERITY_MEDIA_FG),
        "baixa":    (COLOR_SEVERITY_BAIXA_BG,   COLOR_SEVERITY_BAIXA_FG),
    }
    key = str(severity_text).strip().lower()
    if key not in SEVERITY_MAP:
        return
    bg, fg = SEVERITY_MAP[key]
    _set_cell_bg(cell, bg)
    para = cell.paragraphs[0]
    text = para.text
    for run in para.runs:
        run.text = ""
    run = para.add_run(text)
    run.bold = True
    run.font.name = FONT_NAME
    run.font.size = Pt(FONT_SIZE_BODY)
    run.font.color.rgb = RGBColor.from_string(fg)


def _set_cell_bg(cell, color_hex: str):
    """Define cor de fundo de uma célula."""
    tc = cell._tc
    tcPr = tc.find(qn("w:tcPr"))
    if tcPr is None:
        tcPr = OxmlElement("w:tcPr")
        tc.insert(0, tcPr)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color_hex)
    # Remove existing shading
    for existing in tcPr.findall(qn("w:shd")):
        tcPr.remove(existing)
    tcPr.append(shd)


def _cell_text(cell, text: str, bold=False, color_hex=None, align=WD_ALIGN_PARAGRAPH.LEFT, font_size=FONT_SIZE_BODY):
    """Escreve texto formatado em uma célula."""
    para = cell.paragraphs[0]
    para.alignment = align
    # Clear existing runs
    for run in para.runs:
        run.text = ""
    run = para.add_run(str(text))
    run.bold = bold
    run.font.name = FONT_NAME
    run.font.size = Pt(font_size)
    if color_hex:
        run.font.color.rgb = RGBColor.from_string(color_hex)


def _add_heading(doc: Document, text: str, color_hex: str = None, space_before_pt: int = 6):
    """Adiciona parágrafo de título de seção (negrito, 12pt).

    Args:
        color_hex: cor do texto em hex (ex: '0296a6'). None = preto padrão.
        space_before_pt: espaçamento antes do parágrafo em pontos (padrão: 6pt).
    """
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(space_before_pt)
    run = p.add_run(text)
    run.bold = True
    run.font.name = FONT_NAME
    run.font.size = Pt(FONT_SIZE_TITLE)
    if color_hex:
        run.font.color.rgb = RGBColor.from_string(color_hex)
    return p


def _add_body(doc: Document, text: str):
    """Adiciona parágrafo de texto normal."""
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.name = FONT_NAME
    run.font.size = Pt(FONT_SIZE_BODY)
    return p


def _add_recorte(doc: Document, text: str):
    """Adiciona linha de recorte (bold 'Recorte: ' + texto normal)."""
    p = doc.add_paragraph()
    run_label = p.add_run("Recorte: ")
    run_label.bold = True
    run_label.font.name = FONT_NAME
    run_label.font.size = Pt(FONT_SIZE_BODY)
    run_text = p.add_run(text)
    run_text.font.name = FONT_NAME
    run_text.font.size = Pt(FONT_SIZE_BODY)
    return p


def _fmt_brl(value: float) -> str:
    """Formata valor em R$ com separadores BR."""
    try:
        v = float(value)
        return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return str(value)


def _fmt_pct(value: float, decimals=2) -> str:
    """Formata percentual."""
    try:
        return f"{float(value):.{decimals}f}%".replace(".", ",")
    except Exception:
        return str(value)


def _fmt_num(value, decimals=0) -> str:
    """Formata número com separador de milhar BR."""
    try:
        v = float(value)
        if decimals == 0:
            return f"{int(round(v)):,}".replace(",", ".")
        return f"{v:,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return str(value)


def _add_table(doc: Document, headers: list[str], rows: list[list], col_widths_cm=None) -> None:
    """
    Cria tabela com estilo do template BrandGuard:
    - Cabeçalho: fundo azul #0296a6, texto branco
    - Linhas pares: fundo branco
    - Linhas ímpares (exceto header e total): fundo cinza claro #F4F6F8
    - Última linha: fundo cinza total #DFE4EC (se texto começa com 'Total')
    """
    n_cols = len(headers)
    table = doc.add_table(rows=1, cols=n_cols)
    table.style = "Table Grid"

    # Set column widths
    if col_widths_cm:
        for i, w in enumerate(col_widths_cm):
            for cell in table.columns[i].cells:
                cell.width = Cm(w)

    # Header row
    hdr_cells = table.rows[0].cells
    for i, h in enumerate(headers):
        _set_cell_bg(hdr_cells[i], COLOR_HEADER_BG)
        _cell_text(hdr_cells[i], h, bold=True, color_hex=COLOR_HEADER_TEXT, align=WD_ALIGN_PARAGRAPH.CENTER)

    # Data rows
    for row_idx, row_data in enumerate(rows):
        row_cells = table.add_row().cells
        is_total = str(row_data[0]).lower().startswith("total")
        is_alt = (row_idx % 2 == 1) and not is_total

        bg = COLOR_TOTAL_ROW if is_total else (COLOR_ALT_ROW if is_alt else "FFFFFF")
        for c_idx, value in enumerate(row_data):
            _set_cell_bg(row_cells[c_idx], bg)
            bold = is_total
            _cell_text(row_cells[c_idx], value, bold=bold, align=WD_ALIGN_PARAGRAPH.CENTER if c_idx > 0 else WD_ALIGN_PARAGRAPH.LEFT)

    doc.add_paragraph()  # espaço após tabela
    return table


# ─── Gerador principal ──────────────────────────────────────────────────────

def generate_shield_report(client_name: str, data: dict, output_dir: str = None) -> str:
    """
    Gera o .docx da Consultoria de Marketing de Blindagem.

    data esperado:
    {
      "quarterly": {
        "2025 - T2": {"Institucional": {"cost":..., "conv":..., "clicks":...}, "Não Institucional": {...}},
        ...
      },
      "match_types": {
        "EXACT": {"cost":..., "conv":..., "clicks":...},
        "BROAD": {...},
        "PHRASE": {...}
      },
      "search_term_concentration": {
        "threshold_label": "X conv.",
        "rows": [
          {"label": "Mais de X conv.", "count":..., "conv":..., "cost":...},
          ...
        ],
        "total_terms": ...,
        "total_conv": ...,
        "total_cost": ...
      },
      "top10_search": [
        {"term":..., "clicks":..., "cost":..., "conv":..., "cpc":..., "cvr":..., "cpa":...},
        ...
      ],
      "pmax_dilution": null,  # None se não houver PMax
      "top10_pmax": null,
      "pmax_vs_search": null,
      "opportunities": ["texto opp 1", "texto opp 2", ...],
      "anomaly_warning": "Texto sobre anomalia de tracking" or null,
      "period_keywords": "T2/2025 a T1/2026",
      "period_search_terms": "01/01/2026 a 31/03/2026",
      "brand_keywords": ["brandx", "exemplo brand"]
    }
    """
    doc = Document()

    # Page margins (matching template)
    for section in doc.sections:
        section.top_margin = Cm(2)
        section.bottom_margin = Cm(2)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(2.5)

    period_kw = data.get("period_keywords", "últimos 4 trimestres")
    period_st = data.get("period_search_terms", "últimos 3 meses")
    brand_kws = ", ".join(data.get("brand_keywords", []))

    quarterly = data.get("quarterly", {})
    quarters = list(quarterly.keys())

    # ── Aviso anomalia de tracking ──────────────────────────────────────────
    if data.get("anomaly_warning"):
        p = doc.add_paragraph()
        run = p.add_run("⚠️ Aviso de Rastreamento: ")
        run.bold = True
        run.font.name = FONT_NAME
        run.font.size = Pt(FONT_SIZE_BODY)
        run2 = p.add_run(data["anomaly_warning"])
        run2.font.name = FONT_NAME
        run2.font.size = Pt(FONT_SIZE_BODY)
        doc.add_paragraph()

    # ── Tabela A: Share de Investimento ─────────────────────────────────────
    _add_heading(doc, "Análise entre investimento e conversões branded")
    doc.add_paragraph()
    _add_body(doc, (
        "Analisamos o share de investimento e de conversões entre as palavras-chave "
        "de marca e genéricas nos últimos 4 trimestres."
    ))

    # Build insight for best quarter
    best_q = max(quarters, key=lambda q: (
        quarterly[q]["Institucional"]["conv"] /
        max(sum(d["conv"] for d in quarterly[q].values()), 1)
    )) if quarters else ""
    if best_q and quarterly:
        q_data = quarterly[best_q]
        total_cost = sum(d["cost"] for d in q_data.values())
        total_conv = sum(d["conv"] for d in q_data.values())
        inst = q_data.get("Institucional", {})
        pct_conv = inst["conv"] / total_conv * 100 if total_conv else 0
        pct_cost = inst["cost"] / total_cost * 100 if total_cost else 0
        _add_body(doc, (
            f"O melhor período registrado foi em {best_q}, quando as keywords institucionais "
            f"registraram {_fmt_pct(pct_conv, 0)} do total de conversões com apenas "
            f"{_fmt_pct(pct_cost, 0)} do custo."
        ))

    _add_recorte(doc, f"{period_kw}, palavras-chave institucionais: contêm {brand_kws}")
    doc.add_paragraph()

    # Table A headers: Categoria + (Custo, Conv) × quarter
    headers_a = ["Categoria"]
    for q in quarters:
        headers_a += [f"{q}\nCusto", f"{q}\nConv."]

    rows_a = []
    for cat in ["Institucional", "Não Institucional"]:
        row = [cat]
        for q in quarters:
            d = quarterly.get(q, {}).get(cat, {"cost": 0, "conv": 0})
            row += [_fmt_brl(d["cost"]), _fmt_num(d["conv"])]
        rows_a.append(row)

    # % Institucional row
    pct_row = ["% Institucional — Custo / Conv"]
    for q in quarters:
        q_data = quarterly.get(q, {})
        total_cost = sum(d.get("cost", 0) for d in q_data.values()) or 1
        total_conv = sum(d.get("conv", 0) for d in q_data.values()) or 1
        inst = q_data.get("Institucional", {"cost": 0, "conv": 0})
        pct_row += [_fmt_pct(inst["cost"] / total_cost * 100), _fmt_pct(inst["conv"] / total_conv * 100)]
    rows_a.append(pct_row)

    _add_table(doc, headers_a, rows_a)

    # ── Tabela B: Match Types ────────────────────────────────────────────────
    _add_heading(doc, "Análise por tipo de correspondência de palavra-chave")
    doc.add_paragraph()

    match_types = data.get("match_types", {})
    if match_types:
        total_cost = sum(d.get("cost", 0) for d in match_types.values()) or 1
        total_conv = sum(d.get("conv", 0) for d in match_types.values()) or 1
        total_clicks = sum(d.get("clicks", 0) for d in match_types.values()) or 1

        # Find best match type (lowest CPA)
        best_mt = min(
            (mt for mt, d in match_types.items() if d.get("conv", 0) > 0),
            key=lambda mt: match_types[mt]["cost"] / match_types[mt]["conv"],
            default=None
        )
        if best_mt:
            bd = match_types[best_mt]
            bmt_label = {"EXACT": "correspondência exata", "PHRASE": "correspondência de frase", "BROAD": "correspondência ampla"}.get(best_mt, best_mt.lower())
            _add_body(doc, (
                f"As palavras-chave em {bmt_label} geraram {_fmt_pct(bd['conv'] / total_conv * 100, 0)} "
                f"das conversões branded com {_fmt_pct(bd['cost'] / total_cost * 100, 0)} do custo "
                f"e um CPC ({_fmt_brl(bd['cost'] / bd['clicks'] if bd['clicks'] else 0)}) e "
                f"custo/conversão ({_fmt_brl(bd['cost'] / bd['conv'])}) menores que a média."
            ))

        _add_recorte(doc, f"{period_kw}, todas conversões, palavras-chave branded, campanhas de Search")
        doc.add_paragraph()

        MT_LABELS = {"EXACT": "Correspondência exata", "PHRASE": "Correspondência de frase", "BROAD": "Correspondência ampla"}
        headers_b = ["Tipo de Correspondência", "Conversões", "% Conversões", "Custo", "% Custo", "CPC", "Custo/Conversão"]
        rows_b = []
        for mt, d in match_types.items():
            cpc = d["cost"] / d["clicks"] if d.get("clicks") else 0
            cpa = d["cost"] / d["conv"] if d.get("conv") else 0
            rows_b.append([
                MT_LABELS.get(mt, mt),
                _fmt_num(d["conv"]),
                _fmt_pct(d["conv"] / total_conv * 100),
                _fmt_brl(d["cost"]),
                _fmt_pct(d["cost"] / total_cost * 100),
                _fmt_brl(cpc),
                _fmt_brl(cpa),
            ])
        rows_b.append([
            "Total geral",
            _fmt_num(total_conv),
            "100,00%",
            _fmt_brl(total_cost),
            "100,00%",
            _fmt_brl(total_cost / total_clicks),
            _fmt_brl(total_cost / total_conv),
        ])
        _add_table(doc, headers_b, rows_b)

    # ── Tabela C: Concentração de Search Terms ──────────────────────────────
    _add_heading(doc, "Concentração de termos de pesquisa branded")
    doc.add_paragraph()

    conc = data.get("search_term_concentration")
    if conc:
        total_terms = conc.get("total_terms", 1) or 1
        total_conv = conc.get("total_conv", 1) or 1
        total_cost = conc.get("total_cost", 1) or 1

        # Find "Mais de X" row for insight
        mais_row = next((r for r in conc.get("rows", []) if r["label"].startswith("Mais")), None)
        if mais_row:
            _add_body(doc, (
                f"Menos de {_fmt_pct(mais_row['count'] / total_terms * 100, 0)} dos termos de pesquisa "
                f"originaram mais de {_fmt_pct(mais_row['conv'] / total_conv * 100, 0)} das conversões de marca."
            ))

        _add_recorte(doc, f"{period_st}, termos de marca")
        doc.add_paragraph()

        headers_c = ["Teve Conv.?", "Qtd Termos", "% Termos", "Conversões", "% Conv.", "Custo", "% Custo"]
        rows_c = []
        for r in conc.get("rows", []):
            rows_c.append([
                r["label"],
                _fmt_num(r["count"]),
                _fmt_pct(r["count"] / total_terms * 100),
                _fmt_num(r["conv"]),
                _fmt_pct(r["conv"] / total_conv * 100 if total_conv else 0),
                _fmt_brl(r["cost"]),
                _fmt_pct(r["cost"] / total_cost * 100 if total_cost else 0),
            ])
        rows_c.append([
            "Total geral",
            _fmt_num(total_terms),
            "100,00%",
            _fmt_num(total_conv),
            "100,00%",
            _fmt_brl(total_cost),
            "100,00%",
        ])
        _add_table(doc, headers_c, rows_c)

    # ── Tabela D: Top 10 Search Terms ───────────────────────────────────────
    _add_heading(doc, "Top termos de pesquisa por conversões — Search (Branded)")
    doc.add_paragraph()
    _add_recorte(doc, f"{period_st}, termos de marca")
    doc.add_paragraph()

    top10 = data.get("top10_search", [])
    if top10:
        headers_d = ["Termo de pesquisa", "Cliques", "Custo", "Conversões", "CPC", "Taxa Conv.", "Custo/Conv."]
        rows_d = []
        for r in top10:
            rows_d.append([
                r.get("term", ""),
                _fmt_num(r.get("clicks", 0)),
                _fmt_brl(r.get("cost", 0)),
                _fmt_num(r.get("conv", 0), decimals=1),
                _fmt_brl(r.get("cpc", 0)),
                _fmt_pct(r.get("cvr", 0)),
                _fmt_brl(r.get("cpa", 0)),
            ])
        _add_table(doc, headers_d, rows_d)

    # ── Tabelas E, F, G: PMax ───────────────────────────────────────────────
    _add_heading(doc, "Identificação da diluição de palavras-chave entre campanhas — PMax")
    doc.add_paragraph()

    pmax_dilution = data.get("pmax_dilution")
    if pmax_dilution:
        total_conv = sum(d.get("conv", 0) for d in pmax_dilution.values()) or 1
        total_cost = sum(d.get("cost", 0) for d in pmax_dilution.values()) or 1
        total_clicks = sum(d.get("clicks", 0) for d in pmax_dilution.values()) or 1

        inst = pmax_dilution.get("Institucional", {"cost": 0})
        _add_body(doc, (
            f"As palavras-chave institucionais representaram "
            f"{_fmt_pct(inst['cost'] / total_cost * 100, 0)} do custo em campanhas de Performance Max."
        ))
        _add_recorte(doc, f"{period_st}, todas conversões, campanhas PMax")
        doc.add_paragraph()

        headers_e = ["Categoria", "Conversões", "% Conv.", "Custo", "% Custo", "CPC", "Taxa Conv."]
        rows_e = []
        for cat, d in pmax_dilution.items():
            cpc = d["cost"] / d["clicks"] if d.get("clicks") else 0
            cvr = d["conv"] / d["clicks"] * 100 if d.get("clicks") else 0
            rows_e.append([
                cat,
                _fmt_num(d["conv"]),
                _fmt_pct(d["conv"] / total_conv * 100),
                _fmt_brl(d["cost"]),
                _fmt_pct(d["cost"] / total_cost * 100),
                _fmt_brl(cpc),
                _fmt_pct(cvr),
            ])
        rows_e.append([
            "Total geral",
            _fmt_num(total_conv),
            "100,00%",
            _fmt_brl(total_cost),
            "100,00%",
            _fmt_brl(total_cost / total_clicks),
            _fmt_pct(total_conv / total_clicks * 100),
        ])
        _add_table(doc, headers_e, rows_e)

        # Top 10 PMax
        top10_pmax = data.get("top10_pmax", [])
        if top10_pmax:
            _add_heading(doc, "Top termos de pesquisa por conversões — PMax (Branded)")
            _add_recorte(doc, f"{period_st}, termos de marca")
            doc.add_paragraph()
            headers_f = ["Termo de pesquisa", "Cliques", "Custo", "Conversões", "CPC", "Taxa Conv.", "Custo/Conv."]
            rows_f = [[
                r.get("term", ""),
                _fmt_num(r.get("clicks", 0)),
                _fmt_brl(r.get("cost", 0)),
                _fmt_num(r.get("conv", 0), decimals=1),
                _fmt_brl(r.get("cpc", 0)),
                _fmt_pct(r.get("cvr", 0)),
                _fmt_brl(r.get("cpa", 0)),
            ] for r in top10_pmax]
            _add_table(doc, headers_f, rows_f)

        # PMax vs Search
        pmax_vs_search = data.get("pmax_vs_search")
        if pmax_vs_search:
            _add_heading(doc, "Comparação de Termos de Pesquisa — PMax vs Search")
            doc.add_paragraph()

            headers_g_pm = ["Termo de pesquisa - PMax", "CPC", "Taxa Conv.", "Custo/Conv."]
            rows_g_pm = [[
                r.get("term", ""),
                _fmt_brl(r.get("cpc_pmax", 0)),
                _fmt_pct(r.get("cvr_pmax", 0)),
                _fmt_brl(r.get("cpa_pmax", 0)),
            ] for r in pmax_vs_search.get("terms", [])]
            if pmax_vs_search.get("total_pmax"):
                t = pmax_vs_search["total_pmax"]
                rows_g_pm.append(["Total Geral", _fmt_brl(t.get("cpc", 0)), _fmt_pct(t.get("cvr", 0)), _fmt_brl(t.get("cpa", 0))])
            _add_table(doc, headers_g_pm, rows_g_pm)

            headers_g_s = ["Termo de pesquisa - Search", "CPC", "Taxa Conv.", "Custo/Conv."]
            rows_g_s = [[
                r.get("term", ""),
                _fmt_brl(r.get("cpc_search", 0)),
                _fmt_pct(r.get("cvr_search", 0)),
                _fmt_brl(r.get("cpa_search", 0)),
            ] for r in pmax_vs_search.get("terms", [])]
            if pmax_vs_search.get("total_search"):
                t = pmax_vs_search["total_search"]
                rows_g_s.append(["Total Geral", _fmt_brl(t.get("cpc", 0)), _fmt_pct(t.get("cvr", 0)), _fmt_brl(t.get("cpa", 0))])
            if pmax_vs_search.get("variation"):
                v = pmax_vs_search["variation"]
                rows_g_s.append(["% Variação", _fmt_pct(v.get("cpc_var", 0)), _fmt_pct(v.get("cvr_var", 0)), _fmt_pct(v.get("cpa_var", 0))])
            _add_table(doc, headers_g_s, rows_g_s)

            # Insight
            if pmax_vs_search.get("variation"):
                v = pmax_vs_search["variation"]
                _add_body(doc, (
                    f"Comparando os termos em comum, Search possui CPC {abs(v['cpc_var']):.0f}% menor que PMax, "
                    f"taxa de conversão {abs(v['cvr_var']):.0f}% {'maior' if v['cvr_var'] > 0 else 'menor'} que PMax e "
                    f"custo/conversão {abs(v['cpa_var']):.0f}% {'menor' if v['cpa_var'] < 0 else 'maior'} que PMax."
                ))
    else:
        _add_body(doc, (
            "Este cliente não possui dados de Performance Max disponíveis via API no período analisado. "
            "Verifique os termos PMax diretamente na interface do Google Ads "
            "(Insights → Termos de Pesquisa → filtrar por Tipo de Campanha = Performance Max)."
        ))
        doc.add_paragraph()

    # ── Oportunidades ────────────────────────────────────────────────────────
    _add_heading(doc, "Oportunidades encontradas")
    doc.add_paragraph()

    for opp in data.get("opportunities", []):
        p = doc.add_paragraph(style="List Bullet")
        run = p.add_run(opp)
        run.font.name = FONT_NAME
        run.font.size = Pt(FONT_SIZE_BODY)

    # ── Salvar ───────────────────────────────────────────────────────────────
    if output_dir is None:
        output_dir = os.path.dirname(os.path.abspath(__file__))

    date_str = datetime.now().strftime("%d_%m_%Y")
    filename = f"Blindagem - {client_name} - {date_str}.docx"
    out_path = os.path.join(output_dir, filename)
    doc.save(out_path)
    return out_path


# ─── CLI ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Gera relatório Shield Analysis em .docx")
    parser.add_argument("--client", required=True, help="Nome do cliente")
    parser.add_argument("--data", required=True, help="JSON com dados da análise")
    parser.add_argument("--output-dir", default=None, help="Diretório de saída")
    args = parser.parse_args()

    data = json.loads(args.data)
    path = generate_shield_report(args.client, data, args.output_dir)
    print(f"Relatório gerado: {path}")
