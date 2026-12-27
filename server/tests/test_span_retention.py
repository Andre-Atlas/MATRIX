"""`MATRIX_SPAN_RETENTION_DAYS` (docs/retention.md): off by default, applied by the API when it starts, and on a real
ClickHouse it deletes only the spans past the deadline, the ones already stored included."""

from __future__ import annotations

import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from matrix_server.config import Settings
from matrix_server.domain.spans import Span
from matrix_server.storage.spans import ClickHouseSpanStore, MemorySpanStore, apply_span_retention

CLICKHOUSE_URL = os.environ.get("MATRIX_TEST_CLICKHOUSE_URL")


class _Result:
    def __init__(self, rows):
        self.result_rows = rows


class _Client:
    """Answers the DDL of a table and applies the two ALTERs to it."""

    def __init__(self, ttl: str = ""):
        self.ttl, self.commands = ttl, []

    def query(self, sql, parameters=None):
        return _Result([(f"CREATE TABLE matrix.spans (...) ORDER BY x {self.ttl} SETTINGS index_granularity = 8192",)])

    def command(self, sql, parameters=None):
        self.commands.append(sql)
        self.ttl = "" if sql.endswith("REMOVE TTL") else "TTL" + sql.split("MODIFY TTL")[1]


def _store(ttl: str = "") -> tuple[ClickHouseSpanStore, _Client]:
    client = _Client(ttl)
    return ClickHouseSpanStore("http://ch:8123", "matrix", client=client), client


def test_off_by_default_and_when_empty(monkeypatch):
    monkeypatch.delenv("MATRIX_SPAN_RETENTION_DAYS", raising=False)
    assert Settings().span_retention_days is None
    monkeypatch.setenv("MATRIX_SPAN_RETENTION_DAYS", "")
    assert Settings().span_retention_days is None
    monkeypatch.setenv("MATRIX_SPAN_RETENTION_DAYS", "90")
    assert Settings().span_retention_days == 90


@pytest.mark.parametrize("value", ["0", "1", "6", "-90", "3651", "90d"])
def test_a_short_or_odd_deadline_is_refused(monkeypatch, value):
    monkeypatch.setenv("MATRIX_SPAN_RETENTION_DAYS", value)
    with pytest.raises(ValidationError):
        Settings()


def test_without_a_deadline_the_table_is_not_touched():
    store, client = _store()
    apply_span_retention(store, None)
    assert client.commands == []


def test_a_deadline_is_written_once_and_taken_off_when_emptied():
    store, client = _store()
    apply_span_retention(store, 90)
    apply_span_retention(store, 90)  # a restart
    assert client.commands == ["ALTER TABLE `matrix`.`spans` MODIFY TTL toDateTime(start_time) + toIntervalDay(90)"]
    apply_span_retention(store, 30)
    assert store.retention_days() == 30
    apply_span_retention(store, None)
    assert client.commands[-1] == "ALTER TABLE `matrix`.`spans` REMOVE TTL" and len(client.commands) == 3


def test_a_ttl_written_by_hand_stays_without_a_deadline():
    store, client = _store("TTL toDateTime(start_time) + toIntervalMonth(6)")
    apply_span_retention(store, None)
    assert client.commands == []


def test_a_failure_does_not_stop_the_api(caplog):
    store, client = _store()
    client.command = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no rights"))
    apply_span_retention(store, 90)
    assert "could not apply MATRIX_SPAN_RETENTION_DAYS" in caplog.text


def test_the_memory_store_ignores_it():
    apply_span_retention(MemorySpanStore(), 90)


def _span(project: str, n: int, age_days: float) -> Span:
    start = datetime.now(UTC) - timedelta(days=age_days)
    return Span(project_id=project, trace_id=f"{n:032x}", span_id=f"{n:016x}", name="s", start_time=start,
                end_time=start + timedelta(seconds=1))


def test_real_clickhouse_deletes_only_what_expired():
    if not CLICKHOUSE_URL:
        pytest.skip("MATRIX_TEST_CLICKHOUSE_URL not set")
    store = ClickHouseSpanStore(CLICKHOUSE_URL, f"matrix_test_ret_{uuid.uuid4().hex[:10]}", async_insert=False)
    try:
        store.ensure_schema()
        store.insert([_span("p", 1, 200), _span("p", 2, 91), _span("p", 3, 89), _span("p", 4, 0)])
        apply_span_retention(store, None)
        assert store.retention_days() is None and len(_ids(store)) == 4

        apply_span_retention(store, 90)
        assert store.retention_days() == 90
        store.ensure_schema()  # the next start of any process keeps it
        assert store.retention_days() == 90
        deadline = time.monotonic() + 60
        while len(_ids(store)) > 2 and time.monotonic() < deadline:
            store._client.command(f"OPTIMIZE TABLE {store.table} FINAL")
            time.sleep(0.5)
        assert _ids(store) == {f"{3:032x}", f"{4:032x}"}

        apply_span_retention(store, None)
        assert store.retention_days() is None
        store.insert([_span("p", 5, 200)])
        store._client.command(f"OPTIMIZE TABLE {store.table} FINAL")
        assert f"{5:032x}" in _ids(store)
    finally:
        store.drop_database()


def _ids(store: ClickHouseSpanStore) -> set[str]:
    return {t.trace_id for t in store.list_traces("p", limit=50)[0]}
