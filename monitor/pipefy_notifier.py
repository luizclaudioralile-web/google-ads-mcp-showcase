"""
Notificador via Pipefy GraphQL API.
Cria cards automaticamente quando alertas de CPC ou Impression Share são detectados.
Inclui retry com backoff exponencial.
"""
import time
import logging
import requests
from datetime import datetime, timedelta

from google_ads_core.config import get_pipefy_config

logger = logging.getLogger(__name__)

# Métricas monitoradas e a direção que representa piora
# True = aumento é piora, False = diminuição é piora
PIPEFY_ALERT_METRICS = {
    "average_cpc": True,
    "search_impression_share": False,
}


def _is_worsening(alert):
    """Retorna True se a variação do alerta representa piora da métrica."""
    direction = PIPEFY_ALERT_METRICS.get(alert["metric_key"])
    if direction is None:
        return False
    increase = alert["variation_pct"] > 0
    return increase == direction

CREATE_CARD_MUTATION = """
mutation CreateCard($input: CreateCardInput!) {
  createCard(input: $input) {
    card {
      id
      title
    }
  }
}
"""


def _get_next_friday(from_date=None):
    """Retorna a sexta-feira da mesma semana (ou próxima se já passou)."""
    d = from_date or datetime.now()
    days_ahead = 4 - d.weekday()  # 4 = sexta-feira
    if days_ahead < 0:
        days_ahead += 7
    return (d + timedelta(days=days_ahead)).strftime("%Y-%m-%d")


