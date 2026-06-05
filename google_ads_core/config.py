"""
Configuração centralizada do sistema.
Carrega settings do accounts_config.json com cache em memória.
Suporta clients com MCCs (monitorar todas as contas) ou contas individuais.
"""
import json
import os

# BASE_DIR aponta para a raiz do projeto (pasta ads-mcp-server/), onde o código vive.
# Quando instalado via uvx ou pip, BASE_DIR cai no diretório do pacote (cache do uv,
# site-packages etc). Por isso, todos os paths abaixo aceitam override por env var:
#   - ADS_CONFIG_FILE: caminho absoluto para accounts_config.json
#   - ADS_DB_PATH:     caminho absoluto para metrics_history.db (per-user)
#   - ADS_YAML_DIR:    pasta onde estão os google-ads*.yaml
# Sem env vars, comportamento legado é preservado (paths relativos a BASE_DIR).
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CONFIG_FILE = os.environ.get("ADS_CONFIG_FILE") or os.path.join(BASE_DIR, "accounts_config.json")
DB_FILE = os.environ.get("ADS_DB_PATH") or os.path.join(BASE_DIR, "metrics_history.db")
YAML_DIR = os.environ.get("ADS_YAML_DIR") or BASE_DIR
GOOGLE_ADS_YAML = os.path.join(YAML_DIR, "google-ads.yaml")

_config_cache = None


def load_config(force_reload=False):
    """Carrega configuração do accounts_config.json com cache."""
    global _config_cache
    if _config_cache is not None and not force_reload:
        return _config_cache
    if not os.path.exists(CONFIG_FILE):
        raise FileNotFoundError(
            f"Arquivo de configuração não encontrado: {CONFIG_FILE}\n"
            "Copie accounts_config.example.json para accounts_config.json e preencha."
        )
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        _config_cache = json.load(f)
    return _config_cache


def get_thresholds():
    """Retorna os thresholds de alerta."""
    config = load_config()
    defaults = {
        "cpc_variation_pct": 20,
        "impression_share_variation_pct": 15,
        "cost_per_conversion_variation_pct": 20,
    }
    stored = config.get("alert_thresholds", {})
    result = {**defaults, **stored}
    # IS threshold foi atualizado de 10% para 15%. Garante o mínimo caso
    # accounts_config.json ainda tenha o valor antigo.
    if result["impression_share_variation_pct"] < 15:
        result["impression_share_variation_pct"] = 15
    return result


def get_clients():
    """
    Retorna lista de clientes para monitorar.
    Cada cliente tem:
      - client_name
      - mcc_id (se houver)
      - monitor_all_accounts_in_mcc (bool)
      - accounts (lista de {customer_id, name})
      - exclude_accounts (lista de IDs para excluir)
      - keywords (lista de strings, case insensitive)
      - google_ads_yaml (path)
    """
    config = load_config()
    clients = []
    for profile in config.get("profiles", []):
        yaml_path = os.path.join(YAML_DIR, profile.get("google_ads_yaml", "google-ads.yaml"))
        for client in profile.get("clients", []):
            clients.append({
                "client_name": client["client_name"],
                "mcc_id": client.get("mcc_id"),
                "monitor_all_accounts_in_mcc": client.get("monitor_all_accounts_in_mcc", False),
                "accounts": client.get("accounts", []),
                "exclude_accounts": client.get("exclude_accounts", []),
                "keywords": [kw.lower() for kw in client.get("keywords", [])],
                "google_ads_yaml": yaml_path,
                "logo_url": client.get("logo_url"),
                "client_color": client.get("client_color"),
            })
    return clients


def get_webhook_url():
    """Retorna URL do webhook do Google Chat."""
    config = load_config()
    return config.get("google_chat_webhook_url", "")


def get_configured_account_ids():
    """Retorna set de customer_ids de todas as contas configuradas em accounts_config.json."""
    ids = set()
    for client in get_clients():
        for acc in client.get("accounts", []):
            ids.add(acc["customer_id"])
    return ids


def get_configured_mcc_ids():
    """Retorna set de MCC IDs configurados em accounts_config.json."""
    mccs = set()
    for client in get_clients():
        if client.get("mcc_id"):
            mccs.add(client["mcc_id"])
    return mccs


def get_yaml_for_mcc(mcc_id):
    """Retorna o yaml_path configurado para um dado MCC ID, ou None para o default."""
    for client in get_clients():
        if client.get("mcc_id") == mcc_id:
            return client["google_ads_yaml"]
    return None


def get_yaml_for_customer_id(customer_id):
    """Retorna o yaml_path configurado para um dado customer_id, ou None para o default."""
    config = load_config()
    for profile in config.get("profiles", []):
        yaml_path = os.path.join(YAML_DIR, profile.get("google_ads_yaml", "google-ads.yaml"))
        for client in profile.get("clients", []):
            for acc in client.get("accounts", []):
                if acc["customer_id"] == customer_id:
                    return yaml_path
    return None


def get_pipefy_config():
    """Retorna configuração do Pipefy, ou {} se não configurado."""
    config = load_config()
    return config.get("pipefy", {})


def get_clients_with_groups():
    """
    Retorna clientes com keyword_groups (puras/compostas) do accounts_config.json.
    """
    config = load_config()
    result = []
    for profile in config.get("profiles", []):
        yaml_path = os.path.join(YAML_DIR, profile.get("google_ads_yaml", "google-ads.yaml"))
        for client in profile.get("clients", []):
            groups = client.get("keyword_groups", {})
            puras = [kw.lower() for kw in groups.get("puras", [])]
            compostas = [kw.lower() for kw in groups.get("compostas", [])]
            # fallback: sem keyword_groups, usa keywords flat como puras
            if not puras and not compostas:
                puras = [kw.lower() for kw in client.get("keywords", [])]
            all_keywords = list(dict.fromkeys(puras + compostas))
            result.append({
                "client_name": client["client_name"],
                "mcc_id": client.get("mcc_id"),
                "monitor_all_accounts_in_mcc": client.get("monitor_all_accounts_in_mcc", False),
                "accounts": client.get("accounts", []),
                "exclude_accounts": client.get("exclude_accounts", []),
                "keywords": all_keywords,
                "keyword_groups": {"puras": puras, "compostas": compostas},
                "google_ads_yaml": yaml_path,
                "logo_url": client.get("logo_url"),
                "client_color": client.get("client_color"),
            })
    return result
