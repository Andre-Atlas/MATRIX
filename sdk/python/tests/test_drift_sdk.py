"""Drift reports (ciclo 11, D1) against canned server answers."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

import matrix_sdk as mx
from matrix_sdk import drift

DONE = {
    "id": "r1", "name": "a → b", "status": "done", "error": None, "config": {"alpha": 0.05},
    "summary": {"verdict": "drift", "columns": 3, "tested": 2, "drifted": 1, "share": 0.5},
    "columns": [
        {"name": "price", "kind": "numeric", "test": "ks", "statistic": 0.4, "p_value": 1e-9, "p_adjusted": 2e-9,
         "threshold": None, "verdict": "drift", "drifted": True, "reason": None, "reference": {"mean": 1.0},
         "current": {"mean": 2.0}, "histogram": {"edges": [0, 1], "reference": [3], "current": [4]}},
        {"name": "age", "kind": "numeric", "test": "ks", "statistic": 0.1, "verdict": "no_drift", "drifted": False},
        {"name": "few", "kind": "numeric", "verdict": "insufficient_data", "drifted": None, "reason": "3 values"},
    ],
    "text": {}, "quality": {"schema": {"missing": ["x"]}}, "warnings": ["w"],
    "created_at": "2026-12-24T00:00:00Z",
}


def _client(handler):
    return mx.MatrixClient("mx_k", "http://m.test", transport=httpx.MockTransport(handler))


def test_create_sends_only_what_was_given():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(202, json={"id": "r1", "status": "queued"})

    c = _client(handler)
    start = datetime(2026, 12, 1, tzinfo=UTC)
    report = c.drift.create(drift.data_set("sales@3", "t.csv"), drift.traces(start, start + timedelta(days=1), name="chat"),
                            tests={"price": "psi"}, alpha=0.01)
    assert (report.id, report.status, report.finished, report.summary) == ("r1", "queued", False, None)
    assert seen[0].url.path == "/api/v1/drift/reports"
    assert json.loads(seen[0].content) == {
        "reference": {"type": "dataset_version", "ref": "sales@3", "path": "t.csv"},
        "current": {"type": "traces", "ref": "chat",
                    "window": {"from": "2026-12-01T00:00:00+00:00", "to": "2026-12-02T00:00:00+00:00"}},
        "tests": {"price": "psi"}, "alpha": 0.01,
    }
    assert drift.golden_dataset("d1") == {"type": "golden_dataset", "ref": "d1"}
    assert drift.golden_dataset("d1", "c1", sample=5) == {"type": "golden_dataset", "ref": "d1@c1", "sample": 5}
    with pytest.raises(ValueError, match="timezone"):
        drift.traces(datetime(2026, 12, 1))
    c._http.close()


def test_get_and_list():
    def handler(request):
        if request.url.path.endswith("/r1"):
            return httpx.Response(200, json=DONE)
        assert dict(request.url.params) == {"limit": "5"}
        return httpx.Response(200, json={"items": [{k: v for k, v in DONE.items() if k != "columns"}], "total": 1})

    c = _client(handler)
    report = c.drift.get("r1")
    assert report.done and [x.name for x in report.drifted] == ["price"]
    assert report.columns[2].drifted is None and report.columns[2].reason == "3 values"  # no verdict is not "no drift"
    assert report.quality["schema"]["missing"] == ["x"] and report.warnings == ["w"] and report.raw == DONE
    (listed,) = c.drift.list(limit=5)
    assert listed.summary["share"] == 0.5 and listed.columns == []
    c._http.close()


def test_wait_polls_until_finished():
    answers = [{"id": "r1", "status": s} for s in ("queued", "running")] + [DONE]
    c = _client(lambda _r: httpx.Response(200, json=answers.pop(0)))
    assert c.drift.wait("r1", poll=0).done and answers == []
    c._http.close()
    c = _client(lambda _r: httpx.Response(200, json={"id": "r1", "status": "running"}))
    with pytest.raises(TimeoutError, match="still running"):
        c.drift.wait("r1", timeout=0, poll=0)
    c._http.close()
