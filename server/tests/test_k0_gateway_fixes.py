"""K0 (Ciclo 5, AND-70): fixes of the Z1 (Ciclo 4) gateway backlog.

- Z1-M7: a saturated provider (`ProviderBusyError`) is not a provider error in the M1 metrics, and a request
  with an explicit `provider` that never reached it (breaker open, not configured, busy) logs `provider="none"`.
- Z1-L6: an OpenAI-style stream cut before `[DONE]` ends as an error, not as a paid success.
- Z1-L5: the cache does not hand a key limited to some models an answer produced by a model it may not use.
- Z1-L11 / Z1-L15: LRU eviction with a per-project cap; the semantic key keeps the casing.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass

import httpx
import pytest
from fastapi import HTTPException

from matrix_server.gateway import stats as gw_stats
from matrix_server.gateway.cache import GatewayCache, compute_cache_key
from matrix_server.gateway.router import (
    GatewayRouter,
    MockProvider,
    OpenAIProvider,
    ProviderBusyError,
)
from matrix_server.gateway.virtual_keys import VirtualKeyContext

MSG = [{"role": "user", "content": "hello"}]


@pytest.fixture(autouse=True)
def _no_stats_cache(monkeypatch):
    monkeypatch.setenv("MATRIX_GATEWAY_STATS_TTL_S", "0")


def _gateway() -> GatewayRouter:
    gw = GatewayRouter(session_factory=None)
    gw.rate_limiter.set_project_limits("p", rpm=10_000, tpm=10**9)
    return gw


def _prov(out, name):
    return next(p for p in out["providers"] if p["name"] == name)


@dataclass
class _BusyProvider(MockProvider):
    async def complete(self, messages, model, temperature=0.7, max_tokens=None, **kw):
        raise ProviderBusyError("local model busy", retry_after=2)

    async def open_stream(self, messages, model, temperature=0.7, max_tokens=None, **kw):
        raise ProviderBusyError("local model busy", retry_after=2)

    async def embed(self, model, inputs, **kw):
        raise ProviderBusyError("local model busy", retry_after=2)


# --- Z1-M7 ------------------------------------------------------------------------------------------


def test_busy_provider_in_a_cascade_is_not_an_error_of_that_provider():
    gw = _gateway()
    gw.register_provider(_BusyProvider(name="local", simulated_latency_ms=0))
    gw.register_provider(MockProvider(name="backup", simulated_latency_ms=0))
    gw.routing_order = ["local", "backup"]
    for i in range(3):
        asyncio.run(gw.route_chat_completion("p", "gpt-4o", [{"role": "user", "content": f"m{i}"}]))
    out = gw_stats.get_gateway_stats(gw, "p")
    local = _prov(out, "local")
    assert local["errors"] == 0 and local["availability"] is None  # saturated, never failed
    assert _prov(out, "backup")["successes"] == 3


def test_busy_stream_in_a_cascade_is_not_an_error_of_that_provider():
    gw = _gateway()
    gw.register_provider(_BusyProvider(name="local", simulated_latency_ms=0))
    gw.register_provider(MockProvider(name="backup", simulated_latency_ms=0))
    gw.routing_order = ["local", "backup"]

    async def run():
        stream = await gw.open_chat_stream("p", "gpt-4o", MSG)
        async for _ in stream.events():
            pass

    asyncio.run(run())
    assert _prov(gw_stats.get_gateway_stats(gw, "p"), "local")["errors"] == 0


def test_explicit_busy_provider_answers_429_and_logs_no_provider_error():
    gw = _gateway()
    gw.register_provider(_BusyProvider(name="local", simulated_latency_ms=0))
    with pytest.raises(HTTPException) as info:
        asyncio.run(gw.route_chat_completion("p", "gpt-4o", MSG, provider="local"))
    assert info.value.status_code == 429
    out = gw_stats.get_gateway_stats(gw, "p")
    assert _prov(out, "local")["errors"] == 0
    assert out["unattributed_errors"] == 1
    assert gw.get_logs(project_id="p")[0]["provider"] == "none"


def test_explicit_busy_embedding_logs_no_provider_error():
    gw = _gateway()
    gw.register_provider(_BusyProvider(name="local", simulated_latency_ms=0, supports_embeddings=True))
    with pytest.raises(HTTPException) as info:
        asyncio.run(gw.route_embeddings("p", "emb", ["x"], provider="local"))
    assert info.value.status_code == 429
    assert _prov(gw_stats.get_gateway_stats(gw, "p"), "local")["errors"] == 0


def test_explicit_provider_behind_an_open_breaker_logs_provider_none():
    gw = _gateway()
    gw.register_provider(MockProvider(name="primary", simulated_latency_ms=0))
    cb = gw.get_circuit_breaker("p", "primary")
    for _ in range(cb.failure_threshold):
        cb.record_failure()
    assert not cb.can_execute()
    with pytest.raises(HTTPException) as info:
        asyncio.run(gw.route_chat_completion("p", "gpt-4o", MSG, provider="primary"))
    assert info.value.status_code == 503
    out = gw_stats.get_gateway_stats(gw, "p")
    assert _prov(out, "primary")["errors"] == 0 and _prov(out, "primary")["requests"] == 0
    assert out["unattributed_errors"] == 1


def test_explicit_unconfigured_provider_logs_provider_none(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    gw = _gateway()
    with pytest.raises(HTTPException) as info:
        asyncio.run(gw.route_chat_completion("p", "gpt-4o", MSG, provider="openai"))
    assert info.value.status_code == 503
    out = gw_stats.get_gateway_stats(gw, "p")
    assert _prov(out, "openai")["errors"] == 0
    assert out["unattributed_errors"] == 1


def test_explicit_provider_that_really_failed_still_names_it():
    gw = _gateway()
    gw.register_provider(MockProvider(name="primary", should_fail=True, simulated_latency_ms=0))
    with pytest.raises(HTTPException):
        asyncio.run(gw.route_chat_completion("p", "gpt-4o", MSG, provider="primary"))
    out = gw_stats.get_gateway_stats(gw, "p")
    assert _prov(out, "primary")["errors"] == 1 and out["unattributed_errors"] == 0


# --- Z1-L6 ------------------------------------------------------------------------------------------


def _sse_provider(with_done: bool) -> OpenAIProvider:
    chunk = {"id": "c1", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"content": "par"}}]}
    body = f"data: {json.dumps(chunk)}\n\n".encode()
    if with_done:
        body += b"data: [DONE]\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=httpx.ByteStream(body))

    return OpenAIProvider(api_key="sk-test-123456789", transport=httpx.MockTransport(handler))


def _run_stream(gw: GatewayRouter) -> list[bytes]:
    async def run():
        stream = await gw.open_chat_stream("p", "gpt-4o", MSG, provider="openai")
        return [b async for b in stream.events()]

    return asyncio.run(run())


def test_openai_stream_cut_before_done_ends_as_an_error():
    gw = _gateway()
    gw.register_provider(_sse_provider(with_done=False))
    events = _run_stream(gw)
    assert b"[DONE]" not in events[-1] and b"upstream_stream_error" in events[-1]
    assert b"end marker" in events[-1]  # the cut itself, not another failure
    log = gw.get_logs(project_id="p")[0]
    assert log["status"] == "ERROR" and log["provider"] == "openai"


def test_openai_stream_with_done_still_ends_ok():
    gw = _gateway()
    gw.register_provider(_sse_provider(with_done=True))
    events = _run_stream(gw)
    assert events[-1] == b"data: [DONE]\n\n"
    assert gw.get_logs(project_id="p")[0]["status"] == "DIRECT"


# --- Z1-L5 ------------------------------------------------------------------------------------------


def _key(allowed: tuple[str, ...] | None) -> VirtualKeyContext:
    return VirtualKeyContext(
        id="vk1", project_id="p", prefix="mtx_vk", name="k", rpm_limit=None, tpm_limit=None, budget_usd=None,
        budget_tokens=None, spent_usd=0.0, spent_tokens=0, allowed_models=allowed,
    )  # fmt: skip


def test_limited_key_does_not_get_a_cached_answer_from_a_provider_it_cannot_use():
    gw = _gateway()
    gw.register_provider(MockProvider(name="cheap", should_fail=True, simulated_latency_ms=0, mock_content="cheap"))
    gw.register_provider(MockProvider(name="premium", simulated_latency_ms=0, mock_content="premium answer"))
    gw.routing_order = ["cheap", "premium"]
    # a key without limits falls back to `premium`, and the answer is cached
    _, cache, used = asyncio.run(gw.route_chat_completion("p", "gpt-4o", MSG))
    assert (cache, used) == ("MISS", "premium")

    # a key that may use `premium` gets the cached answer
    wide = _key(("premium/gpt-4o",))
    _, cache, _ = asyncio.run(gw.route_chat_completion("p", "gpt-4o", MSG, virtual_key=wide))
    assert cache == "HIT"

    gw.providers["cheap"].should_fail = False
    limited = _key(("cheap/gpt-4o",))
    resp, cache, used = asyncio.run(gw.route_chat_completion("p", "gpt-4o", MSG, virtual_key=limited))
    assert (cache, used) == ("MISS", "cheap")
    assert resp["choices"][0]["message"]["content"] == "cheap"


def test_cache_entry_refused_by_the_filter_stays_for_other_callers():
    cache = GatewayCache()
    cache.set(model="m", messages=MSG, temperature=0.0, response={"x": 1}, project_id="p",
              origin_provider="premium", origin_model="m")  # fmt: skip
    assert cache.get(model="m", messages=MSG, temperature=0.0, project_id="p", accept=lambda e: False) is None
    assert cache.get(model="m", messages=MSG, temperature=0.0, project_id="p") == {"x": 1}


# --- Z1-L11 / Z1-L15 --------------------------------------------------------------------------------


def _msg(i: int) -> list[dict[str, str]]:
    return [{"role": "user", "content": f"prompt {i}"}]


def test_cache_eviction_is_lru_not_oldest_created():
    cache = GatewayCache(max_entries=2, max_entries_per_project=10)
    cache.set(model="m", messages=_msg(1), temperature=0.0, response={"n": 1}, project_id="p")
    cache.set(model="m", messages=_msg(2), temperature=0.0, response={"n": 2}, project_id="p")
    assert cache.get(model="m", messages=_msg(1), temperature=0.0, project_id="p") == {"n": 1}  # 1 is now recent
    cache.set(model="m", messages=_msg(3), temperature=0.0, response={"n": 3}, project_id="p")
    assert cache.get(model="m", messages=_msg(2), temperature=0.0, project_id="p") is None  # LRU evicted
    assert cache.get(model="m", messages=_msg(1), temperature=0.0, project_id="p") == {"n": 1}
    assert cache.get(model="m", messages=_msg(3), temperature=0.0, project_id="p") == {"n": 3}


def test_one_project_cannot_push_out_the_others_entries():
    cache = GatewayCache(max_entries=10, max_entries_per_project=3)
    cache.set(model="m", messages=_msg(0), temperature=0.0, response={"b": 0}, project_id="b")
    for i in range(20):
        cache.set(model="m", messages=_msg(i), temperature=0.0, response={"a": i}, project_id="a")
    assert cache.stats(project_id="a")["cached_entries"] == 3
    assert cache.get(model="m", messages=_msg(0), temperature=0.0, project_id="b") == {"b": 0}
    assert cache.get(model="m", messages=_msg(19), temperature=0.0, project_id="a") == {"a": 19}
    assert cache.get(model="m", messages=_msg(16), temperature=0.0, project_id="a") is None


def test_semantic_cache_keeps_the_casing_but_collapses_whitespace():
    cache = GatewayCache(enable_normalized_cache=True)
    cache.set(model="m", messages=[{"role": "user", "content": "List the IDs"}], temperature=0.0,
              response={"a": "upper"}, project_id="p")  # fmt: skip
    assert cache.get(model="m", messages=[{"role": "user", "content": "list the ids"}], temperature=0.0,
                     project_id="p") is None  # fmt: skip
    assert cache.get(model="m", messages=[{"role": "user", "content": "  List   the IDs "}], temperature=0.0,
                     project_id="p") == {"a": "upper"}  # fmt: skip
    a = compute_cache_key("m", [{"role": "user", "content": "ABC"}], 0.0, normalized=True)
    b = compute_cache_key("m", [{"role": "user", "content": "abc"}], 0.0, normalized=True)
    assert a != b


def test_evicting_an_old_entry_keeps_the_newer_semantic_mapping():
    cache = GatewayCache(max_entries=2, max_entries_per_project=10)
    cache.set(model="m", messages=[{"role": "user", "content": "x  y"}], temperature=0.0, response={"v": 1},
              project_id="p")  # fmt: skip
    cache.set(model="m", messages=[{"role": "user", "content": "x y"}], temperature=0.0, response={"v": 2},
              project_id="p")  # fmt: skip  (same semantic key: the index now points to this one)
    cache.set(model="m", messages=_msg(9), temperature=0.0, response={"v": 9}, project_id="p")  # evicts "x  y"
    assert cache.get(model="m", messages=[{"role": "user", "content": " x   y"}], temperature=0.0,
                     project_id="p") == {"v": 2}  # fmt: skip
