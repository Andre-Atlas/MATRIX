"""Blind pairwise comparisons (ciclo 10, C1) against canned server answers."""

from __future__ import annotations

import json

import httpx
import pytest

import matrix_sdk as mx
from matrix_sdk.blind import BlindComparison, BlindPair

OPEN = {
    "id": "bc_1", "name": "a vs b", "status": "open", "dataset_id": "ds_1",
    "experiment_a": "e1", "variant_a": "small", "experiment_b": "e2", "variant_b": "big",
    "votes_per_item": 1, "pair_count": 2, "skipped": 0, "created_by": "u1",
    "created_at": "2026-12-19T21:00:00Z", "completed_at": None,
    "progress": {"items": 2, "items_complete": 0, "votes": 0, "my_votes": 0},
}
DONE = {
    **OPEN, "status": "done", "completed_at": "2026-12-19T21:05:00Z", "revealed": True,
    "progress": {"items": 2, "items_complete": 2, "votes": 2, "my_votes": 2},
    "results": {
        "wins_a": 1, "wins_b": 0, "ties": 1, "votes": 2, "decisive_votes": 1, "win_rate_a": 1.0,
        "ci95": {"low": 0.2065, "high": 1.0}, "p_value": 1.0,
        "by_item": [{"item_id": "i1", "position": 0, "x_is": "b", "votes": {"a": 1, "b": 0, "tie": 0},
                     "winner": "a", "comments": []}],
    },
}
PAIR = {"comparison_id": "bc_1", "item_id": "i1", "position": 0, "input": {"q": "?"}, "context": ["c"],
        "expected_output": None, "x": "out one", "y": "out two", "progress": OPEN["progress"]}


def _client(handler):
    seen: list[httpx.Request] = []

    def wrap(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return mx.MatrixClient("mx_k", "http://m.test", transport=httpx.MockTransport(wrap)), seen


def test_create_sends_only_given_fields():
    c, seen = _client(lambda r: httpx.Response(201, json={**OPEN, "revealed": False, "results": None}))
    bc = c.blind_comparisons.create("e1", "e2", variant_b="big", sample=2, seed=5)
    assert isinstance(bc, BlindComparison) and bc.status == "open" and bc.results is None and not bc.done
    assert json.loads(seen[0].content) == {"experiment_a": "e1", "experiment_b": "e2", "variant_b": "big",
                                           "sample": 2, "seed": 5}
    assert seen[0].url.path == "/api/v1/blind-comparisons"


def test_next_vote_and_empty():
    replies = iter([httpx.Response(200, json=PAIR), httpx.Response(201, json={"status": "open"}),
                    httpx.Response(204)])
    c, seen = _client(lambda r: next(replies))
    pair = c.blind_comparisons.next("bc_1")
    assert isinstance(pair, BlindPair) and (pair.x, pair.y) == ("out one", "out two")
    assert not hasattr(pair, "x_is")
    c.blind_comparisons.vote("bc_1", pair.item_id, "tie", comment="same")
    assert json.loads(seen[1].content) == {"item_id": "i1", "choice": "tie", "comment": "same"}
    assert c.blind_comparisons.next("bc_1") is None
    with pytest.raises(ValueError):
        c.blind_comparisons.vote("bc_1", "i1", "a")


def test_get_reveal_and_results():
    c, seen = _client(lambda r: httpx.Response(200, json=DONE))
    bc = c.blind_comparisons.get("bc_1", reveal=True)
    assert seen[0].url.params["reveal"] == "1"
    assert bc.done and bc.revealed and bc.progress.items_complete == 2
    assert bc.results.wins_a == 1 and bc.results.ties == 1
    assert bc.results.ci95 == (0.2065, 1.0) and bc.results.by_item[0]["x_is"] == "b"


def test_results_without_decisive_votes_stay_none():
    body = {**DONE, "results": {"wins_a": 0, "wins_b": 0, "ties": 2, "win_rate_a": None, "ci95": None,
                                "p_value": None, "by_item": []}}
    c, _ = _client(lambda r: httpx.Response(200, json=body))
    res = c.blind_comparisons.get("bc_1").results
    assert res.win_rate_a is None and res.ci95 is None and res.p_value is None


def test_list_and_path_segments():
    c, seen = _client(lambda r: httpx.Response(200, json={"items": [OPEN]}))
    assert [b.id for b in c.blind_comparisons.list(limit=5)] == ["bc_1"]
    assert seen[0].url.params["limit"] == "5"
    with pytest.raises(ValueError):
        c.blind_comparisons.get("..")
