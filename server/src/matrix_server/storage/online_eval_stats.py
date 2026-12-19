"""Running counts of the online evals (D1, ciclo 5; table `online_eval_stats`, revision 0014).

`GET /online-evals` used to count every online score of the project on each call (one grouped pass over
`scores`, 493 ms with 500 thousand scores on PostgreSQL 16). The counts now live in one row per eval:

- `scored`, `scored_simulated`: online scores the eval recorded (`dedup_key` `online:{eval}:{trace}:{span}`),
  and how many of them the offline heuristic judged.
- `not_evaluated`: rows of `online_eval_not_evaluated` for the eval.

Every writer of those two tables calls `bump()` in the same transaction as the row it counts, so a count commits
or rolls back with its row; today the only writer is `workers.online_handlers`. A new writer (or a delete) must
bump too. `recount()` rebuilds the rows from `scores` and `online_eval_not_evaluated`: revision 0014 runs the
same computation as its backfill, and it repairs the counts if they ever drift.

The upsert takes a row lock on the eval's counter until the transaction ends, so jobs of the same eval serialise
their last statement; the handler bumps after its other writes to keep that window short.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import case, delete, func, literal_column, select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from matrix_server.storage.db import utcnow
from matrix_server.storage.models import OnlineEval, OnlineEvalNotEvaluated, OnlineEvalStats, Score

ONLINE_PREFIX = "online:"  # online-eval score dedup keys: "online:{eval_id}:{trace_id}:{span_id}"
COUNTERS = ("scored", "scored_simulated", "not_evaluated")


def _insert(session: Session):
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        return postgresql.insert(OnlineEvalStats)
    if dialect == "sqlite":
        return sqlite.insert(OnlineEvalStats)
    raise RuntimeError(f"online_eval_stats: unsupported database {dialect!r}")


def bump(
    session: Session,
    project_id: str,
    online_eval_id: str,
    *,
    scored: int = 0,
    scored_simulated: int = 0,
    not_evaluated: int = 0,
) -> None:
    """Add the deltas to the eval's counters (creating its row), in the caller's transaction."""
    if not (scored or scored_simulated or not_evaluated):
        return
    now = utcnow()
    stmt = _insert(session).values(
        online_eval_id=online_eval_id,
        project_id=project_id,
        scored=scored,
        scored_simulated=scored_simulated,
        not_evaluated=not_evaluated,
        updated_at=now,
    )
    table = OnlineEvalStats.__table__
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[table.c.online_eval_id],
            set_={
                "scored": table.c.scored + stmt.excluded.scored,
                "scored_simulated": table.c.scored_simulated + stmt.excluded.scored_simulated,
                "not_evaluated": table.c.not_evaluated + stmt.excluded.not_evaluated,
                "updated_at": stmt.excluded.updated_at,
            },
        )
    )


def stats_by_eval(session: Session, project_id: str, eval_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The counts of each eval in `eval_ids` (zero for an eval with no row yet), in one primary-key lookup."""
    rows = {
        row.online_eval_id: row
        for row in session.scalars(
            select(OnlineEvalStats).where(
                OnlineEvalStats.project_id == project_id, OnlineEvalStats.online_eval_id.in_(eval_ids)
            )
        )
    } if eval_ids else {}
    out: dict[str, dict[str, Any]] = {}
    for eval_id in eval_ids:
        row = rows.get(eval_id)
        n_scored = row.scored if row else 0
        n_missed = row.not_evaluated if row else 0
        total = n_scored + n_missed
        out[eval_id] = {
            "scored": n_scored,
            "scored_simulated": row.scored_simulated if row else 0,
            "not_evaluated": n_missed,
            "not_evaluated_rate": n_missed / total if total else None,
        }
    return out


def count_rows(session: Session, project_id: str | None = None) -> dict[str, dict[str, Any]]:
    """The counts computed from `scores` and `online_eval_not_evaluated`, for every existing eval (of one project
    when given): `{eval_id: {"project_id", "scored", "scored_simulated", "not_evaluated"}}`.

    One grouped pass over the online scores per distinct eval id length (ids are `new_id()` hex of a fixed
    length, so the id is a fixed-position substring of the key; a different length costs one more query)."""
    evals = select(OnlineEval.id, OnlineEval.project_id)
    if project_id is not None:
        evals = evals.where(OnlineEval.project_id == project_id)
    out: dict[str, dict[str, Any]] = {
        eval_id: {"project_id": pid, "scored": 0, "scored_simulated": 0, "not_evaluated": 0}
        for eval_id, pid in session.execute(evals).all()
    }
    if not out:
        return out
    for length in sorted({len(eval_id) for eval_id in out}):
        # Literal positions, not bind parameters: PostgreSQL would see `substr(k, $1, $2)` in SELECT and
        # `substr(k, $3, $4)` in GROUP BY as different expressions.
        eval_key = func.substr(
            Score.dedup_key, literal_column(str(len(ONLINE_PREFIX) + 1)), literal_column(str(int(length)))
        )
        query = (
            select(
                Score.project_id,
                eval_key,
                func.count(Score.id),
                func.sum(case((Score.simulated.is_(True), 1), else_=0)),
            )
            .where(
                Score.dedup_key.like(f"{ONLINE_PREFIX}%"),
                # The id ends where the key's next ':' is, so a shorter id never matches a longer one's prefix.
                func.substr(Score.dedup_key, literal_column(str(len(ONLINE_PREFIX) + 1 + int(length))), 1) == ":",
            )
            .group_by(Score.project_id, eval_key)
        )
        if project_id is not None:
            query = query.where(Score.project_id == project_id)
        for pid, eval_id, n, n_simulated in session.execute(query).all():
            entry = out.get(eval_id)
            if entry is None or entry["project_id"] != pid:
                continue  # a deleted eval's scores
            entry["scored"] += int(n)
            entry["scored_simulated"] += int(n_simulated or 0)
    missed = select(
        OnlineEvalNotEvaluated.project_id, OnlineEvalNotEvaluated.online_eval_id, func.count(OnlineEvalNotEvaluated.id)
    ).group_by(OnlineEvalNotEvaluated.project_id, OnlineEvalNotEvaluated.online_eval_id)
    if project_id is not None:
        missed = missed.where(OnlineEvalNotEvaluated.project_id == project_id)
    for pid, eval_id, n in session.execute(missed).all():
        entry = out.get(eval_id)
        if entry is not None and entry["project_id"] == pid:
            entry["not_evaluated"] += int(n)
    return out


def recount(session: Session, project_id: str | None = None) -> int:
    """Rebuild the counter rows (of one project, or all) from the rows they count; returns how many evals.
    The caller commits.

    Safe with workers running: on PostgreSQL the table is locked first (SHARE ROW EXCLUSIVE, until the commit), so
    a worker that already bumped commits before the count reads its row, and one that has not yet bumped waits and
    adds its +1 after the rebuild. SQLite has a single writer."""
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("LOCK TABLE online_eval_stats IN SHARE ROW EXCLUSIVE MODE"))
    counts = count_rows(session, project_id)
    stmt = delete(OnlineEvalStats)
    if project_id is not None:
        stmt = stmt.where(OnlineEvalStats.project_id == project_id)
    session.execute(stmt)
    now = utcnow()
    rows = [
        {"online_eval_id": eval_id, "updated_at": now, **{k: entry[k] for k in ("project_id", *COUNTERS)}}
        for eval_id, entry in counts.items()
        if any(entry[k] for k in COUNTERS)
    ]
    if rows:
        session.execute(OnlineEvalStats.__table__.insert(), rows)
    return len(rows)
