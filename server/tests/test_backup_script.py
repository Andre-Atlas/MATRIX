"""scripts/backup.py (Ciclo 7 H1, AND-93): the checks that run before a restore touches anything.

The round trip itself (backup, fresh volumes, restore, verify_mvp) runs against the real compose in the `deploy`
job of the CI; these tests cover the pure parts: schema revision gate, manifest integrity, DDL rewrite, tar summary.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("matrix_backup", ROOT / "scripts" / "backup.py")
backup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup)


def test_code_revisions_match_the_repository_chain():
    revisions = backup.code_revisions()
    head = backup.code_head(revisions)
    assert revisions["0001"] is None
    # Linear chain: walking down from the head reaches 0001 through every revision.
    seen, rev = [], head
    while rev:
        seen.append(rev)
        rev = revisions[rev]
    assert sorted(seen) == sorted(revisions)


def _write_migration(directory: Path, rev: str, down: str | None, typed: bool = True) -> None:
    annotation = ": str" if typed else ""
    down_text = "None" if down is None else repr(down)
    (directory / f"m_{rev}.py").write_text(
        f'"""doc\n\nRevision ID: {rev}\n"""\nrevision{annotation} = {rev!r}\n'
        f"down_revision{': str | None' if typed else ''} = {down_text}\n"
    )


def test_code_head_and_branch_detection(tmp_path):
    _write_migration(tmp_path, "a1", None)
    _write_migration(tmp_path, "a2", "a1", typed=False)
    revisions = backup.code_revisions(tmp_path)
    assert revisions == {"a1": None, "a2": "a1"}
    assert backup.code_head(revisions) == "a2"
    _write_migration(tmp_path, "b2", "a1")
    with pytest.raises(backup.BackupError, match="uma cabeça"):
        backup.code_head(backup.code_revisions(tmp_path))


def test_restore_refuses_a_schema_newer_than_the_code():
    revisions = {"0001": None, "0002": "0001"}
    assert backup.check_schema_revision("0001", revisions) == "0002"  # older: restored, then migrated
    assert backup.check_schema_revision("0002", revisions) == "0002"
    with pytest.raises(backup.Refused, match="mais novo"):
        backup.check_schema_revision("0003", revisions)
    with pytest.raises(backup.Refused, match="revisão do Alembic"):
        backup.check_schema_revision(None, revisions)


def _backup_dir(tmp_path: Path) -> tuple[Path, dict]:
    files = {
        "postgres.dump": b"PGDMP fake",
        "artifacts.tar.gz": b"tar",
        "clickhouse.spans.native.gz": b"native",
    }
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    manifest = {
        "format": backup.FORMAT_VERSION,
        "alembic_revision": "0001",
        "clickhouse": {"database": "matrix", "tables": {"spans": {"file": "clickhouse.spans.native.gz", "rows": 1}}},
        "rustfs": None,
        "files": {n: {"bytes": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in files.items()},
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return tmp_path, manifest


def test_verify_files_accepts_a_good_backup(tmp_path):
    directory, _ = _backup_dir(tmp_path)
    assert backup.verify_files(directory, backup.load_manifest(directory)) == []


def test_verify_files_catches_corruption_missing_files_and_unlisted_ones(tmp_path):
    directory, manifest = _backup_dir(tmp_path)
    (directory / "postgres.dump").write_bytes(b"PGDMP fakf")  # same size, other bytes
    (directory / "artifacts.tar.gz").write_bytes(b"tarx")
    (directory / "clickhouse.spans.native.gz").unlink()
    problems = backup.verify_files(directory, manifest)
    assert "postgres.dump: sha256 não confere" in problems
    assert any(p.startswith("artifacts.tar.gz: 4 bytes") for p in problems)
    assert "clickhouse.spans.native.gz: falta o arquivo" in problems

    manifest["rustfs"] = {"file": "rustfs.tar.gz"}
    assert "rustfs.tar.gz: faltando no manifesto" in backup.verify_files(directory, manifest)


def test_verify_files_rejects_paths_outside_the_backup(tmp_path):
    directory, manifest = _backup_dir(tmp_path)
    manifest["files"]["../etc/passwd"] = {"bytes": 1, "sha256": "x"}
    assert any("nome de arquivo inválido" in p for p in backup.verify_files(directory, manifest))


def test_load_manifest_refuses_other_formats_and_non_backups(tmp_path):
    with pytest.raises(backup.Refused, match="não é uma pasta de backup"):
        backup.load_manifest(tmp_path)
    (tmp_path / "manifest.json").write_text(json.dumps({"format": backup.FORMAT_VERSION + 1}))
    with pytest.raises(backup.Refused, match="formato"):
        backup.load_manifest(tmp_path)


@pytest.mark.parametrize(
    "ddl",
    [
        "CREATE TABLE matrix.spans\n(\n    `project_id` String\n)\nENGINE = ReplacingMergeTree(version)",
        "CREATE TABLE `matrix`.`spans` (`x` UInt8) ENGINE = MergeTree ORDER BY x",
        "CREATE TABLE IF NOT EXISTS matrix.spans (`x` UInt8) ENGINE = MergeTree ORDER BY x",
    ],
)
def test_rewrite_create_table_targets_the_staging_database(ddl):
    out = backup.rewrite_create_table(ddl, "matrix_restore", "spans")
    assert out.startswith("CREATE TABLE `matrix_restore`.`spans`")
    assert "matrix.spans" not in out and "`matrix`.`spans`" not in out
    assert out.split("(", 1)[1] == ddl.split("(", 1)[1]  # columns and engine untouched


def test_rewrite_create_table_drops_the_retention():
    """A restored old backup must not lose rows on the way in; the API puts the retention back when it starts."""
    ddl = (
        "CREATE TABLE matrix.spans\n(\n    `start_time` DateTime64(6, 'UTC')\n)\nENGINE = ReplacingMergeTree(version)\n"
        "ORDER BY start_time\nTTL toDateTime(start_time) + toIntervalDay(90)\nSETTINGS index_granularity = 8192"
    )
    out = backup.rewrite_create_table(ddl, "matrix_restore", "spans")
    assert "TTL" not in out
    assert out.endswith("ORDER BY start_time\nSETTINGS index_granularity = 8192")


def test_rewrite_create_table_refuses_other_statements():
    with pytest.raises(backup.BackupError):
        backup.rewrite_create_table("CREATE VIEW matrix.v AS SELECT 1", "x", "v")
    with pytest.raises(backup.BackupError):
        backup.quote_ch("bad`name")


def _tar_gz(entries: dict[str, bytes]) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as archive:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return raw.getvalue()


def test_tar_summary_counts_files_and_skips_the_rustfs_system_folder(tmp_path):
    path = tmp_path / "v.tar.gz"
    path.write_bytes(_tar_gz({"./a/b.bin": b"12345", "./.rustfs.sys/format.json": b"{}", "./c": b"x"}))
    assert backup.tar_summary(path) == {"files": 3, "bytes": 8}
    assert backup.tar_summary(path, ".rustfs.sys") == {"files": 2, "bytes": 6}


def test_compare_counts_reports_each_difference():
    assert backup.compare_counts({"a": 1}, {"a": 1}, "PG") == []
    assert backup.compare_counts({"a": 1, "b": 2}, {"a": 1, "c": 0}, "PG") == [
        "PG b: backup 2, agora None",
        "PG c: backup None, agora 0",
    ]


def test_restore_without_confirm_or_with_a_newer_schema_never_calls_docker(tmp_path, monkeypatch, capsys):
    directory, manifest = _backup_dir(tmp_path)

    class NoDocker:
        def __getattr__(self, name):
            raise AssertionError(f"docker compose used before the checks: {name}")

    monkeypatch.setattr(backup, "code_revisions", lambda: {"0001": None})
    with pytest.raises(SystemExit) as exc:
        backup.cmd_restore(NoDocker(), directory, confirm=False)
    assert exc.value.code == 2
    assert "CONFIRM=1" in capsys.readouterr().out

    manifest["alembic_revision"] = "0002"
    (directory / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(backup.Refused, match="mais novo"):
        backup.cmd_restore(NoDocker(), directory, confirm=True)


def test_database_names_from_the_manifest_or_the_environment_are_validated(monkeypatch):
    assert backup.valid_name("matrix_2") == "matrix_2"
    for bad in ("matrix'; DROP", "a-b", "", None, "1abc"):
        with pytest.raises(backup.BackupError):
            backup.valid_name(bad)


def test_clickhouse_database_is_the_stack_one_not_the_shell_one(monkeypatch, capsys):
    """Z1 do Ciclo 7 (H1-02): the compose never passes MATRIX_CLICKHOUSE_DATABASE to the api, so the stack always
    uses `matrix`; a shell with the load-test database exported used to back up (and restore) the wrong one."""
    monkeypatch.setenv("MATRIX_CLICKHOUSE_DATABASE", "matrix_load")
    assert backup.ch_database() == "matrix"
    backup.warn_host_ch_database()
    captured = capsys.readouterr()
    assert "matrix_load" in captured.err + captured.out
    monkeypatch.setenv("MATRIX_CLICKHOUSE_DATABASE", "x' OR 1")
    assert backup.ch_database() == "matrix"
    compose_text = (ROOT / "deploy" / "compose.yaml").read_text()
    assert "MATRIX_CLICKHOUSE_DATABASE" not in compose_text


def test_parse_alembic_heads():
    assert backup.parse_alembic_heads("0016 (head)\n") == {"0016"}
    assert backup.parse_alembic_heads("INFO  [alembic] ...\n0015 (head)\n0016 (head)\n") == {"0015", "0016"}
    assert backup.parse_alembic_heads("") == set()


def test_restore_refuses_when_the_migrate_image_is_behind_the_code(tmp_path, monkeypatch):
    """Z1 do Ciclo 7 (H1-01): the backup revision is checked against the checkout, but the image migrates. After a
    git pull without a rebuild, the old image's `alembic upgrade head` failed with PostgreSQL already swapped."""
    directory, _ = _backup_dir(tmp_path)
    monkeypatch.setattr(backup, "docker_endpoint", lambda environ=None: "unix:///var/run/docker.sock")
    monkeypatch.setattr(backup, "code_revisions", lambda: {"0001": None, "0002": "0001"})
    calls: list[tuple[str, ...]] = []

    class ImageBehind:
        def run(self, *args, **kwargs):
            calls.append(args)
            if args[:1] == ("run",) and "heads" in args:
                return "0001 (head)\n"
            raise AssertionError(f"touched the stack after the image check failed: {args}")

    with pytest.raises(backup.Refused, match="imagem do serviço migrate"):
        backup.cmd_restore(ImageBehind(), directory, confirm=True)
    assert calls == [("run", "--rm", "--no-deps", "migrate", "alembic", "heads")]

    class ImageCurrent(ImageBehind):
        def run(self, *args, **kwargs):
            calls.append(args)
            if "heads" in args:
                return "0002 (head)\n"
            raise RuntimeError("stop here")

    calls.clear()
    with pytest.raises(RuntimeError, match="stop here"):
        backup.cmd_restore(ImageCurrent(), directory, confirm=True)
    assert calls[0][-1] == "heads" and calls[1][0] == "up"


