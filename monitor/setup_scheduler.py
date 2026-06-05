"""
Configura tarefa agendada no Windows Task Scheduler para rodar o monitor semanalmente.

Uso:
    python monitor/setup_scheduler.py          # Cria a tarefa (toda segunda às 8h)
    python monitor/setup_scheduler.py --remove # Remove a tarefa agendada
    python monitor/setup_scheduler.py --day sexta --hour 10  # Personalizar dia/hora
    python monitor/setup_scheduler.py --status # Verifica status da tarefa
"""
import subprocess
import sys
import os
import argparse
import tempfile


TASK_NAME = "GoogleAds_CPC_Monitor"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
MONITOR_SCRIPT = os.path.join(SCRIPT_DIR, "monitor.py")
VENV_PYTHON = os.path.join(PROJECT_DIR, "venv", "Scripts", "python.exe")

# Se não houver venv, usa o python atual
PYTHON_EXE = VENV_PYTHON if os.path.exists(VENV_PYTHON) else sys.executable

DAYS_MAP = {
    "segunda": "Monday", "monday": "Monday",
    "terça": "Tuesday", "tuesday": "Tuesday",
    "quarta": "Wednesday", "wednesday": "Wednesday",
    "quinta": "Thursday", "thursday": "Thursday",
    "sexta": "Friday", "friday": "Friday",
    "sábado": "Saturday", "sabado": "Saturday", "saturday": "Saturday",
    "domingo": "Sunday", "sunday": "Sunday",
}

DAYS_PT = {
    "Monday": "segunda-feira",
    "Tuesday": "terça-feira",
    "Wednesday": "quarta-feira",
    "Thursday": "quinta-feira",
    "Friday": "sexta-feira",
    "Saturday": "sábado",
    "Sunday": "domingo",
}


def _build_xml(day_name: str, hour: int) -> str:
    """Gera o XML completo da tarefa para o Task Scheduler do Windows."""
    # Data de início próxima ocorrência do dia escolhido (não importa muito, só precisa ser válida)
    start_boundary = f"2026-04-07T{hour:02d}:00:00"

    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Monitor semanal de CPC e Impression Share do Google Ads. Envia relatorio ao Google Chat.</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>{start_boundary}</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByWeek>
        <WeeksInterval>1</WeeksInterval>
        <DaysOfWeek>
          <{day_name} />
        </DaysOfWeek>
      </ScheduleByWeek>
    </CalendarTrigger>
  </Triggers>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{PYTHON_EXE}</Command>
      <Arguments>"{MONITOR_SCRIPT}"</Arguments>
      <WorkingDirectory>{PROJECT_DIR}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>"""
    return xml


def create_task(day: str = "segunda", hour: int = 8) -> None:
    """Cria tarefa no Windows Task Scheduler via XML."""
    day_name = DAYS_MAP.get(day.lower(), "Monday")
    day_label = DAYS_PT.get(day_name, day_name)
    time_str = f"{hour:02d}:00"

    print(f"\n📅 Criando tarefa agendada: {TASK_NAME}")
    print(f"   🕐 Toda {day_label} às {time_str}")
    print(f"   🐍 Python: {PYTHON_EXE}")
    print(f"   📄 Script: {MONITOR_SCRIPT}")
    print(f"   📁 Diretório: {PROJECT_DIR}")
    print(f"   ✅ StartWhenAvailable: sim (roda mesmo se PC estava desligado)\n")

    xml_content = _build_xml(day_name, hour)

    # Salva XML em arquivo temporário (Task Scheduler exige UTF-16)
    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".xml", delete=False, encoding="utf-16"
    )
    try:
        tmp.write(xml_content)
        tmp.close()

        cmd = [
            "schtasks", "/Create",
            "/XML", tmp.name,
            "/TN", TASK_NAME,
            "/F",  # força sobrescrita se já existir
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0:
            print("✅ Tarefa agendada criada com sucesso!")
            _show_status()
        else:
            print(f"❌ Erro ao criar tarefa:\n{result.stderr.strip()}")
            print("\n💡 Tente rodar como Administrador:")
            print("   1. Abra o Terminal como Administrador")
            print(f"   2. cd \"{PROJECT_DIR}\"")
            print("   3. python monitor/setup_scheduler.py")
    finally:
        os.unlink(tmp.name)


def remove_task() -> None:
    """Remove tarefa do Windows Task Scheduler."""
    cmd = ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode == 0:
        print(f"✅ Tarefa '{TASK_NAME}' removida com sucesso!")
    else:
        print(f"❌ Erro: {result.stderr.strip()}")


def _show_status() -> None:
    """Exibe status atual da tarefa."""
    cmd = ["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST"]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="cp850", errors="replace")
    if result.returncode == 0:
        print("\n📋 Status da tarefa:")
        for line in result.stdout.strip().splitlines():
            print(f"   {line}")
    else:
        print(f"⚠️  Tarefa não encontrada. Erro: {result.stderr.strip()}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Configura agendamento semanal do monitor de CPC"
    )
    parser.add_argument("--remove", action="store_true", help="Remove a tarefa agendada")
    parser.add_argument("--status", action="store_true", help="Exibe status da tarefa")
    parser.add_argument("--day", default="segunda", help="Dia da semana (ex: segunda, sexta)")
    parser.add_argument("--hour", type=int, default=8, help="Hora de execução (0-23)")

    args = parser.parse_args()

    if args.remove:
        remove_task()
    elif args.status:
        _show_status()
    else:
        create_task(day=args.day, hour=args.hour)


if __name__ == "__main__":
    main()
