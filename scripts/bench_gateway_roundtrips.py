"""Count the database round trips of one gateway request (G1, ciclo 6).

Drives `POST /api/v1/gateway/chat/completions` in process (mock provider, no network) and counts, per
request, what the engine sends to the database: pings of the connection pool (`pool_pre_ping`),
transactions opened, statements and commits/rollbacks. On PostgreSQL each of those is one round trip
(psycopg sends `BEGIN` on the first statement of a transaction), so their sum is the round trips of
the request. SQLite has no network; its numbers only show the shape.

Scenarios, each measured REPEAT times after a warm-up and reported as the median:
    write-key-miss : project write key, cache miss (rate limit, log)
    vkey-miss      : virtual key with RPM/TPM limits and a USD budget, cache miss (key and project
                     windows, budget reservation, settlement, log)
    vkey-hit       : the same key, cache hit

    uv run --project server python scripts/bench_gateway_roundtrips.py
    MATRIX_DATABASE_URL=postgresql+psycopg://... uv run --project server python scripts/bench_gateway_roundtrips.py

Only for a throwaway database: the run creates its own tables and project and leaves them there.
"""

from __future__ import annotations

import os
import statistics
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field

from fastapi.testclient import TestClient
from matrix_server.app import create_app
from matrix_server.auth import create_project
from matrix_server.config import Settings
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.router import MockProvider
from sqlalchemy import event

REPEAT = int(os.environ.get("BENCH_REPEAT", "50"))
ROUTE = "/api/v1/gateway/chat/completions"


@dataclass
class Counter:
    checkouts: int = 0
    pings: int = 0
    begins: int = 0
    statements: int = 0
    ends: int = 0  # commits and rollbacks
    samples: list[dict[str, int]] = field(default_factory=list)

    def snapshot(self) -> dict[str, int]:
        return {
            "checkouts": self.checkouts,
            "pings": self.pings,
            "begins": self.begins,
            "statements": self.statements,
            "ends": self.ends,
        }


def instrument(engine) -> Counter:
    counter = Counter()

    @event.listens_for(engine, "checkout")
    def _checkout(*_args) -> None:
        counter.checkouts += 1

    @event.listens_for(engine, "begin")
    def _begin(*_args) -> None:
        counter.begins += 1

    @event.listens_for(engine, "before_cursor_execute")
    def _statement(*_args) -> None:
        counter.statements += 1

    @event.listens_for(engine, "commit")
    def _commit(*_args) -> None:
        counter.ends += 1

    @event.listens_for(engine, "rollback")
    def _rollback(*_args) -> None:
        counter.ends += 1

    dialect = engine.dialect
    original_ping = dialect.do_ping

    def counting_ping(dbapi_connection):  # the pool's pre-ping does not go through the cursor events
        counter.pings += 1
        return original_ping(dbapi_connection)

    dialect.do_ping = counting_ping  # type: ignore[method-assign]
    return counter


def measure(client: TestClient, counter: Counter, headers: dict[str, str], body_for) -> dict[str, float]:
    """Medians per request; `ms` is the in-process latency of the whole request (local database)."""
    client.post(ROUTE, headers=headers, json=body_for(-1))  # warm-up: pool, statement caches
    rows: list[dict[str, int]] = []
    for i in range(REPEAT):
        before = counter.snapshot()
        started = time.perf_counter()
        resp = client.post(ROUTE, headers=headers, json=body_for(i))
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if resp.status_code != 200:
            raise SystemExit(f"request failed: {resp.status_code} {resp.text}")
        after = counter.snapshot()
        row = {k: after[k] - before[k] for k in after}
        row["round_trips"] = row["pings"] + row["begins"] + row["statements"] + row["ends"]
        row["ms"] = elapsed_ms
        rows.append(row)
    return {k: statistics.median(r[k] for r in rows) for k in rows[0]}


def main() -> int:
    url = os.environ.get("MATRIX_DATABASE_URL")
    tmp = None
    if not url:
        tmp = tempfile.TemporaryDirectory()
        url = f"sqlite:///{tmp.name}/bench_gateway.db"
    app = create_app(Settings(database_url=url, span_store="memory"))
    engine = app.state.db_engine
    gw = app.state.gateway_router
    gw.bind_session_factory(app.state.session_factory)
    gw.register_provider(MockProvider(name="mock", simulated_latency_ms=0))

    with app.state.session_factory() as db:
        project, write_key = create_project(db, f"bench-g1-{uuid.uuid4().hex[:8]}")
        _row, vkey_secret = virtual_keys.issue_virtual_key(
            db, project.id, name="bench", rpm_limit=100_000, tpm_limit=10**9, budget_usd=1_000.0
        )
        db.commit()
        pid = project.id
    gw.rate_limiter.set_project_limits(pid, rpm=100_000, tpm=10**9)
    counter = instrument(engine)
    client = TestClient(app)

    def body(content: str) -> dict:
        return {"model": "gpt-4o-mini", "provider": "mock", "messages": [{"role": "user", "content": content}]}

    write_headers = {"Authorization": f"Bearer {write_key}", "X-Matrix-Project": pid}
    vkey_headers = {"Authorization": f"Bearer {vkey_secret}"}
    results = {
        "write-key-miss": measure(client, counter, write_headers, lambda i: body(f"miss w {i} {uuid.uuid4()}")),
        "vkey-miss": measure(client, counter, vkey_headers, lambda i: body(f"miss v {i} {uuid.uuid4()}")),
        "vkey-hit": measure(client, counter, vkey_headers, lambda _i: body("always the same prompt")),
    }

    backend = engine.dialect.name
    print(f"backend={backend} repeat={REPEAT} (medians per request)")
    cols = ["checkouts", "pings", "begins", "statements", "ends", "round_trips", "ms"]
    print(f"{'scenario':<16}" + "".join(f"{c:>12}" for c in cols))
    for name, row in results.items():
        print(f"{name:<16}" + "".join(f"{row[c]:>12.1f}" if c == "ms" else f"{row[c]:>12g}" for c in cols))
    engine.dispose()
    if tmp is not None:
        tmp.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
