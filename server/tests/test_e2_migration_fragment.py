"""The E2 fragment (`e2_judge_provenance.py`: schema in revision 0011, backfill in 0012) matches the models."""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations

from matrix_server.storage import models
from matrix_server.storage.db import Base, make_engine

FRAGMENT = Path(__file__).resolve().parents[1] / "migrations" / "fragments" / "e2_judge_provenance.py"


def _fragment():
    spec = importlib.util.spec_from_file_location("e2_judge_provenance", FRAGMENT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _apply(engine: sa.Engine, fn) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        fn()


def _e2_diff(engine: sa.Engine) -> list:
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    return [d for d in diff if "online_eval_not_evaluated" in str(d) or "scores" in str(d)]


def test_upgrade_over_the_previous_schema_matches_the_models(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/m.db")
    fragment = _fragment()
    Base.metadata.create_all(engine)
    _apply(engine, fragment.downgrade)  # the schema before E2
    scores = sa.Table("scores", sa.MetaData(), autoload_with=engine)
    assert "simulated" not in scores.c
    base = {"project_id": "p", "trace_id": "t", "name": "n", "value": 1.0, "source": "llm",
            "created_at": datetime.now(UTC)}
    with engine.begin() as conn:
        conn.execute(scores.insert(), [
            {**base, "id": uuid.uuid4().hex, "label": "heuristic", "dedup_key": "online:e:t:s"},
            {**base, "id": uuid.uuid4().hex, "label": None, "dedup_key": None},
        ])
    _apply(engine, fragment.upgrade)
    assert _e2_diff(engine) == []

    def kinds():
        with engine.connect() as conn:
            rows = conn.execute(sa.select(models.Score.judge_kind, models.Score.simulated)
                                .order_by(models.Score.judge_kind.is_(None))).all()
        return [tuple(r) for r in rows]

    # The schema step does not scan `scores` (that would run under the ADD COLUMN's exclusive lock)...
    assert kinds() == [(None, False), (None, False)]
    _apply(engine, fragment.backfill)  # ...revision 0012 does, in its own transaction
    assert kinds() == [("heuristic", True), (None, False)]
    _apply(engine, fragment.backfill)  # idempotent
    assert kinds() == [("heuristic", True), (None, False)]
    engine.dispose()


def test_index_by_eval_and_discarded_counts(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/d.db")
    fragment = _fragment()
    Base.metadata.create_all(engine)
    assert "ix_online_eval_not_evaluated_eval" in {i["name"] for i in sa.inspect(engine).get_indexes(fragment.TABLE)}
    now = datetime.now(UTC)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO online_evals (id, project_id, name, metric, params, sampling_rate, filter, "
                             "enabled, created_at) VALUES ('e1', 'p', 'n', 'm', '{}', 1.0, '{}', 1, :ts)"), {"ts": now})
        conn.execute(sa.insert(models.Score), [
            {"id": "s1", "project_id": "p", "trace_id": "t", "name": "n", "value": 1.0, "source": "llm",
             "judge_kind": "llm", "judge_model": "qwen", "created_at": now},
            {"id": "s2", "project_id": "p", "trace_id": "t", "name": "n", "value": 1.0, "source": "api",
             "judge_kind": None, "judge_model": None, "created_at": now},
        ])
        conn.execute(sa.insert(models.OnlineEvalNotEvaluated), [
            {"id": "x1", "project_id": "p", "online_eval_id": "e1", "trace_id": "t", "span_id": "s", "reason": "r",
             "created_at": now},
        ])
    with engine.connect() as conn:
        assert fragment.discarded(conn) == {"scores (judge provenance)": 1, fragment.TABLE: 1}
    engine.dispose()
