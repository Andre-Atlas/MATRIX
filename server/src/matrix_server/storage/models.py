"""Relational models (PostgreSQL in production, SQLite in tests/dev)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from matrix_server.storage.db import Base, new_id, utcnow

# --- Projects and API keys -------------------------------------------------

API_KEY_SCOPES = ("ingest", "read", "write")
_ALL_SCOPES_SQL = text("'[\"ingest\", \"read\", \"write\"]'")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    api_keys: Mapped[list[ApiKey]] = relationship(back_populates="project", cascade="all, delete-orphan")


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    prefix: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # G0 (ADR-006): scopes are a subset of API_KEY_SCOPES; keys from before G0 get all three.
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    scopes: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=lambda: list(API_KEY_SCOPES), server_default=_ALL_SCOPES_SQL
    )
    created_by: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    project: Mapped[Project] = relationship(back_populates="api_keys")


# --- Scores ----------------------------------------------------------------


class Score(Base):
    __tablename__ = "scores"
    __table_args__ = (
        Index("ix_scores_project_trace", "project_id", "trace_id"),
        # F1 (revision 0015, Z1-L1 of the ciclo 5): the `not_evaluated` alert counts one metric of one project over a window.
        Index("ix_scores_project_name_created", "project_id", "name", "created_at"),
        # Automated scores carry a dedup key (online evals: "online:{eval}:{trace}:{span}") so a
        # job delivered twice records one score; NULL (human/SDK scores) never conflicts.
        UniqueConstraint("project_id", "dedup_key", name="uq_scores_dedup"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    span_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    dedup_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Who judged the value (E2): NULL when no judge did. `simulated` marks the offline heuristic.
    judge_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    judge_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# --- Prompts ---------------------------------------------------------------


class PromptVersion(Base):
    """Immutable version of a prompt; `template` is a string ("text") or a list of messages ("chat")."""

    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("project_id", "name", "version", name="uq_prompt_versions_name_version"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    template: Mapped[Any] = mapped_column(JSON, nullable=False)
    variables: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    response_schema: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    commit_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PromptLabel(Base):
    """Movable pointer `label -> version` for a prompt name (rollback = move it back)."""

    __tablename__ = "prompt_labels"
    __table_args__ = (UniqueConstraint("project_id", "name", "label", name="uq_prompt_labels_name_label"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


# --- Datasets and experiments ----------------------------------------------


class Dataset(Base):
    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_datasets_name"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    items: Mapped[list[DatasetItem]] = relationship(
        back_populates="dataset", cascade="all, delete-orphan", passive_deletes=True
    )
    branches: Mapped[list[DatasetBranch]] = relationship(
        back_populates="dataset", cascade="all, delete-orphan", passive_deletes=True
    )
    commits: Mapped[list[DatasetCommit]] = relationship(
        back_populates="dataset", cascade="all, delete-orphan", passive_deletes=True
    )


class DatasetItem(Base):
    __tablename__ = "dataset_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    input: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    expected_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    context: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    media: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    # `metadata` is reserved on declarative classes; the column keeps the contract name.
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)
    # N2 (ciclo 10), shapes of `domain.conversation`: what was said before the answer, and the tool calls the
    # answer should make. NULL is "not given"; `expected_tool_calls = []` states that no tool should be called.
    conversation: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    expected_tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    source_trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_span_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    dataset: Mapped[Dataset] = relationship(back_populates="items")


class Experiment(Base):
    """Offline experiment; `variants`/`metrics` follow the POST /experiments contract, `summary` is
    `Record<variant, Record<metric, {mean, pass_rate}>>`. Status: queued|running|done|failed."""

    __tablename__ = "experiments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # No cascade: a dataset referenced by experiments cannot be deleted silently.
    dataset_id: Mapped[str] = mapped_column(String(32), ForeignKey("datasets.id"), nullable=False, index=True)
    baseline_experiment_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("experiments.id", ondelete="SET NULL"), nullable=True
    )
    # Set on an experiment created by `POST /experiments/{id}/rejudge` (J1, ciclo 8): the experiment whose
    # stored outputs it scores again with the current judge. Its run calls no variant.
    rejudged_from_experiment_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("experiments.id", ondelete="SET NULL"), nullable=True
    )
    variants: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    metrics: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    results: Mapped[list[ExperimentResult]] = relationship(
        back_populates="experiment", cascade="all, delete-orphan", passive_deletes=True
    )


class ExperimentResult(Base):
    """One (item, variant) run; `scores` is `Record<metric, {value, passed, reason}>`."""

    __tablename__ = "experiment_results"
    __table_args__ = (
        UniqueConstraint("experiment_id", "item_id", "variant", name="uq_experiment_results_item_variant"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    experiment_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # Plain reference (no FK): results survive deletion of the dataset item they were computed on.
    item_id: Mapped[str] = mapped_column(String(32), nullable=False)
    variant: Mapped[str] = mapped_column(String(100), nullable=False)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # N2 (ciclo 10): the tools the variant asked to call (`[]` none, NULL not known), kept so a rejudge scores
    # the same answer.
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    scores: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    experiment: Mapped[Experiment] = relationship(back_populates="results")


class JudgeCalibration(Base):
    """A judge calibration run (ADR-019): the configured judge against human labels on one immutable
    version (dataset commit) of a calibration set. Status: queued|running|done|failed.

    `summary` is `Record<metric, {labeled, pairs, not_evaluated, not_evaluated_rate, errors,
    not_applicable, spearman, weighted_kappa, mae, mean_ms_per_case, simulated}>`; `cases` lists one
    `{item_key, metric, human, judge, ...}` per labeled pair. Provenance: the set version
    (`dataset_id`, `commit_id`, `set_tree_hash`, `set_draft`), `judge_kind`, `judge_model`,
    `prompt_hash` and `simulated` (always true for the heuristic). Plain references to the dataset and
    commit (no FK): a calibration's numbers stay readable after its set is deleted.
    """

    __tablename__ = "judge_calibrations"
    __table_args__ = (Index("ix_judge_calibrations_project_created", "project_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    dataset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    commit_id: Mapped[str] = mapped_column(String(32), nullable=False)
    set_tree_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    set_draft: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    case_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metric_types: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    judge: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # requested {provider, name}
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    judge_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    judge_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    prompt_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    simulated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    cases: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- Blind pairwise comparison (C1, ciclo 10) --------------------------------


class BlindComparison(Base):
    """A blind pairwise comparison of two experiment variants on the same dataset (contract G9).

    Status: `open` until every pair has `votes_per_item` votes, then `done` (`completed_at`). Plain references to
    the experiments (no FK): the pairs hold their own copy of each output, so a comparison stays readable as it
    was voted on. The X/Y mapping lives only in `blind_comparison_pairs.x_side` and leaves the server only once
    the comparison is done (or for an admin with `?reveal=1`)."""

    __tablename__ = "blind_comparisons"
    __table_args__ = (Index("ix_blind_comparisons_project_created", "project_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    dataset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    experiment_a_id: Mapped[str] = mapped_column(String(32), nullable=False)
    variant_a: Mapped[str] = mapped_column(String(100), nullable=False)
    experiment_b_id: Mapped[str] = mapped_column(String(32), nullable=False)
    variant_b: Mapped[str] = mapped_column(String(100), nullable=False)
    votes_per_item: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    pair_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BlindComparisonPair(Base):
    """One item of a blind comparison: the two outputs and which of them is shown as X (`x_side`: `a`|`b`).

    `position` is the voting order (shuffled); `input`, `context` and `expected_output` are copied from the
    dataset item when the comparison is created."""

    __tablename__ = "blind_comparison_pairs"
    __table_args__ = (
        UniqueConstraint("comparison_id", "item_id", name="uq_blind_comparison_pairs_item"),
        UniqueConstraint("comparison_id", "position", name="uq_blind_comparison_pairs_position"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    comparison_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("blind_comparisons.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    item_id: Mapped[str] = mapped_column(String(32), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    x_side: Mapped[str] = mapped_column(String(1), nullable=False)
    output_a: Mapped[str] = mapped_column(Text, nullable=False)
    output_b: Mapped[str] = mapped_column(Text, nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    context: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    expected_output: Mapped[str | None] = mapped_column(Text, nullable=True)


class BlindComparisonVote(Base):
    """One evaluator's vote on one item: `choice` is what they saw (`x`|`y`|`tie`); the side it means is worked
    out from the pair's `x_side` when the result is read. One vote per (comparison, item, evaluator), the
    evaluator being `user:<id>` or `api_key:<prefix>`."""

    __tablename__ = "blind_comparison_votes"
    __table_args__ = (
        UniqueConstraint("comparison_id", "item_id", "evaluator", name="uq_blind_comparison_votes_evaluator"),
        Index("ix_blind_comparison_votes_comparison_evaluator", "comparison_id", "evaluator"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    comparison_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("blind_comparisons.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    item_id: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluator: Mapped[str] = mapped_column(String(200), nullable=False)
    choice: Mapped[str] = mapped_column(String(8), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SyntheticJob(Base):
    """A synthetic golden dataset job (D1 of ciclo 10, AND-120). Status: queued|running|done|failed.

    `source` is `{type: dataset_version, dataset_id, commit_id}`, `{type: artifact, artifact_id, sha256}` or
    `{type: texts, texts}` (the texts are kept here so a retry reads the same ones); `params` holds `num_samples`,
    `evolutions`, `seed`, `chunk_chars` and `max_chunks`. `estimate` is the call count shown before the job started,
    `summary` what it did (kept and dropped per evolution and reason, calls), `discards` one entry per dropped pair.
    Provenance: `generator_kind` (`llm` or `fake`), `generator_model`, `embedder` and `simulated` (always true for the
    fake). The output is a dataset commit (`output_dataset_id`, `output_commit_id`); plain references, no FK, so the
    job stays readable after its dataset is deleted.
    """

    __tablename__ = "synthetic_jobs"
    __table_args__ = (Index("ix_synthetic_jobs_project_created", "project_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    generator: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # requested {provider, name}
    generator_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    generator_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    embedder: Mapped[str | None] = mapped_column(String(200), nullable=True)
    simulated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    target_dataset_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    output_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    output_dataset_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    output_commit_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    estimate: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    discards: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- Side-by-side playground (P1, ciclo 10) ----------------------------------


class PlaygroundRun(Base):
    """One playground run: the same request sent to up to four local models through the gateway (P1, ciclo 10).

    `source_kind`: `span` (the messages of a real span), `prompt` (a prompt version rendered with `variables`),
    `span_prompt` (a prompt version rendered with the span's variables) or `messages` (given as they are; with
    a span, edited from it). The span is a plain reference (`source_trace_id`, `source_span_id`): spans live in
    the span store, not here. `messages` is what every model received; `results` holds one entry per model, in
    the order asked (output, tokens, latency, TTFT, status and the sanitized error). A run saved as a dataset
    case keeps the same span reference on the item."""

    __tablename__ = "playground_runs"
    __table_args__ = (
        Index("ix_playground_runs_project_created", "project_id", "created_at"),
        Index("ix_playground_runs_project_span", "project_id", "source_trace_id", "source_span_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    source_trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_span_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    prompt_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    prompt_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    variables: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# --- Drift reports (D1, ciclo 11) --------------------------------------------


class DriftMonitor(Base):
    """A drift report that runs by itself every `every_minutes` (D2 of the ciclo 11; `drift.monitors`).

    `config` keeps the sources as asked, not pinned: each run pins them again, so a trace window slides and `name` means the
    latest version. `state` is `normal` or `drift` after the last run with a verdict (`state_report_id`), NULL before the
    first one. `job_id` is the monitor's only valid `drift.tick` job: any other one does nothing. `job_id`,
    `last_report_id` and `state_report_id` are plain references (no FK): jobs are purged, and reports point here."""

    __tablename__ = "drift_monitors"
    __table_args__ = (Index("ix_drift_monitors_project_created", "project_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    every_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    state_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state_report_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_report_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DriftReport(Base):
    """One comparison of a current source with a reference one (contract G4 §3). Status: queued|running|done|failed.

    `config` is what was asked, with the sources pinned (data-set version and file, end of the trace window), so a report
    says what it compared even after the data changed. `summary` is what a list shows; `result` holds the columns,
    text descriptors, quality and histograms, and is only read with the report itself. Plain references inside `config`
    (no FK): a report stays readable after its sources are deleted. `monitor_id` is set on the runs of a monitor (D2),
    which go away with it."""

    __tablename__ = "drift_reports"
    __table_args__ = (
        Index("ix_drift_reports_project_created", "project_id", "created_at"),
        Index("ix_drift_reports_monitor_created", "monitor_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    monitor_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("drift_monitors.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- Annotation, rules, online evaluation -----------------------------------


class Annotation(Base):
    """Human annotation queue entry. Status: pending|done.

    At most one *pending* annotation per (project, trace): `dedup_key` holds the trace id while
    pending and NULL once done (NULLs never collide in a unique constraint on SQLite or PostgreSQL).
    Use `storage.annotations.open_annotation` to create one.
    """

    __tablename__ = "annotations"
    __table_args__ = (
        UniqueConstraint("project_id", "dedup_key", name="uq_annotations_pending"),
        Index("ix_annotations_project_status", "project_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    dedup_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scores: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    corrected_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PreferencePair(Base):
    """DPO pair `{prompt, chosen, rejected}` produced when an annotation corrects an output."""

    __tablename__ = "preference_pairs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    annotation_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("annotations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    chosen: Mapped[str] = mapped_column(Text, nullable=False)
    rejected: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Rule(Base):
    """`condition` and `actions` follow the POST /rules contract."""

    __tablename__ = "rules"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    condition: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    actions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    dataset_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    # `webhook` action (U1, ciclo 10): `{url, secret_ref, template, routing_key_ref?}`. The refs are names of
    # environment variables of the worker, never secrets (`rule_webhooks`).
    webhook: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DriftMonitorEvent(Base):
    """A change of state of a drift monitor (D2 of the ciclo 11): `drift` or `recovered`, for the monitor itself
    (`rule_id` NULL: any column drifted) or for one rule on it (its own `min_share`). The newest event of a rule is its
    state, so a drift that lasts fires it once. `report_id` is a plain reference: old reports are pruned."""

    __tablename__ = "drift_monitor_events"
    __table_args__ = (
        Index("ix_drift_monitor_events_monitor_created", "monitor_id", "created_at"),
        Index("ix_drift_monitor_events_rule_monitor_created", "rule_id", "monitor_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    monitor_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("drift_monitors.id", ondelete="CASCADE"), nullable=False
    )
    rule_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("rules.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    share: Mapped[float | None] = mapped_column(Float, nullable=True)
    report_id: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class RuleWebhookDelivery(Base):
    """One delivery of a rule's `webhook` action, at most one per (rule, trace), or per (rule, drift report) for a drift
    rule (D2 of the ciclo 11: `trace_id` is NULL). Status: queued|delivered|failed|skipped (the project's queue was full).
    `attempt_log`: one `{attempt, at, status_code, error}` per try (at most 5). Holds no secret, payload or response
    body. `drift_report_id` is a plain reference (no FK): a delivery outlives the report."""

    __tablename__ = "rule_webhook_deliveries"
    __table_args__ = (
        UniqueConstraint("rule_id", "trace_id", name="uq_rule_webhook_deliveries_rule_trace"),
        UniqueConstraint("rule_id", "drift_report_id", name="uq_rule_webhook_deliveries_rule_drift_report"),
        Index("ix_rule_webhook_deliveries_rule_created", "rule_id", "created_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(String(32), ForeignKey("rules.id", ondelete="CASCADE"), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    drift_report_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempt_log: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    last_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OnlineEval(Base):
    __tablename__ = "online_evals"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    metric: Mapped[str] = mapped_column(String(100), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    sampling_rate: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    filter: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    model: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class OnlineEvalNotEvaluated(Base):
    """A sampled span an online eval could not score (unusable judge output, time budget, judge down).
    Kept apart from `scores` so it never counts as a value; replaced by a score if a later run succeeds."""

    __tablename__ = "online_eval_not_evaluated"
    __table_args__ = (
        UniqueConstraint("project_id", "online_eval_id", "trace_id", "span_id",
                         name="uq_online_eval_not_evaluated_span"),
        # The FK's cascade and the per-eval counts look rows up by eval (the unique key leads with project).
        Index("ix_online_eval_not_evaluated_eval", "online_eval_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    online_eval_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("online_evals.id", ondelete="CASCADE"), nullable=False
    )
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    span_id: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    judge_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    judge_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class OnlineEvalStats(Base):
    """Running counts of one online eval (D1, revision 0014): what `GET /online-evals` shows, read in one indexed
    lookup instead of a pass over every online score of the project. Written only through
    `storage.online_eval_stats.bump`, in the same transaction as the score or "not evaluated" row it counts, so
    the counts commit or roll back with it; `recount()` rebuilds them from the rows."""

    __tablename__ = "online_eval_stats"

    online_eval_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("online_evals.id", ondelete="CASCADE"), primary_key=True
    )
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    scored: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    scored_simulated: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    not_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Alert(Base):
    """`drift_monitor_id` and `drift_report_id` (D2 of the ciclo 11) are set on the alerts of a drift rule, and
    `resolved_at` when that drift is over; no other alert is ever resolved."""

    __tablename__ = "alerts"
    __table_args__ = (
        Index("ix_alerts_drift_monitor_id", "drift_monitor_id"),
        Index("ix_alerts_drift_report_id", "drift_report_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    rule_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("rules.id", ondelete="SET NULL"), nullable=True
    )
    online_eval_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("online_evals.id", ondelete="SET NULL"), nullable=True
    )
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    drift_monitor_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("drift_monitors.id", ondelete="SET NULL"), nullable=True
    )
    drift_report_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("drift_reports.id", ondelete="SET NULL"), nullable=True
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- Job queue ---------------------------------------------------------------


class Job(Base):
    """Background job (ADR-003). Status: queued|running|done|failed. See `storage.jobs`."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_run_after", "status", "run_after"),
        # D1 (revision 0014). Leads with `project_id`, so it also serves what `ix_jobs_project_id` did (the
        # per-project quota count); `max(locked_at)` per project is the claim's "least recently served" (S-2).
        Index("ix_jobs_project_locked_at", "project_id", "locked_at"),
        # R-9: the claim's queued branch takes the oldest queued job of one project: a range scan that stops at the
        # first row instead of sorting the queue (`storage.jobs._claim_postgres` queries each branch apart).
        Index(
            "ix_jobs_queued_project_created",
            "project_id",
            "created_at",
            postgresql_where=text("status = 'queued'"),
            sqlite_where=text("status = 'queued'"),
        ),
        # Retention (`storage.job_retention`): only finished jobs, by end time; a cancelled job may have no
        # `finished_at` and is found by `created_at` under `finished_at IS NULL`.
        Index(
            "ix_jobs_finished_purge",
            "status",
            "finished_at",
            "created_at",
            postgresql_where=text("status IN ('done', 'cancelled', 'failed')"),
            sqlite_where=text("status IN ('done', 'cancelled', 'failed')"),
        ),
        # The same for finished jobs with no `finished_at` (cancelled ones), ordered by `created_at`: PostgreSQL does
        # not take `finished_at IS NULL` as an equality for the order of the index above.
        Index(
            "ix_jobs_unfinished_purge",
            "status",
            "created_at",
            postgresql_where=text("finished_at IS NULL AND status IN ('done', 'cancelled', 'failed')"),
            sqlite_where=text("finished_at IS NULL AND status IN ('done', 'cancelled', 'failed')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    locked_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # F1 (revision 0015): end of the lease, written by the worker that holds the job (claim and heartbeat), from its own
    # lease length; claims compare only this with `now` (Z1-M3). NULL for a job claimed before 0015: `locked_at` rule.
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- Audit log (G0) ---------------------------------------------------------


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_project_ts", "project_id", "ts"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)  # user | api_key | system
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target: Mapped[str | None] = mapped_column(String(200), nullable=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


# --- Users, memberships, web sessions (G0, ADR-006) ---------------------------


class User(Base):
    """Person who logs in to the web UI. `email` is stored lower-cased and unique."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Membership(Base):
    """Role of a user in a project: viewer | member | admin | owner (see `auth.Role`)."""

    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "project_id", name="uq_memberships_user_project"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class WebSession(Base):
    """Opaque server-side session. `id` is the SHA-256 (hex) of the `mxs_` token; the token itself
    is never stored. Valid while not revoked, before `expires_at` (absolute) and while
    `last_seen_at` is within the idle TTL. `idle_ttl_seconds` is set only on a session the user asked to
    keep (ADR-025); NULL means the server's default. `device_key_id`: the Touch ID key it belongs to."""

    __tablename__ = "web_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idle_ttl_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    device_key_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("device_keys.id", ondelete="SET NULL"), nullable=True, index=True
    )


class DeviceKey(Base):
    """Public half of a sign-in key kept in the Secure Enclave of a Mac and used only with Touch ID (ADR-025).
    At most one challenge is open per key: only its SHA-256 is stored, it expires, and using it clears it."""

    __tablename__ = "device_keys"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    public_key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    challenge_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    challenge_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LoginAttempt(Base):
    """Failed-login throttle per (e-mail, IP). `key` is a SHA-256 of both, so the table holds no
    e-mail and unknown e-mails are throttled exactly like known ones. `lock_count` escalates the
    lock duration and resets on a successful login. Stale rows are purged (`users.purge_stale_login_rows`)."""

    __tablename__ = "login_attempts"
    __table_args__ = (Index("ix_login_attempts_window_start", "window_start"),)

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lock_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class LoginKnownIp(Base):
    """A network (IPv4 address or IPv6 /64) a user logged in from successfully, for the e-mail lock
    bypass (`users.reserve_login_attempt`). `key` is a SHA-256 of (e-mail, network): no e-mail or
    address is stored. Rows older than `users.KNOWN_IP_TTL` are purged."""

    __tablename__ = "login_known_ips"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_success_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


# --- Defensive Security & OWASP Top 10 Scans --------------------------------


class SafetyScan(Base):
    """Defensive safety audit and compliance scan report (OWASP Top 10 for LLMs)."""

    __tablename__ = "safety_scans"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    target_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # queued | running | passed | warning | failed | not_evaluated | error | cancelled. Never defaults to a
    # verdict: a row nobody judged is `not_evaluated`, not `passed` (L6).
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="not_evaluated")
    global_score: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    total_probes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # counted: passed + failed
    passed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    categories_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    # L6 (fragment `l6_safety.py`): scans against a real target run as a worker job.
    message: Mapped[str | None] = mapped_column(Text, nullable=True)  # why simulated / not evaluated / partial
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    not_tested_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    config: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # name, limits, probe ids
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- MLOps Studio (Training, Sweeps, Artifacts, Lineage & Model Registry) ----


class MLOpsSweep(Base):
    """Hyperparameter sweep configuration and status.

    `best_run_id` is a plain reference to `runs.id` (no FK, like `runs.sweep_id`), so a sweep and
    its runs never form a circular FK.
    """

    __tablename__ = "mlops_sweeps"
    __table_args__ = (Index("ix_mlops_sweeps_project_status", "project_id", "status"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    method: Mapped[str] = mapped_column(String(32), nullable=False, default="random")
    metric_name: Mapped[str] = mapped_column(String(200), nullable=False)
    metric_goal: Mapped[str] = mapped_column(String(16), nullable=False, default="minimize")
    search_space: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    early_stopping: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    max_trials: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    best_run_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    best_metric_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ModelArtifact(Base):
    """Versioned checkpoint / adapter / model metadata (`main`'s MLOps artifacts, T4).

    Unique `name` + `version` per project, `pending_upload` -> `committed`, produced by a `runs`
    row. The bytes are NOT here: `artifact_id` points at the G0 `artifacts` row whose blob the
    artifact store holds (dedup, quota, verified sha256); an artifact registered by reference has
    `external_uri` (s3/gs/hf/lakefs, never fetched) instead. `sha256`/`size_bytes` are the declared
    values for an external URI and the verified ones once a blob upload is committed. A blob row
    deleted through `DELETE /api/v1/artifacts/{id}` leaves `artifact_id` null (the metadata stays)."""

    __tablename__ = "model_artifacts"
    __table_args__ = (
        UniqueConstraint("project_id", "name", "version", name="uq_model_artifacts_name_version"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    run_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    artifact_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    external_uri: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="checkpoint")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending_upload")
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ArtifactLineage(Base):
    """Directed acyclic graph edge connecting datasets, runs, artifacts, model versions, and evals."""

    __tablename__ = "mlops_artifact_lineage"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "source_type",
            "source_id",
            "target_type",
            "target_id",
            "relation",
            name="uq_mlops_lineage_edge",
        ),
        Index("ix_mlops_lineage_source", "project_id", "source_type", "source_id"),
        Index("ix_mlops_lineage_target", "project_id", "target_type", "target_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    relation: Mapped[str] = mapped_column(String(32), nullable=False)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class RegisteredModel(Base):
    """Logical model entry in the Model & LoRA Registry."""

    __tablename__ = "mlops_registered_models"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_mlops_registered_models_name"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_type: Mapped[str] = mapped_column(String(32), nullable=False, default="llm")
    base_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    versions: Mapped[list[ModelVersion]] = relationship(
        back_populates="model", cascade="all, delete-orphan", passive_deletes=True
    )
    aliases: Mapped[list[ModelAlias]] = relationship(
        back_populates="model", cascade="all, delete-orphan", passive_deletes=True
    )


class ModelVersion(Base):
    """Immutable registered version of a model or LoRA adapter."""

    __tablename__ = "mlops_model_versions"
    __table_args__ = (
        UniqueConstraint("model_id", "version", name="uq_mlops_model_versions_model_version"),
        Index(
            "uq_mlops_model_versions_one_production",
            "model_id",
            unique=True,
            sqlite_where=text("stage = 'production'"),
            postgresql_where=text("stage = 'production'"),
        ),
        Index("ix_mlops_mv_project_eval_exp", "project_id", "eval_experiment_id"),
        Index("ix_mlops_mv_project_safety_scan", "project_id", "safety_scan_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("mlops_registered_models.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    artifact_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("model_artifacts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    eval_experiment_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("experiments.id", ondelete="SET NULL"), nullable=True
    )
    safety_scan_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("safety_scans.id", ondelete="SET NULL"), nullable=True
    )
    stage: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    lora_config: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    signature: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    metrics_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    model_card: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    # S1 (ciclo 9): the local model that serves this version (`mlops/serving.py`). All NULL = not served.
    serving_provider: Mapped[str | None] = mapped_column(String(16), nullable=True)
    serving_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    serving_digest: Mapped[str | None] = mapped_column(String(100), nullable=True)
    serving_bound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    serving_bound_by: Mapped[str | None] = mapped_column(String(200), nullable=True)

    model: Mapped[RegisteredModel] = relationship(back_populates="versions")


class ModelAlias(Base):
    """Mutable pointer `alias -> version` for a registered model (e.g. champion, challenger)."""

    __tablename__ = "mlops_model_aliases"
    __table_args__ = (UniqueConstraint("model_id", "alias", name="uq_mlops_model_aliases_model_alias"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("mlops_registered_models.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alias: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    model: Mapped[RegisteredModel] = relationship(back_populates="aliases")


# --- Zero-Copy Data Versioning ---------------------------------------------


class DatasetBranch(Base):
    """Zero-copy mutable branch pointer `(dataset_id, name) -> head_commit_id`."""

    __tablename__ = "dataset_branches"
    __table_args__ = (
        UniqueConstraint("dataset_id", "name", name="uq_dataset_branches_dataset_name"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    dataset_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    head_commit_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    dataset: Mapped[Dataset] = relationship(back_populates="branches")


class DatasetCommit(Base):
    """Immutable snapshot commit of a dataset."""

    __tablename__ = "dataset_commits"
    __table_args__ = (
        Index("ix_dataset_commits_project_created", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    dataset_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_commit_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    second_parent_commit_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    tree_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str | None] = mapped_column(String(200), nullable=True)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    dataset: Mapped[Dataset] = relationship(back_populates="commits")
    items: Mapped[list[DatasetCommitItem]] = relationship(
        back_populates="commit", cascade="all, delete-orphan", passive_deletes=True
    )


class DatasetCommitItem(Base):
    """Immutable versioned item within a dataset commit."""

    __tablename__ = "dataset_commit_items"
    __table_args__ = (
        UniqueConstraint("commit_id", "item_key", name="uq_dataset_commit_items_commit_item_key"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    commit_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("dataset_commits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_key: Mapped[str] = mapped_column(String(200), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    input: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    expected_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    context: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    media: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)
    artifact_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    # N2 (ciclo 10): same as in `DatasetItem`; part of `content_hash` only when given.
    conversation: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    expected_tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    commit: Mapped[DatasetCommit] = relationship(back_populates="items")


# --- Benchmarks (LM-Eval & VLMEvalKit) -------------------------------------


class BenchmarkRun(Base):
    """Foundational and multimodal benchmark run (LM-Eval / VLMEvalKit)."""

    __tablename__ = "benchmark_runs"
    __table_args__ = (
        Index("ix_benchmark_runs_project_created", "project_id", "created_at"),
        Index("ix_benchmark_runs_project_status", "project_id", "status"),
        Index("ix_benchmark_runs_project_ds_commit", "project_id", "dataset_commit_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    suite: Mapped[str] = mapped_column(String(32), nullable=False)
    tasks: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    runner_backend: Mapped[str] = mapped_column(String(32), nullable=False, default="local_sim")
    runner_config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    eval_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="generate_until")
    num_fewshot: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    target_model: Mapped[str] = mapped_column(String(200), nullable=False)
    model_version_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("mlops_model_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    dataset_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True, index=True
    )
    dataset_commit_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    task_results: Mapped[list[BenchmarkTaskResult]] = relationship(
        back_populates="benchmark_run", cascade="all, delete-orphan", passive_deletes=True
    )


class BenchmarkTaskResult(Base):
    """Task-level result within a benchmark run."""

    __tablename__ = "benchmark_task_results"
    __table_args__ = (
        UniqueConstraint("benchmark_run_id", "task_name", name="uq_benchmark_task_results_run_task"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    benchmark_run_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("benchmark_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_name: Mapped[str] = mapped_column(String(200), nullable=False)
    modality: Mapped[str] = mapped_column(String(32), nullable=False, default="text")
    eval_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="generate_until")
    num_fewshot: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    primary_metric: Mapped[str] = mapped_column(String(100), nullable=False)
    primary_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    latency_ms_p50: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_ms_p95: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    benchmark_run: Mapped[BenchmarkRun] = relationship(back_populates="task_results")


# --- Inspect AI Sandboxes --------------------------------------------------


class SandboxRun(Base):
    """Inspect AI agent sandbox evaluation run."""

    __tablename__ = "sandbox_runs"
    __table_args__ = (
        Index("ix_sandbox_runs_project_created", "project_id", "created_at"),
        Index("ix_sandbox_runs_project_status", "project_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    runner_backend: Mapped[str] = mapped_column(String(32), nullable=False, default="docker")
    dataset_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True, index=True
    )
    dataset_commit_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    solver_config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    scorer_config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    sandbox_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pass_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_tasks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passed_tasks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # L4: what the real engine did (Inspect version, image id, model, exit code, caps hit...).
    engine_info: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    transcripts: Mapped[list[SandboxTaskTranscript]] = relationship(
        back_populates="sandbox_run", cascade="all, delete-orphan", passive_deletes=True
    )


class SandboxTaskTranscript(Base):
    """Step-by-step transcript and score verification for an Inspect AI task."""

    __tablename__ = "sandbox_task_transcripts"
    __table_args__ = (
        UniqueConstraint("sandbox_run_id", "task_key", name="uq_sandbox_task_transcripts_run_task"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    sandbox_run_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("sandbox_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_key: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="passed")
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    scorer_details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    verified_artifacts: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    sandbox_run: Mapped[SandboxRun] = relationship(back_populates="transcripts")


# --- Model modules registered here (one import per module, appended by each task) ------------
# Keeps Base.metadata complete for Alembic and create_all without every task editing this file.
import matrix_server.artifacts.models
import matrix_server.data_sets.models
import matrix_server.egress.models
import matrix_server.gateway.models
import matrix_server.mlops.registry_models
import matrix_server.runs.models
import matrix_server.sweeps.models  # noqa: F401  (all of these only register tables)
