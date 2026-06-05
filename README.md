# Google Ads MCP & Analytics Toolkit

Internal tooling for **Google Ads performance analysis, monitoring, and reporting at scale** (100+ accounts), built in Python and integrated with AI assistants through the **Model Context Protocol (MCP)**.

> **Confidentiality note.** This is a sanitized **portfolio showcase** of tooling I built at work. All client data has been removed: account maps are empty/synthetic, fixtures use placeholder brands (`Example Co`, `BrandX`), customer IDs are fake, and no credentials or tokens are included. Configuration files ship as `*.example` templates. This repository is shared to demonstrate engineering and analytics work, not for production use.

---

## What it does

A connected set of tools that turn raw Google Ads data into decisions and remove manual analytical work:

- **MCP server** exposing Google Ads tools to AI assistants (Claude), with correct server-side aggregation and rate-limit handling.
- **Weekly monitor** that watches ~100+ accounts and alerts on metric deterioration (CPC, Impression Share, Cost/Conversion) via Google Chat and Pipefy.
- **CPC variation analysis** — an 11-step root-cause procedure (inflection detection, configuration audit, Search/PMax cannibalization) producing Word reports and interactive dashboards.
- **Dashboard generator** — spec-driven HTML dashboards (Chart.js) with automated Vercel deployment.
- **Branded vs. generic ("shield") analysis** — investment-share, match-type, concentration, and PMax-dilution tables.

## Architecture

```
                          ┌─────────────────────┐
   Claude (AI assistant)  │   MCP Server         │
   ───────────────────►   │   (FastMCP)          │
                          │   8 Google Ads tools │
                          └──────────┬──────────┘
                                     │
                          ┌──────────▼──────────┐      ┌──────────────────┐
                          │ google_ads_core      │◄────►│  Google Ads API   │
                          │ client · db · config │      │  (GAQL)           │
                          └──────────┬──────────┘      └──────────────────┘
                                     │
        ┌────────────────────────────┼────────────────────────────┐
        ▼                            ▼                            ▼
 ┌─────────────┐            ┌─────────────────┐          ┌──────────────────┐
 │ Weekly       │            │ Analysis &      │          │ Dashboard         │
 │ Monitor      │            │ Reporting       │          │ Generator         │
 │ (SQLite +    │            │ (CPC / shield,  │          │ (Jinja2 +         │
 │ Chat/Pipefy) │            │ python-docx)    │          │ Chart.js → Vercel)│
 └─────────────┘            └─────────────────┘          └──────────────────┘
```

## Components

| Path | What it is |
|------|-----------|
| `mcp_server/` | FastMCP server + 8 Google Ads tools (`tools_ads.py`) |
| `google_ads_core/` | API client (auth, retry/backoff, IS handling), SQLite store with composite-index dedup, config loader |
| `monitor/` | Weekly collector, variation analyzer, Google Chat + Pipefy notifiers, scheduler |
| `dashboard_generator.py` | Spec-driven HTML dashboard renderer |
| `vercel_deploy.py` | Dashboard deployment to Vercel |
| `cpc_report_generator.py`, `report_generator.py` | Word (.docx) report builders |
| `skills/` | Documented analysis procedures (CPC analysis, dashboard, shield analysis) |

## Tech stack

Python · FastMCP · Google Ads API (GAQL) · SQLite · BigQuery · Jinja2 · Chart.js · python-docx · proto-plus · Vercel · GitHub Actions

## Engineering highlights (anonymized)

- Monitored **~113 accounts** weekly, removing **~4 hours/day** of manual operational work.
- **Up to 70%** reduction in institutional CPC in strategic accounts via cannibalization and bidding diagnostics.
- **80%+** reduction in the time to produce technical analyses (spec-driven dashboards).
- A companion ETL pipeline (not included here) lands keyword×day data in BigQuery for **141/149 accounts**.
- Correct, defensible metrics: weighted Impression Share, truncated-IS handling, exponential-backoff rate limiting, case-sensitive dedup to prevent click loss.

## Setup

```bash
pip install -r requirements.txt

# Configuration (templates — fill with your own values)
cp accounts_config.example.json accounts_config.json
cp google-ads.example.yaml google-ads.yaml

# Generate an OAuth refresh token (reads client id/secret from env)
export GOOGLE_OAUTH_CLIENT_ID=...; export GOOGLE_OAUTH_CLIENT_SECRET=...
python generate_token.py
```

Credentials and real config never live in the repo (see `.gitignore`).

## License

Shared for portfolio review. Not licensed for production/commercial reuse.
