"""
Dashboard renderer — gera HTML a partir de spec JSON + templates/.

Arquitetura:
- Shell template (shell.html) parametrizado por chaves CSS e slots
- Componentes (components/*.html) por tipo de bloco
- Charts emitidos programaticamente (canvas + init script), sem snippet

Uso CLI:
    python dashboard_generator.py --spec-file spec.json \
      --templates-dir .claude/skills/dashboard/templates \
      --output path.html

Contrato do spec: ver .claude/plans/ ou README da skill.
"""
from __future__ import annotations
import argparse, json, re, html
from pathlib import Path

# ---- Formatadores preservados para uso interno/testes --------------------
def _fmt_brl(v: float) -> str:
    """R$ 12.345,67"""
    s = f"{v:,.2f}"
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")

def _fmt_pct(v: float) -> str:
    """29.7 -> '29,7%'"""
    return f"{v:.1f}".replace(".", ",") + "%"

def _humanize(s: str) -> str:
    """Convert SCREAMING_SNAKE_CASE tokens to Title Case within any text.

    Handles both standalone strings and tokens embedded in sentences.
    Ex: "MAXIMIZE_CLICKS" -> "Maximize Clicks"
    Ex: "Trocar para MAXIMIZE_CLICKS com CPC" -> "Trocar para Maximize Clicks com CPC"
    """
    def _replace_token(m):
        return m.group(0).replace("_", " ").title()
    return re.sub(r'\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b', _replace_token, s)

def _clean_keyword(kw: str) -> str:
    """Remove classification from keyword: 'brandx (pura)' -> 'brandx'"""
    return re.sub(r'\s*\((?:pura|puras|composta|compostas)\)\s*$', '', str(kw), flags=re.IGNORECASE).strip()

# ---- Renderer ------------------------------------------------------------
def render_dashboard(spec: dict, templates_dir: Path, output_path: Path) -> Path:
    tabs = _omit_empty_tabs(spec["tabs"])
    tabs = _resolve_alert_variants(tabs)
    tabs_nav, tabs_content, chart_inits = _render_tabs(tabs, templates_dir)
    shell = (templates_dir / "shell.html").read_text(encoding="utf-8")
    branding = spec["branding"]
    client_logo_html = _render_client_logo(branding.get("client_logo"), spec["client_name"])
    brandguard_logo_html = _render_brandguard_logo(branding.get("brandguard_logo_url"))
    logos = [p for p in (client_logo_html, brandguard_logo_html) if p and p.strip()]
    logos_html = '<span class="sep">&times;</span>'.join(logos)
    vars_ = {
        "CLIENT_NAME": spec["client_name"],
        "TITLE": spec["title"],
        "SUBTITLE": spec.get("subtitle", ""),
        "PASSWORD": spec.get("password", ""),
        "PERIOD_LABEL": spec.get("period_label", ""),
        "GENERATED_AT": spec.get("generated_at", ""),
        "PRIMARY": branding["primary"],
        "PRIMARY_LIGHT": branding.get("primary_light", branding["primary"]),
        "PRIMARY_DARK": branding.get("primary_dark", branding["primary"]),
        "LOGOS_HTML": logos_html,
        "CLIENT_LOGO_HTML": client_logo_html,
        "BRANDGUARD_LOGO_HTML": brandguard_logo_html,
        "TABS_NAV": tabs_nav,
        "TABS_CONTENT": tabs_content,
        "CHART_INIT_SCRIPT": "\n".join(chart_inits),
        "FOOTER_TEXT": spec.get("footer_text", "BrandGuard — Proteção e Performance de Marca"),
    }
    html_out = _substitute(shell, vars_)
    _validate_no_placeholders(html_out)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_out, encoding="utf-8")
    return output_path


def _resolve_alert_variants(tabs: list[dict]) -> list[dict]:
    """Primeira ocorrência de alert-box com variant='auto' vira dark; demais, light.
    Variants explícitos são preservados."""
    first_auto_seen = False
    for tab in tabs:
        for block in tab["blocks"]:
            if block.get("type") == "alert-box" and block.get("variant", "auto") == "auto":
                block["variant"] = "dark" if not first_auto_seen else "light"
                first_auto_seen = True
    return tabs


def _omit_empty_tabs(tabs: list[dict]) -> list[dict]:
    return [t for t in tabs if t.get("blocks")]


