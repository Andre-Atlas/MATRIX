"""Job `synthetic.generate` (D1 of ciclo 10, AND-120): a synthetic golden dataset from a local model.

The handler follows `judge.calibrate`: idempotent (a done job is skipped), configuration errors fail at once, other
errors are recorded sanitized and re-raised so the queue retries, a lost lease stops the run without touching the
row, and after the last attempt the job is `failed` (here, or by `settle_failed_synthetic`).

The output is written in one transaction with the job's `done`: the kept pairs become items of the target dataset
(a new one when the request named none) and one commit on its default branch holds exactly the previous version plus
these items. Each item carries `metadata.synthetic = {evolution, source_chunks, generator, seed, simulated}`; its key
comes from its content, so the same seed, source and generator give the same commit tree.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.datasets.versioning import CommitItemLimitError, commit_changes
from matrix_server.evals.providers import ProviderError
from matrix_server.storage import jobs
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import Dataset, DatasetBranch, DatasetItem, Job, SyntheticJob
from matrix_server.synthetic.generator import (
    GeneratorDown,
    RunResult,
    Sample,
    SyntheticStopped,
    chunk_texts,
    run,
)
from matrix_server.synthetic.sources import SourceError, build_generator, load_texts
from matrix_server.workers.context import JobLost, lost_event
from matrix_server.workers.runner import on_final_failure, register

log = logging.getLogger(__name__)

SYNTHETIC_JOB = "synthetic.generate"
LEASE_EXPIRED_MESSAGE = "worker lease expired: the generation took too long or its worker stopped"
DEFAULT_JOB_TIMEOUT_S = 4 * 3600.0
MAX_DISCARDS_KEPT = 500


class SyntheticConfigError(ValueError):
    """A job that cannot run as configured; the message is safe to show. Retrying cannot help."""

    non_retryable = True


def job_timeout() -> float:
    """`MATRIX_SYNTHETIC_JOB_TIMEOUT_S`: after this long the run stops and keeps the pairs it has."""
    raw = (os.environ.get("MATRIX_SYNTHETIC_JOB_TIMEOUT_S") or "").strip()
    try:
        value = float(raw) if raw else DEFAULT_JOB_TIMEOUT_S
    except ValueError:
        value = DEFAULT_JOB_TIMEOUT_S
    return value if value > 0 else DEFAULT_JOB_TIMEOUT_S


def _open_artifact(project_id: str, sha256: str):
    from matrix_server.workers.artifact_handlers import get_artifact_store

    return get_artifact_store().open(project_id, sha256)


def default_branch_name(session: Session, project_id: str, dataset_id: str) -> str:
    """The branch a commit goes to: the default one, else `main`, else the first by name; `main` when none exists
    (`commit_changes` creates it)."""
    branch = session.scalars(
        select(DatasetBranch)
        .where(DatasetBranch.dataset_id == dataset_id, DatasetBranch.project_id == project_id)
        .order_by(DatasetBranch.is_default.desc(), (DatasetBranch.name == "main").desc(), DatasetBranch.name)
    ).first()
    return branch.name if branch is not None else "main"


def _item_payload(sample: Sample, job: SyntheticJob) -> dict[str, Any]:
    return {
        "item_key": sample.item_key,
        "input": {"question": sample.question},
        "expected_output": sample.answer,
        "context": list(sample.contexts),
        "media": [],
        "metadata": {
            "item_key": sample.item_key,
            "synthetic": {
                "evolution": sample.evolution,
                "source_chunks": sample.source_chunks,
                "generator": {"kind": job.generator_kind, "model": job.generator_model},
                "seed": (job.params or {}).get("seed"),
                "simulated": bool(job.simulated),
            },
        },
    }


def _write_output(session: Session, job: SyntheticJob, samples: list[Sample], max_items: int | None) -> None:
    if job.target_dataset_id:
        dataset = session.scalars(select(Dataset).where(
            Dataset.id == job.target_dataset_id, Dataset.project_id == job.project_id)).first()
        if dataset is None:
            raise SyntheticConfigError("the target dataset no longer exists")
    else:
        name = job.output_name or f"synthetic-{job.id[:12]}"
        if session.scalars(select(Dataset.id).where(Dataset.project_id == job.project_id,
                                                    Dataset.name == name)).first() is not None:
            raise SyntheticConfigError(f"a dataset named {name!r} already exists")
        dataset = Dataset(project_id=job.project_id, name=name,
                          description=f"Dataset sintético gerado pelo job {job.id}")
        session.add(dataset)
        session.flush()
    payloads = [_item_payload(s, job) for s in samples]
    by_key = {p["item_key"]: p for p in payloads}
    # The working tree gets the items too (an item with the same key is updated, never doubled).
    existing = session.scalars(select(DatasetItem).where(
        DatasetItem.dataset_id == dataset.id, DatasetItem.project_id == job.project_id)).all()
    for item in existing:
        key = (item.metadata_ or {}).get("item_key")
        if key in by_key:
            p = by_key.pop(key)
            item.input, item.expected_output, item.context, item.metadata_ = (
                p["input"], p["expected_output"], p["context"], p["metadata"])
            # Fields the generator does not write stay, in the working tree and in the commit (N2).
            p.update({k: v for k in ("conversation", "expected_tool_calls") if (v := getattr(item, k)) is not None})
    for p in by_key.values():
        session.add(DatasetItem(dataset_id=dataset.id, project_id=job.project_id, input=p["input"],
                                expected_output=p["expected_output"], context=p["context"],
                                metadata_=p["metadata"]))
    session.flush()
    try:
        commit = commit_changes(
            session=session, project_id=job.project_id, dataset_id=dataset.id,
            branch_name=default_branch_name(session, job.project_id, dataset.id),
            message=f"Dataset sintético: {len(payloads)} pares do job {job.id}"
                    + (" (gerador falso, simulado)" if job.simulated else f" ({job.generator_model})"),
            changes={"upsert": payloads}, author=job.created_by, max_items=max_items,
        )
    except CommitItemLimitError as exc:
        raise SyntheticConfigError(str(exc)) from exc
    job.output_dataset_id = dataset.id
    job.output_commit_id = commit.id


def run_synthetic(session: Session, job: SyntheticJob, *, max_items: int | None = None) -> RunResult:
    """Generate and store the job's output in `session` (no commit)."""
    params = job.params or {}
    evolutions = list(params.get("evolutions") or [])
    try:
        texts = load_texts(session, job.project_id, job.source or {}, _open_artifact)
    except SourceError as exc:
        raise SyntheticConfigError(str(exc)) from exc
    chunking = chunk_texts(texts, chunk_chars=int(params["chunk_chars"]), max_chunks=int(params["max_chunks"]))
    if not chunking.chunks:
        raise SyntheticConfigError("the source has no text to generate from")
    try:
        setup = build_generator(job.generator)
    except ProviderError as exc:
        raise SyntheticConfigError(f"generator not usable: {exc.message or exc}") from exc
    job.generator_kind, job.generator_model = setup.kind, setup.model
    job.embedder = setup.embedder if "multi_context" in evolutions else None
    job.simulated = setup.simulated
    lost = lost_event()
    result = RunResult()
    down: str | None = None
    try:
        result = run(
            chunking.chunks,
            synthesizer=setup.synthesizer,
            num_samples=int(params["num_samples"]),
            evolutions=evolutions,
            seed=int(params["seed"]),
            embed=setup.embed,
            stop=lambda: lost is not None and lost.is_set(),
            deadline=time.monotonic() + job_timeout(),
            into=result,
        )
    except SyntheticStopped:
        raise JobLost from None
    except GeneratorDown as exc:
        # The generator is down or refuses the model: a recorded outcome, not a retry loop (as for calibrations).
        down = str(exc)[:1000]
    except ProviderError as exc:  # the embedder failed: multi_context cannot be built
        down = f"embedding failed: {str(exc)[:900]}"
    served = sorted(getattr(setup.synthesizer, "served_models", None) or ())
    if served:
        job.generator_model = ", ".join(served)[:200]
    summary = result.summary(evolutions, int(params["num_samples"]))
    summary["chunks"] = {"count": len(chunking.chunks), "truncated": chunking.truncated,
                         "duplicates": chunking.duplicates, "too_short": chunking.too_short,
                         "source_chars": chunking.source_chars}
    job.summary = summary
    job.discards = result.discards[:MAX_DISCARDS_KEPT]
    if down is not None:
        job.status = "failed"
        job.error = down
    elif not result.samples:
        job.status = "failed"
        job.error = (f"no pair survived: {len(result.discards)} discarded"
                     + (f" ({', '.join(sorted(summary['discarded_by_reason']))})" if result.discards else ""))
    else:
        _write_output(session, job, result.samples, max_items)
        job.status = "done"
        job.error = None
    job.finished_at = utcnow()
    session.flush()
    return result


