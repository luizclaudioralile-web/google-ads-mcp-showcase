"""
Funções de acesso à Google Ads API para uso via MCP server.
Cada chamada cria uma nova instância da API para evitar race conditions
em requests concorrentes (login_customer_id é mutável no SDK).
"""
import sys
import os
import logging
import unicodedata



from google_ads_core.google_ads_client import GoogleAdsAPI
from google_ads_core.config import (
    get_configured_account_ids, get_configured_mcc_ids,
    get_yaml_for_mcc, get_yaml_for_customer_id, get_clients,
)

logger = logging.getLogger(__name__)

_mcc_cache = {}  # customer_id → mcc_id (populado por get_client_accounts e _resolve_mcc)


def _resolve_mcc(customer_id, mcc=None):
    """Resolve o MCC de uma conta: usa explícito, cache, config, ou API."""
    if mcc:
        return mcc
    if customer_id in _mcc_cache:
        return _mcc_cache[customer_id]
    # Config: contas com accounts explícitos + mcc_id
    for client in get_clients():
        mcc_id = client.get("mcc_id")
        if mcc_id:
            for acc in client.get("accounts", []):
                if acc["customer_id"] == customer_id:
                    _mcc_cache[customer_id] = mcc_id
                    return mcc_id
    # API: descobre sub-contas de cada MCC configurado
    try:
        for client in get_clients():
            mcc_id = client.get("mcc_id")
            if mcc_id and client.get("monitor_all_accounts_in_mcc"):
                yaml_path = get_yaml_for_mcc(mcc_id)
                api = _get_api(yaml_path)
                exclude = set(client.get("exclude_accounts", []))
                for acc in api.list_accounts_in_mcc(mcc_id, exclude_ids=exclude):
                    _mcc_cache[acc["customer_id"]] = mcc_id
                if customer_id in _mcc_cache:
                    return _mcc_cache[customer_id]
    except Exception:
        pass
    return None


def _build_response(dados, max_items=500):
    """
    Empacota resultados em envelope com metadados e summary server-side.
    Summary é computado sobre TODOS os dados ANTES de truncar,
    garantindo que totais estejam sempre corretos.
    """
    if not isinstance(dados, list):
        return dados

    # Campos que não faz sentido somar
    skip_sum = {"search_impression_share", "average_cpc", "share_pct",
                "cost_per_conversion", "is_limited_by_budget",
                "budget_lost_impression_share"}

    summary = {}
    if dados:
        numeric_fields = {
            k for row in dados
            for k, v in row.items()
            if isinstance(v, (int, float)) and k not in skip_sum
        }
        for field in sorted(numeric_fields):
            summary[f"total_{field}"] = round(
                sum(row.get(field, 0) or 0 for row in dados), 2
            )

    truncated = len(dados) > max_items
    result = {
        "total_rows": len(dados),
        "returned_rows": min(len(dados), max_items),
        "truncated": truncated,
        "summary": summary,
        "rows": dados[:max_items] if truncated else dados,
    }

    if truncated:
        result["truncation_warning"] = (
            f"⚠️ Resultados truncados de {len(dados)} para {max_items} itens. "
            f"Os TOTAIS no campo 'summary' são calculados sobre TODOS os "
            f"{len(dados)} registros e estão CORRETOS. "
            f"Use os valores do 'summary', NÃO some os rows manualmente."
        )

    # ── Agregação ponderada de IS com detecção de truncamento ──
    # A API retorna 9.99% para campanhas com IS real < 10%.
    # Calculamos 3 bounds: upper (usa 9.99%), estimate (usa 5%), lower (usa 1%).
    # O estimate de 5% é CONVENÇÃO OPERACIONAL do projeto, não valor calculado.
    from google_ads_core.google_ads_client import IS_TRUNCATION_THRESHOLD, IS_TRUNCATED_ESTIMATE
    IS_LOWER_BOUND = 1.0  # % — piso conservador para campanhas truncadas

    rows_with_is = [
        r for r in dados
        if r.get("search_impression_share", 0) > 0 and r.get("impressions", 0) > 0
    ]
    if rows_with_is:
        truncated_is_rows = [r for r in rows_with_is if r.get("is_truncated")]

        def _weighted_is(rows, override_truncated=None):
            total_imp = total_eligible = 0
            for r in rows:
                imp = r["impressions"]
                is_val = r["search_impression_share"]
                if override_truncated is not None and r.get("is_truncated"):
                    is_val = override_truncated
                if is_val > 0:
                    total_eligible += imp / (is_val / 100.0)
                    total_imp += imp
            return round((total_imp / total_eligible) * 100, 2) if total_eligible > 0 else 0

        summary["search_impression_share"] = _weighted_is(rows_with_is, IS_TRUNCATED_ESTIMATE)
        summary["is_truncated_count"] = len(truncated_is_rows)

        if truncated_is_rows:
            summary["search_impression_share_upper"] = _weighted_is(rows_with_is)
            summary["search_impression_share_lower"] = _weighted_is(rows_with_is, IS_LOWER_BOUND)
            truncated_imp = sum(r["impressions"] for r in truncated_is_rows)
            total_imp = sum(r["impressions"] for r in rows_with_is)
            summary["is_truncation_warning"] = (
                f"⚠️ {len(truncated_is_rows)} campanha(s) com IS truncado pela API (< 10%, "
                f"representando {round(truncated_imp / total_imp * 100, 1)}% das impressões). "
                f"IS estimado: ~{summary['search_impression_share']}% "
                f"(intervalo real: {summary['search_impression_share_lower']}% "
                f"a {summary['search_impression_share_upper']}%). "
                f"Nota: estimativa usa 5% como convenção operacional para campanhas truncadas. "
                f"Para valor exato, consulte o Google Ads UI."
            )

    return result


