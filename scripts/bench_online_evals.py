"""Measure `GET /online-evals` against a PostgreSQL database with many online scores (D1, ciclo 5).

    seed    : one project, EVALS online evals, SCORES online scores spread over them (a fifth simulated),
              NOT_EVALUATED records and HUMAN scores without a dedup key. Run it on a database at the
              revision you want to measure from (e.g. 0012), then `alembic upgrade head` if needed.
    measure : runs the route's body (`list_online_evals`) REPEAT times after a warm-up and prints the
              median and p95 in milliseconds.

    MATRIX_DATABASE_URL=postgresql+psycopg://... uv run --project server python scripts/bench_online_evals.py seed
    MATRIX_DATABASE_URL=postgresql+psycopg://... uv run --project server python scripts/bench_online_evals.py measure

Only for a throwaway database: `seed` writes rows under the fixed project id below.
"""

from __future__ import annotations

import os
import statistics
import sys
import time

from matrix_server.storage.db import make_engine
from sqlalchemy import text
from sqlalchemy.orm import Session

PROJECT = "bench0000000000000000000000000d1"
EVALS = int(os.environ.get("BENCH_EVALS", "5"))
SCORES = int(os.environ.get("BENCH_SCORES", "500000"))
NOT_EVALUATED = int(os.environ.get("BENCH_NOT_EVALUATED", "20000"))
HUMAN = int(os.environ.get("BENCH_HUMAN", "50000"))
REPEAT = int(os.environ.get("BENCH_REPEAT", "30"))


def _eval_id(i: int) -> str:
    return f"{i:032x}"


def seed(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM scores WHERE project_id = :p"), {"p": PROJECT})
        conn.execute(text("DELETE FROM online_evals WHERE project_id = :p"), {"p": PROJECT})
        for i in range(EVALS):
            conn.execute(
                text(
                    "INSERT INTO online_evals (id, project_id, name, metric, params, sampling_rate, filter, enabled,"
                    " created_at) VALUES (:id, :p, :name, 'latency', '{}', 1.0, '{}', true, now())"
                ),
                {"id": _eval_id(i), "p": PROJECT, "name": f"bench-{i}"},
            )
        conn.execute(
            text(
                "INSERT INTO scores (id, project_id, trace_id, span_id, name, value, source, dedup_key, simulated,"
                " created_at)"
                " SELECT md5('s' || g), :p, md5('t' || g), substr(md5('sp' || g), 1, 16), 'bench', 0.5, 'llm',"
                " 'online:' || lpad(to_hex(g % :evals), 32, '0') || ':' || md5('t' || g) || ':'"
                " || substr(md5('sp' || g), 1, 16), (g % 7 = 0), now() - (g || ' seconds')::interval"
                " FROM generate_series(1, :n) AS g"
            ),
            {"p": PROJECT, "evals": EVALS, "n": SCORES},
        )
        conn.execute(
            text(
                "INSERT INTO scores (id, project_id, trace_id, name, value, source, simulated, created_at)"
                " SELECT md5('h' || g), :p, md5('ht' || g), 'human', 1.0, 'human', false, now()"
                " FROM generate_series(1, :n) AS g"
            ),
            {"p": PROJECT, "n": HUMAN},
        )
        conn.execute(
            text(
                "INSERT INTO online_eval_not_evaluated (id, project_id, online_eval_id, trace_id, span_id, reason,"
                " simulated, created_at)"
                " SELECT md5('ne' || g), :p, lpad(to_hex(g % :evals), 32, '0'), md5('net' || g),"
                " substr(md5('nes' || g), 1, 16), 'judge down', false, now()"
                " FROM generate_series(1, :n) AS g"
            ),
            {"p": PROJECT, "evals": EVALS, "n": NOT_EVALUATED},
        )
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("VACUUM ANALYZE scores"))
        conn.execute(text("VACUUM ANALYZE online_eval_not_evaluated"))
    print(f"seeded {SCORES} online scores, {HUMAN} human, {NOT_EVALUATED} not evaluated, {EVALS} evals")


def measure(engine) -> None:
    from matrix_server.api.online_evals import list_online_evals

    timings: list[float] = []
    out = None
    with Session(engine) as db:
        for i in range(REPEAT + 3):
            start = time.perf_counter()
            out = list_online_evals(db, PROJECT)
            elapsed = (time.perf_counter() - start) * 1000
            db.rollback()
            if i >= 3:  # warm-up
                timings.append(elapsed)
    timings.sort()
    p95 = timings[max(0, int(len(timings) * 0.95) - 1)]
    print(f"GET /online-evals body: median {statistics.median(timings):.1f} ms, p95 {p95:.1f} ms, n={len(timings)}")
    assert out is not None
    for item in out["items"]:
        print(f"  {item['name']}: {item['stats']}")


def main() -> int:
    url = os.environ.get("MATRIX_DATABASE_URL", "")
    if not url.startswith("postgresql"):
        print("set MATRIX_DATABASE_URL to a PostgreSQL database", file=sys.stderr)
        return 2
    engine = make_engine(url)
    command = sys.argv[1] if len(sys.argv) > 1 else "measure"
    {"seed": seed, "measure": measure}[command](engine)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
