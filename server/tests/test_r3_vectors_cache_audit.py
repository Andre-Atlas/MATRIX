"""R3 / audit S-4: `/vectors/projection` and `/vectors/drift` cache briefly per project and do not flood
`audit_log` with one row per embedding batch of a read-only GET; failures and denials stay audited."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from test_vectors_drift import (  # noqa: F401 - fixtures
    _create_project,
    _ingest_timed_traces,
    client_env,
    local_ollama_stub,
)

from matrix_server.storage.models import AuditLog

PROJ = "/api/v1/vectors/projection"
DRIFT = "/api/v1/vectors/drift"


@pytest.fixture
def env(client_env, local_ollama_stub, monkeypatch):  # noqa: F811
    url, state = local_ollama_stub
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", url)
    monkeypatch.setenv("MATRIX_LOCAL_EMBED_MODEL", "all-minilm")
    client, auth = client_env
    client.app.state.settings.__dict__["vector_cache_seconds"] = 30.0
    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)
    return client, auth, state


def _audit_rows(client, action=None, project_id=None):
    with client.app.state.session_factory() as s:
        stmt = select(AuditLog)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        if project_id:
            stmt = stmt.where(AuditLog.project_id == project_id)
        return list(s.scalars(stmt))


def _audit_count(client) -> int:
    with client.app.state.session_factory() as s:
        return s.scalar(select(func.count()).select_from(AuditLog)) or 0


def test_projection_is_cached_and_filters_do_not_recompute(env):
    client, auth, state = env
    first = client.get(PROJ, headers=auth)
    assert first.status_code == 200
    calls = len(state["calls"])
    assert calls > 0
    again = client.get(PROJ, headers=auth)
    assert again.json() == first.json()
    filtered = client.get(PROJ + "?limit=3&kind=query", headers=auth)
    assert filtered.status_code == 200 and len(filtered.json()["points"]) <= 3
    assert len(state["calls"]) == calls  # no second trip to the model server


def test_drift_cache_is_per_parameters(env):
    client, auth, state = env
    d1 = client.get(DRIFT + "?reference_window_days=7&production_window_days=1", headers=auth)
    assert d1.status_code == 200
    calls = len(state["calls"])
    assert client.get(DRIFT + "?reference_window_days=7&production_window_days=1", headers=auth).json() == d1.json()
    assert len(state["calls"]) == calls
    d2 = client.get(DRIFT + "?reference_window_days=14&production_window_days=1", headers=auth)
    assert d2.status_code == 200
    assert len(state["calls"]) > calls  # other parameters: computed again


def test_cache_expires(env, monkeypatch):
    import matrix_server.vectors.response_cache as rc

    client, auth, state = env
    now = [1000.0]
    monkeypatch.setattr(rc.time, "monotonic", lambda: now[0])
    client.get(PROJ, headers=auth)
    calls = len(state["calls"])
    now[0] += 29
    client.get(PROJ, headers=auth)
    assert len(state["calls"]) == calls
    now[0] += 2
    client.get(PROJ, headers=auth)
    assert len(state["calls"]) > calls


def test_ttl_zero_turns_the_cache_off(env):
    client, auth, state = env
    client.app.state.settings.__dict__["vector_cache_seconds"] = 0.0
    client.get(PROJ, headers=auth)
    calls = len(state["calls"])
    client.get(PROJ, headers=auth)
    assert len(state["calls"]) == 2 * calls


def test_cache_is_isolated_between_projects(env):
    client, auth_a, state = env
    a = client.get(PROJ, headers=auth_a).json()
    calls = len(state["calls"])
    auth_b = _create_project(client, "other-tenant")  # no traces: synthetic baseline, simulated
    b = client.get(PROJ, headers=auth_b).json()
    # Told apart by what does not depend on the optional `vectors-engines` extra (without it the projection
    # engine is the simulated PCA fallback for A too, and the old `simulated is False` check failed outside
    # CI): A's own 11 traces embedded by the local model, B's synthetic demo baseline.
    assert a["embedding"] == "ollama/all-minilm" and a["metadata"]["total_points"] == 17
    assert b["simulated"] is True and b["embedding"] == "hash-3gram (demo)" and b != a  # not A's cached answer
    assert client.get(PROJ, headers=auth_a).json() == a
    assert len(state["calls"]) == calls  # A is still served from its own entry
    da = client.get(DRIFT, headers=auth_a).json()
    db = client.get(DRIFT, headers=auth_b).json()
    assert da["embedding"] == "ollama/all-minilm" and da["metadata"]["reference_sample_count"] == 6
    assert db["simulated"] is True and db["embedding"] == "hash-3gram (demo)"


def test_repeated_gets_do_not_flood_the_audit_log(env):
    client, auth, _state = env
    before = _audit_count(client)
    for _ in range(10):
        assert client.get(PROJ, headers=auth).status_code == 200
        assert client.get(DRIFT, headers=auth).status_code == 200
    added = _audit_count(client) - before
    assert added <= 4, added  # was one row per embedding batch per GET


def test_a_computation_leaves_one_summary_row_not_one_per_batch(env):
    client, auth, state = env
    before = _audit_count(client)
    client.get(PROJ, headers=auth)
    batches = len(state["calls"])
    assert batches >= 1
    rows = _audit_rows(client, "egress.request")
    assert rows == []  # successful embedding batches are not audited one by one
    summary = _audit_rows(client, "vectors.embed")
    assert len(summary) == 1
    assert summary[0].detail["requests"] == batches and summary[0].detail["route"] == "projection"
    assert summary[0].project_id is not None
    assert _audit_count(client) - before == 1


def test_failed_embedding_requests_are_still_audited(env):
    client, auth, state = env
    state["fail_embeddings"] = True
    assert client.get(PROJ, headers=auth).status_code == 200  # degrades to the simulated embedding
    rows = _audit_rows(client, "egress.request")
    assert rows and all(r.detail.get("status") == 500 for r in rows)


def test_egress_denial_is_still_audited(env):
    """Inside the aggregation, a refused request (not an allowed endpoint) is still one audit row."""
    from matrix_server.egress.client import EgressError
    from matrix_server.egress.local_models import (
        LocalModelSettings,
        aggregate_success_audit,
        local_model_client,
    )

    client, _auth, _state = env
    settings = LocalModelSettings(local_model_endpoints="http://127.0.0.1:9", local_llm_url="http://127.0.0.1:9")
    with aggregate_success_audit() as tally, pytest.raises(EgressError):
        local_model_client(
            purpose="embedding", project_id=None, session_factory=client.app.state.session_factory, settings=settings
        ).post("http://169.254.169.254/v1/embeddings", json={})
    assert tally.requests == 0
    rows = _audit_rows(client, "egress.request")
    assert len(rows) == 1 and rows[0].detail.get("reason")


@pytest.mark.parametrize("route, target", [(PROJ, "run_vector_projection"), (DRIFT, "compute_drift_report")])
def test_successful_embeddings_are_audited_when_the_computation_then_fails(env, monkeypatch, route, target):
    """R3-security-1 / R3-correctness-2: the vectors.embed summary is written on every exit, so embedding
    calls that succeeded before a later step raised still leave an audit trace."""
    import matrix_server.api.vectors as vectors_api

    client, auth, state = env
    real = getattr(vectors_api, target)

    def embed_then_fail(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("boom after embedding")

    monkeypatch.setattr(vectors_api, target, embed_then_fail)
    with pytest.raises(RuntimeError):
        client.get(route, headers=auth)
    calls = len(state["calls"])
    assert calls >= 1
    assert _audit_rows(client, "egress.request") == []
    summary = _audit_rows(client, "vectors.embed")
    assert len(summary) == 1 and summary[0].detail["requests"] == calls


class _BusyGate:
    async def call(self, *_args, **_kwargs):
        from matrix_server.gateway.router import ProviderBusyError

        raise ProviderBusyError("saturated", retry_after=2)


@pytest.mark.parametrize("route", [PROJ, DRIFT])
def test_a_cache_hit_does_not_wait_for_the_local_model_gate(env, monkeypatch, route):
    """R3-correctness-1 (a): a cached answer is served without entering the (saturated) gate."""
    import matrix_server.api.vectors as vectors_api

    client, auth, _state = env
    first = client.get(route, headers=auth)
    assert first.status_code == 200
    monkeypatch.setattr(vectors_api, "local_model_gate", lambda: _BusyGate())
    again = client.get(route, headers=auth)
    assert again.status_code == 200 and again.json() == first.json()
    client.app.state.vector_cache = None  # empty cache: the saturated gate answers 429
    assert client.get(route, headers=auth).status_code == 429


class _QueuedGate:
    """Runs the body twice: once for a request that held the slot, then for the one that waited behind it."""

    async def call(self, _project_id, fn, *args, **_kwargs):
        from fastapi.concurrency import run_in_threadpool

        await run_in_threadpool(fn, *args)
        return await run_in_threadpool(fn, *args)


@pytest.mark.parametrize("route", [PROJ, DRIFT])
def test_a_request_that_waited_at_the_gate_reuses_the_answer_it_waited_for(env, monkeypatch, route):
    """R3-correctness-1 (b): the waiter re-checks the cache instead of embedding again."""
    import matrix_server.api.vectors as vectors_api

    client, auth, state = env
    monkeypatch.setattr(vectors_api, "local_model_gate", lambda: _QueuedGate())
    assert client.get(route, headers=auth).status_code == 200
    summary = _audit_rows(client, "vectors.embed")
    assert len(summary) == 1, [r.detail for r in summary]
    assert summary[0].detail["requests"] == len(state["calls"])


@pytest.mark.parametrize("route", [PROJ, DRIFT])
def test_a_lost_embed_summary_is_logged_at_error_with_the_count(env, monkeypatch, caplog, route):
    """Z1-L2: if the `vectors.embed` summary row cannot be written, the successful calls it stood for have
    no audit row at all. That is logged at ERROR with how many calls went unrecorded (not a quiet warning)."""
    import logging

    from matrix_server import audit as audit_mod

    client, auth, state = env
    real_record = audit_mod.record

    def failing_summary(session, *, action, **kwargs):
        if action == "vectors.embed":
            raise RuntimeError("audit table unavailable")
        return real_record(session, action=action, **kwargs)

    monkeypatch.setattr(audit_mod, "record", failing_summary)
    with caplog.at_level(logging.WARNING):
        resp = client.get(route, headers=auth)
    assert resp.status_code == 200  # the read itself still answers
    calls = len(state["calls"])
    assert calls >= 1 and _audit_rows(client, "vectors.embed") == []
    errors = [r for r in caplog.records if r.levelno == logging.ERROR and "vectors.embed" in r.getMessage()]
    assert len(errors) == 1, [r.getMessage() for r in caplog.records]
    msg = errors[0].getMessage()
    assert f"{calls} successful local-model call(s)" in msg and "NOT recorded" in msg
    assert errors[0].exc_info is not None
    assert not [r for r in caplog.records if r.levelno == logging.WARNING and "vectors.embed" in r.getMessage()]