def _render_tabs(tabs, templates_dir):
    nav_parts, content_parts, inits = [], [], []
    for i, tab in enumerate(tabs):
        active = " active" if i == 0 else ""
        tab_id = html.escape(tab["id"])
        nav_parts.append(
            f'<button class="nav-item{active}" onclick="showSection(\'{tab_id}\')">'
            f'<i class="{html.escape(tab.get("icon","fas fa-circle"))}"></i>{html.escape(tab["label"])}</button>'
        )
        blocks_html = []
        for block in tab["blocks"]:
            b_html, b_inits = _render_block(block, templates_dir)
            blocks_html.append(b_html)
            inits.extend(b_inits)
        content_parts.append(
            f'<section class="section{active}" id="{html.escape(tab["id"])}">'
            f'<h2 class="section-title"><i class="{html.escape(tab.get("icon",""))}"></i>{html.escape(tab["label"])}</h2>'
            + "\n".join(blocks_html) + "</section>"
        )
    return "\n".join(nav_parts), "\n".join(content_parts), inits


def _render_block(block, templates_dir):
    html_body, inits = _dispatch_block(block, templates_dir)
    # Blocos não-chart e não-alert-box ganham heading opcional via block.title
    t = block.get("type", "")
    wraps_title = t not in ("chart-line", "chart-bar", "chart-doughnut", "chart-mixed",
                             "chart-scatter", "chart-doughnut-grid", "chart-grid",
                             "alert-box", "html-block", "table-sortable", "opportunity-list")
    # (table-sortable e opportunity-list já têm title interno via _render_*)
    if wraps_title and block.get("title"):
        icon = block.get("icon", "")
        icon_html = f'<i class="{html.escape(icon)}"></i>' if icon else ""
        heading = f'<h3 class="block-heading">{icon_html}{html.escape(block["title"])}</h3>'
        return heading + html_body, inits
    return html_body, inits


def _dispatch_block(block, templates_dir):
    t = block.get("type", "")
    if t == "chart-doughnut-grid":
        return _render_doughnut_grid(block)
    if t == "chart-grid":
        return _render_chart_grid(block, templates_dir)
    if t.startswith("chart-"):
        return _render_chart(block)
    if t == "html-block":
        return block.get("html", ""), []
    if t == "alert-box":
        return _render_alert_box(block, templates_dir), []
    if t == "summary-banner":
        return _render_summary_banner(block, templates_dir), []
    if t == "kpi-cards":
        return _render_kpi_cards(block, templates_dir), []
    if t == "evolution-cards":
        return _render_evolution_cards(block, templates_dir), []
    if t == "table-sortable":
        return _render_table_sortable(block, templates_dir), []
    if t == "correlation-table":
        return _render_correlation_table(block, templates_dir), []
    if t == "issue-cards":
        return _render_issue_cards(block, templates_dir), []
    if t == "opportunity-list":
        return _render_opportunity_list(block, templates_dir), []
    raise ValueError(f"Tipo de bloco desconhecido: {t!r}")


def _render_chart(block):
    cid = block["id"]
    title = html.escape(block.get("title", ""))
    config = dict(block["config"])  # shallow copy

    # --- Annotations/enhancements ------------------------------------
    # 1. inflection_dates: highlights data points in red
    inflection = block.get("inflection_dates") or []
    if inflection and "data" in config and "datasets" in config["data"]:
        labels = config["data"].get("labels") or []
        # normaliza labels: '2026-03-26' ou '26/03' — aceita ambos
        def _match(label, inf):
            return label == inf or label.endswith(inf[-5:].replace('-', '/'))
        inflection_colors = ["#E74C3C" if any(_match(str(lab), inf) for inf in inflection) else None
                             for lab in labels]
        for ds in config["data"]["datasets"]:
            if ds.get("type") == "line" or config.get("type") == "line":
                ds.setdefault("pointBackgroundColor", [c or ds.get("borderColor", "#2563EB") for c in inflection_colors])
                ds.setdefault("pointRadius", [6 if c else 3 for c in inflection_colors])
                ds.setdefault("pointBorderColor", [c or "#fff" for c in inflection_colors])

    # 2. reference_line + shaded_zone via plugin annotation
    annotations = {}
    ref = block.get("reference_line")
    if ref:
        annotations["refLine"] = {
            "type": "line",
            "yScaleID": ref.get("yScaleID", "y"),
            "yMin": ref["value"], "yMax": ref["value"],
            "borderColor": ref.get("color", "#94A3B8"),
            "borderWidth": 2,
            "borderDash": [6, 4],
            "label": {
                "display": True,
                "content": ref.get("label", ""),
                "position": "start",
                "backgroundColor": "rgba(148,163,184,0.9)",
                "color": "#fff",
                "font": {"size": 10, "weight": "600"},
            },
        }
    zone = block.get("shaded_zone")
    if zone and zone.get("from"):
        annotations["shadedZone"] = {
            "type": "box",
            "xMin": zone["from"],
            "xMax": zone.get("to"),
            "backgroundColor": zone.get("color", "rgba(231,76,60,0.06)"),
            "borderWidth": 0,
        }
    if annotations:
        config.setdefault("options", {}).setdefault("plugins", {})["annotation"] = {"annotations": annotations}

    # --- HTML -------------------------------------------------------
    explanation = block.get("explanation", "")
    expl_html = f'<p class="chart-explanation">{explanation}</p>' if explanation else ""
    canvas = (f'<div class="chart-card"><h3 class="chart-title">{title}</h3>'
              f'{expl_html}<canvas id="{cid}" height="350"></canvas></div>')
    config_json = json.dumps(config, ensure_ascii=False)
    init = f'new Chart(document.getElementById("{cid}").getContext("2d"), {config_json});'
    return canvas, [init]


