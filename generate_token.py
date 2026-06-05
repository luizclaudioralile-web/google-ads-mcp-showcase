"""
Gera um novo refresh_token para um e-mail Google Ads.
Uso: python generate_token.py
"""
import yaml
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Credenciais do tipo Desktop app (OAuth 2.0 para instalados).
# Desktop apps não exigem redirect URI cadastrado — aceitam qualquer porta localhost.
# NÃO use as credenciais Web app do google-ads.yaml aqui; elas causam redirect_uri_mismatch.
client_id = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "YOUR_CLIENT_ID.apps.googleusercontent.com")
client_secret = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "YOUR_CLIENT_SECRET")

from google_auth_oauthlib.flow import InstalledAppFlow

client_config = {
    "installed": {
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uris": ["http://localhost"],
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
}

flow = InstalledAppFlow.from_client_config(
    client_config,
    scopes=["https://www.googleapis.com/auth/adwords"],
)

# Necessário para permitir redirect via http://localhost (sem HTTPS) — seguro em ambiente local
os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

flow.redirect_uri = "http://localhost"
auth_url, _ = flow.authorization_url(prompt="consent", access_type="offline")

print("\n=== PASSO 1 — Abra este URL no browser com a conta desejada ===\n")
print(auth_url)
print("\n=== PASSO 2 — Após autorizar, o browser vai tentar abrir localhost e mostrar erro ===")
print("Isso é esperado (ERR_CONNECTION_REFUSED). Copie o URL COMPLETO da barra de endereços e cole abaixo.\n")

redirect_url = input("URL completo da barra de endereços: ").strip()

from urllib.parse import urlparse, parse_qs
code = parse_qs(urlparse(redirect_url).query).get("code", [None])[0]
if not code:
    print("\nErro: parâmetro 'code' não encontrado na URL. Verifique se copiou o URL completo.")
    raise SystemExit(1)

flow.fetch_token(code=code)
credentials = flow.credentials

print("\n=== NOVO REFRESH TOKEN ===")
print(credentials.refresh_token)
print("==========================\n")
print("Copie o token acima e cole no novo google-ads-googleads.yaml")