def _get_api(yaml_path=None):
    """Cria nova instância da API por request (thread-safe)."""
    return GoogleAdsAPI(yaml_path=yaml_path)


def _resolve_yaml(customer_id, mcc=None):
    """Resolve o yaml correto para uma conta: primeiro pelo MCC, depois pelo customer_id."""
    if mcc:
        yaml_path = get_yaml_for_mcc(mcc)
        if yaml_path:
            return yaml_path
    return get_yaml_for_customer_id(customer_id)


def _validate_access(customer_id, mcc_id=None):
    """
    Valida que a conta está configurada no sistema.
    Permite acesso se:
      - O customer_id está explicitamente configurado, OU
      - O mcc_id fornecido é um MCC configurado (a conta pertence a ele)
    """
    configured_accounts = get_configured_account_ids()
    configured_mccs = get_configured_mcc_ids()

    if not configured_accounts and not configured_mccs:
        return

    if customer_id in configured_accounts:
        return

    if mcc_id and mcc_id in configured_mccs:
        return

    raise ValueError(
        f"Conta {customer_id} não está configurada no sistema. "
        f"Adicione-a ao accounts_config.json para permitir acesso."
    )


def get_accounts():
    """Lista contas do Google Ads configuradas/acessíveis."""
    try:
        from google_ads_core.config import load_config, YAML_DIR
        import os
        config = load_config()

        configured_ids = get_configured_account_ids()
        configured_mccs = get_configured_mcc_ids()

        all_accounts = []
        seen_ids = set()
        for profile in config.get("profiles", []):
            yaml_raw = profile.get("google_ads_yaml", "google-ads.yaml")
            yaml_path = os.path.join(YAML_DIR, yaml_raw)
            try:
                api = _get_api(yaml_path)
                for acc in api.list_accessible_accounts():
                    if acc["id"] not in seen_ids:
                        all_accounts.append(acc)
                        seen_ids.add(acc["id"])
            except Exception as e:
                logger.warning(f"Erro ao listar contas de {yaml_raw}: {e}")

        if not configured_ids and not configured_mccs:
            return all_accounts

        filtered = []
        for acc in all_accounts:
            if acc["id"] in configured_ids:
                filtered.append(acc)
            elif acc.get("mcc") in configured_mccs:
                filtered.append(acc)

        return filtered
    except Exception as e:
        logger.error(f"Erro ao listar contas: {e}")
        return [{"error": str(e)}]


def get_campaign_metrics(customer_id, mcc=None, date_range="LAST_30_DAYS"):
    """Busca métricas de campanhas para o período especificado."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_campaign_metrics(
            customer_id=customer_id,
            mcc_id=mcc,
            date_range=date_range
        ))
    except Exception as e:
        logger.error(f"Erro ao buscar campanhas: {e}")
        return {"error": str(e)}


def get_keyword_metrics(customer_id, mcc=None, keywords=None, date_range="LAST_7_DAYS"):
    """Busca métricas de keywords (CPC, impression share, custo/conversão)."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_keyword_metrics(
            customer_id=customer_id,
            mcc_id=mcc,
            keyword_filter=keywords,
            date_range=date_range
        ))
    except Exception as e:
        logger.error(f"Erro ao buscar keywords: {e}")
        return {"error": str(e)}


def get_ad_group_metrics(customer_id, mcc=None, date_range="LAST_30_DAYS"):
    """Busca métricas detalhadas de grupos de anúncios (ad groups)."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_ad_group_metrics(
            customer_id=customer_id,
            mcc_id=mcc,
            date_range=date_range
        ))
    except Exception as e:
        logger.error(f"Erro ao buscar ad groups: {e}")
        return {"error": str(e)}


def get_search_terms_report(customer_id, mcc=None, date_range="LAST_7_DAYS"):
    """Busca relatório de termos de pesquisa que acionaram anúncios."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_search_terms(
            customer_id=customer_id,
            mcc_id=mcc,
            date_range=date_range
        ))
    except Exception as e:
        logger.error(f"Erro ao buscar termos de pesquisa: {e}")
        return {"error": str(e)}