def _render_chart_grid(block, templates_dir):
    """Grid responsivo de chart blocks (chart-mixed, chart-line, etc.).

    Spec:
      {"type": "chart-grid", "columns": 2,
       "items": [ {chart-mixed-spec}, {chart-mixed-spec}, ... ]}
    """
    items = block.get("items") or []
    if not items:
        return "", []
    cols = block.get("columns") or 2
    cards = []
    inits = []
    for it in items:
        h, i = _render_chart(it)
        cards.append(f'<div class="chart-grid-cell">{h}</div>')
        inits.extend(i)
    body = (
        f'<div class="chart-grid" '
        f'style="display:grid;grid-template-columns:repeat({cols},minmax(0,1fr));'
        f'gap:18px;margin:10px 0 18px;">'
        + "".join(cards) +
        '</div>'
    )
    return body, inits


def _render_doughnut_grid(block):
    """Grid compacto de doughnuts lado a lado. Cada item segue shape do chart-doughnut.

    Spec:
      {"type": "chart-doughnut-grid", "title": "...", "items": [
         {"id": "...", "title": "...", "config": {...}},
         ...
      ]}
    """
    items = block.get("items") or []
    if not items:
        return "", []
    title = block.get("title", "")
    title_html = (f'<h3 class="block-heading">'
                  f'<i class="{html.escape(block.get("icon",""))}"></i>'
                  f'{html.escape(title)}</h3>') if title else ""

    n = len(items)
    cols = min(n, 4)
    cards = []
    inits = []
    for it in items:
        cid = it["id"]
        sub = it.get("title", "")
        center_txt = it.get("center_text", "")
        center_html = (f'<div class="donut-center">{html.escape(center_txt)}</div>'
                       if center_txt else "")
        cards.append(
            f'<div style="display:flex;flex-direction:column;align-items:center;'
            f'background:#fff;border:1px solid #E2E8F0;border-radius:12px;'
            f'padding:14px 8px;box-shadow:0 1px 2px rgba(0,0,0,0.04);">'
            f'<div style="font-size:13px;font-weight:600;color:#334155;'
            f'margin-bottom:8px;text-align:center;">{html.escape(sub)}</div>'
            f'<div class="donut-wrapper" style="position:relative;width:100%;height:170px;">'
            f'<canvas id="{cid}"></canvas>{center_html}</div></div>'
        )
        cfg = json.dumps(it["config"], ensure_ascii=False)
        inits.append(
            f'new Chart(document.getElementById("{cid}").getContext("2d"), {cfg});'
        )

    body = (
        f'{title_html}'
        f'<div style="display:grid;grid-template-columns:repeat({cols},1fr);'
        f'gap:14px;margin:12px 0 18px;">' + "".join(cards) + '</div>'
    )
    return body, inits


