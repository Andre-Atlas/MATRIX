"""Z1 (ciclo 4): a provider that is not configured does not turn the next one into a fallback, and a
provider's `total_tokens: null` does not turn a successful call into a 500."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest

from matrix_server.gateway import stats as gw_stats
from matrix_server.gateway.router import GatewayRouter, MockProvider


def _gateway() -> GatewayRouter:
    gw = GatewayRouter(session_factory=None)
    gw.rate_limiter.set_project_limits("p", rpm=10_000, tpm=10**9)
    return gw


def test_unconfigured_provider_does_not_make_the_next_one_a_fallback(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("MATRIX_GATEWAY_STATS_TTL_S", "0")
    gw = _gateway()
    gw.register_provider(MockProvider(name="backup", simulated_latency_ms=0))
    gw.routing_order = ["openai", "backup"]
    for i in range(3):
        asyncio.run(gw.route_chat_completion("p", "gpt-4o", [{"role": "user", "content": f"m{i}"}]))
    assert [log["status"] for log in gw.get_logs(project_id="p")] == ["DIRECT"] * 3
    out = gw_stats.get_gateway_stats(gw, "p")
    backup = next(p for p in out["providers"] if p["name"] == "backup")
    assert backup["latency_samples"] == 3 and backup["latency_p50_ms"] is not None
    assert out["fallback_events_24h"] == 0


@dataclass
class _NullTotal(MockProvider):
    total: object = None

    async def complete(self, messages, model, temperature=0.7, max_tokens=None, **kw):
        return {"choices": [{"message": {"role": "assistant", "content": "hi"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": self.total}}


@pytest.mark.parametrize("total, expected", [(None, 4), ("junk", 4), (7, 7)])
def test_total_tokens_is_read_tolerantly(total, expected):
    gw = _gateway()
    gw.register_provider(_NullTotal(name="p1", simulated_latency_ms=0, total=total))
    result = asyncio.run(gw.route_chat_completion("p", "gpt-4o", [{"role": "user", "content": "x"}], provider="p1"))
    response = result[0] if isinstance(result, tuple) else result
    assert response["choices"][0]["message"]["content"] == "hi"
    logs = gw.get_logs(project_id="p")
    assert len(logs) == 1 and logs[0]["status"] == "DIRECT"
    assert logs[0]["total_tokens"] == expected
