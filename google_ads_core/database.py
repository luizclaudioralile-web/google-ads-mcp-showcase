"""
Camada de persistência com SQLite para armazenar histórico de métricas de keywords.
Suporta comparação temporal, deduplicação e limpeza de dados antigos.

Modelo de períodos:
- `period_start` / `period_end` definem a janela de dados que cada row representa.
- `collection_date` é o timestamp do run do monitor (para auditoria).
- O índice único `idx_dedup` inclui `match_type` e `period_end` — múltiplos match_types
  na mesma campanha coexistem, e duas runs cobrindo a mesma janela deduplicam.
- Comparação "vs 7d" = `period_end` atual vs `period_end - 7 dias`, sempre adjacente.
"""
import sys
import sqlite3
import logging
from datetime import datetime, timedelta, date
from google_ads_core.config import DB_FILE

logger = logging.getLogger(__name__)


def _to_iso(d):
    """Aceita date, datetime ou string YYYY-MM-DD e retorna string YYYY-MM-DD."""
    if isinstance(d, str):
        return d
    if isinstance(d, datetime):
        return d.strftime("%Y-%m-%d")
    if isinstance(d, date):
        return d.strftime("%Y-%m-%d")
    raise TypeError(f"Esperado date/datetime/str, recebi {type(d)}")


