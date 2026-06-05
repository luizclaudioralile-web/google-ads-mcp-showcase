"""Vercel deployment helper for HTML dashboards.

Deploys a single-page HTML file as a Vercel project and returns
the production URL.  Requires VERCEL_TOKEN in the environment (or .env).
"""
from __future__ import annotations

import base64
import os
import re
import unicodedata

__all__ = ["deploy_to_vercel", "_slugify"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _slugify(text: str, max_len: int = 20) -> str:
    """Converte nome em slug URL-safe."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^\w\s-]", "", text.lower())
    text = re.sub(r"[\s_]+", "-", text).strip("-")
    return text[:max_len].rstrip("-")


# ---------------------------------------------------------------------------
# Deploy
# ---------------------------------------------------------------------------

def deploy_to_vercel(
    html_path: str,
    client_name: str,
    period_label: str,
    report_type: str = "cpc",
) -> str:
    """Faz deploy do dashboard no Vercel. Retorna URL de producao."""
    import requests
    import time
    from dotenv import load_dotenv
    load_dotenv()

    token = os.environ.get("VERCEL_TOKEN")
    if not token:
        raise EnvironmentError(
            "VERCEL_TOKEN nao encontrado.\n"
            "Configure: 1. https://vercel.com/account/tokens\n"
            "           2. Crie token 'brandguard-reports'\n"
            "           3. Adicione VERCEL_TOKEN=<token> no .env"
        )

    slug = _slugify(client_name)
    project_name = "report-{}-{}-{}".format(report_type, slug, period_label)

    with open(html_path, "rb") as f:
        html_b64 = base64.b64encode(f.read()).decode()

    payload = {
        "name": project_name,
        "files": [{"file": "index.html", "data": html_b64, "encoding": "base64"}],
        "projectSettings": {"framework": None},
        "target": "production",
    }

    r = requests.post(
        "https://api.vercel.com/v13/deployments",
        headers={
            "Authorization": "Bearer {}".format(token),
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=60,
    )
    r.raise_for_status()
    resp = r.json()
    dpl_id = resp.get("id")
    dpl_url = resp.get("url", "")

    if dpl_id:
        for _ in range(12):
            time.sleep(5)
            check = requests.get(
                "https://api.vercel.com/v13/deployments/{}".format(dpl_id),
                headers={"Authorization": "Bearer {}".format(token)},
                timeout=30,
            )
            data = check.json()
            if data.get("readyState") in ("READY", "ERROR", "CANCELED"):
                dpl_url = data.get("url", dpl_url)
                aliases = data.get("alias", [])
                for alias in aliases:
                    if project_name in alias and "projects.vercel.app" not in alias:
                        return "https://{}".format(alias)
                if aliases:
                    return "https://{}".format(aliases[0])
                break

    return "https://{}".format(dpl_url) if dpl_url else "https://{}.vercel.app".format(project_name)