def get_budget_status(customer_id, mcc=None):
    """Busca status de orçamento das campanhas."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_budget_status(
            customer_id=customer_id,
            mcc_id=mcc
        ))
    except Exception as e:
        logger.error(f"Erro ao buscar status de orçamento: {e}")
        return {"error": str(e)}


def get_keyword_cost_share(customer_id, term, mcc=None, date_range="LAST_30_DAYS"):
    """Calcula share de custo: keywords contendo vs não contendo o termo."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return api.get_keyword_cost_share(
            customer_id=customer_id,
            term=term,
            mcc_id=mcc,
            date_range=date_range
        )
    except Exception as e:
        logger.error(f"Erro ao calcular keyword cost share: {e}")
        return {"error": str(e)}


def get_keyword_metrics_daily(customer_id, mcc=None, date_range="LAST_30_DAYS", keywords=None):
    """Keywords com segmentação diária, quality score e tipo de campanha (Shield Analysis)."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_keyword_metrics_daily(
            customer_id=customer_id,
            mcc_id=mcc,
            date_range=date_range,
            keyword_filter=keywords
        ), max_items=1000)
    except Exception as e:
        logger.error(f"Erro ao buscar keyword_metrics_daily: {e}")
        return {"error": str(e)}


def get_search_terms_full(customer_id, mcc=None, date_range="LAST_30_DAYS"):
    """Search terms completo (sem LIMIT), com tipo de campanha (Shield Analysis)."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_search_terms_full(
            customer_id=customer_id,
            mcc_id=mcc,
            date_range=date_range
        ), max_items=1000)
    except Exception as e:
        logger.error(f"Erro ao buscar search_terms_full: {e}")
        return {"error": str(e)}


def get_campaign_settings(customer_id, mcc=None):
    """Configurações detalhadas de campanhas (tipo, lance, orçamento)."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_campaign_settings(
            customer_id=customer_id,
            mcc_id=mcc
        ))
    except Exception as e:
        logger.error(f"Erro ao buscar campaign_settings: {e}")
        return {"error": str(e)}


def get_ad_group_ad_details(customer_id, mcc=None):
    """Detalhes de anúncios por grupo (quantidade, classificação de força)."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_ad_group_ad_details(
            customer_id=customer_id,
            mcc_id=mcc
        ))
    except Exception as e:
        logger.error(f"Erro ao buscar ad_group_ad_details: {e}")
        return {"error": str(e)}


def get_change_history(customer_id, mcc=None, date_range="LAST_30_DAYS"):
    """Histórico de alterações em campanhas via change_event resource."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_change_history(
            customer_id=customer_id,
            mcc_id=mcc,
            date_range=date_range
        ))
    except Exception as e:
        logger.error(f"Erro ao buscar change_history: {e}")
        return {"error": str(e)}


def get_rlsa_bid_adjustments(customer_id, mcc=None):
    """Ajustes de lance por lista RLSA (audiences) nas campanhas."""
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.get_rlsa_bid_adjustments(
            customer_id=customer_id,
            mcc_id=mcc
        ))
    except Exception as e:
        logger.error(f"Erro ao buscar rlsa_bid_adjustments: {e}")
        return {"error": str(e)}


def _normalize(s: str) -> str:
    """Normaliza string para comparação: minúsculo, sem acentos."""
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def get_client_accounts(client_name: str) -> dict:
    """Resolve nome de cliente → customer_ids e MCC."""
    name_norm = _normalize(client_name)
    clients = get_clients()

    match = next((c for c in clients if _normalize(c["client_name"]) == name_norm), None)
    if not match:
        match = next((c for c in clients if name_norm in _normalize(c["client_name"])), None)
    if not match:
        available = [c["client_name"] for c in clients]
        return {"error": f"Cliente '{client_name}' não encontrado. Disponíveis: {available}"}

    result = {
        "client_name": match["client_name"],
        "mcc_id": match.get("mcc_id"),
        "accounts": [],
        "logo_url": match.get("logo_url"),
        "client_color": match.get("client_color"),
    }

    if match.get("accounts"):
        result["accounts"] = match["accounts"]
    elif match.get("mcc_id") and match.get("monitor_all_accounts_in_mcc"):
        try:
            yaml_path = get_yaml_for_mcc(match["mcc_id"])
            api = _get_api(yaml_path)
            exclude = set(match.get("exclude_accounts", []))
            result["accounts"] = api.list_accounts_in_mcc(match["mcc_id"], exclude_ids=exclude)
        except Exception as e:
            result["error"] = f"Erro ao descobrir sub-contas: {e}"

    # Popula cache para chamadas subsequentes
    mcc_id = result.get("mcc_id")
    if mcc_id:
        for acc in result.get("accounts", []):
            _mcc_cache[acc["customer_id"]] = mcc_id

    return result


def query_ads(customer_id, mcc=None, gaql_query=""):
    """
    Executa uma query GAQL arbitrária.
    Campos _micros são convertidos automaticamente para valores reais.
    """
    try:
        mcc = _resolve_mcc(customer_id, mcc)
        _validate_access(customer_id, mcc)
        api = _get_api(_resolve_yaml(customer_id, mcc))
        return _build_response(api.execute_query(
            customer_id=customer_id,
            query=gaql_query,
            mcc_id=mcc
        ))
    except Exception as e:
        logger.error(f"Erro ao executar query: {e}")
        return {"error": str(e)}