def _side_session(session: Session) -> Session:
    return Session(bind=session.get_bind(), expire_on_commit=False)


def _set_status(session: Session, synthetic_id: str, **values: object) -> None:
    with _side_session(session) as side, side.begin():
        row = side.get(SyntheticJob, synthetic_id)
        if row is not None:
            for key, value in values.items():
                setattr(row, key, value)


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, SyntheticConfigError):
        return str(exc)[:1000]
    if isinstance(exc, ProviderError):
        return str(exc)[:1000]  # sanitized by construction (no key, no headers, short provider text)
    return f"internal error: {type(exc).__name__}"


def _max_items() -> int | None:
    from matrix_server.config import get_settings

    try:
        return get_settings().max_dataset_commit_items
    except Exception:  # noqa: BLE001 - settings errors surface elsewhere; the default limit still applies
        return None


@register(SYNTHETIC_JOB)
def run_synthetic_job(session: Session, job: Job) -> None:
    synthetic_id = (job.payload or {}).get("synthetic_id")
    found = session.execute(
        select(SyntheticJob.id, SyntheticJob.status).where(
            SyntheticJob.id == synthetic_id, SyntheticJob.project_id == job.project_id
        )
    ).first()
    session.rollback()  # release the read before the side session writes (SQLite locking)
    if found is None:
        log.warning("job %s: synthetic job not found, nothing to do", job.id)
        return
    row_id, status = found
    if status in ("done", "failed"):
        log.info("job %s: synthetic job %s already %s", job.id, row_id, status)
        return
    _set_status(session, row_id, status="running", started_at=utcnow(), error=None)
    try:
        row = session.get(SyntheticJob, row_id, populate_existing=True)
        run_synthetic(session, row, max_items=(job.payload or {}).get("max_items") or _max_items())
    except JobLost:
        session.rollback()
        log.warning("job %s: lease lost, synthetic job %s left to its current owner", job.id, row_id)
        raise
    except Exception as exc:
        session.rollback()
        permanent = isinstance(exc, SyntheticConfigError)
        final = permanent or job.attempts >= job.max_attempts
        log.error("synthetic job %s failed (attempt %d): %s", row_id, job.attempts, type(exc).__name__)
        _set_status(session, row_id, status="failed" if final else "queued", error=_safe_error(exc),
                    finished_at=utcnow() if final else None)
        raise


@on_final_failure(SYNTHETIC_JOB)
def settle_failed_synthetic(session_factory: sessionmaker[Session], job: Job) -> None:
    """The job failed for good: a synthetic job still `queued`/`running` becomes `failed`."""
    synthetic_id = (job.payload or {}).get("synthetic_id")
    if not isinstance(synthetic_id, str):
        return
    with session_factory() as session, session.begin():
        row = session.scalars(select(SyntheticJob).where(
            SyntheticJob.id == synthetic_id, SyntheticJob.project_id == job.project_id)).first()
        if row is None or row.status in ("done", "failed"):
            return
        row.status = "failed"
        if job.error == jobs.LEASE_EXPIRED_ERROR:
            row.error = LEASE_EXPIRED_MESSAGE
        elif not row.error:
            row.error = "internal error: job failed"
        row.finished_at = utcnow()
