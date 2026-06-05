"""
Leitor de clientes a partir do CSV de contas.
Parse keywords multiline e mapeia nomes de contas para IDs/MCCs descobertos via API.

NOTA (showcase público): o ACCOUNT_MAP abaixo é um EXEMPLO SINTÉTICO. No uso real,
ele mapeia o nome de cada cliente (lido do CSV) para os customer_ids/MCC descobertos
via Google Ads API. Dados reais de clientes foram removidos por confidencialidade.
"""
import csv
import os
import logging

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_FILE = os.path.join(BASE_DIR, "accounts.csv")

# Mapeamento nome do CSV -> IDs/MCCs (no uso real, descoberto via API).
# Exemplo sintético — substitua pelos seus clientes/contas.
ACCOUNT_MAP = {
    "Example Client A": {
        "accounts": [{"customer_id": "1111111111", "name": "Example Client A"}],
    },
    "Example Client B (MCC)": {
        "mcc_id": "2222222222",
        "monitor_all_accounts_in_mcc": True,
        "exclude_accounts": ["3333333333"],
    },
    "Example Client C": {
        "accounts": [
            {"customer_id": "4444444444", "name": "Example C - Brand"},
            {"customer_id": "5555555555", "name": "Example C - Generic"},
        ],
    },
}


def _parse_keywords(cell_value):
    """Parse keywords de uma célula CSV (podem ser multiline, separadas por \\n)."""
    if not cell_value or not cell_value.strip():
        return []
    # Split por newline, remove espaços e linhas vazias
    keywords = [kw.strip().lower() for kw in cell_value.strip().split("\n")]
    return [kw for kw in keywords if kw]


def load_clients_from_csv(csv_path=None):
    """
    Lê o CSV de contas e retorna lista de clientes com keyword groups.

    Returns:
        Lista de dicts:
        {
            "client_name": str,
            "account_name": str,
            "keywords_puras": [str],
            "keywords_compostas": [str],
        }
    """
    path = csv_path or CSV_FILE

    if not os.path.exists(path):
        logger.error(f"Arquivo CSV não encontrado: {path}")
        return []

    clients = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                client_name = (row.get("Cliente") or "").strip()
                if not client_name:
                    continue

                account_name = (row.get("Nome da conta") or "").strip()
                puras = _parse_keywords(row.get("Palavra-chave pura", ""))
                compostas = _parse_keywords(row.get("Palavra-chave compostas", ""))

                clients.append({
                    "client_name": client_name,
                    "account_name": account_name,
                    "keywords_puras": puras,
                    "keywords_compostas": compostas,
                })
    except Exception as e:
        logger.error(f"Erro ao ler CSV: {e}")

    return clients


def get_clients_from_csv(csv_path=None, google_ads_yaml=None):
    """
    Retorna clientes do CSV enriquecidos com IDs/MCCs do ACCOUNT_MAP.
    Cada cliente inclui keyword_groups com puras e compostas.

    Returns:
        Lista de dicts compatíveis com o monitor:
        {
            "client_name": str,
            "mcc_id": str or None,
            "monitor_all_accounts_in_mcc": bool,
            "accounts": [{"customer_id": str, "name": str}],
            "exclude_accounts": [str],
            "keywords": [str],  # todas as keywords (puras + compostas) para coleta
            "keyword_groups": {"puras": [str], "compostas": [str]},
            "google_ads_yaml": str,
        }
    """
    yaml_path = google_ads_yaml or os.path.join(BASE_DIR, "google-ads.yaml")
    csv_clients = load_clients_from_csv(csv_path)
    result = []

    for csv_client in csv_clients:
        name = csv_client["client_name"]
        mapping = ACCOUNT_MAP.get(name, {})

        if not mapping:
            logger.warning(f"Cliente '{name}' não tem mapeamento de conta/MCC. Ignorando.")
            continue

        all_keywords = csv_client["keywords_puras"] + csv_client["keywords_compostas"]

        result.append({
            "client_name": name,
            "mcc_id": mapping.get("mcc_id"),
            "monitor_all_accounts_in_mcc": mapping.get("monitor_all_accounts_in_mcc", False),
            "accounts": mapping.get("accounts", []),
            "exclude_accounts": mapping.get("exclude_accounts", []),
            "keywords": all_keywords if all_keywords else [],
            "keyword_groups": {
                "puras": csv_client["keywords_puras"],
                "compostas": csv_client["keywords_compostas"],
            },
            "google_ads_yaml": yaml_path,
        })

    return result
