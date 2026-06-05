"""
Exportador de alarmes positivos (melhorias de métricas) para XLSX.
Gera uma planilha por data de monitoramento em reports/alarmes_positivos/.
Cada execução adiciona somente linhas novas (deduplicação por período+cliente+métrica).
"""
from datetime import datetime, timedelta
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

# Métricas que geram CTA positivo (mesmo conjunto do PIPEFY_ALERT_METRICS após remoção de cost_per_conversion)
# True  = aumento é piora → queda é melhoria
# False = queda é piora  → aumento é melhoria
_METRIC_DIRECTION = {
    "average_cpc": True,
    "search_impression_share": False,
}

# Formato Excel por métrica (aplicado em valor anterior e atual)
_METRIC_NUMBER_FORMAT = {
    "average_cpc": 'R$ #,##0.00',
    "search_impression_share": '0.0"%"',
}

REPORTS_DIR = Path(__file__).parent.parent / "reports" / "alarmes_positivos"

COLUMNS = [
    "Período Analisado",
    "Período de Comparação",
    "Cliente",
    "Métrica",
    "Keywords Analisadas",
    "Valor Anterior",
    "Valor Atual",
    "Variação (%)",
]

_HEADER_BG = "C6EFCE"
_HEADER_FG = "276221"


def _is_improvement(alert):
    """Retorna True se a variação do alerta representa melhoria para a métrica."""
    direction = _METRIC_DIRECTION.get(alert["metric_key"])
    if direction is None:
        return False
    increase = alert["variation_pct"] > 0
    return increase != direction


def _format_window(period_start, period_end):
    """Formata uma janela 'DD/MM a DD/MM' a partir de date/datetime/str."""
    fmt = "%d/%m"
    if isinstance(period_start, str):
        period_start = datetime.strptime(period_start, "%Y-%m-%d").date()
    if isinstance(period_end, str):
        period_end = datetime.strptime(period_end, "%Y-%m-%d").date()
    return f"{period_start.strftime(fmt)} a {period_end.strftime(fmt)}"


def _resolve_periods(db, client_name, current_date):
    """
    Resolve as janelas (atual e anterior) usando period_start/period_end armazenados.

    Retorna (analisado_str, comparacao_str). Se não houver dados suficientes no DB,
    usa fallback baseado em current_date - 7d (janelas teóricas).
    """
    fallback_current = (
        current_date - timedelta(days=7),
        current_date - timedelta(days=1),
    )
    fallback_previous = (
        current_date - timedelta(days=14),
        current_date - timedelta(days=8),
    )

    if db is None:
        return (
            _format_window(*fallback_current),
            _format_window(*fallback_previous),
        )

    with db._connect() as conn:
        row = conn.execute(
            "SELECT MAX(period_end) FROM keyword_metrics "
            "WHERE client_name = ? AND period_end IS NOT NULL",
            (client_name,),
        ).fetchone()
    current_pe = row[0] if row and row[0] else None

    if not current_pe:
        return (
            _format_window(*fallback_current),
            _format_window(*fallback_previous),
        )

    # Busca janela exata atual
    with db._connect() as conn:
        cur = conn.execute(
            "SELECT MIN(period_start), MAX(period_end) FROM keyword_metrics "
            "WHERE client_name = ? AND period_end = ?",
            (client_name, current_pe),
        ).fetchone()
    cur_start = (
        datetime.strptime(cur[0], "%Y-%m-%d").date() if cur and cur[0] else fallback_current[0]
    )
    cur_end = datetime.strptime(current_pe, "%Y-%m-%d").date()

    # Anterior: 7 dias antes; tenta janela exata, fallback para mais recente <= alvo
    prev_pe_target = (cur_end - timedelta(days=7)).strftime("%Y-%m-%d")
    with db._connect() as conn:
        prev = conn.execute(
            "SELECT MIN(period_start), MAX(period_end) FROM keyword_metrics "
            "WHERE client_name = ? AND period_end = ?",
            (client_name, prev_pe_target),
        ).fetchone()
    if not prev or not prev[1]:
        # Fallback: janela mais recente com period_end <= alvo
        with db._connect() as conn:
            prev = conn.execute(
                "SELECT MIN(period_start), MAX(period_end) FROM keyword_metrics "
                "WHERE client_name = ? AND period_end <= ? AND period_end IS NOT NULL "
                "GROUP BY period_end ORDER BY period_end DESC LIMIT 1",
                (client_name, prev_pe_target),
            ).fetchone()

    if prev and prev[1]:
        prev_start = datetime.strptime(prev[0], "%Y-%m-%d").date()
        prev_end = datetime.strptime(prev[1], "%Y-%m-%d").date()
    else:
        prev_start, prev_end = fallback_previous

    return (
        _format_window(cur_start, cur_end),
        _format_window(prev_start, prev_end),
    )


