"""W2 (ciclo 11): a semantic cache hit is told apart from an exact one in the log and in the statistics, and the key
list says whether this server takes the semantic mode. Hermetic: the fake embedder of `test_g2_semantic_cache`."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import add_membership, make_user, session_token
from test_g2_semantic_cache import KEYS, _cache, _chat, _hermetic_env, _key, env  # noqa: F401 - fixtures

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings

LOGS = "/api/v1/gateway/logs"
STATS = "/api/v1/gateway/stats"


@pytest.fixture(autouse=True)
def _no_stats_cache(monkeypatch):
    monkeypatch.setenv("MATRIX_GATEWAY_STATS_TTL_S", "0")


def _three_calls(client, heads) -> None:
    key = _key(client, heads)
    assert _cache(_chat(client, key, "How do I reset my password?")) == "MISS"
    assert _cache(_chat(client, key, "How do I reset my password?")) == "HIT"
    assert _cache(_chat(client, key, "how can i recover my passcode")) == "SEMANTIC"


def _check(client, heads) -> None:
    logs = client.get(LOGS, headers=heads).json()["logs"]
    by_kind = {row["cache_kind"]: row for row in logs}
    assert set(by_kind) == {None, "exact", "semantic"} and len(logs) == 3
    assert by_kind["semantic"]["cache_hit"] is True and 0.85 <= by_kind["semantic"]["cache_score"] <= 1.0
    assert by_kind["exact"]["cache_hit"] is True and by_kind["exact"]["cache_score"] is None
    assert by_kind[None]["cache_hit"] is False and by_kind[None]["cache_score"] is None
    cache = client.get(STATS, headers=heads).json()["cache"]
    assert (cache["hits"], cache["semantic_hits"], cache["requests"]) == (2, 1, 3)


def test_log_and_statistics_tell_a_semantic_hit_from_an_exact_one(env):  # noqa: F811
    _app, client, heads, other = env
    _three_calls(client, heads)
    _check(client, heads)
    empty = client.get(STATS, headers=other).json()["cache"]
    assert empty["semantic_hits"] == 0 and empty["hits"] == 0  # the other project sees nothing of it


def test_the_same_without_a_database(env):  # noqa: F811
    app, client, heads, _ = env
    key = _key(client, heads)
    gw = app.state.gateway_router
    _chat(client, key, "How do I reset my password?")
    _chat(client, key, "how can i recover my passcode")
    gw.session_factory = None  # statistics and log from memory
    cache = client.get(STATS, headers=heads).json()["cache"]
    assert (cache["hits"], cache["semantic_hits"]) == (1, 1)
    assert {row["cache_kind"] for row in client.get(LOGS, headers=heads).json()["logs"]} == {None, "semantic"}


def test_the_key_list_says_whether_the_semantic_mode_is_on(env, tmp_path):  # noqa: F811
    _app, client, heads, _ = env
    assert client.get(KEYS, headers=heads).json()["semantic_cache"] == {
        "enabled": True, "threshold": 0.95, "reason": None,
    }
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/off.db", span_store="memory"))
    try:
        factory = app.state.session_factory
        with factory() as db:
            project, _ = create_project(db, "off", with_key=False)
            db.commit()
            pid = project.id
        uid = make_user(factory)
        add_membership(factory, uid, pid, Role.ADMIN)
        off = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}
        off_client = TestClient(app)
        state = off_client.get(KEYS, headers=off).json()["semantic_cache"]
        refused = off_client.post(KEYS, headers=off, json={"name": "k", "cache_mode": "semantic"})
        assert state["enabled"] is False and state["reason"] == refused.json()["detail"]
    finally:
        app.state.db_engine.dispose()
