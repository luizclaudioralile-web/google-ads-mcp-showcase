"""
Monitor principal — orquestra coleta, análise agrupada e notificação.
Envia relatório semanal com médias de grupo (Puras/Compostas) para Google Chat.

Uso:
    python monitor/monitor.py              # Execução normal
    python monitor/monitor.py --dry-run    # Simula sem enviar ao Google Chat
    python monitor/monitor.py --test-chat  # Envia mensagem de teste no Google Chat
    python monitor/monitor.py --list       # Lista clientes configurados
    python monitor/monitor.py --collect-only  # Apenas coleta (sem análise/alerta)
"""
import sys
import os
import time
import argparse
from datetime import datetime, date, timedelta

_DIR = os.path.dirname(os.path.abspath(__file__))
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

# Fix Windows console encoding para suportar emojis
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

from google_ads_core.config import get_clients_with_groups, get_thresholds, get_webhook_url
from google_ads_core.google_ads_client import GoogleAdsAPI
from google_ads_core.database import MetricsDB
from analyzer import analyze_client_grouped
from notifier import GoogleChatNotifier
from pipefy_notifier import PipefyNotifier, PIPEFY_ALERT_METRICS
from positive_alerts_exporter import export_positive_alerts


def print_header():
    print("\n" + "=" * 60)
    print("  📊 MONITOR DE CPC — Google Ads")
    print(f"  🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60 + "\n")


def cmd_list_clients():
    """Lista clientes configurados com grupos de keywords."""
    print_header()
    clients = get_clients_with_groups()
    if not clients:
        print("❌ Nenhum cliente configurado.")
        return

    print(f"📋 {len(clients)} cliente(s) configurado(s):\n")
    for c in clients:
        groups = c.get("keyword_groups", {})
        puras = groups.get("puras", [])
        compostas = groups.get("compostas", [])
        mcc_info = f" (MCC: {c['mcc_id']})" if c.get("mcc_id") else ""
        monitor_all = " [todas as contas do MCC]" if c.get("monitor_all_accounts_in_mcc") else ""
        print(f"  • {c['client_name']}{mcc_info}{monitor_all}")
        if c.get("accounts"):
            for acc in c["accounts"]:
                print(f"      Conta: {acc.get('name', acc['customer_id'])} [{acc['customer_id']}]")
        print(f"    🔵 Puras ({len(puras)}): {', '.join(puras[:5])}{'...' if len(puras) > 5 else ''}" if puras else "    🔵 Puras: nenhuma")
        print(f"    🟠 Compostas ({len(compostas)}): {', '.join(compostas[:5])}{'...' if len(compostas) > 5 else ''}" if compostas else "    🟠 Compostas: nenhuma")
        print()


def cmd_test_chat():
    """Envia mensagem de teste no Google Chat."""
    print_header()
    print("📤 Enviando mensagem de teste para Google Chat...\n")
    notifier = GoogleChatNotifier()
    if notifier.send_test_message():
        print("✅ Mensagem enviada com sucesso! Verifique o Google Chat.")
    else:
        print("❌ Falha ao enviar. Verifique o webhook em accounts_config.json.")


def cmd_test_pipefy():
    """Testa conexão com a API do Pipefy."""
    print_header()
    print("📋 Testando conexão com Pipefy...\n")
    pn = PipefyNotifier()
    if pn.test_connection():
        print("\n✅ Conexão com Pipefy OK!")
        print(f"  Pipe ID: {pn.pipe_id}")
        print(f"  Clientes mapeados: {len(pn.client_campaign_records)}")
    else:
        print("\n❌ Falha na conexão. Verifique api_token em accounts_config.json.")


def resolve_accounts_for_client(client, api, mcc_cache=None):
    """
    Resolve quais contas (customer_id) devem ser monitoradas para um cliente.
    """
    if mcc_cache is None:
        mcc_cache = {}

    mcc_id = client.get("mcc_id")

    if client.get("monitor_all_accounts_in_mcc") and mcc_id:
        if mcc_id not in mcc_cache:
            print(f"  🔍 Descobrindo contas dentro do MCC {mcc_id}...")
            mcc_cache[mcc_id] = api.list_accounts_in_mcc(mcc_id)
            print(f"  📋 {len(mcc_cache[mcc_id])} conta(s) encontrada(s) no MCC")
        else:
            print(f"  📋 Usando cache do MCC {mcc_id} ({len(mcc_cache[mcc_id])} contas)")

        exclude = set(client.get("exclude_accounts", []))
        return [
            {"customer_id": a["customer_id"], "name": a["name"], "mcc_id": mcc_id}
            for a in mcc_cache[mcc_id]
            if a["customer_id"] not in exclude
        ]

    # Contas explícitas
    result = []
    for acc in client.get("accounts", []):
        result.append({
            "customer_id": acc["customer_id"],
            "name": acc.get("name", acc["customer_id"]),
            "mcc_id": mcc_id
        })
    return result


def cmd_run(dry_run=False, collect_only=False):
    """Execução principal do monitor."""
    print_header()

    if dry_run:
        print("🔸 MODO DRY-RUN — Nenhuma mensagem será enviada ao Google Chat\n")
    if collect_only:
        print("🔸 MODO COLLECT-ONLY — Apenas coleta, sem análise\n")

    # 1. Carregar configuração do CSV
    clients = get_clients_with_groups()
    thresholds = get_thresholds()

    if not clients:
        print("❌ Nenhum cliente configurado.")
        return

    print(f"📋 Clientes para monitorar: {len(clients)}")
    print(f"📐 Thresholds: CPC={thresholds.get('cpc_variation_pct', 20)}%, "
          f"Imp.Share={thresholds.get('impression_share_variation_pct', 10)}%, "
          f"Custo/Conv={thresholds.get('cost_per_conversion_variation_pct', 20)}%\n")

    db = MetricsDB()
    notifier = GoogleChatNotifier() if not dry_run else None
    pipefy = PipefyNotifier() if not dry_run else None

    # Janelas de comparação fechadas (não dependem do horário do run).
    # Atual: [hoje-7, hoje-1] inclusive · Anterior: [hoje-14, hoje-8] inclusive.
    today = date.today()
    current_end = today - timedelta(days=1)
    current_start = current_end - timedelta(days=6)
    prev_end = current_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=6)
    current_range = f"{current_start.strftime('%Y-%m-%d')},{current_end.strftime('%Y-%m-%d')}"
    prev_range = f"{prev_start.strftime('%Y-%m-%d')},{prev_end.strftime('%Y-%m-%d')}"
    print(f"📅 Janela atual:    {current_start} → {current_end}")
    print(f"📅 Janela anterior: {prev_start} → {prev_end}\n")

    total_alerts = 0
    total_keywords = 0

    api_cache = {}
    mcc_cache = {}

    # 2. Para cada cliente: resolver contas, coletar, salvar, analisar
    for client in clients:
        print(f"\n{'━' * 50}")
        print(f"🏢 {client['client_name']}")
        print(f"{'━' * 50}")

        yaml_path = client.get("google_ads_yaml")
        if yaml_path not in api_cache:
            try:
                api_cache[yaml_path] = GoogleAdsAPI(yaml_path=yaml_path)
            except Exception as e:
                print(f"  ❌ Erro ao conectar à API: {e}")
                continue
        api = api_cache[yaml_path]

        # Resolver contas
        try:
            accounts = resolve_accounts_for_client(client, api, mcc_cache)
        except Exception as e:
            error_msg = str(e)
            if "cota diária" in error_msg.lower() or "quota" in error_msg.lower():
                print(f"  ❌ {error_msg}")
                print(f"\n  ⚠️  Nenhuma métrica coletada para {client['client_name']} — relatório ignorado")
                continue
            print(f"  ❌ Erro ao resolver contas: {e}")
            accounts = []
        if not accounts:
            print(f"  ⚠️  Nenhuma conta encontrada para este cliente.")

        current_metrics = []
        previous_metrics = []
        quota_exhausted = False

        def _fetch(acc, date_range, label):
            """Coleta métricas de uma conta para um date_range específico."""
            try:
                rows = api.get_keyword_metrics(
                    customer_id=acc["customer_id"],
                    mcc_id=acc.get("mcc_id"),
                    keyword_filter=client["keywords"] if client["keywords"] else None,
                    date_range=date_range,
                )
            except Exception as e:
                error_msg = str(e)
                if "cota diária" in error_msg.lower() or "quota" in error_msg.lower():
                    return None, error_msg, True
                return None, f"Erro na conta {acc['customer_id']} ({label}): {e}", False

            if rows:
                for m in rows:
                    m["account_name"] = acc["name"]
                    m["customer_id"] = acc["customer_id"]
            return rows or [], None, False

        # Coletar de cada conta — duas chamadas (atual + anterior) por conta
        for i, acc in enumerate(accounts):
            if quota_exhausted:
                print(f"\n  ⏭️  Pulando {acc['name']} — cota diária esgotada")
                continue

            print(f"\n  📥 Coletando: {acc['name']} [{acc['customer_id']}]")

            # Janela atual
            cur_rows, err, quota_hit = _fetch(acc, current_range, "atual")
            if quota_hit:
                quota_exhausted = True
                print(f"     ❌ {err}")
                continue
            if err:
                print(f"     ❌ {err}")
                continue
            current_metrics.extend(cur_rows)
            print(f"     ✅ atual:    {len(cur_rows)} keyword(s)")

            # Throttle curto entre as duas chamadas da mesma conta
            time.sleep(1)

            # Janela anterior
            prev_rows, err, quota_hit = _fetch(acc, prev_range, "anterior")
            if quota_hit:
                quota_exhausted = True
                print(f"     ❌ {err}")
                continue
            if err:
                print(f"     ❌ {err}")
                continue
            previous_metrics.extend(prev_rows)
            print(f"     ✅ anterior: {len(prev_rows)} keyword(s)")

            # Throttle entre contas
            if i < len(accounts) - 1:
                time.sleep(2)

        # Salvar ambas as janelas no banco com period_start/period_end explícitos
        saved_anything = False
        if current_metrics:
            total_keywords += len(current_metrics)
            db.save_metrics(
                current_metrics,
                client["client_name"],
                period_start=current_start,
                period_end=current_end,
            )
            saved_anything = True
        if previous_metrics:
            db.save_metrics(
                previous_metrics,
                client["client_name"],
                period_start=prev_start,
                period_end=prev_end,
            )
            saved_anything = True

        if not saved_anything:
            print(f"\n  ⚠️  Nenhuma métrica coletada para {client['client_name']} — relatório ignorado")
            continue

        if collect_only:
            continue

        # 3. Analisar variações AGRUPADAS (Puras/Compostas)
        keyword_groups = client.get("keyword_groups", {})
        print(f"\n  🔍 Analisando variações por grupo...")
        result = analyze_client_grouped(client["client_name"], keyword_groups, db)
        groups = result["groups"]
        alerts = result["alerts"]

        if groups:
            for g in groups:
                print(f"  📊 {g['group_name']}: {g['keyword_count']} keyword(s)")
        if alerts:
            print(f"  🚨 {len(alerts)} alerta(s)!")
            total_alerts += len(alerts)
            for alert in alerts:
                print(f"     {alert['direction']} {alert['metric_name']}: "
                      f"{alert['keyword_text']} ({alert['variation_pct']:+.1f}%, {alert['period']})")
                db.log_alert(
                    client_name=client["client_name"],
                    customer_id="",
                    keyword_text=alert["keyword_text"],
                    metric_name=alert["metric_key"],
                    previous_value=alert["previous_value"],
                    current_value=alert["current_value"],
                    variation_pct=alert["variation_pct"],
                    comparison_period=alert["period"],
                    sent=not dry_run
                )
        else:
            print(f"  ✅ Sem variações acima dos thresholds.")

        # 3b. Exportar alarmes positivos para planilha XLSX
        export_positive_alerts(
            client["client_name"], alerts, keyword_groups.get("puras", []),
            db=db, current_date=datetime.now().date(),
        )

        # 4. Enviar relatório agrupado
        if dry_run:
            print(f"\n  🔸 DRY-RUN: relatório NÃO enviado ao Google Chat")
            if groups:
                print(f"\n  --- Prévia do Relatório Agrupado ---")
                for g in groups:
                    icon = "🔵" if "Pura" in g["group_name"] else "🟠"
                    print(f"  {icon} {g['group_name']} ({g['keyword_count']} keywords)")
                    for mk in ("average_cpc", "search_impression_share", "cost_per_conversion"):
                        mv = g["metrics"].get(mk)
                        if mv:
                            v7 = f"{mv['variation_7d']}%" if mv.get("variation_7d") is not None else "sem dados"
                            print(f"     {mv['display_name']}: {mv['current_fmt']} (vs 7d: {v7})")
            if alerts:
                pipefy_alerts = [a for a in alerts if a["metric_key"] in PIPEFY_ALERT_METRICS]
                if pipefy_alerts:
                    print(f"\n  🔸 DRY-RUN: {len(pipefy_alerts)} card(s) do Pipefy NÃO criado(s)")
        else:
            if notifier and notifier.enabled:
                print(f"\n  📤 Enviando relatório agrupado para Google Chat...")
                if notifier.send_grouped_report(result):
                    print(f"  ✅ Relatório enviado!")
                else:
                    print(f"  ❌ Falha ao enviar relatório.")

            # 4b. Criar cards no Pipefy para alertas de CPC/IS
            if pipefy and pipefy.enabled and alerts:
                pipefy_alerts = [a for a in alerts if a["metric_key"] in PIPEFY_ALERT_METRICS]
                if pipefy_alerts:
                    print(f"\n  📋 Criando cards no Pipefy ({len(pipefy_alerts)} alerta(s))...")
                    try:
                        created = pipefy.create_cards_for_alerts(
                            client["client_name"], pipefy_alerts
                        )
                        print(f"  ✅ {created} card(s) criado(s) no Pipefy.")
                    except Exception as e:
                        print(f"  ⚠️  Erro Pipefy (não bloqueante): {e}")

    # 5. Limpeza de dados antigos
    print(f"\n🧹 Limpeza de dados antigos...")
    db.cleanup_old_data(days=90)

    # Resumo final
    print(f"\n{'=' * 50}")
    print(f"🏁 Monitoramento concluído — {datetime.now().strftime('%H:%M:%S')}")
    print(f"   Keywords coletadas: {total_keywords}")
    if not collect_only:
        print(f"   Alertas detectados: {total_alerts}")
    print()


def main():
    parser = argparse.ArgumentParser(
        description="Monitor de variação de CPC — Google Ads"
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="Simula execução sem enviar ao Google Chat")
    parser.add_argument("--test-chat", action="store_true",
                        help="Envia mensagem de teste no Google Chat")
    parser.add_argument("--list", action="store_true",
                        help="Lista clientes configurados")
    parser.add_argument("--collect-only", action="store_true",
                        help="Apenas coleta dados, sem análise/alertas")
    parser.add_argument("--test-pipefy", action="store_true",
                        help="Testa conexão com a API do Pipefy")

    args = parser.parse_args()

    if args.test_chat:
        cmd_test_chat()
    elif args.test_pipefy:
        cmd_test_pipefy()
    elif args.list:
        cmd_list_clients()
    else:
        cmd_run(dry_run=args.dry_run, collect_only=args.collect_only)


if __name__ == "__main__":
    main()
