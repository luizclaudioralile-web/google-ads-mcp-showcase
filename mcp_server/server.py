"""
Servidor MCP (Model Context Protocol) para Google Ads.
Expõe ferramentas para que LLMs (Claude, etc.) consultem dados do Google Ads.
"""
from typing import Optional
from mcp.server.fastmcp import FastMCP
from mcp_server.tools_ads import (
    get_accounts,
    get_client_accounts,
    get_campaign_metrics,
    get_keyword_metrics,
    get_ad_group_metrics,
    get_search_terms_report,
    get_budget_status,
    get_keyword_cost_share,
    query_ads,
    get_keyword_metrics_daily,
    get_search_terms_full,
    get_campaign_settings,
    get_ad_group_ad_details,
    get_change_history,
    get_rlsa_bid_adjustments,
)
from google_ads_core.config import get_clients_with_groups

mcp = FastMCP("google-ads")

@mcp.prompt()
def context() -> str:
    """Retorna o contexto das contas Google Ads configuradas para você usar.
    Chame isso para descobrir os customer_ids e mcc_ids sem usar a tool accounts().
    """
    clients = get_clients_with_groups()
    if not clients:
        return "Nenhuma conta configurada. Verifique o CSV e o ACCOUNT_MAP no excel_loader.py."

    linhas = ["CONTAS GOOGLE ADS CONFIGURADAS E DISPONÍVEIS:"]
    for c in clients:
        linhas.append(f"\n- Cliente: {c['client_name']}")
        if c.get("mcc_id"):
            linhas.append(f"  MCC ID: {c['mcc_id']}")
        if c.get("accounts"):
            linhas.append("  Contas específicas:")
            for acc in c["accounts"]:
                linhas.append(f"    * {acc.get('name', 'Sem nome')} (ID: {acc.get('customer_id')})")
        kw_groups = c.get("keyword_groups", {})
        kw_puras = kw_groups.get("puras", [])
        kw_compostas = kw_groups.get("compostas", [])
        if kw_puras or kw_compostas:
            if kw_puras:
                linhas.append(f"  Keywords puras (marca): {', '.join(kw_puras)}")
            if kw_compostas:
                linhas.append(f"  Keywords compostas (marca + modificador): {', '.join(kw_compostas)}")
        else:
            kw = c.get("keywords", [])
            if kw:
                linhas.append(f"  Keywords monitoradas: {', '.join(kw)}")

    return "\n".join(linhas)

@mcp.tool()
def accounts() -> list[dict]:
    """Lista todas as contas do Google Ads configuradas e acessíveis.

    Retorna lista de contas com os campos: id, name, mcc.
    Use esta ferramenta PRIMEIRO para descobrir quais customer_ids e MCCs
    estão disponíveis antes de buscar métricas.

    Exemplo de retorno:
    [{"id": "1234567890", "name": "Minha Conta", "mcc": "9876543210"}]
    """
    return get_accounts()


@mcp.tool()
def campaign_metrics(
    customer_id: str,
    mcc: Optional[str] = None,
    date_range: str = "LAST_30_DAYS"
) -> dict:
    """Busca métricas de CAMPANHAS de uma conta do Google Ads.

    Args:
        customer_id: ID da conta Google Ads (obtido via accounts()).
        mcc: ID do MCC pai da conta (obtido via accounts()). None se não houver.
        date_range: Período. Opções: TODAY, YESTERDAY, LAST_7_DAYS,
                    LAST_14_DAYS, LAST_30_DAYS, THIS_MONTH, LAST_MONTH.
                    Ou datas custom: "2026-03-01,2026-03-31".
                    Padrão: LAST_30_DAYS.

    Retorna envelope com:
    - summary: totais pré-computados server-side (SEMPRE corretos), inclui search_impression_share agregado
    - rows: detalhamento por campanha com campos: campaign, clicks, impressions,
      cost, conversions, cost_per_conversion, search_impression_share
    - truncated: se dados foram cortados

    IS de campanha já está aqui — NÃO use query_google_ads para IS de campanhas.
    IMPORTANTE: Para totais, use SEMPRE o campo 'summary', NÃO some rows.
    """
    return get_campaign_metrics(customer_id, mcc, date_range)


