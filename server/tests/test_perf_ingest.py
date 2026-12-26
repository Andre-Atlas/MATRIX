"""Ingestion waits less, with the same guarantee: a 200 still means stored (docs/atlas/2026-12-25-otimizacao)."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import event, func, select
from test_span_store import mk

from matrix_server import rules
from matrix_server.auth import create_project
from matrix_server.runs.store import ClickHouseMetricStore
from matrix_server.storage.db import Base, make_engine, make_session_factory
from matrix_server.storage.models import Alert, Rule
from matrix_server.storage.spans import ClickHouseSpanStore, MemorySpanStore

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")


@pytest.mark.parametrize("store", [ClickHouseSpanStore, ClickHouseMetricStore])
def test_clickhouse_answers_only_after_storing_and_gathers_for_at_most_50_ms(store):
    settings = store("http://unused", client=object())._insert_settings
    assert settings["async_insert"] == 1 and settings["wait_for_async_insert"] == 1
    assert settings["async_insert_busy_timeout_min_ms"] <= settings["async_insert_busy_timeout_max_ms"] == 50
    assert store("http://unused", client=object(), async_insert=False)._insert_settings == {}


@pytest.fixture(params=["sqlite", "postgres"])
def engine(request, tmp_path):
    if request.param == "postgres" and not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    eng = make_engine(f"sqlite:///{tmp_path}/rules.db" if request.param == "sqlite" else PG_URL)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


def test_a_project_without_trace_rules_costs_one_statement_outside_a_transaction(engine):
    factory = make_session_factory(engine)
    with factory() as db:
        project, _ = create_project(db, f"rules {uuid.uuid4().hex[:8]}", with_key=False)
        # a rule about scores says nothing about a trace: it must not bring the transaction back
        db.add(Rule(project_id=project.id, name="scores", condition={"score_name": "x", "lt": 1}, actions=["alert"]))
        db.commit()
        pid = project.id
    seen: list[str | None] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _statement(conn, *_args) -> None:
        seen.append(conn.get_execution_options().get("isolation_level"))

    store = MemorySpanStore()
    span = mk(pid, 1)
    store.insert([span])
    assert rules.evaluate_on_trace(factory, store, pid, [span]) == 0
    assert seen == ["AUTOCOMMIT"]


def test_a_rule_that_matches_still_fires_once_and_commits(engine):
    factory = make_session_factory(engine)
    with factory() as db:
        project, _ = create_project(db, f"rules {uuid.uuid4().hex[:8]}", with_key=False)
        db.add(Rule(project_id=project.id, name="slow", condition={"min_latency_ms": 1}, actions=["alert"]))
        db.commit()
        pid = project.id
    store = MemorySpanStore()
    span = mk(pid, 1)
    store.insert([span])
    fired = rules.evaluate_on_trace(factory, store, pid, [span])
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Alert).where(Alert.project_id == pid)) == fired == 1
