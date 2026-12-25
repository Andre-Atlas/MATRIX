"""R3 / audit S-5: the gateway cache key includes every parameter that changes the answer."""

from __future__ import annotations

import pytest

from matrix_server.gateway.cache import GatewayCache, compute_cache_key
from matrix_server.gateway.router import GatewayRouter, MockProvider

MSG = [{"role": "user", "content": "same prompt"}]


@pytest.mark.parametrize(
    "a, b",
    [
        ({"max_tokens": 10}, {"max_tokens": 500}),
        ({"stop": ["\n"]}, {"stop": ["END"]}),
        ({"seed": 1}, {"seed": 2}),
        ({"tools": [{"type": "function", "function": {"name": "a"}}]}, {"tools": [{"type": "function", "function": {"name": "b"}}]}),
        ({"top_p": 0.1}, {"top_p": 0.9}),
        ({"response_format": {"type": "json_object"}}, {"response_format": {"type": "text"}}),
        ({}, {"max_tokens": 10}),
    ],
)
@pytest.mark.parametrize("normalized", [False, True])
def test_different_params_give_different_keys(a, b, normalized):
    ka = compute_cache_key("m", MSG, 0.0, normalized=normalized, project_id="p", params=a)
    kb = compute_cache_key("m", MSG, 0.0, normalized=normalized, project_id="p", params=b)
    assert ka != kb


def test_same_params_same_key_regardless_of_order_and_none_values():
    ka = compute_cache_key("m", MSG, 0.0, project_id="p", params={"max_tokens": 5, "seed": 3, "stop": None})
    kb = compute_cache_key("m", MSG, 0.0, project_id="p", params={"seed": 3, "max_tokens": 5})
    assert ka == kb
    # no params is the historical key
    assert compute_cache_key("m", MSG, 0.0, project_id="p") == compute_cache_key("m", MSG, 0.0, project_id="p", params={})


def test_user_is_not_part_of_the_key():
    ka = compute_cache_key("m", MSG, 0.0, project_id="p", params={"user": "u1"})
    kb = compute_cache_key("m", MSG, 0.0, project_id="p", params={"user": "u2"})
    assert ka == kb


def test_cache_does_not_serve_an_answer_for_other_params_or_projects():
    cache = GatewayCache()
    cache.set("m", MSG, 0.0, {"content": "short"}, project_id="A", params={"max_tokens": 5})
    assert cache.get("m", MSG, 0.0, project_id="A", params={"max_tokens": 5}) == {"content": "short"}
    assert cache.get("m", MSG, 0.0, project_id="A", params={"max_tokens": 500}) is None
    assert cache.get("m", MSG, 0.0, project_id="A") is None
    assert cache.get("m", MSG, 0.0, project_id="B", params={"max_tokens": 5}) is None  # cross-tenant


@pytest.mark.asyncio
async def test_router_misses_when_max_tokens_or_stop_change():
    router = GatewayRouter(providers={"mock": MockProvider(name="mock", mock_content="hi")}, routing_order=["mock"])

    async def call(project="p", **kw):
        _resp, status, _prov = await router.route_chat_completion(project_id=project, model="gpt-4o", messages=MSG, **kw)
        return status

    assert await call(max_tokens=10) == "MISS"
    assert await call(max_tokens=10) == "HIT"
    assert await call(max_tokens=200) == "MISS"
    assert await call(max_tokens=10, stop=["x"]) == "MISS"
    assert await call(max_tokens=10, stop=["x"]) == "HIT"
    assert await call(max_tokens=10, seed=7) == "MISS"
    assert await call(project="other", max_tokens=10) == "MISS"  # cross-tenant


_TOOL_CALL = {"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": '{"q": "a"}'}}


def _tool_conversation(arguments: str, call_id: str = "call_1", name: str = "lookup") -> list[dict]:
    call = {**_TOOL_CALL, "id": call_id, "function": {"name": name, "arguments": arguments}}
    return [
        {"role": "user", "content": "find it"},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "content": "result", "tool_call_id": call_id, "name": name},
    ]


@pytest.mark.parametrize("normalized", [False, True])
@pytest.mark.parametrize(
    "other",
    [
        _tool_conversation('{"q": "b"}'),  # other tool_calls arguments
        _tool_conversation('{"q": "a"}', call_id="call_2"),  # other tool_call_id
        _tool_conversation('{"q": "a"}', name="search"),  # other tool name
    ],
)
def test_message_fields_that_change_the_answer_are_part_of_the_key(other, normalized):
    """R3-security-2: tool_calls, tool_call_id and name reach the provider, so they must split the key."""
    base = compute_cache_key("m", _tool_conversation('{"q": "a"}'), 0.0, normalized=normalized, project_id="p")
    assert compute_cache_key("m", other, 0.0, normalized=normalized, project_id="p") != base


def test_plain_messages_keep_the_historical_key_and_none_fields_are_ignored():
    with_none = [{"role": "user", "content": "same prompt", "name": None, "tool_calls": None}]
    assert compute_cache_key("m", with_none, 0.0, project_id="p") == compute_cache_key("m", MSG, 0.0, project_id="p")


def test_pydantic_messages_and_dicts_share_a_key():
    from matrix_server.api.gateway import ChatMessage

    msgs = _tool_conversation('{"q": "a"}')
    models = [ChatMessage(**m) for m in msgs]
    assert compute_cache_key("m", models, 0.0, project_id="p") == compute_cache_key("m", msgs, 0.0, project_id="p")


def test_cache_does_not_serve_another_tool_conversation():
    cache = GatewayCache()
    cache.set("m", _tool_conversation('{"q": "a"}'), 0.0, {"content": "A"}, project_id="P")
    assert cache.get("m", _tool_conversation('{"q": "b"}'), 0.0, project_id="P") is None
