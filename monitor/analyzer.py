"""
Analisador de variações de métricas.
Suporta análise individual (legado) e análise agrupada (Puras/Compostas).
Compara métricas atuais vs 7 dias e vs 30 dias atrás.
"""
import sys
import os



from google_ads_core.database import MetricsDB
from google_ads_core.config import get_thresholds


# Mapeamento de métrica → chave do threshold
METRIC_THRESHOLD_MAP = {
    "average_cpc": "cpc_variation_pct",
    "search_impression_share": "impression_share_variation_pct",
    "cost_per_conversion": "cost_per_conversion_variation_pct",
}

# Nomes legíveis para exibição
METRIC_DISPLAY_NAMES = {
    "average_cpc": "CPC Médio",
    "search_impression_share": "Impression Share (%)",
    "cost_per_conversion": "Custo por Conversão",
}

# Métricas que devem ser SOMADAS
SUM_METRICS = {"clicks", "impressions", "cost", "conversions"}


def calculate_variation(previous, current):
    """
    Calcula variação percentual entre dois valores.
    Retorna None se previous é None (sem dados para comparar).
    """
    if previous is None:
        return None
    if previous == 0:
        return 100.0 if (current and current > 0) else 0.0
    return round(((current - previous) / abs(previous)) * 100, 2)


def format_value(metric_key, value):
    """Formata valor para exibição conforme o tipo de métrica."""
    if value is None or value == 0:
        return "N/A"
    if metric_key in ("average_cpc", "cost_per_conversion", "cost"):
        return f"R$ {value:.2f}"
    elif metric_key == "search_impression_share":
        return f"{value:.1f}%"
    elif metric_key in ("clicks", "impressions"):
        return f"{int(value):,}".replace(",", ".")
    elif metric_key == "conversions":
        return f"{value:.1f}"
    return f"{value}"


def _aggregate_metrics_for_group(keyword_list, client_name, db, period_fn):
    """
    Agrega métricas de um grupo de keywords.
    - Métricas de média (CPC, IS, Cost/Conv): calcula média ponderada
    - Métricas de soma (clicks, impressions, cost, conversions): soma

    Args:
        keyword_list: lista de keywords (lowercase)
        client_name: nome do cliente
        db: instância MetricsDB
        period_fn: função do db para buscar métricas (get_current_metrics, etc.)

    Returns:
        dict com métricas agregadas, ou None se sem dados
    """
    all_metrics = []
    for kw in keyword_list:
        metrics = period_fn(client_name, kw)
        if metrics:
            all_metrics.append(metrics)

    if not all_metrics:
        return None

    count = len(all_metrics)
    aggregated = {}

    # Somas
    for key in SUM_METRICS:
        aggregated[key] = sum(m.get(key, 0) or 0 for m in all_metrics)

    # Cost per conversion recalculada a partir dos totais
    if aggregated.get("conversions", 0) > 0:
        aggregated["cost_per_conversion"] = round(
            aggregated["cost"] / aggregated["conversions"], 2
        )
    else:
        aggregated["cost_per_conversion"] = 0

    # Average CPC recalculado a partir dos totais
    if aggregated.get("clicks", 0) > 0:
        aggregated["average_cpc"] = round(
            aggregated["cost"] / aggregated["clicks"], 2
        )
    else:
        aggregated["average_cpc"] = 0

    # Search Impression Share: (Total Impressions / Total Eligible Impressions)
    # Eligible Impressions = Impressions / (IS / 100)
    # NOTA: A API trunca IS para 9.99% quando o valor real é < 10%.
    # Para campanhas truncadas, usamos IS_TRUNCATED_ESTIMATE (5%) como convenção
    # operacional do projeto. Esse valor NÃO é calculado — é um midpoint adotado
    # e deve ser substituído por histórico real da campanha quando disponível.
    from google_ads_core.google_ads_client import IS_TRUNCATION_THRESHOLD, IS_TRUNCATED_ESTIMATE

    total_eligible = 0
    total_imp_for_is = 0
    for m in all_metrics:
        imp = m.get("impressions", 0) or 0
        is_val = m.get("search_impression_share")
        if is_val and is_val > 0 and imp > 0:
            total_imp_for_is += imp
            # Detecta truncamento por flag ou por valor
            truncated = m.get("is_truncated") or (is_val <= IS_TRUNCATION_THRESHOLD)
            effective_is = IS_TRUNCATED_ESTIMATE if truncated else is_val
            total_eligible += imp / (effective_is / 100.0)

    if total_eligible > 0:
        aggregated["search_impression_share"] = round((total_imp_for_is / total_eligible) * 100.0, 2)
    else:
        aggregated["search_impression_share"] = 0

    aggregated["keyword_count"] = count
    return aggregated