def _render_client_logo(logo, client_name: str) -> str:
    if logo is None:
        return ""  # sem badge nem nome (estudo interno, não cliente)
    t = logo.get("type")
    if t == "img" and logo.get("url"):
        img_filter = "" if logo.get("no_invert") else "filter:brightness(0) invert(1);"
        show_name = "" if logo.get("hide_name") else f'<span>{html.escape(client_name)}</span>'
        height = logo.get("height", 28)
        return (f'<div class="client-logo"><img src="{html.escape(logo["url"])}" '
                f'alt="{html.escape(client_name)}" style="height:{int(height)}px;{img_filter}">'
                f'{show_name}</div>')
    if t == "icon" and logo.get("icon_class"):
        return (f'<div class="client-logo"><i class="{html.escape(logo["icon_class"])}"></i>'
                f'<span>{html.escape(client_name)}</span></div>')
    if t == "letter":
        letter = logo.get("letter") or (client_name[:1] if client_name else "?")
        bg = logo.get("bg", "#192840")
        svg = (f'<svg width="28" height="28" viewBox="0 0 28 28" xmlns="http://www.w3.org/2000/svg">'
               f'<circle cx="14" cy="14" r="14" fill="{html.escape(bg)}"/>'
               f'<text x="14" y="19" text-anchor="middle" font-family="Montserrat,sans-serif" '
               f'font-weight="800" font-size="14" fill="white">{html.escape(letter.upper())}</text></svg>')
        return f'<div class="client-logo">{svg}<span>{html.escape(client_name)}</span></div>'
    return f'<div class="client-logo"><span>{html.escape(client_name)}</span></div>'


def _render_brandguard_logo(url: str | None) -> str:
    if url == "":
        return ""  # explicitamente vazio = não renderizar (estudo interno, não cliente)
    if url:
        return f'<img class="brandguard-img" src="{html.escape(url)}" alt="BrandGuard">'
    # SVG inline simples — BrandGuard não fornece SVG público, usamos texto estilizado
    return '<span class="brandguard-img">BRANDGUARD</span>'


# ---- Render helpers por tipo (usam snippets em components/) --------------
def _load_component(templates_dir: Path, name: str) -> str:
    return (templates_dir / "components" / f"{name}.html").read_text(encoding="utf-8")


def _render_summary_banner(block, templates_dir):
    items = "".join(
        f'<div class="banner-item"><div class="label">{html.escape(it.get("label",""))}</div>'
        f'<div class="value">{html.escape(str(it.get("value","")))}</div>'
        f'<div class="sub">{html.escape(it.get("sub",""))}</div></div>'
        for it in block.get("items", [])
    )
    snippet = _load_component(templates_dir, "summary-banner")
    return _substitute(snippet, {"BANNER_ITEMS": items})


def _render_kpi_cards(block, templates_dir):
    parts = []
    for it in block.get("items", []):
        classes = ["kpi-card"]
        if it.get("border"):
            classes.append(html.escape(it["border"]))
        # value_size: "text" downsizes font for long/textual values
        if it.get("value_size") == "text" or block.get("value_size") == "text":
            classes.append("kpi-card--text")
        sub_classes = ["kpi-sub"]
        sub_style = it.get("sub_style")
        if sub_style in ("badge-red", "badge-green", "badge-gray"):
            sub_classes.append(sub_style)
        parts.append(
            f'<div class="{" ".join(classes)}">'
            f'<div class="kpi-label">{html.escape(it.get("label",""))}</div>'
            f'<div class="kpi-value {html.escape(it.get("tone",""))}">{html.escape(str(it.get("value","")))}</div>'
            f'<div class="{" ".join(sub_classes)}">{html.escape(it.get("sub",""))}</div></div>'
        )
    snippet = _load_component(templates_dir, "kpi-cards")
    return _substitute(snippet, {"KPI_ITEMS": "".join(parts)})


def _render_evolution_cards(block, templates_dir):
    items = []
    for it in block.get("items", []):
        tone = it.get("tone", "neutral")
        badge = it.get("badge", "")
        badge_bg = it.get("badge_bg", "#F1F5F9")
        badge_color = it.get("badge_color", "#334155")
        items.append(
            f'<div class="evo-card"><div class="evo-label">{html.escape(it.get("label",""))}</div>'
            f'<div class="evo-arrow"><span class="from">{html.escape(str(it.get("from","")))}</span>'
            f'<i class="fas fa-arrow-right arrow-icon"></i>'
            f'<span class="to {html.escape(tone)}">{html.escape(str(it.get("to","")))}</span></div>'
            + (f'<span class="evo-badge" style="background:{html.escape(badge_bg)};color:{html.escape(badge_color)};">{html.escape(badge)}</span>' if badge else "")
            + '</div>'
        )
    snippet = _load_component(templates_dir, "evolution-cards")
    return _substitute(snippet, {"EVO_ITEMS": "".join(items)})