@mcp.tool()
def keyword_metrics(
    customer_id: str,
    mcc: Optional[str] = None,
    keywords: Optional[list[str]] = None,
    date_range: str = "LAST_7_DAYS"
) -> dict:
    """Busca métricas detalhadas de KEYWORDS de uma conta do Google Ads.

    Args:
        customer_id: ID da conta Google Ads (obtido via accounts()).
        mcc: ID do MCC pai da conta. None se a conta não usar MCC.
        keywords: Lista de keywords para filtrar por MATCH EXATO
                  (case-insensitive). Ex: ["brandx"] retorna só a keyword
                  cujo texto é exatamente "brandx", NÃO "notebook brandx".
                  Se None, retorna TODAS as keywords.
        date_range: Período (padrão LAST_7_DAYS). Aceita custom: "2026-03-01,2026-03-31".

    Retorna envelope com summary (totais server-side) + rows.
    Campos por row: keyword_text, match_type, campaign_name, clicks,
    impressions, cost, conversions, average_cpc, cost_per_conversion,
    search_impression_share. IS já está aqui — NÃO use query_google_ads para IS de keywords.

    ⚠️ ATENÇÃO SOBRE TRUNCAMENTO: Contas grandes podem ter milhares de keywords.
    O resultado é truncado a 500 itens, mas os TOTAIS no 'summary' são
    computados sobre TODOS os dados e estão CORRETOS.
    Para cálculos de TOTAL ou SHARE, use 'summary.total_cost', não some rows.

    ⚠️ PARA SHARE DE CUSTO (ex: "keywords com brandx vs sem brandx"):
    NÃO use esta ferramenta! Use `keyword_cost_share` que faz a agregação
    server-side com 100% de precisão, sem truncamento.
    """
    return get_keyword_metrics(customer_id, mcc, keywords, date_range)


@mcp.tool()
def ad_group_metrics(
    customer_id: str,
    mcc: Optional[str] = None,
    date_range: str = "LAST_30_DAYS"
) -> dict:
    """Busca métricas de GRUPOS DE ANÚNCIOS (Ad Groups) de uma conta.

    Args:
        customer_id: ID da conta Google Ads.
        mcc: ID do MCC pai da conta. None se não houver.
        date_range: Período (padrão LAST_30_DAYS). Aceita custom: "2026-03-01,2026-03-31".

    Retorna envelope com summary + rows.
    Útil quando perguntado sobre 'grupos de anúncios', 'ad groups' ou
    desempenho num nível mais granular que campanha, mas menos que keyword.
    """
    return get_ad_group_metrics(customer_id, mcc, date_range)


@mcp.tool()
def search_terms_report(
    customer_id: str,
    mcc: Optional[str] = None,
    date_range: str = "LAST_7_DAYS"
) -> dict:
    """Busca os TERMOS DE PESQUISA (Search Terms) que reais pessoas digitaram.

    Args:
        customer_id: ID da conta Google Ads.
        mcc: ID do MCC pai da conta. None se não houver.
        date_range: Período (padrão: LAST_7_DAYS). Aceita custom: "2026-03-01,2026-03-31".

    Retorna os 100 termos reais mais clicados pelos usuários.
    DIFERENTE DE KEYWORDS: Isso mostra o termo que o usuário digitou, 
    não a palavra-chave configurada na conta.
    """
    return get_search_terms_report(customer_id, mcc, date_range)


@mcp.tool()
def budget_status(
    customer_id: str,
    mcc: Optional[str] = None
) -> dict:
    """Verifica o status de ORÇAMENTO das campanhas ativas.

    Args:
        customer_id: ID da conta Google Ads.
        mcc: ID do MCC pai da conta. None se não houver.

    Retorna campanhas com: orçamento diário, se estão limitadas por budget,
    e a parcela de impressão perdida.
    """
    return get_budget_status(customer_id, mcc)


@mcp.tool()
def keyword_cost_share(
    customer_id: str,
    term: str,
    mcc: Optional[str] = None,
    date_range: str = "LAST_30_DAYS"
) -> dict:
    """Calcula o SHARE DE CUSTO entre keywords que CONTÊM vs NÃO CONTÊM um termo.

    ESTA É A FERRAMENTA CORRETA para perguntas como:
    - "Qual o share de custo da marca brandx?"
    - "Quanto gastamos em keywords com 'webmotors' vs sem?"
    - "% do custo de keywords de marca vs genéricas"

    A agregação é feita 100% server-side, sem truncamento.
    Os totais são SEMPRE precisos, independente do volume de keywords.

    Args:
        customer_id: ID da conta Google Ads.
        term: Termo para filtrar (case-insensitive, substring match).
              Ex: "brandx" encontra "brandx", "notebook brandx", "brandx gaming".
        mcc: ID do MCC pai da conta. None se não houver.
        date_range: Período (padrão LAST_30_DAYS). Aceita custom: "2026-03-01,2026-03-31".

    Retorna dict com:
    - contains_term: {cost, clicks, impressions, conversions, share_pct}
    - not_contains_term: {cost, clicks, impressions, conversions, share_pct}
    - total: agregado geral
    """
    return get_keyword_cost_share(customer_id, term, mcc, date_range)


