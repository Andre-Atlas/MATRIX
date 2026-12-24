"""Judge calibration (cycle 5, J1/J4): how well the judge agrees with human labels.

A calibration runs the judge over a pinned version of a calibration set (a dataset commit whose items
carry `metadata.calibration`) and stores, per metric, Spearman's rho, quadratic weighted kappa on five
bands and the mean absolute error, with the judge that produced them. A set whose labels were written
by Claude and not reviewed by a person is a draft (`set.draft`): its numbers say how the judge behaves,
not whether it agrees with people.

`client.calibrations.create(...)` only queues the job (`status="queued"`); poll `get(id)` until the
status is `done` or `failed`. Every field the server may leave out is optional here and stays `None`
when it does (never a made-up `""`, `0` or `False`), and `raw` keeps the response untouched for anything
not modelled.

Real and simulated (ADR-018): `Calibration.simulated` is true when *any* metric was simulated (the
heuristic judge, or an LLM judge with the lexical embedder for the metrics that need it). Read each
metric's own `MetricAgreement.simulated` before comparing or averaging agreements.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .client import _seg

if TYPE_CHECKING:
    from .client import MatrixClient

__all__ = [
    "CALIBRATION_METRICS",
    "Calibration",
    "CalibrationCase",
    "CalibrationSet",
    "CalibrationsClient",
    "MetricAgreement",
    "StarterSet",
]

CALIBRATION_METRICS = (
    "faithfulness", "answer_relevancy", "context_precision", "g_eval",
    "context_recall", "factual_correctness", "noise_sensitivity",
    "agent_goal_accuracy", "knowledge_retention", "role_adherence", "conversation_completeness",
)
SUMMARY_META_KEY = "_meta"


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


def _int(value: Any) -> int | None:
    return None if value is None else int(value)


def _bool(value: Any) -> bool | None:
    return None if value is None else bool(value)


def _gap(case: CalibrationCase) -> float | None:
    """Absolute judge-human error, or None when one side is missing."""
    if case.abs_error is not None:
        return case.abs_error
    if case.judge is None or case.human is None:
        return None
    return abs(case.judge - case.human)


@dataclass(frozen=True)
class MetricAgreement:
    """Agreement of one metric. `pairs` counts the cases the judge gave a value for; the rest are
    `not_evaluated`, `errors` or `not_applicable` and stay out of rho, kappa and MAE.

    `simulated` is this metric's own provenance (True: heuristic judge or lexical embedder; False: a
    real model judged it; None: the server did not say). Never compare a simulated agreement with a
    real one as if both measured the model."""

    metric: str
    labeled: int = 0
    pairs: int = 0
    not_evaluated: int = 0
    not_evaluated_rate: float | None = None
    errors: int = 0
    not_applicable: int = 0
    spearman: float | None = None
    weighted_kappa: float | None = None
    mae: float | None = None
    mean_ms_per_case: float | None = None
    simulated: bool | None = None

    @classmethod
    def from_api(cls, metric: str, d: dict[str, Any]) -> MetricAgreement:
        return cls(
            metric=metric,
            labeled=int(d.get("labeled") or 0),
            pairs=int(d.get("pairs") or 0),
            not_evaluated=int(d.get("not_evaluated") or 0),
            not_evaluated_rate=_float(d.get("not_evaluated_rate")),
            errors=int(d.get("errors") or 0),
            not_applicable=int(d.get("not_applicable") or 0),
            spearman=_float(d.get("spearman")),
            weighted_kappa=_float(d.get("weighted_kappa")),
            mae=_float(d.get("mae")),
            mean_ms_per_case=_float(d.get("mean_ms_per_case")),
            simulated=_bool(d.get("simulated")),
        )


@dataclass(frozen=True)
class CalibrationCase:
    """One labeled (case, metric): the human label next to what the judge said (`judge` is None when
    it gave no value; `human` is None when the server sent no label, never a made-up 0)."""

    item_key: str
    metric: str
    human: float | None = None
    judge: float | None = None
    not_evaluated: bool = False
    error: bool = False
    ms: float | None = None
    reason: str = ""
    judge_text: str | None = None  # the judge's justification, cleaned by the server: model output, not a verdict
    abs_error: float | None = None
    human_band: int | None = None
    judge_band: int | None = None

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> CalibrationCase:
        return cls(
            item_key=str(d.get("item_key", "")),
            metric=str(d.get("metric", "")),
            human=_float(d.get("human")),
            judge=_float(d.get("judge")),
            not_evaluated=bool(d.get("not_evaluated")),
            error=bool(d.get("error")),
            ms=_float(d.get("ms")),
            reason=str(d.get("reason") or ""),
            judge_text=d.get("judge_text") if isinstance(d.get("judge_text"), str) else None,
            abs_error=_float(d.get("abs_error")),
            human_band=_int(d.get("human_band")),
            judge_band=_int(d.get("judge_band")),
        )


@dataclass(frozen=True)
class CalibrationSet:
    """The pinned set version: dataset, commit and its content hash. Fields the server did not send
    (e.g. the bare `{id, status}` answer of `create()`) stay None: `draft=None` means "not known", not
    "reviewed by a person"."""

    dataset_id: str | None = None
    commit_id: str | None = None
    tree_hash: str | None = None
    draft: bool | None = None
    case_count: int | None = None

    @classmethod
    def from_api(cls, d: dict[str, Any] | None) -> CalibrationSet:
        d = d or {}
        dataset_id = d.get("dataset_id")
        return cls(
            dataset_id=None if dataset_id is None else str(dataset_id),
            commit_id=d.get("commit_id"),
            tree_hash=d.get("tree_hash"),
            draft=_bool(d.get("draft")),
            case_count=_int(d.get("case_count")),
        )


@dataclass(frozen=True)
class Calibration:
    id: str
    status: str
    name: str | None = None
    error: str | None = None
    set: CalibrationSet = field(default_factory=CalibrationSet)
    metrics: list[str] = field(default_factory=list)
    judge_requested: dict[str, Any] | None = None
    judge_kind: str | None = None
    judge_model: str | None = None
    prompt_hash: str | None = None
    simulated: bool | None = None
    agreement: dict[str, MetricAgreement] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    cases: list[CalibrationCase] = field(default_factory=list)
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

    def divergent(self, metric: str | None = None, *, min_abs_error: float = 0.0) -> list[CalibrationCase]:
        """Cases the judge scored whose error is strictly greater than `min_abs_error`, largest first
        (needs a calibration read with `get`). With the default 0.0, exact agreements are left out."""
        gaps = [
            (c, _gap(c))
            for c in self.cases
            if c.judge is not None and (metric is None or c.metric == metric)
        ]
        rows = [(c, g) for c, g in gaps if g is not None and g > min_abs_error]
        return [c for c, _ in sorted(rows, key=lambda x: -x[1])]

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> Calibration:
        summary = d.get("summary") or {}
        agreement = {
            m: MetricAgreement.from_api(m, v)
            for m, v in summary.items()
            if m != SUMMARY_META_KEY and isinstance(v, dict)
        }
        meta = summary.get(SUMMARY_META_KEY) if isinstance(summary.get(SUMMARY_META_KEY), dict) else {}
        simulated = d.get("simulated")
        return cls(
            id=str(d["id"]),
            status=str(d.get("status", "")),
            name=d.get("name"),
            error=d.get("error"),
            set=CalibrationSet.from_api(d.get("set")),
            metrics=list(d.get("metrics") or []),
            judge_requested=d.get("judge_requested"),
            judge_kind=d.get("judge_kind"),
            judge_model=d.get("judge_model"),
            prompt_hash=d.get("prompt_hash"),
            simulated=None if simulated is None else bool(simulated),
            agreement=agreement,
            meta=dict(meta),
            cases=[CalibrationCase.from_api(c) for c in d.get("cases") or []],
            created_by=d.get("created_by"),
            created_at=d.get("created_at"),
            started_at=d.get("started_at"),
            finished_at=d.get("finished_at"),
            raw=dict(d),
        )


@dataclass(frozen=True)
class StarterSet:
    """The starter set of 24 cases: labels written by Claude, reviewed by a person from version 2 on
    (`draft` False). A project that created it before keeps its first version, which is still a draft.
    A field the server did not send is None (a missing commit is never the text "None")."""

    dataset_id: str
    commit_id: str | None
    case_count: int | None
    draft: bool | None
    created: bool | None
    starter: bool | None = None  # carries the starter mark (a user dataset with the same name does not)

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> StarterSet:
        commit_id = d.get("commit_id")
        return cls(
            dataset_id=str(d["dataset_id"]),
            commit_id=None if commit_id is None else str(commit_id),
            case_count=_int(d.get("case_count")),
            draft=_bool(d.get("draft")),
            created=_bool(d.get("created")),
            starter=_bool(d.get("starter")),
        )


class CalibrationsClient:
    """Judge calibrations (`client.calibrations`). Errors surface as `httpx.HTTPStatusError`; a 429 with
    `calibration_quota_exceeded` means two calibrations are already queued or running."""

    def __init__(self, client: MatrixClient) -> None:
        self._client = client

    def create(
        self,
        dataset_id: str,
        *,
        commit_id: str | None = None,
        metrics: list[str] | None = None,
        judge_provider: str | None = None,
        judge_model: str | None = None,
        name: str | None = None,
    ) -> Calibration:
        """Queue a calibration of `dataset_id` (its default branch head unless `commit_id` is given).

        The judge is the server's configured one unless `judge_provider` is `"ollama"` or `"fake"`;
        endpoints and keys never come from the client."""
        if metrics is not None:
            unknown = [m for m in metrics if m not in CALIBRATION_METRICS]
            if unknown:
                raise ValueError(f"not a judge metric: {unknown}")
        if judge_model is not None and judge_provider is None:
            raise ValueError("judge_model needs judge_provider ('ollama' or 'fake')")
        body: dict[str, Any] = {"dataset_id": dataset_id}
        if commit_id is not None:
            body["commit_id"] = commit_id
        if metrics is not None:
            body["metrics"] = list(metrics)
        if name is not None:
            body["name"] = name
        if judge_provider is not None:
            judge: dict[str, Any] = {"provider": judge_provider}
            if judge_model is not None:
                judge["name"] = judge_model
            body["judge"] = judge
        res = self._client._request("POST", "/api/v1/judge/calibrations", json=body)
        return Calibration.from_api(res)

    def list(self, *, dataset_id: str | None = None, limit: int | None = None) -> list[Calibration]:
        params: dict[str, Any] = {}
        if dataset_id is not None:
            params["dataset_id"] = dataset_id
        if limit is not None:
            params["limit"] = limit
        res = self._client._request("GET", "/api/v1/judge/calibrations", params=params or None)
        return [Calibration.from_api(c) for c in (res or {}).get("items", [])]

    def get(self, calibration_id: str) -> Calibration:
        res = self._client._request("GET", f"/api/v1/judge/calibrations/{_seg(calibration_id)}")
        return Calibration.from_api(res)

    def create_starter_set(self) -> StarterSet:
        """Create (or return, if the project has it) the starter set of 24 cases."""
        res = self._client._request("POST", "/api/v1/judge/calibration-sets/starter")
        return StarterSet.from_api(res)