def _render_alert_box(block, templates_dir):
    variant = block.get("variant", "light")
    bullets_html = "".join(
        f'<li><span class="bullet"></span><span>{b}</span></li>'
        for b in block.get("bullets", [])
    )
    snippet = _load_component(templates_dir, "alert-box")
    return _substitute(snippet, {
        "VARIANT": "" if variant == "dark" else "light",
        "ICON_CLASS": block.get("icon", "fas fa-info-circle"),
        "TITLE": html.escape(block.get("title", "")),
        "BULLETS_HTML": bullets_html,
    })


_TABLE_FORMATTERS = {
    "brl": _fmt_brl,
    "pct": _fmt_pct,
    "pct_signed": lambda v: ("+" if v >= 0 else "-") + _fmt_pct(abs(v)),
    "int": lambda v: f"{int(v):,}".replace(",", "."),
    "num": lambda v: f"{v:.2f}".replace(".", ","),
}


_TABLE_ID_COUNTER = {"n": 0}


def _next_table_id(block):
    if block.get("id"):
        return block["id"]
    _TABLE_ID_COUNTER["n"] += 1
    return f"tbl_{_TABLE_ID_COUNTER['n']}"


def _render_table_sortable(block, templates_dir):
    columns = block.get("columns")
    rows_raw = block.get("rows", [])
    row_emails = block.get("row_emails") or []  # opcional: 1 e-mail por row

    def _row_attr(idx: int) -> str:
        if idx < len(row_emails) and row_emails[idx]:
            return f' data-email="{html.escape(row_emails[idx])}"'
        return ""

    if columns:
        headers = "".join(
            f'<th>{html.escape(c.get("label", c.get("key", "")))}</th>' for c in columns
        )
        rows_html = []
        for idx, row in enumerate(rows_raw):
            if not isinstance(row, dict):
                raise ValueError(
                    f"table-sortable with 'columns' requires 'rows' as list[dict]; "
                    f"got row of type {type(row).__name__}"
                )
            cells = []
            for col in columns:
                value = row.get(col["key"], "")
                fmt = col.get("format")
                if fmt and fmt in _TABLE_FORMATTERS and isinstance(value, (int, float)):
                    value = _TABLE_FORMATTERS[fmt](value)
                if isinstance(value, str):
                    cells.append(f"<td>{value}</td>")
                else:
                    cells.append(f"<td>{html.escape(str(value))}</td>")
            rows_html.append(f"<tr{_row_attr(idx)}>{''.join(cells)}</tr>")
    elif block.get("headers") is not None:
        headers = "".join(f'<th>{html.escape(h)}</th>' for h in block["headers"])
        rows_html = []
        for idx, row in enumerate(rows_raw):
            cells = "".join(
                f'<td>{c if isinstance(c, str) else html.escape(str(c))}</td>' for c in row
            )
            rows_html.append(f"<tr{_row_attr(idx)}>{cells}</tr>")
    else:
        raise ValueError(
            "table-sortable block requires either 'headers' (list[str]) + 'rows' (list[list]) "
            f"or 'columns' (list[dict]) + 'rows' (list[dict]). Got keys: {sorted(block.keys())}"
        )

    table_id = _next_table_id(block)

    search_html = ""
    if block.get("searchable"):
        placeholder = block.get("search_placeholder", "Buscar...")
        search_html = (
            f'<input type="search" class="table-filter" '
            f'placeholder="{html.escape(placeholder)}" '
            f'oninput="filterTable(this, \'{table_id}\')">'
        )

    email_filter_html = ""
    email_options = block.get("email_filter_options")
    if email_options:
        opts = ['<option value="">Todos os e-mails</option>']
        for opt in email_options:
            val = html.escape(opt["value"])
            label = html.escape(opt["label"])
            opts.append(f'<option value="{val}">{label}</option>')
        email_filter_html = (
            f'<div class="email-filter-wrap">'
            f'<label for="emailFilter_{table_id}"><i class="fas fa-filter"></i> Filtrar por e-mail:</label>'
            f'<select id="emailFilter_{table_id}" '
            f'onchange="filterTableByEmail(this, \'{table_id}\')">'
            + "".join(opts) +
            f'</select></div>'
        )

    snippet = _load_component(templates_dir, "table-sortable")
    return _substitute(snippet, {
        "TITLE": html.escape(block.get("title", "")),
        "TABLE_ID": table_id,
        "SEARCH_FILTER_HTML": search_html,
        "EMAIL_FILTER_HTML": email_filter_html,
        "HEADERS_HTML": headers,
        "ROWS_HTML": "".join(rows_html),
    })


