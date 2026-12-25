"""Z1 of cycle 10 (AND-129): the deliveries of the rule webhooks no longer grow without bound (left open by U1,
AND-124). Settled ones past their retention are deleted by the `runs.reaper`, in batches."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy import select

from matrix_server import rule_webhooks
from matrix_server.runs import service as runs_service
from matrix_server.storage.db import Base, init_db, make_engine, make_session_factory, utcnow
from matrix_server.storage.models import Rule, RuleWebhookDelivery
from matrix_server.workers import runner

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
OLD = rule_webhooks.DELIVERY_RETENTION + timedelta(days=1)
NEW = rule_webhooks.DELIVERY_RETENTION - timedelta(days=1)


@pytest.fixture(params=["sqlite", "postgres"])
def factory(request, tmp_path):
    if request.param == "sqlite":
        eng = make_engine(f"sqlite:///{tmp_path / 'matrix.db'}")
    else:
        if not PG_URL:
            pytest.skip("MATRIX_TEST_DATABASE_URL not set")
        eng = make_engine(PG_URL)
        Base.metadata.drop_all(eng)
    init_db(eng)
    yield make_session_factory(eng)
    if request.param == "postgres":
        Base.metadata.drop_all(eng)
    eng.dispose()


def _seed(factory, rows) -> None:
    with factory() as s, s.begin():
        for rule_id in ("r1", "r2"):
            s.add(Rule(id=rule_id, project_id="p1", name=rule_id, condition={"status": "error"}, actions=["webhook"]))
        s.flush()
        for i, (rule_id, status, age) in enumerate(rows):
            s.add(RuleWebhookDelivery(id=f"{rule_id}-{status}-{i}", project_id="p1", rule_id=rule_id, trace_id=f"t{i}",
                                      reason="x", status=status, created_at=utcnow() - age))


def _ids(factory) -> set[str]:
    with factory() as s:
        return set(s.scalars(select(RuleWebhookDelivery.id)))


ROWS = [("r1", "delivered", OLD), ("r1", "failed", OLD), ("r2", "skipped", OLD), ("r2", "queued", OLD),
        ("r1", "delivered", NEW), ("r2", "failed", NEW)]
KEPT = {"r2-queued-3", "r1-delivered-4", "r2-failed-5"}


def test_only_settled_deliveries_past_the_retention_are_deleted(factory):
    _seed(factory, ROWS)
    with factory() as s, s.begin():
        assert rule_webhooks.purge_deliveries(s) == 3
        assert rule_webhooks.purge_deliveries(s) == 0  # idempotent
    assert _ids(factory) == KEPT


def test_the_purge_is_bounded_and_drains_a_backlog(factory):
    _seed(factory, [("r1", "delivered", OLD)] * 7)
    with factory() as s, s.begin():
        assert rule_webhooks.purge_deliveries(s, limit=2, max_batches=2) == 4
        assert rule_webhooks.purge_deliveries(s, limit=2) == 3


def test_the_reaper_deletes_old_deliveries(factory):
    runner.load_handler_modules(["matrix_server.workers.run_handlers"])
    _seed(factory, ROWS)
    with factory() as s, s.begin():
        assert runs_service.ensure_reaper_scheduled(s) is True
    assert runner.run_once(factory, "w")
    assert _ids(factory) == KEPT


def test_the_search_uses_the_index_of_each_rule(factory):
    """With nothing to delete, which is every minute, the whole table is not read."""
    _seed(factory, [("r1", "delivered", NEW)] * 3000)
    seen: list[tuple[str, object]] = []
    with factory() as s:
        engine = s.get_bind()
        with engine.begin() as conn:
            conn.execute(sa.text("ANALYZE"))
        sa.event.listen(engine, "before_cursor_execute",
                        lambda _c, _cur, sql, params, *_: seen.append((sql, params)))
        rule_webhooks.purge_deliveries(s)
        sql, params = next(q for q in list(seen) if "rule_webhook_deliveries" in q[0])
        explain = "EXPLAIN " if engine.dialect.name == "postgresql" else "EXPLAIN QUERY PLAN "
        plan = "\n".join(str(tuple(r)) for r in s.connection().exec_driver_sql(explain + sql, params))
    assert "ix_rule_webhook_deliveries_rule_created" in plan, plan
