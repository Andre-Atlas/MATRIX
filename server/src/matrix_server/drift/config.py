"""What a drift report asks for (contract G4 §3), and what a monitor asks for each time it runs (D2)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from matrix_server.drift.table import MAX_COLUMN_NAME_CHARS, MAX_COLUMNS
from matrix_server.patterns import compile_pattern

DEFAULT_SAMPLE = 10_000
MAX_SAMPLE = 50_000
MAX_PATTERNS = 20

TestName = Literal["auto", "ks", "psi", "wasserstein", "kl", "chi2"]
ColumnName = Annotated[str, StringConstraints(min_length=1, max_length=MAX_COLUMN_NAME_CHARS)]
# No control character: PostgreSQL text takes no NUL, and these end up in names shown in lists.
Label = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")]
Pattern = Annotated[str, StringConstraints(min_length=1, max_length=500)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DataSetSource(_Strict):
    """A CSV, TSV or JSONL file of a data-set version. `ref`: `name`, `name@3`, `name@v3` or `name@tag`; the version is
    pinned when the report is created. `path` may be left out when the version has a single such file."""

    type: Literal["dataset_version"]
    ref: str = Field(min_length=1, max_length=200)
    path: str | None = Field(default=None, min_length=1, max_length=1024)
    sample: int = Field(default=DEFAULT_SAMPLE, ge=1, le=MAX_SAMPLE)


class GoldenSource(_Strict):
    """A golden dataset. `ref`: `dataset_id` (its items as they are when the job runs) or `dataset_id@commit_id`."""

    type: Literal["golden_dataset"]
    ref: str = Field(min_length=1, max_length=65)
    sample: int = Field(default=DEFAULT_SAMPLE, ge=1, le=MAX_SAMPLE)


class TraceWindow(_Strict):
    """Traces that start in `[from, to)`; without `to`, up to the moment the report is created."""

    from_: AwareDatetime = Field(alias="from")
    to: AwareDatetime | None = None

    @model_validator(mode="after")
    def _ordered(self) -> TraceWindow:
        if self.to is not None and self.to <= self.from_:
            raise ValueError("window.to must be after window.from")
        return self


class TracesSource(_Strict):
    """A window of traces, optionally only those whose root span is called `ref`."""

    type: Literal["traces"]
    ref: Annotated[str, StringConstraints(min_length=1, max_length=500, pattern=r"^[^\x00]+$")] | None = None
    window: TraceWindow
    sample: int = Field(default=DEFAULT_SAMPLE, ge=1, le=MAX_SAMPLE)


Source = Annotated[DataSetSource | GoldenSource | TracesSource, Field(discriminator="type")]


class DriftConfig(_Strict):
    reference: Source
    current: Source
    columns: list[ColumnName] | None = Field(default=None, min_length=1, max_length=MAX_COLUMNS)
    text_columns: list[ColumnName] = Field(default_factory=list, max_length=MAX_COLUMNS)
    tests: dict[ColumnName, TestName] = Field(default_factory=dict, max_length=MAX_COLUMNS)
    forbidden_patterns: list[Pattern] = Field(default_factory=list, max_length=MAX_PATTERNS)
    alpha: float = Field(default=0.05, gt=0, lt=0.5, allow_inf_nan=False)
    psi_threshold: float = Field(default=0.2, gt=0, le=10, allow_inf_nan=False)
    kl_threshold: float = Field(default=0.1, gt=0, le=10, allow_inf_nan=False)
    wasserstein_threshold: float = Field(default=0.1, gt=0, le=10, allow_inf_nan=False)

    @field_validator("forbidden_patterns")
    @classmethod
    def _patterns_compile(cls, value: list[str]) -> list[str]:
        for i, pattern in enumerate(value):
            try:
                compile_pattern(pattern)
            except ValueError as exc:
                raise ValueError(f"forbidden_patterns[{i}] is not a valid regular expression: {exc}") from None
        if len(set(value)) != len(value):
            raise ValueError("forbidden_patterns has a repeated pattern")
        return value

    @model_validator(mode="after")
    def _columns_agree(self) -> DriftConfig:
        if both := sorted(set(self.text_columns) & {c for c, t in self.tests.items() if t != "auto"}):
            raise ValueError(f"a text column takes no test of its own: {both[0]!r}")
        if self.columns is not None:
            asked = set(self.columns)
            if extra := sorted((set(self.text_columns) | set(self.tests)) - asked):
                raise ValueError(f"column {extra[0]!r} is not in `columns`")
        return self

    def stored(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)


MIN_EVERY_MINUTES = 15
MAX_EVERY_MINUTES = 7 * 24 * 60
MAX_WINDOW_MINUTES = 90 * 24 * 60


class RollingWindow(_Strict):
    """The `last_minutes` before each run, or before `ending_minutes_ago`."""

    last_minutes: int = Field(ge=15, le=MAX_WINDOW_MINUTES)
    ending_minutes_ago: int = Field(default=0, ge=0, le=MAX_WINDOW_MINUTES)


class ClosedWindow(TraceWindow):
    """A window that stays where it is, usually the reference. It needs an end: without one it would grow at each run."""

    to: AwareDatetime


class MonitorTracesSource(TracesSource):
    window: RollingWindow | ClosedWindow  # type: ignore[assignment]

    def at(self, now: datetime) -> TracesSource:
        if isinstance(self.window, RollingWindow):
            end = now - timedelta(minutes=self.window.ending_minutes_ago)
            start = end - timedelta(minutes=self.window.last_minutes)
        else:
            start, end = self.window.from_, self.window.to
        return TracesSource(type="traces", ref=self.ref, sample=self.sample, window={"from": start, "to": end})


MonitorSource = Annotated[DataSetSource | GoldenSource | MonitorTracesSource, Field(discriminator="type")]


class MonitorConfig(DriftConfig):
    """A report config whose sources are worked out again at each run. `embedding` also compares the embeddings of the
    text columns, with the local model."""

    reference: MonitorSource  # type: ignore[assignment]
    current: MonitorSource  # type: ignore[assignment]
    embedding: bool = True


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)
