"""scripts/backup_auto.py (docs/local.md, 2.8.1): when it makes a backup, what it deletes and what it never does. The
backup itself is replaced here; a real one, on the real stack, runs in the `deploy` job of the CI."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import plistlib
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from matrix_server.workers.runner import SYSTEM_JOB_KINDS

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("matrix_backup_auto", ROOT / "scripts" / "backup_auto.py")
auto = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(auto)

NOW = dt.datetime(2026, 12, 27, 12, 0, tzinfo=dt.UTC)


def _made(directory: Path, name: str, hours_ago: float) -> Path:
    path = directory / name
    path.mkdir(parents=True)
    made = (NOW - dt.timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z")
    (path / "manifest.json").write_text(json.dumps({"format": 1, "created_at": made, "files": {}}))
    return path


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A stack that is up, with no job running and room on the disk; `made` lists the backups asked for."""
    state = type("World", (), {"dir": tmp_path / "backups", "made": [], "up": True, "jobs": 0, "error": None})()

    def cmd_backup(compose, out):
        state.made.append(out.name)
        out.mkdir()
        (out / "postgres.dump").write_text("half")
        if state.error:
            raise auto.backup.BackupError(state.error)
        (out / "manifest.json").write_text(json.dumps({"format": 1, "created_at": NOW.isoformat(), "files": {}}))

    monkeypatch.setattr(auto.backup, "cmd_backup", cmd_backup)
    monkeypatch.setattr(auto.backup, "verify_files", lambda directory, manifest: [])
    monkeypatch.setattr(auto, "stack_is_up", lambda: state.up)
    monkeypatch.setattr(auto, "running_jobs", lambda compose: state.jobs)
    monkeypatch.setattr(auto, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(sys, "platform", "linux")  # no notification
    monkeypatch.setenv("MATRIX_BACKUP_MIN_FREE_GB", "0")
    monkeypatch.setenv("MATRIX_BACKUP_KEEP", "")
    state.run = lambda: auto.run(None, state.dir, NOW)
    return state


def test_the_first_backup(world):
    assert world.run() == 0
    assert world.made == ["20261227T120000Z-auto"]
    assert (world.dir / world.made[0] / "manifest.json").is_file()


@pytest.mark.parametrize(("name", "hours", "expected"), [("20261226T130000Z", 23, 0), ("by-hand", 23.9, 0), ("by-hand", 24, 1)])
def test_a_recent_backup_by_hand_counts(world, name, hours, expected):
    _made(world.dir, name, hours)
    world.run()
    assert len(world.made) == expected


def test_an_unfinished_folder_does_not_count(world):
    (world.dir / "20261227T110000Z").mkdir(parents=True)
    world.run()
    assert len(world.made) == 1


def test_nothing_while_the_stack_is_turning_on_or_off(world):
    with auto.stack_lock.hold(path=world.dir / ".lock"):
        assert world.run() == 0
    assert world.made == []
    world.run()
    assert len(world.made) == 1


def test_nothing_with_the_stack_off(world):
    world.up = False
    assert world.run() == 0
    assert world.made == [] and not world.dir.exists()


def test_it_waits_for_jobs_but_not_forever(world):
    world.jobs = 1
    old = _made(world.dir, "by-hand", 30)
    world.run()
    assert world.made == []
    old.joinpath("manifest.json").write_text(json.dumps({"created_at": "2026-12-25T11:00:00Z"}))
    world.run()
    assert len(world.made) == 1


def test_a_failure_leaves_no_folder_and_is_not_repeated_right_away(world):
    kept = _made(world.dir, "by-hand", 30)
    world.error = "pg_dump failed"
    assert world.run() == 1
    assert [p.name for p in world.dir.glob("[!.]*") if p.is_dir()] == [kept.name]
    os.utime(world.dir / auto.FAILURE_MARK, (NOW.timestamp(), NOW.timestamp()))
    assert world.run() == 0 and len(world.made) == 1
    past = (NOW - dt.timedelta(hours=6)).timestamp()
    os.utime(world.dir / auto.FAILURE_MARK, (past, past))
    world.error = None
    assert world.run() == 0 and len(world.made) == 2
    assert not (world.dir / auto.FAILURE_MARK).exists()


def test_no_room_on_the_disk(world, monkeypatch):
    monkeypatch.setenv("MATRIX_BACKUP_MIN_FREE_GB", "99999999")
    assert world.run() == 1
    assert world.made == []


def test_it_deletes_nothing_by_default(world):
    for day in range(1, 10):
        _made(world.dir, f"202612{day:02d}T000000Z-auto", 24 * (27 - day))
    world.run()
    assert len(list(world.dir.glob("*-auto"))) == 10


def test_keep_deletes_only_the_older_automatic_ones(world, monkeypatch):
    monkeypatch.setenv("MATRIX_BACKUP_KEEP", "2")
    for day in range(1, 5):
        _made(world.dir, f"202612{day:02d}T000000Z-auto", 24 * (27 - day))
    _made(world.dir, "20261201T000000Z", 700)
    _made(world.dir, "before-the-upgrade-auto", 700)
    (world.dir / "20261102T000000Z-auto").mkdir()  # unfinished
    (world.dir / "20261103T000000Z-auto").symlink_to(world.dir / "20261201T000000Z")
    world.run()
    assert sorted(p.name for p in world.dir.glob("[!.]*")) == [
        "20261102T000000Z-auto", "20261103T000000Z-auto", "20261201T000000Z", "20261204T000000Z-auto",
        "20261227T120000Z-auto", "before-the-upgrade-auto",
    ]


def test_a_failed_backup_deletes_no_old_one(world, monkeypatch):
    monkeypatch.setenv("MATRIX_BACKUP_KEEP", "1")
    for day in (1, 2):
        _made(world.dir, f"202612{day:02d}T000000Z-auto", 24 * (27 - day))
    world.error = "x"
    world.run()
    assert len(list(world.dir.glob("*-auto"))) == 2


def test_keep_from_the_env_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# MATRIX_BACKUP_KEEP=3\nMATRIX_BACKUP_KEEP=7\n")
    monkeypatch.delenv("MATRIX_BACKUP_KEEP", raising=False)
    assert auto.keep_count(env) == 7
    env.write_text("MATRIX_BACKUP_KEEP=\n")
    assert auto.keep_count(env) is None
    assert auto.keep_count(tmp_path / "missing") is None


@pytest.mark.parametrize("value", ["0", "-1", "all", "1.5"])
def test_a_wrong_keep_stops_before_anything(world, monkeypatch, value):
    monkeypatch.setenv("MATRIX_BACKUP_KEEP", value)
    with pytest.raises(auto.backup.BackupError, match="MATRIX_BACKUP_KEEP"):
        world.run()
    assert world.made == []


def test_the_example_env_keeps_them_all():
    assert "\nMATRIX_BACKUP_KEEP=\n" in (ROOT / "deploy" / ".env.example").read_text()


def test_the_stack_is_asked_by_its_port():
    with socket.create_server(("127.0.0.1", 0)) as server:
        address = server.getsockname()
        assert auto.stack_is_up(address)
    assert not auto.stack_is_up(address)


def test_the_jobs_it_ignores_are_the_system_ones(monkeypatch):
    asked = []
    monkeypatch.setattr(auto.backup, "_psql", lambda compose, sql: asked.append(sql) or "3")
    assert auto.running_jobs(None) == 3
    assert "(" + ", ".join(f"'{kind}'" for kind in SYSTEM_JOB_KINDS) + ")" in asked[0]


def test_the_agent_calls_make_every_15_minutes(tmp_path):
    agent = plistlib.loads(plistlib.dumps(auto.agent_plist(tmp_path)))
    assert agent["ProgramArguments"][1:] == ["--no-print-directory", "-s", "-C", str(tmp_path), "backup-auto"]
    assert agent["StartInterval"] == 900 and "RunAtLoad" not in agent
    assert "/usr/local/bin" in agent["EnvironmentVariables"]["PATH"]
    assert set(agent["EnvironmentVariables"]) == {"PATH"}  # no secret in the file


def test_schedule_installs_and_unschedule_takes_it_off(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(auto, "agent_path", lambda: tmp_path / "LaunchAgents" / "x.plist")
    monkeypatch.setattr(auto, "BACKUPS", tmp_path / "backups")
    monkeypatch.setenv("MATRIX_BACKUP_KEEP", "7")
    monkeypatch.setattr(auto, "_launchctl", lambda *a: calls.append(a[0]) or subprocess.CompletedProcess(a, 0, "", ""))
    assert auto.schedule() == 0
    assert calls == ["bootout", "bootstrap"] and auto.agent_path().is_file()
    assert auto.unschedule() == 0
    assert calls[-1] == "bootout" and not auto.agent_path().exists()


def test_a_refused_schedule_leaves_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(auto, "agent_path", lambda: tmp_path / "x.plist")
    monkeypatch.setattr(auto, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(auto.time, "sleep", lambda s: None)
    monkeypatch.setattr(auto, "_launchctl", lambda *a: subprocess.CompletedProcess(a, 5, "", "refused"))
    with pytest.raises(auto.backup.BackupError, match="refused"):
        auto.schedule()
    assert not auto.agent_path().exists()


def test_other_systems_get_the_crontab_line(monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "linux")
    assert auto.main(["schedule"]) == 1
    assert "crontab" in capsys.readouterr().err