class PipefyNotifier:

    MAX_RETRIES = 3
    REQUEST_TIMEOUT = 15

    def __init__(self):
        config = get_pipefy_config()
        self.api_token = config.get("api_token", "")
        self.api_url = config.get("api_url", "https://api.pipefy.com/graphql")
        self.pipe_id = config.get("pipe_id", "")
        self.field_ids = config.get("field_ids", {})
        self.default_values = config.get("default_values", {})
        self.client_campaign_records = config.get("client_campaign_records", {})

        self.enabled = bool(self.api_token and self.pipe_id)
        if not self.enabled:
            if not self.api_token:
                print("⚠️  Pipefy: api_token não configurado em accounts_config.json")
            if not self.pipe_id:
                print("⚠️  Pipefy: pipe_id não configurado em accounts_config.json")

    def create_cards_for_alerts(self, client_name, alerts):
        """
        Cria um único card no Pipefy consolidando todos os alertas de CPC/IS do cliente.

        Args:
            client_name: Nome do cliente (deve existir em client_campaign_records)
            alerts: Lista de dicts de alerta do analyzer

        Returns:
            int: 1 se o card foi criado, 0 caso contrário
        """
        if not self.enabled:
            return 0

        record_id = self.client_campaign_records.get(client_name)
        if not record_id:
            logger.info(f"Pipefy: sem record_id para '{client_name}', pulando.")
            return 0

        relevant = [a for a in alerts if _is_worsening(a)]
        if not relevant:
            return 0

        return 1 if self._create_card(client_name, record_id, relevant) else 0

    def _build_card_title(self, client_name):
        """Título do card = nome do cliente (padrão dos cards existentes)."""
        return client_name

    def _build_description(self, client_name, alerts):
        """Gera descrição consolidada com todas as métricas que geraram alarme."""
        lines = [
            f"Alerta automático de monitoramento — {client_name}",
        ]
        for alert in alerts:
            direction = "subiu" if alert["variation_pct"] > 0 else "caiu"
            lines += [
                "",
                f"── {alert['metric_name']} | {alert['keyword_text']} ──",
                f"Variação: {alert['variation_pct']:+.1f}% ({direction} vs 7 dias)",
                f"Valor atual: {alert['current_value']}  |  Valor anterior (7d): {alert['previous_value']}",
                f"Threshold: {alert.get('threshold', 'N/A')}%",
            ]
        lines += [
            "",
            f"Gerado em: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        ]
        return "\n".join(lines)

    def _build_fields_attributes(self, client_name, record_id, alerts):
        """Monta a lista de fields_attributes para a mutation createCard."""
        fids = self.field_ids
        dv = self.default_values
        fields = []

        # E-mail do Solicitante
        if fids.get("email_solicitante") and dv.get("email_solicitante"):
            fields.append({
                "field_id": fids["email_solicitante"],
                "field_value": dv["email_solicitante"],
            })

        # Tipo de Solicitação (checklist — array JSON)
        if fids.get("tipo_solicitacao") and dv.get("tipo_solicitacao"):
            val = dv["tipo_solicitacao"]
            fields.append({
                "field_id": fids["tipo_solicitacao"],
                "field_value": val if isinstance(val, list) else [val],
            })

        # Objetivo da Reunião
        if fids.get("objetivo_reuniao") and dv.get("objetivo_reuniao"):
            fields.append({
                "field_id": fids["objetivo_reuniao"],
                "field_value": dv["objetivo_reuniao"],
            })

        # Campanha (connector — array com record_id)
        if fids.get("campanha") and record_id:
            fields.append({
                "field_id": fids["campanha"],
                "field_value": [str(record_id)],
            })

        # Nível de Urgência
        if fids.get("nivel_urgencia") and dv.get("nivel_urgencia"):
            fields.append({
                "field_id": fids["nivel_urgencia"],
                "field_value": dv["nivel_urgencia"],
            })

        # Data de Entrega (sexta-feira da mesma semana)
        if fids.get("data_entrega"):
            fields.append({
                "field_id": fids["data_entrega"],
                "field_value": _get_next_friday(),
            })

        # Descrição consolidada com todos os alertas
        if fids.get("descricao"):
            fields.append({
                "field_id": fids["descricao"],
                "field_value": self._build_description(client_name, alerts),
            })

        # É uma análise recorrente?
        if fids.get("analise_recorrente") and dv.get("analise_recorrente"):
            fields.append({
                "field_id": fids["analise_recorrente"],
                "field_value": dv["analise_recorrente"],
            })

        return fields

    def _create_card(self, client_name, record_id, alerts):
        """Cria um único card no Pipefy consolidando todos os alertas do cliente."""
        title = self._build_card_title(client_name)
        fields = self._build_fields_attributes(client_name, record_id, alerts)

        variables = {
            "input": {
                "pipe_id": self.pipe_id,
                "title": title,
                "fields_attributes": fields,
            }
        }

        result = self._execute_graphql(CREATE_CARD_MUTATION, variables)
        if result and "errors" not in result:
            card_id = (
                result.get("data", {})
                .get("createCard", {})
                .get("card", {})
                .get("id", "?")
            )
            logger.info(f"Pipefy: card #{card_id} criado para {client_name}")
            return True
        return False

    def _execute_graphql(self, query, variables):
        """Executa request GraphQL com retry e backoff exponencial."""
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
        }
        payload = {"query": query, "variables": variables}

        for attempt in range(self.MAX_RETRIES):
            try:
                response = requests.post(
                    self.api_url,
                    json=payload,
                    headers=headers,
                    timeout=self.REQUEST_TIMEOUT,
                )

                if response.status_code == 200:
                    data = response.json()
                    if "errors" in data:
                        logger.error(f"Pipefy GraphQL errors: {data['errors']}")
                        return data
                    return data

                if response.status_code >= 500 or response.status_code == 429:
                    wait = 2 ** attempt
                    logger.warning(
                        f"Pipefy retornou {response.status_code}, "
                        f"retry {attempt + 1}/{self.MAX_RETRIES} em {wait}s"
                    )
                    time.sleep(wait)
                    continue

                logger.error(f"Pipefy erro: {response.status_code} - {response.text}")
                return None

            except requests.exceptions.RequestException as e:
                if attempt < self.MAX_RETRIES - 1:
                    wait = 2 ** attempt
                    logger.warning(
                        f"Pipefy conexão erro, retry {attempt + 1}/{self.MAX_RETRIES} em {wait}s: {e}"
                    )
                    time.sleep(wait)
                    continue
                logger.error(f"Pipefy falha após {self.MAX_RETRIES} tentativas: {e}")
                return None

        logger.error("Pipefy: falha ao executar GraphQL após todas as tentativas.")
        return None

    def test_connection(self):
        """Testa conexão com a API do Pipefy consultando o usuário autenticado."""
        if not self.enabled:
            return False
        result = self._execute_graphql("{ me { id name email } }", {})
        if result and "errors" not in result:
            me = result.get("data", {}).get("me", {})
            print(f"  Conectado como: {me.get('name', '?')} ({me.get('email', '?')})")
            return True
        return False