def _render_correlation_table(block, templates_dir):
    rows = []
    for r in block.get("rows", []):
        trend = r.get("trend", "flat")
        trend_glyph = {"up": "▲", "down": "▼", "flat": "●"}.get(trend, "●")
        trend_icon = f'<span class="trend-icon {html.escape(trend)}">{trend_glyph}</span>'
        variacao_sub = r.get("variacao_sub", "")
        variacao_sub_html = f'<span class="corr-sub">{html.escape(variacao_sub)}</span>' if variacao_sub else ""
        rows.append(
            f'<tr><td>{trend_icon}{html.escape(r.get("variacao",""))}{variacao_sub_html}</td>'
            f'<td>{html.escape(r.get("causa",""))}</td>'
            f'<td>{html.escape(r.get("evidencia",""))}</td>'
            f'<td>{html.escape(r.get("acao",""))}</td></tr>'
        )
    snippet = _load_component(templates_dir, "correlation-table")
    return _substitute(snippet, {"ROWS_HTML": "".join(rows)})


def _render_issue_cards(block, templates_dir):
    parts = []
    for it in block.get("items", []):
        sev = (it.get("severity") or "").strip().lower()
        sev_class = {
            "alta": "severity-alta", "critica": "severity-alta",
            "média": "severity-media", "media": "severity-media",
            "baixa": "severity-baixa",
        }.get(sev, "severity-alta")
        sev_display = it.get("severity", "").strip().upper()
        header = ""
        campaign = it.get("campaign", "")
        if campaign or sev_display:
            campaign_html = (f'<span class="campaign-name">{html.escape(campaign)}</span>'
                             if campaign else "")
            sev_html = (f'<span class="sev-badge">{html.escape(sev_display)}</span>'
                        if sev_display else "")
            header = f'<div class="issue-header">{campaign_html}{sev_html}</div>'
        parts.append(
            f'<div class="issue-card {sev_class}">'
            f'{header}'
            f'<h4>{html.escape(it.get("problem",""))}</h4>'
            f'<p>{html.escape(it.get("detail",""))}</p></div>'
        )
    snippet = _load_component(templates_dir, "issue-cards")
    return _substitute(snippet, {"ISSUE_ITEMS": "".join(parts)})


def _render_opportunity_list(block, templates_dir):
    items = []
    for it in block.get("items", []):
        sev = it.get("severity", "MÉDIA").upper()
        sev_class = {"ALTA": "high", "MÉDIA": "medium", "BAIXA": "low", "CRÍTICA": "critical"}.get(sev, "medium")
        items.append(
            f'<li class="opportunity-item"><span class="opp-badge opp-{sev_class}">{sev}</span>'
            f'<div class="opp-content"><div class="opp-title">{html.escape(it.get("title",""))}</div>'
            f'<div class="opp-description">{html.escape(it.get("description",""))}</div></div></li>'
        )
    snippet = _load_component(templates_dir, "opportunity-list")
    return _substitute(snippet, {
        "TITLE": html.escape(block.get("title", "Recomendações")),
        "OPPORTUNITY_ITEMS": "".join(items),
    })


def _substitute(template: str, vars_: dict) -> str:
    for k, v in vars_.items():
        template = template.replace("{{" + k + "}}", str(v))
    return template


def _validate_no_placeholders(html_out: str) -> None:
    leftover = re.findall(r"\{\{[A-Z_]+\}\}", html_out)
    if leftover:
        raise ValueError(f"Placeholders não substituídos: {sorted(set(leftover))}")


def main():
    p = argparse.ArgumentParser(description="Render dashboard HTML from spec JSON")
    p.add_argument("--spec-file", required=True, type=Path)
    p.add_argument("--templates-dir", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    spec = json.loads(args.spec_file.read_text(encoding="utf-8"))
    out = render_dashboard(spec, args.templates_dir, args.output)
    print(f"OK: {out}")

if __name__ == "__main__":
    main()