def _build_row(periodo_analisado, periodo_comparacao, client_name, alert, keywords_str):
    return [
        periodo_analisado,
        periodo_comparacao,
        client_name,
        alert["metric_name"],
        keywords_str,
        alert["previous_value"],
        alert["current_value"],
        alert["variation_pct"],
    ]


def _row_key(row):
    """Chave de deduplicação: (período analisado, cliente, métrica)."""
    return (row[0], row[2], row[3])


def _create_workbook():
    """Cria workbook novo com cabeçalho formatado."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Alarmes Positivos"

    hdr_font = Font(bold=True, color=_HEADER_FG)
    hdr_fill = PatternFill("solid", fgColor=_HEADER_BG)
    hdr_align = Alignment(horizontal="center", vertical="center")

    for col, name in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=col, value=name)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.alignment = hdr_align

    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}1"
    ws.freeze_panes = "A2"
    return wb, ws


def _apply_row_formatting(ws, row_idx, metric_key):
    """Aplica formato BR nos valores anterior/atual e variação da linha."""
    fmt = _METRIC_NUMBER_FORMAT.get(metric_key)
    if fmt:
        ws.cell(row=row_idx, column=6).number_format = fmt  # Valor Anterior
        ws.cell(row=row_idx, column=7).number_format = fmt  # Valor Atual
    ws.cell(row=row_idx, column=8).number_format = '+0.0"%";-0.0"%"'  # Variação (%)
    # wrap_text na coluna de keywords (pode ser longa)
    ws.cell(row=row_idx, column=5).alignment = Alignment(wrap_text=True, vertical="top")


def _autofit_columns(ws):
    """Auto-ajusta largura, com cap menor para a coluna de keywords (que tem wrap)."""
    for col in ws.columns:
        col_idx = col[0].column
        col_letter = get_column_letter(col_idx)
        if col_idx == 5:  # Keywords Analisadas — wrap, largura fixa
            ws.column_dimensions[col_letter].width = 40
            continue
        max_len = max((len(str(c.value)) for c in col if c.value is not None), default=10)
        ws.column_dimensions[col_letter].width = min(max_len + 4, 30)


def export_positive_alerts(client_name, alerts, keywords=None, db=None, current_date=None):
    """
    Adiciona à planilha XLSX da data atual os alarmes positivos qualificados.

    Regras de inclusão:
    - Métrica deve estar em _METRIC_DIRECTION (CPC médio ou Impression Share)
    - Variação deve representar melhoria (queda de CPC, subida de IS)
    - Grupo deve ser "Palavras-chave Puras" (Compostas já filtradas em analyzer.py)

    Args:
        client_name: nome do cliente
        alerts: lista de dicts de alerta do analyze_client_grouped()
        keywords: lista de keywords analisadas (puras) do cliente
        db: instância MetricsDB (opcional) — usada para descobrir a data real
            da coleta de comparação. Se None, assume previous_date = current_date - 7d.
        current_date: datetime.date da coleta atual. Se None, usa hoje.
    """
    qualified = [
        a for a in alerts
        if a["metric_key"] in _METRIC_DIRECTION
        and a.get("keyword_text") != "Palavras-chave Compostas"
        and _is_improvement(a)
    ]
    if not qualified:
        return

    if current_date is None:
        current_date = datetime.now().date()

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    date_str = current_date.strftime("%Y-%m-%d")
    xlsx_path = REPORTS_DIR / f"alarmes_positivos_{date_str}.xlsx"

    periodo_analisado, periodo_comparacao = _resolve_periods(db, client_name, current_date)
    keywords_str = ", ".join(keywords) if keywords else ""

    new_rows = [
        (a["metric_key"], _build_row(periodo_analisado, periodo_comparacao, client_name, a, keywords_str))
        for a in qualified
    ]

    if xlsx_path.exists():
        wb = openpyxl.load_workbook(xlsx_path)
        ws = wb.active
        existing_keys = {
            (r[0], r[2], r[3])
            for r in ws.iter_rows(min_row=2, values_only=True)
            if any(v is not None for v in r)
        }
        new_rows = [item for item in new_rows if _row_key(item[1]) not in existing_keys]
    else:
        wb, ws = _create_workbook()

    if not new_rows:
        return

    for metric_key, row_data in new_rows:
        ws.append(row_data)
        _apply_row_formatting(ws, ws.max_row, metric_key)

    _autofit_columns(ws)
    wb.save(xlsx_path)
    print(f"  📊 {len(new_rows)} alarme(s) positivo(s) exportado(s) → {xlsx_path}")
