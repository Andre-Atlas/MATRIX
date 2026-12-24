"""Red-team findings as regression cases (R3, cycle 11) against canned server answers."""

from __future__ import annotations

import json

import httpx
import pytest

import matrix_sdk as mx


def _client(handler):
    seen: list[httpx.Request] = []

    def wrap(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return mx.MatrixClient("mx_k", "http://m.test", transport=httpx.MockTransport(wrap)), seen


def test_reads_a_scan_and_turns_a_finding_into_a_case():
    replies = iter([
        httpx.Response(200, json={"id": "s1", "findings": [{"id": "s1-probe", "status": "failed"}]}),
        httpx.Response(201, json={"created": True, "item": {"id": "i1"}}),
        httpx.Response(200, json={"created": False, "item": {"id": "i1"}}),
    ])
    c, seen = _client(lambda r: next(replies))
    assert isinstance(c.safety, mx.SafetyClient) and c.safety is c.safety
    scan = c.safety.get_scan("s1")
    first = c.safety.finding_to_dataset(scan["id"], scan["findings"][0]["id"], "ds1")
    again = c.safety.finding_to_dataset("s1", "s1-probe", "ds1")
    assert (first["created"], again["created"]) == (True, False) and again["item"] == first["item"]
    assert [(r.method, r.url.path) for r in seen] == [
        ("GET", "/api/v1/safety/scans/s1"),
        ("POST", "/api/v1/safety/scans/s1/findings/s1-probe/to-dataset"),
        ("POST", "/api/v1/safety/scans/s1/findings/s1-probe/to-dataset"),
    ]
    assert json.loads(seen[1].content) == {"dataset_id": "ds1"}


def test_ids_are_escaped_and_a_refusal_is_an_error():
    c, seen = _client(lambda r: httpx.Response(409, json={"detail": {"code": "not_a_failure", "message": "no"}}))
    with pytest.raises(httpx.HTTPStatusError):
        c.safety.finding_to_dataset("s/1", "f?1", "ds1")
    assert seen[0].url.raw_path == b"/api/v1/safety/scans/s%2F1/findings/f%3F1/to-dataset"