# --- Ciclo 8 P1 (AND-103): the time of the last backup that finished, for the stale-backup alert ---


def test_backup_status_text_is_prometheus_text_format():
    text = backup.backup_status_text(1766150000.25, 12345)
    lines = text.splitlines()
    assert "matrix_backup_last_success_timestamp_seconds 1766150000.250" in lines
    assert "matrix_backup_last_size_bytes 12345" in lines
    assert "# TYPE matrix_backup_last_success_timestamp_seconds gauge" in lines
    assert text.endswith("\n")
    assert "/" not in text.replace("# HELP", "")  # no path of the backup leaks into the metric


def test_write_backup_status_is_atomic_and_world_readable(tmp_path):
    status_dir = tmp_path / "textfile"
    (status_dir).mkdir()
    (status_dir / f".{backup.STATUS_FILE}.tmp").write_text("leftover of an interrupted write")
    assert backup.write_backup_status(100.0, 7, status_dir)
    target = status_dir / backup.STATUS_FILE
    assert "matrix_backup_last_size_bytes 7" in target.read_text()
    assert oct(target.stat().st_mode & 0o777) == "0o644"
    assert sorted(p.name for p in status_dir.iterdir()) == [backup.STATUS_FILE]
    assert backup.write_backup_status(200.0, 8, status_dir)  # replaces the previous one
    assert "matrix_backup_last_success_timestamp_seconds 200.000" in target.read_text()