def analyze_client_grouped(client_name, keyword_groups, db=None):
    """
    Analisa métricas agrupadas por tipo de keyword (Puras/Compostas).

    Args:
        client_name: nome do cliente
        keyword_groups: {"puras": [str], "compostas": [str]}
        db: instância MetricsDB (opcional)

    Returns:
        {
            "client_name": str,
            "groups": [
                {
                    "group_name": "Palavras-chave Puras",
                    "keyword_count": int,
                    "metrics": {metric_key: {current, prev_7d, variation_7d, ...}}
                },
                ...
            ],
            "alerts": [...]
        }
    """
    if db is None:
        db = MetricsDB()

    thresholds = get_thresholds()
    groups = []
    alerts = []

    group_defs = [
        ("Palavras-chave Puras", keyword_groups.get("puras", [])),
        ("Palavras-chave Compostas", keyword_groups.get("compostas", [])),
    ]

    for group_name, keywords in group_defs:
        if not keywords:
            continue

        # Agregar métricas do grupo para cada período
        current = _aggregate_metrics_for_group(
            keywords, client_name, db, db.get_current_metrics
        )
        prev_7d = _aggregate_metrics_for_group(
            keywords, client_name, db, db.get_previous_7d_metrics
        )

        if not current:
            continue

        group_report = {
            "group_name": group_name,
            "keyword_count": current.get("keyword_count", len(keywords)),
            "metrics": {},
        }

        # Métricas monitoradas (com threshold e alerta)
        for metric_key, threshold_key in METRIC_THRESHOLD_MAP.items():
            threshold = thresholds.get(threshold_key, 20)
            curr_val = current.get(metric_key, 0) or 0

            prev_7d_val = (prev_7d.get(metric_key, 0) or 0) if prev_7d else None

            var_7d = calculate_variation(prev_7d_val, curr_val)

            group_report["metrics"][metric_key] = {
                "display_name": METRIC_DISPLAY_NAMES.get(metric_key, metric_key),
                "current": curr_val,
                "current_fmt": format_value(metric_key, curr_val),
                "prev_7d": prev_7d_val,
                "prev_7d_fmt": format_value(metric_key, prev_7d_val),
                "variation_7d": var_7d,
                "threshold": threshold,
            }

            # Alerta se a MÉDIA DO GRUPO excede threshold
            for period, var, prev_val in [("7d", var_7d, prev_7d_val)]:
                if var is not None and abs(var) >= threshold:
                    if group_name == "Palavras-chave Compostas":
                        continue
                    direction = "📈 SUBIU" if var > 0 else "📉 CAIU"
                    alerts.append({
                        "client_name": client_name,
                        "keyword_text": group_name,
                        "metric_name": METRIC_DISPLAY_NAMES.get(metric_key, metric_key),
                        "metric_key": metric_key,
                        "previous_value": prev_val,
                        "current_value": curr_val,
                        "variation_pct": var,
                        "direction": direction,
                        "threshold": threshold,
                        "period": period,
                    })

        for extra in ["clicks", "impressions", "cost", "conversions"]:
            curr_val = current.get(extra, 0) or 0
            prev_7d_val = (prev_7d.get(extra, 0) or 0) if prev_7d is not None else None
            var_7d = calculate_variation(prev_7d_val, curr_val) if prev_7d_val is not None else None

            group_report["metrics"][extra] = {
                "display_name": extra.capitalize(),
                "current": curr_val,
                "current_fmt": format_value(extra, curr_val),
                "prev_7d": prev_7d_val,
                "prev_7d_fmt": format_value(extra, prev_7d_val) if prev_7d_val is not None else "N/A",
                "variation_7d": var_7d,
            }

        groups.append(group_report)

    return {
        "client_name": client_name,
        "groups": groups,
        "alerts": alerts,
    }
