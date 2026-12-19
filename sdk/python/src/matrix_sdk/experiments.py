"""Experiments, online evals and scores with their judge provenance (cycle 4, E2/E3).

Every judged value says who judged it: `judge_kind` is `"llm"` (a real model, named in `judge_model`)
or `"heuristic"` (the offline lexical judge, `simulated=True`), and `None` when no judge scored it
(latency, `contains`, a human score). A cell the judge could not score is `not_evaluated`: it has no
value and no verdict, which is neither 0 nor "passed". A metric compares with its baseline only when both
were scored by the same judge (`judge_kind` and `judge_model`), so `ExperimentDetail.regressions_incomparable`
lists the cells where the baseline and the run were judged differently, with the `reason`:
`"judge_changed"` (another judge or model, cycle 8) or `"simulated_mixed"` (heuristic against a model).
`ExperimentsClient.rejudge` scores an experiment's outputs again with the current judge, as a new
experiment (`Experiment.rejudged_from_experiment_id` points at the source).

All the provenance fields are optional: a server from before E2 does not send them, and the models
then carry `None` (or `False`). `raw` keeps the response untouched for anything not modelled here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .client import _seg

if TYPE_CHECKING:
    from .client import MatrixClient

__all__ = [
    "INCOMPARABLE_JUDGE_CHANGED",
    "INCOMPARABLE_SIMULATED_MIXED",
    "Experiment",
    "ExperimentDetail",
    "ExperimentMeta",
    "ExperimentResult",
    "ExperimentsClient",
    "IncomparableCell",
    "MetricAggregate",
    "MetricScore",
    "OnlineEval",
    "OnlineEvalStats",
    "Regression",
    "Score",
]

SUMMARY_META_KEY = "_meta"
# `IncomparableCell.reason`: why a cell was not compared with its baseline.
INCOMPARABLE_JUDGE_CHANGED = "judge_changed"
INCOMPARABLE_SIMULATED_MIXED = "simulated_mixed"


def _kind(data: dict[str, Any]) -> str | None:
    """`judge_kind`, or (before E2) the `judge` of a summary `_meta` / `details.judge` of a cell score.

    From E2 on the server always sends `judge_kind`, null when no judged metric ran; the legacy `judge`
    label next to it then says "heuristic" for an unjudged run, so it is read only when `judge_kind` is absent."""
    if "judge_kind" in data:
        return data["judge_kind"]
    kind = data.get("judge")
    if kind is None:
        kind = (data.get("details") or {}).get("judge")
    return kind


def _simulated(data: dict[str, Any], kind: str | None) -> bool | None:
    if data.get("simulated") is not None:
        return bool(data["simulated"])
    return None if kind is None else kind == "heuristic"


class Score(dict):
    """A score as the server returns it, still a plain `dict`, plus typed access to who judged it."""

    @property
    def judge_kind(self) -> str | None:
        return self.get("judge_kind")

    @property
    def judge_model(self) -> str | None:
        return self.get("judge_model")

    @property
    def simulated(self) -> bool:
        return bool(self.get("simulated", False))


@dataclass(frozen=True)
class MetricScore:
    """One metric of one cell. `value` and `passed` are None when the metric did not apply or was `not_evaluated`."""

    value: float | None
    passed: bool | None
    reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    judge_kind: str | None = None
    judge_model: str | None = None
    simulated: bool | None = None
    not_evaluated: bool = False

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> MetricScore:
        details = data.get("details") or {}
        kind = _kind(data)
        return cls(
            value=data.get("value"),
            passed=data.get("passed"),
            reason=data.get("reason"),
            details=details,
            judge_kind=kind,
            judge_model=data.get("judge_model"),
            simulated=_simulated(data, kind),
            not_evaluated=bool(data.get("not_evaluated") or details.get("not_evaluated")),
        )

    @property
    def statements(self) -> list[dict[str, Any]] | None:
        """Sentence-level decomposition of a faithfulness score: `[{statement, supported, reason}]`, else None."""
        found = self.details.get("statements")
        return found if isinstance(found, list) else None


@dataclass(frozen=True)
class ExperimentResult:
    item_id: str
    variant: str
    output: str | None
    error: str | None
    latency_ms: float | None
    cost_usd: float | None
    input_tokens: int | None
    output_tokens: int | None
    scores: dict[str, MetricScore]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> ExperimentResult:
        return cls(
            item_id=data["item_id"],
            variant=data["variant"],
            output=data.get("output"),
            error=data.get("error"),
            latency_ms=data.get("latency_ms"),
            cost_usd=data.get("cost_usd"),
            input_tokens=data.get("input_tokens"),
            output_tokens=data.get("output_tokens"),
            scores={name: MetricScore.from_api(s) for name, s in (data.get("scores") or {}).items()},
        )


@dataclass(frozen=True)
class MetricAggregate:
    """One metric of one variant. `not_evaluated` counts the cells left out of mean and pass_rate;
    `simulated_excluded` the heuristic cells left out because model-judged ones exist."""

    mean: float | None
    pass_rate: float | None
    judge_kind: str | None = None
    judge_model: str | None = None
    simulated: bool | None = None
    not_evaluated: int | None = None
    simulated_excluded: int | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> MetricAggregate:
        kind = _kind(data)
        return cls(
            mean=data.get("mean"),
            pass_rate=data.get("pass_rate"),
            judge_kind=kind,
            judge_model=data.get("judge_model"),
            simulated=_simulated(data, kind),
            not_evaluated=data.get("not_evaluated"),
            simulated_excluded=data.get("simulated_excluded"),
        )


@dataclass(frozen=True)
class ExperimentMeta:
    """The summary's reserved `_meta` entry."""

    cells_total: int
    cells_failed: int
    partial: bool
    judge_kind: str | None = None
    judge_model: str | None = None
    simulated: bool | None = None
    not_evaluated: int | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> ExperimentMeta:
        kind = _kind(data)
        return cls(
            cells_total=data.get("cells_total", 0),
            cells_failed=data.get("cells_failed", 0),
            partial=bool(data.get("partial", False)),
            judge_kind=kind,
            judge_model=data.get("judge_model"),
            simulated=_simulated(data, kind),
            not_evaluated=data.get("not_evaluated"),
        )