def test_write_backup_status_never_fails_the_backup(tmp_path, capsys):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    assert backup.write_backup_status(1.0, 1, blocker / "textfile") is False
    assert "AVISO" in capsys.readouterr().out


def test_status_dir_is_the_one_backup_status_mounts():
    compose = (ROOT / "deploy" / "compose.yaml").read_text()
    assert "./observability/textfile:/textfile:ro" in compose
    assert backup.STATUS_DIR == ROOT / "deploy" / "observability" / "textfile"
    assert (backup.STATUS_DIR / ".gitignore").exists()


def test_ch_restore_skips_the_insert_of_an_empty_table(tmp_path, monkeypatch):
    """clickhouse-client refuses an INSERT with no data (NO_DATA_TO_INSERT): an empty table is only a CREATE."""
    ddl = "CREATE TABLE matrix.spans (`id` String) ENGINE = MergeTree ORDER BY id"
    section = {"tables": {"spans": {"engine": "MergeTree", "rows": 0, "file": "clickhouse.spans.native.gz", "create": ddl}}}
    sent: list[str] = []

    class FakeCompose:
        def stream_in(self, command, path, compressed=False):
            sent.append(" ".join(command))

    monkeypatch.setattr(backup, "_ch", lambda compose, query: "")
    monkeypatch.setattr(backup, "_ch_cmd", lambda compose, query, *extra: [query])
    monkeypatch.setattr(backup, "ch_count", lambda compose, db, table, engine: 0)
    monkeypatch.setattr(backup, "ch_database_exists", lambda compose, db: False)
    backup.ch_restore(FakeCompose(), tmp_path, section, "matrix", "matrix_before")
    assert sent == []
    section["tables"]["spans"]["rows"] = 1
    monkeypatch.setattr(backup, "ch_count", lambda compose, db, table, engine: 1)
    backup.ch_restore(FakeCompose(), tmp_path, section, "matrix", "matrix_before")
    assert len(sent) == 1


