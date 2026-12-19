"""R-2: `next_trial` allocates the trial index atomically first and computes the configuration once.

The old optimistic loop read the sweep without a lock, fetched the history, suggested a configuration and
only then compared-and-swapped `next_index`; every loser redid the history and the suggestion (16 agents:
p95 12.8 s; 32: 409s and an exhausted connection pool)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select
from test_sweeps_api import env  # noqa: F401 - fixture

from matrix_server.sweeps import service as sweep_service
from matrix_server.sweeps.models import Sweep, SweepRun


def _grid_sweep(client, headers, name: str, points: int, **extra: Any) -> str:
    resp = client.post(
        "/api/v1/sweeps",
        headers=headers,
        json={
            "name": name,
            "config": {
                "method": "grid",
                "metric": {"key": "loss", "goal": "minimize"},
                "parameters": {"k": {"type": "int", "min": 1, "max": points, "step": 1}},
                **extra,
            },
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_concurrent_callers_suggest_once_each(env, monkeypatch):  # noqa: F811
    app, pid = env["app"], env["project_a"]
    sid = _grid_sweep(env["client"], env["member_a"], "once", 12)
    calls: list[int] = []
    lock = threading.Lock()
    real = sweep_service.suggest_next

    def counting(config, trial_index, scored):
        with lock:
            calls.append(trial_index)
        return real(config, trial_index, scored)

    monkeypatch.setattr(sweep_service, "suggest_next", counting)

    def one(_i: int):
        with app.state.session_factory() as db:
            result = sweep_service.next_trial(db, app.state.metric_store, app.state.settings, pid, sid)
            db.commit()
            return result.outcome, (result.params or {}).get("k")

    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(one, range(10)))
    assert [o for o, _ in results] == ["ok"] * 10
    assert sorted(k for _, k in results) == list(range(1, 11))
    assert sorted(calls) == list(range(10)), calls  # one suggestion per caller, no recomputation
    with app.state.session_factory() as db:
        assert db.scalar(select(Sweep.next_index).where(Sweep.id == sid)) == 10
        assert sorted(db.scalars(select(SweepRun.trial_index).where(SweepRun.sweep_id == sid))) == list(range(10))


def test_exhausted_grid_and_max_runs_do_not_burn_indexes(env):  # noqa: F811
    app, pid = env["app"], env["project_a"]

    def next_(sid: str):
        with app.state.session_factory() as db:
            result = sweep_service.next_trial(db, app.state.metric_store, app.state.settings, pid, sid)
            db.commit()
            return result

    grid = _grid_sweep(env["client"], env["member_a"], "grid2", 2)
    assert [next_(grid).outcome for _ in range(3)] == ["ok", "ok", "exhausted"]
    capped = _grid_sweep(env["client"], env["member_a"], "capped", 5, max_runs=1)
    assert [next_(capped).outcome for _ in range(2)] == ["ok", "exhausted"]
    with app.state.session_factory() as db:
        rows = dict(db.execute(select(Sweep.id, Sweep.next_index).where(Sweep.id.in_((grid, capped)))).all())
        status = dict(db.execute(select(Sweep.id, Sweep.status).where(Sweep.id.in_((grid, capped)))).all())
    assert rows == {grid: 2, capped: 1}
    assert status == {grid: "finished", capped: "finished"}


def test_capacity_refusal_allocates_nothing(env, monkeypatch):  # noqa: F811
    from matrix_server.runs import service as runs_service

    app, pid = env["app"], env["project_a"]
    sid = _grid_sweep(env["client"], env["member_a"], "full", 3)

    def refuse(*_a, **_k):
        raise runs_service.CapacityError(429, "full", 60)

    monkeypatch.setattr(runs_service, "check_capacity", refuse)
    with app.state.session_factory() as db:
        try:
            sweep_service.next_trial(db, app.state.metric_store, app.state.settings, pid, sid)
        except runs_service.CapacityError:
            db.rollback()
        else:
            raise AssertionError("expected CapacityError")
    with app.state.session_factory() as db:
        assert db.scalar(select(Sweep.next_index).where(Sweep.id == sid)) == 0


def test_manual_run_reported_into_a_sweep_takes_an_index_next_trial_skips(env):  # noqa: F811
    """A run created with `POST /runs {sweep_id}` gets its trial index on its first report. It used to take
    `max(trial_index) + 1` without advancing `sweeps.next_index`, so the next `next_trial` collided on
    `uq_sweep_runs_sweep_index` on every retry (a 500). It now takes the index the same atomic way."""
    client, member = env["client"], env["member_a"]
    sid = _grid_sweep(client, member, "manual", 5)
    first = client.post(f"/api/v1/sweeps/{sid}/next", headers=member, json={})
    assert first.status_code == 200, first.text
    manual = client.post("/api/v1/runs", headers=member, json={"name": "by-hand", "sweep_id": sid})
    assert manual.status_code in (200, 201), manual.text
    rid = manual.json()["id"]
    rep = client.post(f"/api/v1/sweeps/{sid}/runs/{rid}/report", headers=member, json={"step": 1, "value": 0.5})
    assert rep.status_code == 200, rep.text
    again = client.post(f"/api/v1/sweeps/{sid}/next", headers=member, json={})
    assert again.status_code == 200, again.text
    with env["app"].state.session_factory() as db:
        indexes = dict(db.execute(select(SweepRun.run_id, SweepRun.trial_index).where(SweepRun.sweep_id == sid)).all())
        assert db.scalar(select(Sweep.next_index).where(Sweep.id == sid)) == 3
    assert sorted(indexes.values()) == [0, 1, 2] and indexes[rid] == 1