def _summary(raw: dict[str, Any] | None) -> tuple[dict[str, dict[str, MetricAggregate]], ExperimentMeta | None]:
    variants: dict[str, dict[str, MetricAggregate]] = {}
    meta = None
    for key, value in (raw or {}).items():
        if key == SUMMARY_META_KEY:
            meta = ExperimentMeta.from_api(value) if isinstance(value, dict) else None
        elif isinstance(value, dict):
            variants[key] = {m: MetricAggregate.from_api(a) for m, a in value.items() if isinstance(a, dict)}
    return variants, meta


@dataclass(frozen=True)
class Experiment:
    """An experiment; the judge fields are None until it ran (and for metrics no judge scored)."""

    id: str
    name: str
    dataset_id: str
    status: str
    baseline_experiment_id: str | None = None
    rejudged_from_experiment_id: str | None = None  # the experiment this one rejudged (None from older servers)
    error: str | None = None
    created_at: str | None = None
    finished_at: str | None = None
    judge_kind: str | None = None
    judge_model: str | None = None
    simulated: bool | None = None
    summary: dict[str, dict[str, MetricAggregate]] = field(default_factory=dict)
    meta: ExperimentMeta | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Experiment:
        summary, meta = _summary(data.get("summary"))
        kind = data.get("judge_kind")
        model = data.get("judge_model")
        simulated = data.get("simulated")
        if "judge_kind" not in data and meta is not None:  # a server before E2 only stored `_meta.judge`
            kind, model = meta.judge_kind, meta.judge_model
            simulated = meta.simulated if simulated is None else simulated
        return cls(
            id=data["id"],
            name=data.get("name", ""),
            dataset_id=data.get("dataset_id", ""),
            status=data.get("status", ""),
            baseline_experiment_id=data.get("baseline_experiment_id"),
            rejudged_from_experiment_id=data.get("rejudged_from_experiment_id"),
            error=data.get("error"),
            created_at=data.get("created_at"),
            finished_at=data.get("finished_at"),
            judge_kind=kind,
            judge_model=model,
            simulated=simulated,
            summary=summary,
            meta=meta,
            raw=data,
        )


@dataclass(frozen=True)
class Regression:
    """A metric of a cell that got worse than the baseline. With `not_evaluated`, the judge could not
    score the current cell (`current` is None): that is not "no regression"."""

    item_id: str
    variant: str
    metric: str
    baseline: float | None
    current: float | None
    errored: bool = False
    not_evaluated: bool = False

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Regression:
        return cls(
            item_id=data["item_id"],
            variant=data["variant"],
            metric=data["metric"],
            baseline=data.get("baseline"),
            current=data.get("current"),
            errored=bool(data.get("errored", False)),
            not_evaluated=bool(data.get("not_evaluated", False)),
        )