# --- Ciclo 8 R2 (AND-130): the PostgreSQL counts right after pg_restore (H1-06) and the local Docker (H1-07) ---


@pytest.mark.parametrize(
    "endpoint, local",
    [
        ("", True),
        ("unix:///var/run/docker.sock", True),
        ("unix:///Users/andre/.colima/default/docker.sock", True),
        ("npipe:////./pipe/docker_engine", True),
        ("tcp://127.0.0.1:2375", True),
        ("tcp://localhost:2376", True),
        ("tcp://[::1]:2375", True),
        ("tcp://192.168.0.10:2375", False),
        ("tcp://docker.example.com:2376", False),
        ("ssh://user@build-box", False),
    ],
)
def test_is_local_docker(endpoint, local):
    assert backup.is_local_docker(endpoint) is local


def test_docker_endpoint_prefers_docker_host_over_the_context():
    assert backup.docker_endpoint({"DOCKER_HOST": "ssh://user@other"}) == "ssh://user@other"


def test_restore_refuses_a_remote_docker_unless_allowed(tmp_path, monkeypatch, capsys):
    """H1-07: the restore followed DOCKER_HOST (or the docker context) wherever it pointed and would wipe another
    machine's stack. It now refuses before any compose command, unless --allow-remote-docker."""
    directory, _ = _backup_dir(tmp_path)
    monkeypatch.setattr(backup, "code_revisions", lambda: {"0001": None})
    monkeypatch.setenv("DOCKER_HOST", "ssh://user@build-box")

    class NoDocker:
        def __getattr__(self, name):
            raise AssertionError(f"docker compose used before the Docker check: {name}")

    with pytest.raises(backup.Refused, match="ALLOW_REMOTE_DOCKER=1"):
        backup.cmd_restore(NoDocker(), directory, confirm=True)

    class StopAtImageCheck:
        def run(self, *args, **kwargs):
            raise RuntimeError("past the Docker check")

    with pytest.raises(RuntimeError, match="past the Docker check"):
        backup.cmd_restore(StopAtImageCheck(), directory, confirm=True, allow_remote_docker=True)
    assert "ssh://user@build-box" in capsys.readouterr().out