class MetricsDB:

    def __init__(self, db_path=None):
        self.db_path = db_path or DB_FILE
        self._init_db()

    def _init_db(self):
        """Cria tabelas e aplica migrações de schema se necessário."""
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS keyword_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_name TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    account_name TEXT,
                    campaign_name TEXT,
                    keyword_text TEXT NOT NULL,
                    keyword_text_lower TEXT NOT NULL,
                    match_type TEXT,
                    average_cpc REAL,
                    clicks INTEGER,
                    impressions INTEGER,
                    cost REAL,
                    conversions REAL,
                    cost_per_conversion REAL,
                    search_impression_share REAL,
                    collection_date TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Migrações idempotentes
            self._migrate_add_is_truncated(conn)
            self._migrate_v2_periods(conn)
            self._migrate_v3_ad_group(conn)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS alert_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_name TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    keyword_text TEXT NOT NULL,
                    metric_name TEXT NOT NULL,
                    previous_value REAL,
                    current_value REAL,
                    variation_pct REAL,
                    comparison_period TEXT,
                    alert_date TEXT NOT NULL,
                    sent_to_chat INTEGER DEFAULT 0
                )
            """)
            conn.commit()

    def _migrate_add_is_truncated(self, conn):
        """Adiciona coluna is_truncated se ainda não existir (legacy)."""
        cols = {r[1] for r in conn.execute("PRAGMA table_info(keyword_metrics)")}
        if "is_truncated" not in cols:
            conn.execute("ALTER TABLE keyword_metrics ADD COLUMN is_truncated INTEGER DEFAULT 0")

    def _migrate_v2_periods(self, conn):
        """
        Migração v2: introduz `period_start` / `period_end` e troca o índice único
        para incluir `match_type` e `period_end`.

        Antes: idx_dedup = (client_name, customer_id, keyword_text_lower, campaign_name, collection_date)
               → descartava match_types via INSERT OR REPLACE
        Depois: idx_dedup = (client_name, customer_id, keyword_text_lower, campaign_name, match_type, period_end)
               → preserva todos os match_types e usa janela de dados real

        Backfill: para rows antigas, period_end = collection_date - 1 dia,
        period_start = collection_date - 7 dias (assume que LAST_7_DAYS foi usado).
        """
        cols = {r[1] for r in conn.execute("PRAGMA table_info(keyword_metrics)")}
        already_migrated = "period_end" in cols and "period_start" in cols

        if not already_migrated:
            if "period_start" not in cols:
                conn.execute("ALTER TABLE keyword_metrics ADD COLUMN period_start TEXT")
            if "period_end" not in cols:
                conn.execute("ALTER TABLE keyword_metrics ADD COLUMN period_end TEXT")

            # Backfill: assume que coletas legadas usaram LAST_7_DAYS no dia da coleta.
            # period_end = collection_date - 1 (último dia fechado)
            # period_start = collection_date - 7 (6 dias antes do period_end)
            conn.execute("""
                UPDATE keyword_metrics
                SET period_end   = date(collection_date, '-1 day'),
                    period_start = date(collection_date, '-7 day')
                WHERE period_end IS NULL OR period_start IS NULL
            """)

        # Drop dos índices antigos (idempotente). Inclui o nome legado idx_metrics_dedup
        # que apareceu em uma versão intermediária do schema.
        conn.execute("DROP INDEX IF EXISTS idx_dedup")
        conn.execute("DROP INDEX IF EXISTS idx_metrics_dedup")
        conn.execute("DROP INDEX IF EXISTS idx_keyword_date")

        # Novo índice único contemplando match_type + janela de dados.
        # Em DBs com duplicatas legadas isso pode falhar — nesse caso seguimos
        # sem o índice (mesmo comportamento defensivo da versão anterior).
        try:
            conn.execute("""
                CREATE UNIQUE INDEX idx_dedup ON keyword_metrics (
                    client_name, customer_id, keyword_text_lower, campaign_name,
                    match_type, period_end
                )
            """)
        except (sqlite3.OperationalError, sqlite3.IntegrityError) as e:
            logger.warning(
                f"Não foi possível criar idx_dedup com match_type/period_end: {e}. "
                "Pode haver duplicatas legadas — investigue manualmente."
            )

        # Índice de leitura para análise temporal
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_keyword_period ON keyword_metrics (
                client_name, keyword_text_lower, period_end
            )
        """)

    def _migrate_v3_ad_group(self, conn):
        """
        Migração v3: introduz `ad_group_name` e `ad_group_id` e amplia o índice
        único para incluir `ad_group_id` + `keyword_text` (case-sensitive).

        Bugs cobertos:
        - Mesma keyword (mesmo case) em ad_groups distintos da mesma campanha
          colidiam (sem ad_group_id no índice).
        - Duas keywords no mesmo ad_group com casing diferente do texto
          (ex.: "BrandX" e "brandx" ambas EXACT no mesmo ad_group) também
          colidiam porque o índice usava `keyword_text_lower`. No Google Ads
          são duas entidades distintas — preservamos ambas usando o
          `keyword_text` original (case-sensitive) no índice.

        Antes: idx_dedup = (client, customer, kw_lower, campaign, match_type, period_end)
        Depois: idx_dedup = (client, customer, keyword_text, campaign, match_type,
                             ad_group_id, period_end)

        `keyword_text_lower` continua sendo a chave de busca usada por
        `_get_metrics_for_period` (que soma todas as variações de case).

        Backfill: linhas legacy ficam com ad_group_name/id NULL. Para evitar
        soma duplicada na janela atual (legacy NULL + nova com id), apaga
        legacy SÓ da janela atual antes de recriar o índice.
        """
        cols = {r[1] for r in conn.execute("PRAGMA table_info(keyword_metrics)")}
        if "ad_group_name" not in cols:
            conn.execute("ALTER TABLE keyword_metrics ADD COLUMN ad_group_name TEXT")
        if "ad_group_id" not in cols:
            conn.execute("ALTER TABLE keyword_metrics ADD COLUMN ad_group_id TEXT")

        # Apaga legacy só da janela atual (period_end = ontem) para evitar
        # soma duplicada quando a nova coleta entrar com ad_group preenchido.
        # LAST_7_DAYS no Google Ads = 7 dias antes da execução, não inclui hoje.
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        conn.execute(
            "DELETE FROM keyword_metrics "
            "WHERE period_end = ? AND ad_group_name IS NULL",
            (yesterday,)
        )

        # Recria idx_dedup com keyword_text (case-sensitive) + ad_group_id
        conn.execute("DROP INDEX IF EXISTS idx_dedup")
        try:
            conn.execute("""
                CREATE UNIQUE INDEX idx_dedup ON keyword_metrics (
                    client_name, customer_id, keyword_text, campaign_name,
                    match_type, ad_group_id, period_end
                )
            """)
        except (sqlite3.OperationalError, sqlite3.IntegrityError) as e:
            logger.warning(
                f"Não foi possível criar idx_dedup v3 (kw_text + ad_group_id): {e}. "
                "Pode haver duplicatas legadas — investigue manualmente."
            )

    def _connect(self):
        return sqlite3.connect(self.db_path)

    def save_metrics(self, metrics_list, client_name, period_start, period_end):
        """
        Salva lista de métricas para uma janela de dados específica.

        Args:
            metrics_list: lista de dicts vindos da API (campaign_name, keyword_text,
                match_type, clicks, cost, ...).
            client_name: nome do cliente (chave de agregação).
            period_start: primeiro dia da janela (date, datetime ou "YYYY-MM-DD").
            period_end: último dia da janela (inclusive).

        Deduplicação: rows com mesmo (client, customer, keyword, campaign, match_type,
        period_end) são substituídas. Match types diferentes coexistem.
        """
        period_start = _to_iso(period_start)
        period_end = _to_iso(period_end)
        collection_date = datetime.now().strftime("%Y-%m-%d")
        inserted = 0

        with self._connect() as conn:
            for m in metrics_list:
                try:
                    conn.execute("""
                        INSERT OR REPLACE INTO keyword_metrics (
                            client_name, customer_id, account_name,
                            campaign_name, ad_group_name, ad_group_id,
                            keyword_text, keyword_text_lower,
                            match_type, average_cpc,
                            clicks, impressions, cost,
                            conversions, cost_per_conversion, search_impression_share,
                            is_truncated, collection_date,
                            period_start, period_end
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        client_name,
                        m.get("customer_id"),
                        m.get("account_name", ""),
                        m.get("campaign_name", ""),
                        m.get("ad_group_name", ""),
                        m.get("ad_group_id", ""),
                        m.get("keyword_text"),
                        m.get("keyword_text", "").lower(),
                        m.get("match_type", ""),
                        m.get("average_cpc"),
                        m.get("clicks"),
                        m.get("impressions"),
                        m.get("cost"),
                        m.get("conversions"),
                        m.get("cost_per_conversion"),
                        m.get("search_impression_share"),
                        1 if m.get("is_truncated") else 0,
                        collection_date,
                        period_start,
                        period_end,
                    ))
                    inserted += 1
                except sqlite3.Error as e:
                    logger.warning(f"Erro ao inserir métrica para '{m.get('keyword_text')}': {e}")
            conn.commit()

        print(
            f"  ✅ {inserted} registros salvos no banco "
            f"(period: {period_start} → {period_end})",
            file=sys.stderr,
        )

    def cleanup_old_data(self, days=90):
        """Remove dados de métricas mais antigos que o número de dias especificado.

        Critério: `collection_date` (data do run do monitor). Rows cujo run é mais
        antigo que `days` são apagadas, independente da janela `period_end`.
        """
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM keyword_metrics WHERE collection_date < ?",
                (cutoff,)
            )
            deleted = cursor.rowcount
            conn.commit()
        if deleted > 0:
            print(f"  🗑️  {deleted} registros antigos removidos (>{days} dias)", file=sys.stderr)
        return deleted

    def _get_metrics_for_period(self, client_name, keyword_text_lower, target_period_end):
        """Agrega métricas (SUM nos aditivos, IS ponderado) para uma janela específica.

        Soma todas as rows com `period_end = target_period_end` para a (client, keyword),
        agregando match_types e campanhas distintas em uma única linha.
        """
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("""
                SELECT
                    CASE WHEN SUM(clicks) > 0 THEN SUM(cost)/SUM(clicks) ELSE 0 END as average_cpc,
                    SUM(clicks) as clicks,
                    SUM(impressions) as impressions,
                    SUM(cost) as cost,
                    SUM(conversions) as conversions,
                    CASE WHEN SUM(conversions) > 0
                         THEN SUM(cost) / SUM(conversions)
                         ELSE 0 END as cost_per_conversion,
                    CASE WHEN SUM(impressions / NULLIF(
                        CASE WHEN COALESCE(is_truncated, 0) = 1
                                  OR (search_impression_share > 0 AND search_impression_share <= 9.99)
                             THEN 5.0
                             ELSE search_impression_share
                        END / 100.0, 0)) > 0
                         THEN (SUM(impressions) / SUM(impressions / NULLIF(
                            CASE WHEN COALESCE(is_truncated, 0) = 1
                                      OR (search_impression_share > 0 AND search_impression_share <= 9.99)
                                 THEN 5.0
                                 ELSE search_impression_share
                            END / 100.0, 0))) * 100.0
                         ELSE 0 END as search_impression_share,
                    COUNT(*) as record_count,
                    MIN(period_start) as period_start,
                    MAX(period_end) as period_end
                FROM keyword_metrics
                WHERE client_name = ?
                  AND keyword_text_lower = ?
                  AND period_end = ?
            """, (client_name, keyword_text_lower, target_period_end))
            row = cursor.fetchone()
            if row and row["record_count"] > 0 and row["average_cpc"] is not None:
                return dict(row)
            return None

    def _get_max_period_end(self, client_name, keyword_text_lower, max_period_end_allowed=None):
        """Retorna o `period_end` mais recente (opcionalmente limitado por um teto)."""
        with self._connect() as conn:
            query = (
                "SELECT MAX(period_end) as max_pe FROM keyword_metrics "
                "WHERE client_name = ? AND keyword_text_lower = ? "
                "AND period_end IS NOT NULL"
            )
            params = [client_name, keyword_text_lower]
            if max_period_end_allowed:
                query += " AND period_end <= ?"
                params.append(max_period_end_allowed)
            cursor = conn.execute(query, params)
            row = cursor.fetchone()
            return row[0] if row and row[0] else None

    def get_current_metrics(self, client_name, keyword_text_lower):
        """Métricas da janela mais recente disponível para a keyword."""
        target_pe = self._get_max_period_end(client_name, keyword_text_lower)
        if not target_pe:
            return None
        return self._get_metrics_for_period(client_name, keyword_text_lower, target_pe)

    def get_previous_7d_metrics(self, client_name, keyword_text_lower):
        """Métricas da janela imediatamente anterior (7 dias antes da janela atual).

        Comparação correta: se atual cobre [D-6, D], anterior cobre [D-13, D-7].
        Busca exata por `period_end = current_period_end - 7 dias`. Se não houver row
        para essa janela exata (ex.: dados legados antes da migração v2), faz fallback
        para "janela mais recente com period_end <= target" — comportamento legado que
        pode introduzir gap, mas degrada graciosamente em DBs antigos.
        """
        current_pe = self._get_max_period_end(client_name, keyword_text_lower)
        if not current_pe:
            return None
        target_pe = (
            datetime.strptime(current_pe, "%Y-%m-%d") - timedelta(days=7)
        ).strftime("%Y-%m-%d")
        # Tentativa exata
        metrics = self._get_metrics_for_period(client_name, keyword_text_lower, target_pe)
        if metrics:
            return metrics
        # Fallback para dados legados
        fallback_pe = self._get_max_period_end(
            client_name, keyword_text_lower, max_period_end_allowed=target_pe
        )
        if not fallback_pe:
            return None
        return self._get_metrics_for_period(client_name, keyword_text_lower, fallback_pe)

    def get_all_keywords_for_client(self, client_name):
        """Lista todas as keywords já registradas para um cliente."""
        with self._connect() as conn:
            cursor = conn.execute("""
                SELECT DISTINCT keyword_text_lower, keyword_text
                FROM keyword_metrics
                WHERE client_name = ?
                ORDER BY keyword_text_lower
            """, (client_name,))
            return [(row[0], row[1]) for row in cursor.fetchall()]

    def log_alert(self, client_name, customer_id, keyword_text, metric_name,
                  previous_value, current_value, variation_pct,
                  comparison_period="7d", sent=False):
        """Registra alerta no log."""
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO alert_log (
                    client_name, customer_id, keyword_text, metric_name,
                    previous_value, current_value, variation_pct,
                    comparison_period, alert_date, sent_to_chat
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                client_name, customer_id, keyword_text, metric_name,
                previous_value, current_value, variation_pct,
                comparison_period,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                1 if sent else 0
            ))
            conn.commit()