@mcp.tool()
def query_google_ads(
    customer_id: str,
    gaql_query: str,
    mcc: Optional[str] = None
) -> dict:
    """Executa uma query GAQL (Google Ads Query Language) personalizada.

    Use esta ferramenta APENAS quando as outras ferramentas não cobrem
    a métrica ou filtro que você precisa. Campos _micros são convertidos
    automaticamente (ex: cost_micros → cost em reais).

    Args:
        customer_id: ID da conta Google Ads (obtido via accounts()).
        gaql_query: Query GAQL completa.
        mcc: ID do MCC pai. None se não houver.

    Recursos GAQL: campaign, ad_group, ad_group_ad, keyword_view,
    ad_group_criterion, search_term_view, geographic_view, etc.

    Métricas comuns: metrics.clicks, metrics.impressions,
    metrics.cost_micros, metrics.conversions, metrics.ctr,
    metrics.average_cpc, metrics.cost_per_conversion,
    metrics.search_impression_share, metrics.conversions_value.

    COMO ESCOLHER A FERRAMENTA CERTA:
    1. Métricas de Campanhas (cliques, custo, IS por campanha) → campaign_metrics
    2. Keywords/Palavras-chave (cliques, custo, IS por keyword, CPC) → keyword_metrics
    3. Share de custo marca vs genérico → keyword_cost_share
    4. Grupos de Anúncios → ad_group_metrics
    5. Termos de Pesquisa reais → search_terms_report
    6. Status de Orçamento → budget_status
    7. Filtros complexos, IS por ad_group, CTR<1%, ROAS, devices, locais → query_google_ads

    DICA ROAS: Busque metrics.conversions_value e divida por metrics.cost_micros.

    Períodos: TODAY, YESTERDAY, LAST_7_DAYS, LAST_14_DAYS, LAST_30_DAYS,
    THIS_MONTH, LAST_MONTH. Para datas custom use:
    segments.date BETWEEN '2026-03-01' AND '2026-03-31'
    """
    return query_ads(customer_id, mcc, gaql_query)


@mcp.tool()
def keyword_metrics_daily(
    customer_id: str,
    mcc: Optional[str] = None,
    date_range: str = "LAST_30_DAYS",
    keywords: Optional[list[str]] = None
) -> dict:
    """Busca keywords com segmentação DIÁRIA, quality score e tipo de campanha.

    Ideal para análises que precisam de dados por dia/trimestre, como a
    Consultoria de Marketing de Blindagem (Shield Analysis).

    Args:
        customer_id: ID da conta Google Ads.
        mcc: ID do MCC pai da conta. None se não houver.
        date_range: Período. Aceita custom: "2025-04-01,2026-04-01" para 12 meses.
        keywords: Lista de keywords para filtrar (match exato no keyword_text,
                  case-insensitive). None = todas as keywords.

    Retorna envelope com rows contendo: keyword_text, match_type, quality_score,
    campaign_name, channel_type (SEARCH/PERFORMANCE_MAX), date, clicks,
    impressions, cost, conversions.

    ⚠️ VOLUME: 12 meses de dados diários pode retornar muitos registros.
    Use o 'summary' para totais. Se precisar de dados completos, faça chamadas
    trimestrais (ex: "2025-04-01,2025-06-30", "2025-07-01,2025-09-30", etc).
    """
    return get_keyword_metrics_daily(customer_id, mcc, date_range, keywords)


@mcp.tool()
def search_terms_full(
    customer_id: str,
    mcc: Optional[str] = None,
    date_range: str = "LAST_30_DAYS"
) -> dict:
    """Busca TODOS os termos de pesquisa (sem limite de 100), com tipo de campanha.

    Diferente de search_terms_report (que retorna top 100), esta ferramenta
    retorna todos os termos disponíveis, incluindo o tipo de campanha
    (SEARCH vs PERFORMANCE_MAX) para análise de diluição.

    Args:
        customer_id: ID da conta Google Ads.
        mcc: ID do MCC pai da conta. None se não houver.
        date_range: Período. Aceita custom: "2026-01-01,2026-04-01" para 3 meses.

    Retorna envelope com rows contendo: search_term, campaign_name,
    channel_type, date, clicks, impressions, cost, conversions.

    Use para: análise de concentração de termos, diluição PMax,
    comparação Search vs PMax.
    """
    return get_search_terms_full(customer_id, mcc, date_range)


