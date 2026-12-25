"""Drift reports (ciclo 11, D1): what changed between a reference and a current source, column by column.

    ref = drift.data_set("sales@3")
    report = client.drift.create(ref, drift.data_set("sales"), name="v3 x latest")
    report = client.drift.wait(report.id)
    for column in report.drifted:
        print(column.name, column.test, column.statistic)

The sources are a CSV, TSV or JSONL file of a data-set version, a golden dataset and a window of traces, always of the
client's project. `create` only queues the work; `wait` polls until the worker is done. `drifted` is None, never False,
when there was too little data for a verdict (`verdict="insufficient_data"`), and `raw` keeps the response untouched.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from .client import _seg

if TYPE_CHECKING:
    from .client import MatrixClient

__all__ = ["DriftClient", "DriftColumn", "DriftReport", "data_set", "golden_dataset", "traces"]


def data_set(ref: str, path: str | None = None, *, sample: int | None = None) -> dict[str, Any]:
    """A file of a data-set version: `"name"` (latest), `"name@3"` or `"name@tag"`. `path` may be left out when the
    version has a single CSV, TSV or JSONL file."""
    return _source("dataset_version", ref=ref, path=path, sample=sample)


def golden_dataset(dataset_id: str, commit_id: str | None = None, *, sample: int | None = None) -> dict[str, Any]:
    """The items of a golden dataset, as they are now or in one commit."""
    return _source("golden_dataset", ref=f"{dataset_id}@{commit_id}" if commit_id else dataset_id, sample=sample)


def traces(
    start: datetime, end: datetime | None = None, *, name: str | None = None, sample: int | None = None
) -> dict[str, Any]:
    """The traces that start in `[start, end)` (until now without `end`), optionally only those called `name`: latency,
    tokens, cost, status, model, input and output. The datetimes need a timezone."""
    window: dict[str, str] = {}
    for key, value in (("from", start), ("to", end)):
        if value is None:
            continue
        if value.tzinfo is None:
            raise ValueError("start and end need a timezone (for example datetime.now(timezone.utc))")
        window[key] = value.isoformat()
    return _source("traces", ref=name, window=window, sample=sample)


def _source(kind: str, **values: Any) -> dict[str, Any]:
    return {"type": kind, **{k: v for k, v in values.items() if v is not None}}


@dataclass(frozen=True)
class DriftColumn:
    """One compared column. `kind` is `numeric`, `categorical`, `text` or `identifier` (not compared). `verdict` is `drift`,
    `no_drift`, `insufficient_data` or `not_tested`, with the `reason` when there is no verdict."""

    name: str
    kind: str
    verdict: str
    drifted: bool | None = None
    test: str | None = None
    statistic: float | None = None
    p_value: float | None = None
    p_adjusted: float | None = None
    threshold: float | None = None
    reason: str | None = None
    reference: dict[str, Any] = field(default_factory=dict)
    current: dict[str, Any] = field(default_factory=dict)
    histogram: dict[str, Any] | None = None

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> DriftColumn:
        return cls(
            name=str(d.get("name", "")),
            kind=str(d.get("kind", "")),
            verdict=str(d.get("verdict", "")),
            drifted=d.get("drifted"),
            test=d.get("test"),
            statistic=d.get("statistic"),
            p_value=d.get("p_value"),
            p_adjusted=d.get("p_adjusted"),
            threshold=d.get("threshold"),
            reason=d.get("reason"),
            reference=dict(d.get("reference") or {}),
            current=dict(d.get("current") or {}),
            histogram=d.get("histogram"),
        )


@dataclass(frozen=True)
class DriftReport:
    """Status: `queued`, `running`, `done` or `failed` (see `error`). `columns`, `text`, `quality` and `warnings` come only
    from `get` and `wait`; `summary` is None until the report is done."""

    id: str
    status: str
    name: str | None = None
    error: str | None = None
    config: dict[str, Any] = field(default_factory=dict)
    summary: dict[str, Any] | None = None
    columns: list[DriftColumn] = field(default_factory=list)
    text: dict[str, Any] = field(default_factory=dict)
    quality: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    created_by: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def done(self) -> bool:
        return self.status == "done"

    @property
    def finished(self) -> bool:
        return self.status in ("done", "failed")

    @property
    def drifted(self) -> list[DriftColumn]:
        return [c for c in self.columns if c.drifted]

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> DriftReport:
        return cls(
            id=str(d["id"]),
            status=str(d.get("status", "")),
            name=d.get("name"),
            error=d.get("error"),
            config=dict(d.get("config") or {}),
            summary=d.get("summary"),
            columns=[DriftColumn.from_api(c) for c in d.get("columns") or []],
            text=dict(d.get("text") or {}),
            quality=dict(d.get("quality") or {}),
            warnings=list(d.get("warnings") or []),
            created_by=d.get("created_by"),
            created_at=d.get("created_at"),
            started_at=d.get("started_at"),
            finished_at=d.get("finished_at"),
            raw=dict(d),
        )


class DriftClient:
    """Drift reports (`client.drift`). Errors surface as `httpx.HTTPStatusError`: 404 when a source does not exist in the
    project, 422 when it cannot be compared."""

    def __init__(self, client: MatrixClient) -> None:
        self._client = client

    def create(
        self,
        reference: dict[str, Any],
        current: dict[str, Any],
        *,
        name: str | None = None,
        columns: list[str] | None = None,
        text_columns: list[str] | None = None,
        tests: dict[str, str] | None = None,
        forbidden_patterns: list[str] | None = None,
        alpha: float | None = None,
        psi_threshold: float | None = None,
        kl_threshold: float | None = None,
        wasserstein_threshold: float | None = None,
    ) -> DriftReport:
        """Queue a report. Build the sources with `data_set`, `golden_dataset` and `traces`. `tests` picks a test for a
        column (`ks`, `psi`, `wasserstein`, `kl` or `chi2`); the others use `auto`."""
        options = {
            "name": name, "columns": columns, "text_columns": text_columns, "tests": tests,
            "forbidden_patterns": forbidden_patterns, "alpha": alpha, "psi_threshold": psi_threshold,
            "kl_threshold": kl_threshold, "wasserstein_threshold": wasserstein_threshold,
        }
        body = {"reference": reference, "current": current, **{k: v for k, v in options.items() if v is not None}}
        return DriftReport.from_api(self._client._request("POST", "/api/v1/drift/reports", json=body))

    def list(self, *, limit: int | None = None, offset: int | None = None) -> list[DriftReport]:
        """Newest first, with the summary and without the columns."""
        params = {k: v for k, v in (("limit", limit), ("offset", offset)) if v is not None}
        res = self._client._request("GET", "/api/v1/drift/reports", params=params or None)
        return [DriftReport.from_api(r) for r in (res or {}).get("items", [])]

    def get(self, report_id: str) -> DriftReport:
        return DriftReport.from_api(self._client._request("GET", f"/api/v1/drift/reports/{_seg(report_id)}"))

    def wait(self, report_id: str, *, timeout: float = 300.0, poll: float = 1.0) -> DriftReport:
        """Poll until the report is `done` or `failed`; `TimeoutError` after `timeout` seconds."""
        deadline = time.monotonic() + timeout
        while True:
            report = self.get(report_id)
            if report.finished:
                return report
            if time.monotonic() >= deadline:
                raise TimeoutError(f"drift report {report_id} is still {report.status} after {timeout:g} s")
            time.sleep(poll)