def test_main_passes_allow_remote_docker(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(backup.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(
        backup, "cmd_restore", lambda compose, directory, confirm, allow: seen.update(confirm=confirm, allow=allow)
    )
    assert backup.main(["restore", str(tmp_path), "--confirm", "--allow-remote-docker"]) == 0
    assert seen == {"confirm": True, "allow": True}


def test_makefile_restore_passes_allow_remote_docker():
    makefile = (ROOT / "Makefile").read_text()
    assert "$(if $(filter 1,$(ALLOW_REMOTE_DOCKER)),--allow-remote-docker)" in makefile


class _FakeRestoreStack:
    """Records the SQL and the stream of a pg_restore; the restored database holds `restored` rows per table."""

    def __init__(self, restored: dict[str, int]) -> None:
        self.restored = restored
        self.sql: list[str] = []
        self.streamed: list[str] = []

    def cmd(self, *args, **kwargs):
        return list(args)

    def stream_in(self, command, source, compressed):
        self.streamed.append(command[3])


def _patch_pg(monkeypatch, stack: _FakeRestoreStack) -> list[str]:
    counted: list[str] = []
    monkeypatch.setattr(backup, "_psql", lambda compose, sql, database=backup.PG_DATABASE: stack.sql.append(sql) or "")
    monkeypatch.setattr(backup, "pg_database_exists", lambda compose, name: True)

    def counts(compose, database=backup.PG_DATABASE):
        counted.append(database)
        return dict(stack.restored)

    monkeypatch.setattr(backup, "pg_counts", counts)
    return counted


def test_pg_restore_checks_the_counts_before_swapping_the_databases(tmp_path, monkeypatch):
    """H1-06: a backup of an older schema is migrated after the swap, so the counts after the restore were never
    compared for PostgreSQL. They are now compared on `matrix_restore`, right after pg_restore, and a mismatch
    leaves the live database where it was."""
    stack = _FakeRestoreStack({"users": 2, "runs": 5})
    counted = _patch_pg(monkeypatch, stack)
    with pytest.raises(backup.BackupError, match="não batem") as exc:
        backup.pg_restore(stack, tmp_path / "postgres.dump", "matrix_old", expected={"users": 2, "runs": 6})
    assert "PostgreSQL runs: backup 6, agora 5" in str(exc.value)
    assert counted == [backup.PG_RESTORE_DATABASE]
    assert not [q for q in stack.sql if q.startswith("ALTER DATABASE")]  # the live database was not touched

    stack.sql.clear()
    backup.pg_restore(stack, tmp_path / "postgres.dump", "matrix_old", expected={"users": 2, "runs": 5})
    renames = [q for q in stack.sql if q.startswith("ALTER DATABASE")]
    assert renames == ['ALTER DATABASE "matrix" RENAME TO "matrix_old"', 'ALTER DATABASE "matrix_restore" RENAME TO "matrix"']


def test_restore_compares_the_postgres_counts_of_an_older_schema_before_the_migrate(tmp_path, monkeypatch):
    """H1-06, through cmd_restore: with a backup one revision behind the code, the manifest's PostgreSQL counts reach
    pg_restore, which compares them before the migrate runs."""
    directory, manifest = _backup_dir(tmp_path)
    manifest["postgres"] = {"database": "matrix", "file": "postgres.dump", "tables": {"users": 3}}
    (directory / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(backup, "code_revisions", lambda: {"0001": None, "0002": "0001"})
    monkeypatch.setattr(backup, "docker_endpoint", lambda environ=None: "")
    monkeypatch.setattr(backup, "check_image_head", lambda compose, head: None)
    order: list[str] = []

    class Stack:
        def run(self, *args, **kwargs):
            order.append(" ".join(args))
            if args[:2] == ("run", "--rm") and "migrate" in args:
                raise RuntimeError("stop at the migrate")
            return ""

        def running(self):
            return set()

    def fake_pg_restore(compose, source, old_name, expected=None):
        order.append(f"pg_restore {expected}")

    monkeypatch.setattr(backup, "pg_restore", fake_pg_restore)
    with pytest.raises(backup.BackupError, match="stop at the migrate"):
        backup.cmd_restore(Stack(), directory, confirm=True)
    assert order.index("pg_restore {'users': 3}") < order.index("run --rm migrate")
