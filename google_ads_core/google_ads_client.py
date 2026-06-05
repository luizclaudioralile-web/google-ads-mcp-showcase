"""
Cliente da Google Ads API.
Suporta descoberta de contas dentro de MCCs, extração de métricas por keyword,
e queries GAQL genéricas.

NOTA: Este cliente muta `login_customer_id` no objeto do SDK.
Para uso concorrente (ex: MCP server), crie uma instância por request.
"""
import re
import sys
import time
import logging
from datetime import datetime, timedelta
from google.ads.googleads.client import GoogleAdsClient
from google.ads.googleads.errors import GoogleAdsException
from google.protobuf.json_format import MessageToDict
from google_ads_core.config import GOOGLE_ADS_YAML

logger = logging.getLogger(__name__)

# Truncamento de IS: a Google Ads API retorna 0.0999 (9.99%) para qualquer
# campanha cujo IS real é inferior a 10%. Isso é uma limitação documentada da API.
# O threshold abaixo detecta valores truncados. O IS_TRUNCATED_ESTIMATE (5%) é uma
# CONVENÇÃO OPERACIONAL adotada pelo projeto, NÃO um valor calculado —
# deve ser substituído por histórico real da campanha sempre que disponível.
IS_TRUNCATION_THRESHOLD = 9.99   # % — API retorna este valor para IS < 10%
IS_TRUNCATED_ESTIMATE = 5.0      # % — midpoint operacional (convenção do projeto)

# Rate limiting: retry com backoff para erros 429
RATE_LIMIT_MAX_RETRIES = 3
RATE_LIMIT_MAX_WAIT = 60  # segundos — acima disso = cota diária esgotada, abort


class QuotaExhaustedException(Exception):
    """Cota diária da Google Ads API esgotada. Retry em horas, não segundos."""
    def __init__(self, retry_seconds=None):
        self.retry_seconds = retry_seconds
        hours = round(retry_seconds / 3600, 1) if retry_seconds else "?"
        super().__init__(
            f"⚠️ Cota diária da Google Ads API esgotada (nível Explorer). "
            f"Próxima janela em ~{hours}h. "
            f"Considere aplicar para acesso Basic: "
            f"https://developers.google.com/google-ads/api/docs/access-levels"
        )


def _parse_retry_seconds(error):
    """Extrai 'Retry in N seconds' da mensagem de erro 429."""
    match = re.search(r'Retry in (\d+) seconds', str(error))
    return int(match.group(1)) if match else None

# Períodos GAQL válidos para o filtro segments.date DURING
VALID_DATE_RANGES = [
    "TODAY", "YESTERDAY", "LAST_7_DAYS", "LAST_14_DAYS", "LAST_30_DAYS",
    "THIS_WEEK_MON_TODAY", "THIS_WEEK_SUN_TODAY", "LAST_WEEK_MON_SUN",
    "LAST_WEEK_SUN_SAT", "THIS_MONTH", "LAST_MONTH", "LAST_BUSINESS_WEEK",
]


def _is_valid_date_range(date_range):
    """Aceita VALID_DATE_RANGES ou datas custom 'YYYY-MM-DD,YYYY-MM-DD'."""
    if date_range in VALID_DATE_RANGES:
        return True
    if ',' in str(date_range):
        return len(date_range.split(',')) == 2
    return False


_DATE_RE = __import__('re').compile(r'^\d{4}-\d{2}-\d{2}$')


def _date_clause(date_range):
    """Converte date_range para cláusula GAQL (DURING ou BETWEEN)."""
    if ',' in str(date_range):
        parts = date_range.split(',')
        start, end = parts[0].strip(), parts[1].strip()
        if not (_DATE_RE.match(start) and _DATE_RE.match(end)):
            raise ValueError(f"Formato de data inválido: '{date_range}'. Use 'YYYY-MM-DD,YYYY-MM-DD'.")
        return f"segments.date BETWEEN '{start}' AND '{end}'"
    return f"segments.date DURING {date_range}"


def _sanitize_gaql_string(value):
    """Sanitiza string para uso seguro em queries GAQL (previne injection)."""
    return str(value).replace("'", "").replace("\\", "").replace(";", "").replace("--", "")


