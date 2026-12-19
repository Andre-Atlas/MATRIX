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
    monkeypatch.setenv("MATRIX_CLICKHOUSE_DATABASE", "x' OR 1")
    with pytest.raises(backup.BackupError):
        backup.ch_database()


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


# --------------------------------------------------------------------------- W1 (Ciclo 7): the backup marker


def test_backup_marker_sql_quotes_everything_and_keeps_only_plain_detail():
    sql = backup.backup_marker_sql("x'; DROP TABLE users; --", "2026-12-19T13:00:00Z", {"a": "it's", "b": [1], "n": 3})
    assert "DROP TABLE users" not in sql  # an odd folder name becomes the generic target
    assert "'backup'" in sql
    assert "it''s" in sql and '"b"' not in sql and '"n": 3' in sql
    assert sql.count("platform.backup") == 2
    good = backup.backup_marker_sql("20261219T130000Z", "2026-12-19T13:00:00Z", {})
    assert "'20261219T130000Z'" in good and "project_id IS NULL" in good


def test_counts_leave_the_backup_markers_out(monkeypatch):
    answers = {backup._PG_COUNTS: "audit_log|7\nusers|2", backup._PG_MARKERS: "3"}
    monkeypatch.setattr(backup, "_psql", lambda compose, sql, database=backup.PG_DATABASE: answers[sql])
    assert backup.pg_counts(object()) == {"audit_log": 4, "users": 2}


def test_a_failed_marker_only_warns(monkeypatch, tmp_path, capsys):
    def broken(*_a, **_k):
        raise backup.BackupError("psql gone")

    monkeypatch.setattr(backup, "_psql", broken)
    backup.record_backup(object(), tmp_path, "", {"files": {"postgres.dump": {"bytes": 10}}})
    captured = capsys.readouterr()
    assert "não ficou registrado" in captured.err + captured.out


PG_URL = __import__("os").environ.get("MATRIX_TEST_DATABASE_URL")


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_marker_lands_once_and_feeds_the_metric():
    """The INSERT the script sends to psql, run on a real PostgreSQL, is what the API's gauge reads."""
    from sqlalchemy import func, select, text

    from matrix_server import metrics_http
    from matrix_server.storage.db import Base, init_db, make_engine, make_session_factory
    from matrix_server.storage.models import AuditLog

    eng = make_engine(PG_URL)
    Base.metadata.drop_all(eng)
    init_db(eng)
    try:
        sql = backup.backup_marker_sql("20261219T130000Z", "2026-12-19T13:00:00Z", {"bytes": 123, "format": 1})
        with eng.begin() as conn:
            conn.execute(text(sql))
            conn.execute(text(backup.backup_marker_sql("20261219T130000Z", "2026-12-19T14:00:00Z", {})))
        factory = make_session_factory(eng)
        with factory() as s:
            assert s.execute(select(func.count()).select_from(AuditLog)).scalar_one() == 1
            row = s.execute(select(AuditLog)).scalar_one()
            assert row.actor_kind == "system" and row.project_id is None and row.detail == {"bytes": 123, "format": 1}
        assert metrics_http._last_backup(factory, "postgresql") == pytest.approx(1797685200.0)
    finally:
        Base.metadata.drop_all(eng)
        eng.dispose()
