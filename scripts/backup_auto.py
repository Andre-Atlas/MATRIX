#!/usr/bin/env python3
"""Backup automático da stack local do MATRIX, em cima de scripts/backup.py (docs/local.md, 2.8.1).

    make backup-auto        # faz um backup só se o último tiver 24 h ou mais; é o que o agendamento chama
    make backup-schedule    # no Mac: roda o de cima a cada 15 min (LaunchAgent do seu usuário)
    make backup-unschedule  # tira o agendamento; os backups ficam

Quando `run` não faz nada, e por quê:
- a API não responde em 127.0.0.1:8000 (stack desligada, ou um `make perf` medindo). Ele pergunta à porta, não ao
  Docker, para não acordar a máquina virtual do Docker Desktop;
- já há um backup recente em `backups/`, feito à mão ou por aqui;
- há job rodando. Ele tenta de novo em 15 min, até o último backup passar de 48 h;
- a stack está ligando, desligando ou em outro backup (scripts/stack_lock.py);
- o disco tem menos de 10 GB livres (`MATRIX_BACKUP_MIN_FREE_GB` no ambiente muda), ou a última tentativa falhou há menos de 6 h.

`MATRIX_BACKUP_KEEP=N` em deploy/.env guarda só os N últimos backups automáticos. Vazia, o padrão, não apaga nenhum. Um
backup feito à mão nunca é apagado: só entram na conta as pastas `<UTC>-auto`, que só este script cria.

Só a biblioteca padrão: roda com o `python3` do sistema.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import plistlib
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backup  # noqa: E402
import stack_lock  # noqa: E402

ROOT = backup.ROOT
BACKUPS = ROOT / "backups"
ENV_FILE = ROOT / "deploy" / ".env"
FAILURE_MARK = ".auto-failed"  # em backups/: hora da última falha
AUTO_NAME = re.compile(r"^\d{8}T\d{6}Z-auto$")

EVERY = dt.timedelta(hours=24)
WAIT_FOR_JOBS = dt.timedelta(hours=48)
RETRY_AFTER = dt.timedelta(hours=6)
MIN_FREE_GB = 10
API = ("127.0.0.1", 8000)

LABEL = "local.matrix.backup"
CHECK_SECONDS = 900  # curto, para pegar também quem liga o MATRIX por pouco tempo


def log(message: str) -> None:
    print(f"[backup-auto] {dt.datetime.now().strftime('%Y-%m-%d %H:%M')} {message}", flush=True)


def keep_count(env_file: Path = ENV_FILE) -> int | None:
    """`MATRIX_BACKUP_KEEP` do ambiente ou de deploy/.env; `None` guarda todos."""
    value = os.environ.get("MATRIX_BACKUP_KEEP")
    if value is None and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            name, sep, rest = line.strip().partition("=")
            if sep and name.strip() == "MATRIX_BACKUP_KEEP":
                value = rest
    value = (value or "").strip().strip("\"'")
    if not value:
        return None
    if not value.isdigit() or int(value) < 1:
        raise backup.BackupError(f"MATRIX_BACKUP_KEEP deve ser um número a partir de 1, ou vazia; veio {value!r}")
    return int(value)


def last_backup(directory: Path = BACKUPS) -> dt.datetime | None:
    """Hora do backup completo mais novo da pasta, feito à mão ou não (sem manifesto, não terminou)."""
    newest = None
    for manifest in directory.glob(f"*/{backup.MANIFEST}"):
        try:
            made = dt.datetime.fromisoformat(json.loads(manifest.read_text(encoding="utf-8"))["created_at"].replace("Z", "+00:00"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if made.tzinfo is not None and (newest is None or made > newest):
            newest = made
    return newest


def stack_is_up(address: tuple[str, int] = API) -> bool:
    try:
        with socket.create_connection(address, timeout=2):
            return True
    except OSError:
        return False


def running_jobs(compose: backup.Compose) -> int:
    """Jobs em andamento, sem os de manutenção, que rodam a cada minuto."""
    return int(backup._psql(
        compose,
        "SELECT count(*) FROM jobs WHERE status = 'running' "
        "AND kind NOT IN ('runs.reaper', 'artifacts.gc', 'webhooks.deliver', 'webhooks.rule_deliver')",
    ))


def _failed_at(directory: Path) -> dt.datetime | None:
    try:
        return dt.datetime.fromtimestamp((directory / FAILURE_MARK).stat().st_mtime, dt.timezone.utc)  # noqa: UP017
    except OSError:
        return None


def prune(directory: Path, keep: int) -> list[str]:
    """Apaga os backups automáticos além dos `keep` últimos que terminaram; devolve os nomes. Nunca toca nos outros."""
    done = sorted(p for p in directory.iterdir()
                  if AUTO_NAME.match(p.name) and p.is_dir() and not p.is_symlink() and (p / backup.MANIFEST).is_file())
    old = done[:-keep]
    for path in old:
        shutil.rmtree(path)
    return [path.name for path in old]


def run(compose: backup.Compose, directory: Path = BACKUPS, now: dt.datetime | None = None) -> int:
    if not stack_is_up():
        return 0
    try:
        with stack_lock.hold(wait=0, path=directory / ".lock"):
            return _run(compose, directory, now)
    except stack_lock.Busy:
        return 0


def _run(compose: backup.Compose, directory: Path, now: dt.datetime | None) -> int:
    now = now or backup._utcnow()
    keep = keep_count()
    last = last_backup(directory)
    age = now - last if last else None
    if age is not None and age < EVERY:
        return 0
    failed = _failed_at(directory)
    if failed and now - failed < RETRY_AFTER:
        return 0
    if not stack_is_up():
        return 0
    if age is not None and age < WAIT_FOR_JOBS and (jobs := running_jobs(compose)):
        log(f"{jobs} job(s) rodando; tento de novo em 15 min")
        return 0
    directory.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(directory).free / 1024**3
    least = float(os.environ.get("MATRIX_BACKUP_MIN_FREE_GB") or MIN_FREE_GB)
    if free < least:
        return _failure(directory, f"só {free:.1f} GB livres no disco; o mínimo é {least:g} GB")
    target = directory / f"{now.strftime('%Y%m%dT%H%M%SZ')}-auto"
    try:
        backup.cmd_backup(compose, target)
        problems = backup.verify_files(target, backup.load_manifest(target))
        if problems:
            raise backup.BackupError("; ".join(problems))
    except (backup.BackupError, OSError, ValueError, KeyError) as exc:
        if target.is_dir():  # criada por esta tentativa: sem isto, cada falha deixaria uma pasta para trás
            shutil.rmtree(target, ignore_errors=True)
        return _failure(directory, str(exc))
    (directory / FAILURE_MARK).unlink(missing_ok=True)
    log(f"pronto: {target.name}")
    if keep is not None and (removed := prune(directory, keep)):
        log(f"apagados por MATRIX_BACKUP_KEEP={keep}: {', '.join(removed)}")
    return 0


def _failure(directory: Path, reason: str) -> int:
    log(f"FALHOU: {reason}")
    (directory / FAILURE_MARK).touch()
    if sys.platform == "darwin":  # o log ninguém lê: avise na tela
        subprocess.run(
            ["osascript", "-e", 'display notification "Veja backups/auto.log" with title "Backup do MATRIX falhou"'],
            check=False, capture_output=True,
        )
    return 1


# ------------------------------------------------------------------------------------------------ agendamento (macOS)


def agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def agent_plist(root: Path = ROOT) -> dict:
    """O launchd começa com um PATH mínimo: leva as pastas onde o `docker`, o `python3` e o `make` estão agora."""
    found = [str(Path(p).parent) for p in (shutil.which(n) for n in ("docker", "python3", "make", "git")) if p]
    path = list(dict.fromkeys([*found, "/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]))
    output = str(root / "backups" / "auto.log")
    return {
        "Label": LABEL,
        "ProgramArguments": [shutil.which("make") or "/usr/bin/make", "--no-print-directory", "-s", "-C", str(root), "backup-auto"],
        "EnvironmentVariables": {"PATH": ":".join(path)},
        "StartInterval": CHECK_SECONDS,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "StandardOutPath": output,
        "StandardErrorPath": output,
    }


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], check=False, capture_output=True, text=True)


def _only_mac() -> None:
    if sys.platform != "darwin":
        raise backup.BackupError(
            "o agendamento é do macOS. No Linux, ponha no crontab: "
            f"0 * * * * make -s -C {shlex.quote(str(ROOT))} backup-auto >> {shlex.quote(str(BACKUPS / 'auto.log'))} 2>&1"
        )


def schedule() -> int:
    _only_mac()
    keep = keep_count()  # um valor errado aparece agora, não de madrugada
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    path = agent_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(agent_plist()))
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{LABEL}")  # um agendamento anterior; falha se não houver
    for _ in range(5):  # o bootout termina depois de responder
        done = _launchctl("bootstrap", domain, str(path))
        if done.returncode == 0:
            break
        time.sleep(1)
    if done.returncode != 0:
        path.unlink(missing_ok=True)
        raise backup.BackupError(f"o launchctl recusou o agendamento: {done.stderr.strip()}")
    kept = "todos ficam guardados" if keep is None else f"ficam os {keep} últimos automáticos"
    log(f"agendado: confere a cada 15 min e faz um backup por dia com a stack ligada; {kept}. Log em backups/auto.log")
    return 0


def unschedule() -> int:
    _only_mac()
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    agent_path().unlink(missing_ok=True)
    log("agendamento removido; os backups continuam em backups/")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--compose", default=os.environ.get("COMPOSE") or backup.DEFAULT_COMPOSE)
    parser.add_argument("command", choices=("run", "schedule", "unschedule"))
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return run(backup.Compose(shlex.split(args.compose)))
        return schedule() if args.command == "schedule" else unschedule()
    except backup.BackupError as exc:
        print(f"[backup-auto] ERRO: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