class GoogleAdsAPI:

    def __init__(self, yaml_path=None):
        yaml_file = yaml_path or GOOGLE_ADS_YAML
        self.client = GoogleAdsClient.load_from_storage(yaml_file)
        self.customer_service = self.client.get_service("CustomerService")
        self.googleads_service = self.client.get_service("GoogleAdsService")

    def _set_login_customer_id(self, mcc_id):
        """Define login_customer_id e recria services (SDK captura o header na criação)."""
        self.client.login_customer_id = mcc_id if mcc_id else None
        self.customer_service = self.client.get_service("CustomerService")
        self.googleads_service = self.client.get_service("GoogleAdsService")

    def _run_query(self, customer_id, query, mcc_id=None):
        """Executa query GAQL via Search com retry para 429."""
        self._set_login_customer_id(mcc_id)
        for attempt in range(RATE_LIMIT_MAX_RETRIES):
            try:
                return self.googleads_service.search(
                    customer_id=customer_id, query=query
                )
            except GoogleAdsException as ex:
                retry_secs = _parse_retry_seconds(ex)
                if retry_secs is not None and retry_secs > RATE_LIMIT_MAX_WAIT:
                    raise QuotaExhaustedException(retry_secs) from ex
                if retry_secs and attempt < RATE_LIMIT_MAX_RETRIES - 1:
                    wait = min(retry_secs, 2 ** attempt * 5)
                    logger.warning(
                        f"Rate limit 429 conta {customer_id}, "
                        f"retry {attempt + 1}/{RATE_LIMIT_MAX_RETRIES} em {wait}s"
                    )
                    time.sleep(wait)
                    continue
                raise

    def _run_stream(self, customer_id, query, mcc_id=None):
        """Executa query GAQL via SearchStream com retry para 429."""
        self._set_login_customer_id(mcc_id)
        for attempt in range(RATE_LIMIT_MAX_RETRIES):
            try:
                stream = self.googleads_service.search_stream(
                    customer_id=customer_id, query=query
                )
                for batch in stream:
                    for row in batch.results:
                        yield row
                return  # stream consumido com sucesso
            except GoogleAdsException as ex:
                retry_secs = _parse_retry_seconds(ex)
                if retry_secs is not None and retry_secs > RATE_LIMIT_MAX_WAIT:
                    raise QuotaExhaustedException(retry_secs) from ex
                if retry_secs and attempt < RATE_LIMIT_MAX_RETRIES - 1:
                    wait = min(retry_secs, 2 ** attempt * 5)
                    logger.warning(
                        f"Rate limit 429 stream conta {customer_id}, "
                        f"retry {attempt + 1}/{RATE_LIMIT_MAX_RETRIES} em {wait}s"
                    )
                    time.sleep(wait)
                    continue
                raise

    # ─── Account Discovery ────────────────────────────────────────────

    def list_accessible_accounts(self):
        """Lista todas as contas acessíveis (não-MCC), deduplicadas."""
        accessible = self.customer_service.list_accessible_customers()
        contas = []
        seen = set()

        query = """
        SELECT
          customer_client.client_customer,
          customer_client.descriptive_name,
          customer_client.manager,
          customer_client.status
        FROM customer_client
        WHERE customer_client.status = 'ENABLED'
        """

        for resource in accessible.resource_names:
            root = resource.split("/")[1]
            try:
                for row in self._run_query(root, query, root):
                    if not row.customer_client.manager:
                        cid = row.customer_client.client_customer.split("/")[1]
                        if cid not in seen:
                            seen.add(cid)
                            contas.append({
                                "id": cid,
                                "name": row.customer_client.descriptive_name,
                                "mcc": root
                            })
            except GoogleAdsException as ex:
                logger.debug(f"Conta {root}: {ex.failure.errors[0].message}")
            except Exception as e:
                logger.debug(f"Conta {root} não acessível: {e}")

        return contas

    def list_accounts_in_mcc(self, mcc_id, exclude_ids=None):
        """Lista todas as contas (não-MCC) dentro de um MCC."""
        exclude_ids = set(exclude_ids or [])
        query = """
        SELECT
          customer_client.client_customer,
          customer_client.descriptive_name,
          customer_client.manager,
          customer_client.status
        FROM customer_client
        WHERE customer_client.status = 'ENABLED'
        """

        contas = []
        try:
            for row in self._run_query(mcc_id, query, mcc_id):
                if not row.customer_client.manager:
                    cid = row.customer_client.client_customer.split("/")[1]
                    if cid not in exclude_ids:
                        contas.append({
                            "customer_id": cid,
                            "name": row.customer_client.descriptive_name,
                        })
        except QuotaExhaustedException:
            raise
        except GoogleAdsException as ex:
            logger.error(f"Erro ao listar contas do MCC {mcc_id}: {ex.failure.errors[0].message}")
        except Exception as e:
            logger.error(f"Erro ao listar contas do MCC {mcc_id}: {e}")

        return contas

    # ─── Metrics Methods ──────────────────────────────────────────────

    def get_campaign_metrics(self, customer_id, mcc_id=None, date_range="LAST_30_DAYS"):
        """Busca métricas de campanhas para o período especificado."""
        if not _is_valid_date_range(date_range):
            date_range = "LAST_30_DAYS"

        query = f"""
        SELECT
          campaign.name,
          campaign.status,
          metrics.clicks,
          metrics.impressions,
          metrics.cost_micros,
          metrics.conversions,
          metrics.cost_per_conversion,
          metrics.search_impression_share
        FROM campaign
        WHERE {_date_clause(date_range)}
          AND metrics.impressions > 0
        """

        dados = []
        for row in self._run_query(customer_id, query, mcc_id):
            cost_micros = row.metrics.cost_micros
            cost_per_conv_micros = row.metrics.cost_per_conversion
            impression_share = row.metrics.search_impression_share
            is_truncated = False
            if impression_share:
                impression_share = round(impression_share * 100, 2)
                if impression_share <= IS_TRUNCATION_THRESHOLD:
                    is_truncated = True
            dados.append({
                "campaign": row.campaign.name,
                "clicks": row.metrics.clicks,
                "impressions": row.metrics.impressions,
                "cost": round(cost_micros / 1_000_000, 2) if cost_micros else 0,
                "conversions": row.metrics.conversions or 0,
                "cost_per_conversion": round(cost_per_conv_micros / 1_000_000, 2) if cost_per_conv_micros else 0,
                "search_impression_share": impression_share or 0,
                "is_truncated": is_truncated,
            })
        return dados

    def get_keyword_metrics(self, customer_id, mcc_id=None, keyword_filter=None,
                            date_range="LAST_7_DAYS"):
        """Busca métricas de keywords para o período especificado."""
        if not _is_valid_date_range(date_range):
            logger.warning(f"Período inválido '{date_range}', usando LAST_7_DAYS")
            date_range = "LAST_7_DAYS"

        query = f"""
        SELECT
          ad_group_criterion.keyword.text,
          ad_group_criterion.keyword.match_type,
          campaign.name,
          ad_group.name,
          ad_group.id,
          metrics.average_cpc,
          metrics.clicks,
          metrics.impressions,
          metrics.cost_micros,
          metrics.conversions,
          metrics.cost_per_conversion,
          metrics.search_impression_share
        FROM keyword_view
        WHERE {_date_clause(date_range)}
          AND metrics.impressions > 0
        ORDER BY metrics.cost_micros DESC
        """

        try:
            response = self._run_query(customer_id, query, mcc_id)
        except QuotaExhaustedException:
            raise
        except GoogleAdsException as ex:
            err = ex.failure.errors[0].message
            if "permission" in err.lower():
                logger.warning(f"Conta {customer_id} sem permissão via MCC {mcc_id}")
            else:
                logger.error(f"Erro keywords conta {customer_id}: {err}")
            return []
        except Exception as e:
            logger.error(f"Erro ao buscar keywords da conta {customer_id}: {e}")
            return []

        filter_lower = [k.lower() for k in keyword_filter] if keyword_filter else None

        dados = []
        for row in response:
            keyword_text = row.ad_group_criterion.keyword.text
            if filter_lower and keyword_text.lower() not in filter_lower:
                continue

            cost_micros = row.metrics.cost_micros
            cost = cost_micros / 1_000_000 if cost_micros else 0
            avg_cpc_micros = row.metrics.average_cpc
            avg_cpc = avg_cpc_micros / 1_000_000 if avg_cpc_micros else 0
            impression_share = row.metrics.search_impression_share
            is_truncated = False
            if impression_share:
                impression_share = round(impression_share * 100, 2)
                if impression_share <= IS_TRUNCATION_THRESHOLD:
                    is_truncated = True
            cost_per_conv_micros = row.metrics.cost_per_conversion
            cost_per_conv = cost_per_conv_micros / 1_000_000 if cost_per_conv_micros else 0

            dados.append({
                "campaign_name": row.campaign.name,
                "ad_group_name": row.ad_group.name,
                "ad_group_id": str(row.ad_group.id),
                "keyword_text": keyword_text,
                "match_type": str(row.ad_group_criterion.keyword.match_type).split(".")[-1],
                "average_cpc": round(avg_cpc, 2),
                "clicks": row.metrics.clicks,
                "impressions": row.metrics.impressions,
                "cost": round(cost, 2),
                "conversions": row.metrics.conversions or 0,
                "cost_per_conversion": round(cost_per_conv, 2),
                "search_impression_share": impression_share or 0,
                "is_truncated": is_truncated,
            })

        return dados

    def get_ad_group_metrics(self, customer_id, mcc_id=None, date_range="LAST_30_DAYS"):
        """Busca métricas por grupo de anúncios."""
        if not _is_valid_date_range(date_range):
            date_range = "LAST_30_DAYS"

        query = f"""
        SELECT
          campaign.name,
          ad_group.name,
          ad_group.status,
          metrics.clicks,
          metrics.impressions,
          metrics.cost_micros,
          metrics.conversions,
          metrics.cost_per_conversion
        FROM ad_group
        WHERE {_date_clause(date_range)}
          AND metrics.impressions > 0
        ORDER BY metrics.cost_micros DESC
        """

        dados = []
        try:
            for row in self._run_query(customer_id, query, mcc_id):
                cost_micros = row.metrics.cost_micros
                cost = cost_micros / 1_000_000 if cost_micros else 0
                cost_per_conv_micros = row.metrics.cost_per_conversion
                cost_per_conv = cost_per_conv_micros / 1_000_000 if cost_per_conv_micros else 0
                dados.append({
                    "campaign_name": row.campaign.name,
                    "ad_group_name": row.ad_group.name,
                    "status": str(row.ad_group.status).split(".")[-1],
                    "clicks": row.metrics.clicks,
                    "impressions": row.metrics.impressions,
                    "cost": round(cost, 2),
                    "conversions": row.metrics.conversions or 0,
                    "cost_per_conversion": round(cost_per_conv, 2),
                })
        except GoogleAdsException as ex:
            logger.error(f"Erro ad_groups conta {customer_id}: {ex.failure.errors[0].message}")
        except Exception as e:
            logger.error(f"Erro ao buscar ad_groups da conta {customer_id}: {e}")
        return dados

    def get_search_terms(self, customer_id, mcc_id=None, date_range="LAST_7_DAYS"):
        """Busca relatório de termos de pesquisa."""
        if not _is_valid_date_range(date_range):
            date_range = "LAST_7_DAYS"

        query = f"""
        SELECT
          search_term_view.search_term,
          campaign.name,
          ad_group.name,
          metrics.clicks,
          metrics.impressions,
          metrics.cost_micros,
          metrics.conversions
        FROM search_term_view
        WHERE {_date_clause(date_range)}
          AND metrics.clicks > 0
        ORDER BY metrics.clicks DESC
        LIMIT 100
        """

        dados = []
        try:
            for row in self._run_query(customer_id, query, mcc_id):
                cost_micros = row.metrics.cost_micros
                cost = cost_micros / 1_000_000 if cost_micros else 0
                dados.append({
                    "search_term": row.search_term_view.search_term,
                    "campaign_name": row.campaign.name,
                    "ad_group_name": row.ad_group.name,
                    "clicks": row.metrics.clicks,
                    "impressions": row.metrics.impressions,
                    "cost": round(cost, 2),
                    "conversions": row.metrics.conversions or 0,
                })
        except GoogleAdsException as ex:
            logger.error(f"Erro search terms conta {customer_id}: {ex.failure.errors[0].message}")
        except Exception as e:
            logger.error(f"Erro ao buscar search terms da conta {customer_id}: {e}")
        return dados

    def get_budget_status(self, customer_id, mcc_id=None):
        """Busca campanhas com orçamento limitado."""
        query = """
        SELECT
          campaign.name,
          campaign.status,
          campaign_budget.amount_micros,
          metrics.search_budget_lost_impression_share
        FROM campaign
        WHERE campaign.status = 'ENABLED'
        """

        dados = []
        try:
            for row in self._run_query(customer_id, query, mcc_id):
                amount_micros = row.campaign_budget.amount_micros
                amount = amount_micros / 1_000_000 if amount_micros else 0
                lost_is = row.metrics.search_budget_lost_impression_share
                dados.append({
                    "campaign_name": row.campaign.name,
                    "daily_budget": round(amount, 2),
                    "budget_lost_impression_share": round(lost_is * 100, 2) if lost_is else 0,
                    "is_limited_by_budget": (lost_is or 0) > 0.05
                })
        except GoogleAdsException as ex:
            logger.error(f"Erro budget conta {customer_id}: {ex.failure.errors[0].message}")
        except Exception as e:
            logger.error(f"Erro ao buscar orçamentos da conta {customer_id}: {e}")
        return dados

    # ─── Shield Analysis Methods ────────────────────────────────────────

    def get_keyword_metrics_daily(self, customer_id, mcc_id=None, date_range="LAST_30_DAYS", keyword_filter=None):
        """Keywords com segmentação diária, quality score e tipo de campanha (para Shield Analysis)."""
        if not _is_valid_date_range(date_range):
            date_range = "LAST_30_DAYS"

        query = f"""
        SELECT
          ad_group_criterion.keyword.text,
          ad_group_criterion.keyword.match_type,
          ad_group_criterion.quality_info.quality_score,
          campaign.name,
          campaign.advertising_channel_type,
          segments.date,
          metrics.clicks,
          metrics.impressions,
          metrics.cost_micros,
          metrics.conversions
        FROM keyword_view
        WHERE {_date_clause(date_range)}
          AND metrics.cost_micros > 0
        ORDER BY metrics.cost_micros DESC
        """

        filter_lower = [k.lower() for k in keyword_filter] if keyword_filter else None

        dados = []
        try:
            for row in self._run_stream(customer_id, query, mcc_id):
                keyword_text = row.ad_group_criterion.keyword.text
                if filter_lower and keyword_text.lower() not in filter_lower:
                    continue
                cost_micros = row.metrics.cost_micros
                cost = cost_micros / 1_000_000 if cost_micros else 0
                qs = row.ad_group_criterion.quality_info.quality_score
                dados.append({
                    "keyword_text": keyword_text,
                    "match_type": row.ad_group_criterion.keyword.match_type.name,
                    "quality_score": qs if qs else None,
                    "campaign_name": row.campaign.name,
                    "channel_type": row.campaign.advertising_channel_type.name,
                    "date": str(row.segments.date),
                    "clicks": row.metrics.clicks,
                    "impressions": row.metrics.impressions,
                    "cost": round(cost, 2),
                    "conversions": row.metrics.conversions or 0,
                })
        except GoogleAdsException as ex:
            logger.error(f"Erro keyword_metrics_daily conta {customer_id}: {ex.failure.errors[0].message}")
        except Exception as e:
            logger.error(f"Erro keyword_metrics_daily conta {customer_id}: {e}")
        return dados

    def get_search_terms_full(self, customer_id, mcc_id=None, date_range="LAST_30_DAYS"):
        """Search terms completo (sem LIMIT), com tipo de campanha (para Shield Analysis)."""
        if not _is_valid_date_range(date_range):
            date_range = "LAST_30_DAYS"

        query = f"""
        SELECT
          search_term_view.search_term,
          campaign.name,
          campaign.advertising_channel_type,
          segments.date,
          metrics.clicks,
          metrics.impressions,
          metrics.cost_micros,
          metrics.conversions
        FROM search_term_view
        WHERE {_date_clause(date_range)}
          AND metrics.cost_micros > 0
        ORDER BY metrics.cost_micros DESC
        """

        dados = []
        try:
            for row in self._run_stream(customer_id, query, mcc_id):
                cost_micros = row.metrics.cost_micros
                cost = cost_micros / 1_000_000 if cost_micros else 0
                dados.append({
                    "search_term": row.search_term_view.search_term,
                    "campaign_name": row.campaign.name,
                    "channel_type": row.campaign.advertising_channel_type.name,
                    "date": str(row.segments.date),
                    "clicks": row.metrics.clicks,
                    "impressions": row.metrics.impressions,
                    "cost": round(cost, 2),
                    "conversions": row.metrics.conversions or 0,
                })
        except GoogleAdsException as ex:
            logger.error(f"Erro search_terms_full conta {customer_id}: {ex.failure.errors[0].message}")
        except Exception as e:
            logger.error(f"Erro search_terms_full conta {customer_id}: {e}")
        return dados

    def get_campaign_settings(self, customer_id, mcc_id=None):
        """Configurações detalhadas de campanhas (tipo, lance, orçamento, IS de leilão)."""
        query = """
        SELECT
          campaign.name,
          campaign.status,
          campaign.advertising_channel_type,
          campaign.bidding_strategy_type,
          campaign.selective_optimization.conversion_actions,
          campaign.target_cpa.target_cpa_micros,
          campaign.experiment_type,
          campaign_budget.amount_micros,
          metrics.search_budget_lost_impression_share,
          metrics.search_rank_lost_impression_share,
          metrics.search_absolute_top_impression_share,
          metrics.search_impression_share
        FROM campaign
        WHERE campaign.status != 'REMOVED'
        """

        dados = []
        try:
            for row in self._run_query(customer_id, query, mcc_id):
                amount_micros = row.campaign_budget.amount_micros
                amount = amount_micros / 1_000_000 if amount_micros else 0
                lost_budget = row.metrics.search_budget_lost_impression_share
                lost_rank = row.metrics.search_rank_lost_impression_share
                abs_top = row.metrics.search_absolute_top_impression_share
                is_val = row.metrics.search_impression_share
                is_pct = round(is_val * 100, 2) if is_val else 0
                is_truncated = is_pct > 0 and is_pct <= IS_TRUNCATION_THRESHOLD
                selective = list(row.campaign.selective_optimization.conversion_actions)
                target_cpa_micros = row.campaign.target_cpa.target_cpa_micros
                target_cpa = round(target_cpa_micros / 1_000_000, 2) if target_cpa_micros else None
                experiment_type = row.campaign.experiment_type.name if row.campaign.experiment_type else None
                dados.append({
                    "campaign_name": row.campaign.name,
                    "status": row.campaign.status.name,
                    "channel_type": row.campaign.advertising_channel_type.name,
                    "bidding_strategy": row.campaign.bidding_strategy_type.name,
                    "target_cpa": target_cpa,
                    "is_experiment": experiment_type in ("EXPERIMENT", "DRAFT"),
                    "experiment_type": experiment_type,
                    "daily_budget": round(amount, 2),
                    "budget_lost_impression_share": round(lost_budget * 100, 2) if lost_budget else 0,
                    "rank_lost_impression_share": round(lost_rank * 100, 2) if lost_rank else 0,
                    "search_absolute_top_impression_share": round(abs_top * 100, 2) if abs_top else 0,
                    "search_impression_share": is_pct,
                    "is_truncated": is_truncated,
                    "is_limited_by_budget": (lost_budget or 0) > 0.05,
                    "uses_selective_conversions": len(selective) > 0,
                    "selective_conversion_actions": selective,
                })
        except GoogleAdsException as ex:
            logger.error(f"Erro campaign_settings conta {customer_id}: {ex.failure.errors[0].message}")
        except Exception as e:
            logger.error(f"Erro campaign_settings conta {customer_id}: {e}")
        return dados

    def get_change_history(self, customer_id, mcc_id=None, date_range="LAST_30_DAYS"):
        """Histórico de alterações via change_event resource (últimos 30 dias max)."""
        # change_event usa change_date_time (não segments.date), converte para datetime
        if "," in str(date_range):
            parts = date_range.split(",")
            start_dt = parts[0].strip() + " 00:00:00"
            end_dt = parts[1].strip() + " 23:59:59"
        else:
            days_map = {
                "LAST_7_DAYS": 7, "LAST_14_DAYS": 14, "LAST_30_DAYS": 30,
                "YESTERDAY": 1, "TODAY": 0, "LAST_MONTH": 31,
            }
            days = days_map.get(date_range, 30)
            now = datetime.utcnow()
            start_dt = (now - timedelta(days=days)).strftime("%Y-%m-%d 00:00:00")
            end_dt = now.strftime("%Y-%m-%d 23:59:59")

        query = f"""
        SELECT
          change_event.change_date_time,
          change_event.change_resource_type,
          change_event.user_email,
          change_event.client_type,
          change_event.campaign,
          change_event.old_resource,
          change_event.new_resource
        FROM change_event
        WHERE change_event.change_date_time >= '{start_dt}'
          AND change_event.change_date_time <= '{end_dt}'
        ORDER BY change_event.change_date_time DESC
        LIMIT 100
        """

        dados = []
        try:
            for row in self._run_query(customer_id, query, mcc_id):
                dados.append({
                    "change_date_time": str(row.change_event.change_date_time),
                    "resource_type": row.change_event.change_resource_type.name,
                    "user_email": row.change_event.user_email or "(automático)",
                    "client_type": row.change_event.client_type.name,
                    "campaign": row.change_event.campaign or "",
                    "old_resource": str(row.change_event.old_resource)[:500] if row.change_event.old_resource else "",
                    "new_resource": str(row.change_event.new_resource)[:500] if row.change_event.new_resource else "",
                })
        except GoogleAdsException as ex:
            err = ex.failure.errors[0].message
            logger.error(f"Erro change_history conta {customer_id}: {err}")
            return [{"error": err}]
        except Exception as e:
            logger.error(f"Erro change_history conta {customer_id}: {e}")
            return [{"error": str(e)}]
        return dados

    def get_rlsa_bid_adjustments(self, customer_id, mcc_id=None):
        """Ajustes de lance por lista RLSA (audiences) nas campanhas ativas."""
        query = """
        SELECT
          campaign.name,
          campaign.status,
          campaign_criterion.criterion_id,
          campaign_criterion.bid_modifier,
          campaign_criterion.negative,
          campaign_criterion.status,
          campaign_criterion.user_list.user_list,
          user_list.name,
          user_list.membership_status,
          user_list.size_for_display
        FROM campaign_criterion
        WHERE campaign_criterion.type = 'USER_LIST'
          AND campaign.status != 'REMOVED'
        ORDER BY campaign.name, campaign_criterion.bid_modifier DESC
        """

        dados = []
        try:
            for row in self._run_query(customer_id, query, mcc_id):
                bid_mod = row.campaign_criterion.bid_modifier
                dados.append({
                    "campaign_name": row.campaign.name,
                    "campaign_status": row.campaign.status.name,
                    "audience_name": row.user_list.name,
                    "audience_status": row.user_list.membership_status.name,
                    "audience_size": row.user_list.size_for_display,
                    "bid_modifier": round(bid_mod, 4) if bid_mod else 1.0,
                    "bid_adjustment_pct": round((bid_mod - 1) * 100, 1) if bid_mod else 0,
                    "is_negative": row.campaign_criterion.negative,
                    "criterion_status": row.campaign_criterion.status.name,
                })
        except GoogleAdsException as ex:
            err = ex.failure.errors[0].message
            logger.error(f"Erro rlsa_bid_adjustments conta {customer_id}: {err}")
            return [{"error": err}]
        except Exception as e:
            logger.error(f"Erro rlsa_bid_adjustments conta {customer_id}: {e}")
            return [{"error": str(e)}]
        return dados

    def get_ad_group_ad_details(self, customer_id, mcc_id=None):
        """Detalhes de anúncios por grupo (quantidade, classificação de força)."""
        query = """
        SELECT
          campaign.name,
          ad_group.name,
          ad_group_ad.ad.type,
          ad_group_ad.ad_strength,
          ad_group_ad.status
        FROM ad_group_ad
        WHERE ad_group_ad.status != 'REMOVED'
          AND campaign.status = 'ENABLED'
        """

        dados = []
        try:
            for row in self._run_query(customer_id, query, mcc_id):
                dados.append({
                    "campaign_name": row.campaign.name,
                    "ad_group_name": row.ad_group.name,
                    "ad_type": row.ad_group_ad.ad.type.name,
                    "ad_strength": row.ad_group_ad.ad_strength.name,
                    "status": row.ad_group_ad.status.name,
                })
        except GoogleAdsException as ex:
            logger.error(f"Erro ad_group_ad_details conta {customer_id}: {ex.failure.errors[0].message}")
        except Exception as e:
            logger.error(f"Erro ad_group_ad_details conta {customer_id}: {e}")
        return dados

    # ─── Aggregation (SearchStream) ───────────────────────────────────

    def get_keyword_cost_share(self, customer_id, term, mcc_id=None, date_range="LAST_30_DAYS"):
        """Agrega custo de keywords server-side via SearchStream: contém vs não contém o termo."""
        if not _is_valid_date_range(date_range):
            date_range = "LAST_30_DAYS"
        dc = _date_clause(date_range)
        term_clean = _sanitize_gaql_string(term.lower().strip())

        q_with = f"""
        SELECT metrics.cost_micros, metrics.clicks, metrics.impressions, metrics.conversions
        FROM keyword_view
        WHERE {dc}
          AND ad_group_criterion.keyword.text LIKE '%{term_clean}%'
          AND metrics.cost_micros > 0
        """
        q_without = f"""
        SELECT metrics.cost_micros, metrics.clicks, metrics.impressions, metrics.conversions
        FROM keyword_view
        WHERE {dc}
          AND ad_group_criterion.keyword.text NOT LIKE '%{term_clean}%'
          AND metrics.cost_micros > 0
        """

        def _agg(query):
            cost = clicks = impr = conv = count = 0
            api_error = None
            try:
                for row in self._run_stream(customer_id, query, mcc_id):
                    count += 1
                    cost += row.metrics.cost_micros or 0
                    clicks += row.metrics.clicks or 0
                    impr += row.metrics.impressions or 0
                    conv += row.metrics.conversions or 0
            except GoogleAdsException as ex:
                api_error = ex.failure.errors[0].message
                logger.error(f"Erro ao agregar keywords conta {customer_id}: {api_error}")
            except Exception as e:
                api_error = str(e)
                logger.error(f"Erro ao agregar keywords conta {customer_id}: {e}")
            result = {"cost": round(cost / 1_000_000, 2), "clicks": clicks,
                      "impressions": impr, "conversions": round(conv, 2),
                      "keywords_count": count}
            if api_error:
                result["api_error"] = api_error
            return result

        w = _agg(q_with)
        wo = _agg(q_without)

        # Se houve erro de API em qualquer uma das queries, levanta exceção com detalhes
        errors = []
        if w.get("api_error"):
            errors.append(f"Query 'contém \"{term}\"': {w['api_error']}")
        if wo.get("api_error"):
            errors.append(f"Query 'não contém \"{term}\"': {wo['api_error']}")
        if errors:
            raise RuntimeError(
                f"Erro ao consultar conta {customer_id} (MCC: {mcc_id}): "
                + " | ".join(errors)
            )

        total = w["cost"] + wo["cost"]

        return {
            "term": term, "date_range": date_range,
            "contains_term": {**w, "share_pct": round(w["cost"] / total * 100, 2) if total else 0},
            "not_contains_term": {**wo, "share_pct": round(wo["cost"] / total * 100, 2) if total else 0},
            "total": {"cost": round(total, 2),
                      "clicks": w["clicks"] + wo["clicks"],
                      "impressions": w["impressions"] + wo["impressions"],
                      "conversions": round(w["conversions"] + wo["conversions"], 2),
                      "keywords_count": w["keywords_count"] + wo["keywords_count"]}
        }

    # ─── Generic GAQL ─────────────────────────────────────────────────

    def execute_query(self, customer_id, query, mcc_id=None):
        """Executa query GAQL arbitrária. Campos _micros convertidos automaticamente."""
        try:
            response = self._run_query(customer_id, query, mcc_id)
        except GoogleAdsException as ex:
            err = ex.failure.errors[0].message
            logger.error(f"GAQL error conta {customer_id}: {err}")
            raise RuntimeError(f"Erro GAQL: {err}")
        except Exception as e:
            logger.error(f"Erro ao executar query na conta {customer_id}: {e}")
            raise RuntimeError(f"Erro na query do Google Ads: {e}")

        results = []
        for row in response:
            try:
                raw_pb = type(row).pb(row)
                row_dict = MessageToDict(raw_pb, preserving_proto_field_name=True)
                flat = self._flatten_dict(row_dict)
                results.append(flat)
            except Exception as e:
                logger.warning(f"Erro ao parsear row: {e}")
                results.append({"raw": str(row)})

        return results

    def _flatten_dict(self, d, parent_key="", sep="."):
        """Achata um dict aninhado e converte campos _micros para valores reais."""
        items = []
        for k, v in d.items():
            new_key = f"{parent_key}{sep}{k}" if parent_key else k
            if isinstance(v, dict):
                items.extend(self._flatten_dict(v, new_key, sep).items())
            else:
                if "micros" in k.lower() and isinstance(v, (int, float, str)):
                    clean_key = new_key.replace("_micros", "").replace("Micros", "")
                    try:
                        items.append((clean_key, round(float(v) / 1_000_000, 2)))
                    except (ValueError, TypeError):
                        items.append((new_key, v))
                else:
                    items.append((new_key, v))
        return dict(items)