@dataclass(frozen=True)
class IncomparableCell:
    """Baseline and current scores were judged differently: no regression was computed.

    `reason` is `"judge_changed"` (another judge kind or model, e.g. a 1.5b baseline against a 7b run) or
    `"simulated_mixed"` (the offline heuristic against a model); None from a server before cycle 8, which
    only marked the latter. Rejudging the baseline (`ExperimentsClient.rejudge`) makes them comparable."""

    item_id: str
    variant: str
    metric: str
    reason: str | None = None

    @property
    def judge_changed(self) -> bool:
        return self.reason == INCOMPARABLE_JUDGE_CHANGED

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> IncomparableCell:
        return cls(data["item_id"], data["variant"], data["metric"], data.get("reason"))


@dataclass(frozen=True)
class ExperimentDetail:
    experiment: Experiment
    results: list[ExperimentResult]
    regressions: list[Regression]
    regressions_incomparable: list[IncomparableCell]
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> ExperimentDetail:
        return cls(
            experiment=Experiment.from_api(data["experiment"]),
            results=[ExperimentResult.from_api(r) for r in data.get("results") or []],
            regressions=[Regression.from_api(r) for r in data.get("regressions") or []],
            regressions_incomparable=[IncomparableCell.from_api(c) for c in data.get("regressions_incomparable") or []],
            raw=data,
        )


@dataclass(frozen=True)
class OnlineEvalStats:
    """Spans an online eval scored and could not evaluate. `not_evaluated_rate` is None before any."""

    scored: int
    scored_simulated: int
    not_evaluated: int
    not_evaluated_rate: float | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> OnlineEvalStats:
        return cls(
            scored=data.get("scored", 0),
            scored_simulated=data.get("scored_simulated", 0),
            not_evaluated=data.get("not_evaluated", 0),
            not_evaluated_rate=data.get("not_evaluated_rate"),
        )


@dataclass(frozen=True)
class OnlineEval:
    id: str
    name: str
    metric: str
    sampling_rate: float
    enabled: bool = True
    model: dict[str, Any] | None = None
    filter: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None
    stats: OnlineEvalStats | None = None  # None from a server before E2
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> OnlineEval:
        stats = data.get("stats")
        return cls(
            id=data["id"],
            name=data.get("name", ""),
            metric=data.get("metric", ""),
            sampling_rate=data.get("sampling_rate", 0.0),
            enabled=bool(data.get("enabled", True)),
            model=data.get("model"),
            filter=data.get("filter") or {},
            created_at=data.get("created_at"),
            stats=OnlineEvalStats.from_api(stats) if isinstance(stats, dict) else None,
            raw=data,
        )


class ExperimentsClient:
    """Read experiments and online evals with their judge provenance, and rejudge an experiment
    (`client.experiments`)."""

    def __init__(self, client: MatrixClient) -> None:
        self._client = client

    def list(self) -> list[Experiment]:
        res = self._client._request("GET", "/api/v1/experiments")
        return [Experiment.from_api(e) for e in (res or {}).get("items", [])]

    def get(self, experiment_id: str) -> ExperimentDetail:
        res = self._client._request("GET", f"/api/v1/experiments/{_seg(experiment_id)}")
        return ExperimentDetail.from_api(res)

    def rejudge(
        self, experiment_id: str, *, name: str | None = None, baseline_experiment_id: str | None | object = ...
    ) -> dict[str, Any]:
        """Score a finished experiment's stored outputs again with the judge the server has now.

        Creates and queues a new experiment (the variants are not called again; the source is left as it
        was) and returns `{id, status, rejudged_from_experiment_id}`; read it with `get` once it ran.
        `baseline_experiment_id` defaults to the source's baseline; pass None for no baseline."""
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if baseline_experiment_id is not ...:
            body["baseline_experiment_id"] = baseline_experiment_id
        return self._client._request("POST", f"/api/v1/experiments/{_seg(experiment_id)}/rejudge", json=body)

    def list_online_evals(self) -> list[OnlineEval]:
        res = self._client._request("GET", "/api/v1/online-evals")
        return [OnlineEval.from_api(e) for e in (res or {}).get("items", [])]