@mcp.tool()
def campaign_settings(
    customer_id: str,
    mcc: Optional[str] = None
) -> dict:
    """Busca configurações detalhadas de TODAS as campanhas (inclusive pausadas).

    Retorna tipo de campanha, estratégia de lance, orçamento e se está limitada.
    Útil para diagnóstico de canibalização e configuração.

    Args:
        customer_id: ID da conta Google Ads.
        mcc: ID do MCC pai da conta. None se não houver.

    Retorna rows com: campaign_name, status (ENABLED/PAUSED), channel_type,
    bidding_strategy, daily_budget, budget_lost_impression_share, is_limited_by_budget.
    """
    return get_campaign_settings(customer_id, mcc)


@mcp.tool()
def ad_group_ad_details(
    customer_id: str,
    mcc: Optional[str] = None
) -> dict:
    """Busca detalhes dos anúncios por grupo: tipo, classificação de força e status.

    Útil para verificar se há 3+ anúncios por grupo e se a classificação é 'EXCELLENT'.

    Args:
        customer_id: ID da conta Google Ads.
        mcc: ID do MCC pai da conta. None se não houver.

    Retorna rows com: campaign_name, ad_group_name, ad_type,
    ad_strength (EXCELLENT/GOOD/AVERAGE/POOR/UNSPECIFIED), status.
    """
    return get_ad_group_ad_details(customer_id, mcc)


@mcp.tool()
def change_history(
    customer_id: str,
    mcc: Optional[str] = None,
    date_range: str = "LAST_30_DAYS"
) -> dict:
    """Retorna o histórico de alterações feitas nas campanhas da conta.

    Usa o recurso change_event da Google Ads API para listar mudanças recentes:
    alterações de orçamento, estratégia de lance, keywords, negativações,
    correspondência de keywords, target CPA/ROAS, etc.

    Args:
        customer_id: ID da conta Google Ads.
        mcc: ID do MCC pai. None se não houver.
        date_range: Período. Aceita ENUMs (LAST_7_DAYS, LAST_30_DAYS) ou
                    "YYYY-MM-DD,YYYY-MM-DD". Máximo: 30 dias (limitação da API).

    Retorna rows com: change_date_time, resource_type, user_email,
    client_type (GOOGLE_ADS_API / GOOGLE_ADS_WEB_CLIENT), campaign,
    old_resource, new_resource (campos alterados em JSON).

    Use para: investigar quando e o que mudou nas campanhas numa data específica.
    """
    return get_change_history(customer_id, mcc, date_range)


@mcp.tool()
def audience_bid_adjustments(
    customer_id: str,
    mcc: Optional[str] = None
) -> dict:
    """Retorna ajustes de lance por lista RLSA (audiências de remarketing) nas campanhas.

    Identifica quais campanhas têm bid multipliers por audience e quais
    listas RLSA estão associadas. Útil para diagnosticar picos de CPC
    causados por ajustes de lance elevados em audiências específicas.

    Args:
        customer_id: ID da conta Google Ads.
        mcc: ID do MCC pai. None se não houver.

    Retorna rows com: campaign_name, campaign_status, audience_name,
    audience_status, audience_size, bid_modifier (1.5 = +50%),
    bid_adjustment_pct (+50 = 50%), is_negative, criterion_status.

    Use para: identificar se bid adjustments por RLSA estão elevando o CPC médio
    de uma campanha além do esperado.
    """
    return get_rlsa_bid_adjustments(customer_id, mcc)


@mcp.tool()
def client_accounts(client_name: str) -> dict:
    """Resolve o nome de um cliente para seus customer_ids e MCC.

    Use SEMPRE PRIMEIRO quando o usuário mencionar um cliente pelo nome
    (ex: "Example Client", "Vitafor", "Savegnago") sem informar IDs.
    Retorna os customer_ids e mcc_id necessários para as demais ferramentas.

    Args:
        client_name: Nome do cliente (ex: "Example Client", "BrandX", "Example Client").
                     Busca exata ou parcial (case-insensitive).

    Retorna:
        {client_name, mcc_id, accounts: [{customer_id, name}]}

    Fluxo típico:
    1. client_accounts("Example Client") → obtém customer_ids das sub-contas
    2. campaign_metrics(customer_id, mcc) → busca métricas de cada sub-conta
    """
    return get_client_accounts(client_name)


def main():
    """Entry point para uvx/console_scripts (definido em pyproject.toml)."""
    mcp.run()


if __name__ == "__main__":
    main()
