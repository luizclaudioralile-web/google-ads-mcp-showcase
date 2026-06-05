"""
Notificador via Google Chat Webhook.
Envia relatório agrupado (Puras/Compostas) + alertas formatados.
Inclui retry com backoff exponencial e controle de rate-limiting.
"""
import sys
import os
import time
import logging
import requests



from google_ads_core.config import get_webhook_url

logger = logging.getLogger(__name__)

# Ícones por grupo
GROUP_ICONS = {
    "Palavras-chave Puras": "🔵",
    "Palavras-chave Compostas": "🟠",
}


class GoogleChatNotifier:

    MAX_RETRIES = 3
    CHUNK_DELAY_SECS = 0.5

    def __init__(self, webhook_url=None):
        self.webhook_url = webhook_url or get_webhook_url()
        if not self.webhook_url or "COLE_SEU_WEBHOOK" in self.webhook_url:
            print("⚠️  Webhook do Google Chat não configurado em accounts_config.json")
            self.enabled = False
        else:
            self.enabled = True

    def send_test_message(self):
        """Envia mensagem de teste para verificar se o webhook funciona."""
        if not self.enabled:
            print("❌ Webhook não configurado.")
            return False

        message = {
            "text": "✅ *Teste de conexão*\nO sistema de monitoramento de CPC está funcionando!"
        }
        return self._send(message)

    def send_grouped_report(self, analysis_result):
        """
        Envia relatório agrupado (Puras/Compostas) de um cliente.
        analysis_result = output de analyzer.analyze_client_grouped()
        """
        if not self.enabled:
            return False

        client_name = analysis_result["client_name"]
        groups = analysis_result["groups"]
        alerts = analysis_result["alerts"]

        lines = []
        lines.append(f"📊 *RELATÓRIO SEMANAL — {client_name}*")
        lines.append(f"{'━' * 35}")

        if not groups:
            lines.append("⚠️ Nenhum dado coletado para este cliente.")
            return self._send({"text": "\n".join(lines)})

        monitored_metrics = ["average_cpc", "search_impression_share", "cost_per_conversion"]
        extra_metrics = ["clicks", "impressions", "cost", "conversions"]

        for group in groups:
            group_name = group["group_name"]
            kw_count = group["keyword_count"]
            icon = GROUP_ICONS.get(group_name, "🔘")

            lines.append(f"\n{icon} *{group_name}* ({kw_count} keywords)")

            # Métricas monitoradas com variação
            for metric_key in monitored_metrics:
                m = group["metrics"].get(metric_key)
                if not m:
                    continue
                name = m["display_name"]
                curr = m["current_fmt"]

                var_parts = []
                if m.get("prev_7d") is not None:
                    var_parts.append(f"vs 7d: {self._format_variation(m.get('variation_7d'))}")

                var_str = f" ({', '.join(var_parts)})" if var_parts else ""
                lines.append(f"   {name}: {curr}{var_str}")

            # Métricas extras em uma linha
            extras = []
            for metric_key in extra_metrics:
                m = group["metrics"].get(metric_key)
                if m:
                    extras.append(f"{m['display_name']}: {m['current_fmt']}")
            if extras:
                lines.append(f"   📋 {' | '.join(extras)}")

        # Seção de alertas
        if alerts:
            lines.append(f"\n{'━' * 35}")
            lines.append(f"🚨 *{len(alerts)} ALERTA(S):*")
            for alert in alerts:
                lines.append(
                    f"   {alert['direction']} {alert['metric_name']} "
                    f"`{alert['keyword_text']}` "
                    f"*{alert['variation_pct']:+.1f}%* (vs 7d)"
                )

        full_text = "\n".join(lines)

        if len(full_text) <= 4000:
            return self._send({"text": full_text})
        else:
            return self._send_long(lines, client_name)

    def _send_long(self, lines, client_name):
        """Send long messages in chunks with delay between them."""
        chunks = []
        current_chunk = [f"📊 *RELATÓRIO — {client_name}*\n"]
        current_len = len(current_chunk[0])

        for line in lines[2:]:
            if current_len + len(line) + 1 > 3800:
                chunks.append("\n".join(current_chunk))
                part_num = len(chunks) + 1
                current_chunk = [f"📊 *RELATÓRIO — {client_name}* (cont. {part_num})\n"]
                current_len = len(current_chunk[0])
            current_chunk.append(line)
            current_len += len(line) + 1

        if current_chunk:
            chunks.append("\n".join(current_chunk))

        success = True
        for i, chunk in enumerate(chunks):
            if not self._send({"text": chunk}):
                success = False
            if i < len(chunks) - 1:
                time.sleep(self.CHUNK_DELAY_SECS)
        return success

    def _format_variation(self, variation):
        """Formata variação com emoji."""
        if variation is None:
            return "N/A"
        if variation > 0:
            return f"📈 +{variation:.1f}%"
        elif variation < 0:
            return f"📉 {variation:.1f}%"
        return "→ 0%"

    def _send(self, message):
        """Envia mensagem via webhook com retry e backoff exponencial."""
        for attempt in range(self.MAX_RETRIES):
            try:
                response = requests.post(
                    self.webhook_url,
                    json=message,
                    headers={"Content-Type": "application/json; charset=UTF-8"},
                    timeout=10
                )
                if response.status_code == 200:
                    return True

                if response.status_code >= 500:
                    wait = 2 ** attempt
                    logger.warning(
                        f"Google Chat retornou {response.status_code}, "
                        f"retry {attempt + 1}/{self.MAX_RETRIES} em {wait}s"
                    )
                    time.sleep(wait)
                    continue

                print(f"❌ Erro Google Chat: {response.status_code} - {response.text}")
                return False

            except requests.exceptions.RequestException as e:
                if attempt < self.MAX_RETRIES - 1:
                    wait = 2 ** attempt
                    logger.warning(f"Erro de conexão, retry {attempt + 1}/{self.MAX_RETRIES} em {wait}s: {e}")
                    time.sleep(wait)
                    continue
                print(f"❌ Erro de conexão após {self.MAX_RETRIES} tentativas: {e}")
                return False

        print("❌ Falha ao enviar após todas as tentativas de retry.")
        return False
