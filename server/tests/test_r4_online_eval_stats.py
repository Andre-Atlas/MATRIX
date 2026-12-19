"""The online-eval list reads every eval's stats without scanning `scores` (database review of E2, then D1).

Since D1 the counts live in `online_eval_stats`: the list does one lookup there and none in `scores` or
`online_eval_not_evaluated`. Rows written straight to the tables (as here) are counted by `recount()`, the repair
path and the computation revision 0014 backfills with; the worker keeps the counts itself
(`test_d1_online_eval_stats.py`)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import event, insert
from test_online_evals import _create, env  # noqa: F401  (env is a fixture)

from matrix_server.storage import online_eval_stats
from matrix_server.storage.models import OnlineEval, OnlineEvalNotEvaluated, Score


def test_stats_of_every_eval_in_one_lookup_after_a_recount(env):  # noqa: F811
    app, client, auth = env
    ids = []
    for name in ("a", "b", "c"):
        resp = _create(client, auth, name=name)
        assert resp.status_code == 201, resp.text
        ids.append(resp.json()["id"])
    with app.state.session_factory() as db:
        pid = db.get(OnlineEval, ids[0]).project_id
    now = datetime.now(UTC)

    def score(i: int, key: str | None, simulated: bool) -> dict:
        return {"id": f"s{i}", "project_id": pid, "trace_id": "t", "name": "n", "value": 1.0, "source": "llm",
                "dedup_key": key, "simulated": simulated, "judge_kind": None, "judge_model": None, "created_at": now}

    with app.state.session_factory() as db, db.begin():
        db.execute(insert(Score), [
            score(1, f"online:{ids[0]}:t:1", False),
            score(2, f"online:{ids[0]}:t:2", True),
            score(3, f"online:{ids[1]}:t:1", True),
            score(4, None, False),  # a manual score: no eval's
            score(5, "online:ffffffffffffffffffffffffffffffff:t:1", False),  # a deleted eval's
            score(6, f"online:{ids[2]}x:t:1", False),  # an id that only starts with eval c's
        ])
        db.execute(insert(OnlineEvalNotEvaluated), [
            {"id": "n1", "project_id": pid, "online_eval_id": ids[1], "trace_id": "t", "span_id": "2",
             "reason": "r", "created_at": now},
            {"id": "n2", "project_id": pid, "online_eval_id": ids[2], "trace_id": "t", "span_id": "1",
             "reason": "r", "created_at": now},
        ])

    with app.state.session_factory() as db, db.begin():
        assert online_eval_stats.recount(db, pid) == 3

    statements: list[str] = []

    def record(_conn, _cursor, statement, *_args) -> None:
        statements.append(statement)

    event.listen(app.state.db_engine, "before_cursor_execute", record)
    try:
        items = client.get("/api/v1/online-evals", headers=auth).json()["items"]
    finally:
        event.remove(app.state.db_engine, "before_cursor_execute", record)
    stats = {i["name"]: i["stats"] for i in items}
    assert stats == {
        "a": {"scored": 2, "scored_simulated": 1, "not_evaluated": 0, "not_evaluated_rate": 0.0},
        "b": {"scored": 1, "scored_simulated": 1, "not_evaluated": 1, "not_evaluated_rate": 0.5},
        "c": {"scored": 0, "scored_simulated": 0, "not_evaluated": 1, "not_evaluated_rate": 1.0},
    }
    assert sum("FROM online_eval_stats" in s for s in statements) == 1, statements
    assert not any("FROM scores" in s or "FROM online_eval_not_evaluated" in s for s in statements), statements
