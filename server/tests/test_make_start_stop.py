"""`make start` and `make stop` (docs/local.md, 2.3.1), run for real with a fake `docker` and `curl` in the PATH that
record how they were called: start does not rebuild unless asked and only waits on api, worker and web; stop reaches
the services of every profile and never removes a container or a volume; both use the compose files of `make up`."""

from __future__ import annotations

import fcntl
import os
import shutil
import stat
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

FAKE_DOCKER = """#!/bin/sh
printf '%s\\n' "docker $*" >> "$CALLS"
case "$*" in
  info) exit "${DOCKER_INFO_EXIT:-0}" ;;
  "ps -q") printf '%b' "${RUNNING_IDS:-}" ;;
  *" up "*) exit "${UP_EXIT:-0}" ;;
esac
"""
FAKE_CURL = """#!/bin/sh
printf '%s\\n' "curl $*" >> "$CALLS"
exit "${CURL_EXIT:-0}"
"""


@pytest.fixture
def stack(tmp_path):
    (tmp_path / "deploy").mkdir()
    (tmp_path / "scripts").mkdir()
    for script in ("ensure_app_password.py", "stack_lock.py"):
        shutil.copy(ROOT / "scripts" / script, tmp_path / "scripts")
    (tmp_path / "deploy" / ".env").write_text("MATRIX_WEB_ORIGIN=http://localhost:3000\nPOSTGRES_APP_PASSWORD=x\n")
    fakes = tmp_path / "bin"
    fakes.mkdir()
    for name, body in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL)):
        (fakes / name).write_text(body)
        (fakes / name).chmod(0o755 | stat.S_IXUSR)
    calls = tmp_path / "calls.log"
    calls.touch()

    def run(*args: str, **env: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        inherited = {k: v for k, v in os.environ.items() if k not in ("COMPOSE", "BUILD", "MAKEFLAGS", "MAKELEVEL")}
        result = subprocess.run(
            ["make", "-C", str(tmp_path), "-f", str(ROOT / "Makefile"), "MATRIX_OLLAMA=container", "UNAME_S=Linux", *args],
            capture_output=True, text=True, check=False, timeout=60,
            env={**inherited, "PATH": f"{fakes}:{os.environ['PATH']}", "CALLS": str(calls), **env},
        )
        return result, calls.read_text().splitlines()

    return run


def _compose(calls: list[str]) -> list[str]:
    return [c for c in calls if c.startswith("docker compose")]


def test_start_does_not_rebuild_and_waits_for_the_web(stack):
    result, calls = stack("start")
    assert result.returncode == 0, result.stderr
    assert _compose(calls) == ["docker compose -f deploy/compose.yaml up -d --wait api worker web"]
    assert any(c.startswith("curl ") and c.endswith("http://127.0.0.1:3000/") for c in calls)
    assert "Abra http://localhost:3000" in result.stdout


def test_start_rebuilds_when_asked(stack):
    _, calls = stack("start", "BUILD=1")
    assert _compose(calls) == ["docker compose -f deploy/compose.yaml up -d --build --wait api worker web"]


@pytest.mark.parametrize("target, tail", [("start", "up -d --wait api worker web"), ("stop", "--profile * stop")])
def test_native_ollama_file_of_make_up_is_kept(stack, target, tail):
    # Without it, api and worker would be recreated pointing at the container's Ollama (Z1 of ciclo 8, P1-01).
    _, calls = stack(target, "MATRIX_OLLAMA=native")
    assert _compose(calls) == [f"docker compose -f deploy/compose.yaml -f deploy/compose.ollama-native.yaml {tail}"]


def test_start_fails_when_the_stack_does_not_come_up(stack):
    result, calls = stack("start", UP_EXIT="1")
    assert result.returncode != 0
    assert "no ar" not in result.stdout
    assert not any(c.startswith("curl ") for c in calls)


def test_start_fails_when_the_web_does_not_answer(stack):
    result, _ = stack("start", "START_WEB_SECONDS=1", CURL_EXIT="7")
    assert result.returncode != 0
    assert "a web nao respondeu" in result.stderr


def test_start_says_so_when_docker_is_off(stack):
    result, calls = stack("start", DOCKER_INFO_EXIT="1")
    assert result.returncode != 0
    assert "Docker nao esta respondendo" in result.stderr
    assert _compose(calls) == []


def test_stop_reaches_every_profile_and_keeps_the_data(stack):
    result, calls = stack("stop")
    assert result.returncode == 0, result.stderr
    assert _compose(calls) == ["docker compose -f deploy/compose.yaml --profile * stop"]
    assert not any(word in c.split() for c in calls for word in ("down", "rm", "-v", "prune", "kill"))
    assert "outros" not in result.stdout and "fora do MATRIX" not in result.stdout


def test_stop_says_when_other_containers_hold_the_memory(stack):
    result, _ = stack("stop", RUNNING_IDS="abc\\ndef\\n")
    assert "ainda ha 2 conteiner(es)" in result.stdout


def test_jobs_running_only_reads(stack):
    result, calls = stack("-s", "jobs-running")
    assert result.returncode == 0, result.stderr
    (call,) = _compose(calls)
    assert call.startswith("docker compose -f deploy/compose.yaml exec -T postgres psql -U matrix -d matrix -tAc SELECT ")
    assert not any(word in call.lower() for word in ("insert", "update", "delete"))


@pytest.mark.parametrize("target", ["start", "stop"])
def test_it_waits_for_a_backup_to_finish(stack, tmp_path, target):
    # A backup starts api and worker again at its end: a stop in the middle of it would leave MATRIX on.
    lock = tmp_path / "backups" / ".lock"
    lock.parent.mkdir()
    calls = tmp_path / "calls.log"
    with lock.open("w") as backup, ThreadPoolExecutor(1) as pool:
        fcntl.flock(backup, fcntl.LOCK_EX)
        running = pool.submit(stack, target)
        time.sleep(1.5)
        assert _compose(calls.read_text().splitlines()) == [] and not running.done()
        fcntl.flock(backup, fcntl.LOCK_UN)
        result, seen = running.result()
    assert result.returncode == 0, result.stderr
    assert "espero ele terminar" in result.stdout
    assert len(_compose(seen)) == 1


@pytest.mark.parametrize("target", ["start", "stop"])
def test_missing_env_file_is_explained(stack, tmp_path, target):
    (tmp_path / "deploy" / ".env").rename(tmp_path / "deploy" / "other")
    result, calls = stack(target)
    assert result.returncode != 0
    assert "Missing deploy/.env" in result.stderr
    assert calls == []
