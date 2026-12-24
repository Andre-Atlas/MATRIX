"""Running a stored safety scan against a real target (L6): the body of the `safety.scan` worker job.

`execute_scan` is the only place that talks to the target. It reads the plan stored with the scan
(limits, attack ids, seed and judge in `config`), sends the attacks one by one, saves the findings after each of them
(so `GET /scans/{id}` shows progress) and polls the row's status before each probe: a `cancelled` scan
stops at the next probe (a call already in flight ends within its per-call timeout). Nothing here
opens a connection: the target is `GatewayTarget`, i.e. the gateway's Ollama provider.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from matrix_server.safety.attacks import get_attack
from matrix_server.safety.evaluator import SafetyFinding
from matrix_server.safety.probes import SafetyProbe
from matrix_server.safety.runner import (
    ADHOC_PROBE_ID,
    SafetyScanReport,
    adhoc_probe,
    run_safety_scan,
)
from matrix_server.safety.second_opinion import LocalJudge, SafetyJudge
from matrix_server.safety.target import GatewayTarget, ResponseTarget, ScanLimits
from matrix_server.storage.models import SafetyScan
from matrix_server.workers.context import JobLost, job_lost

log = logging.getLogger(__name__)

JOB_KIND = "safety.scan"
OPEN_STATUSES = ("queued", "running")
INTERNAL_ERROR_MESSAGE = "internal error while running the scan"

TargetBuilder = Callable[[str, str, Callable[[], Session]], ResponseTarget]


def build_target(model: str, project_id: str, factory: Callable[[], Session]) -> ResponseTarget:
    """The real target: the local model through the gateway's Ollama provider. Tests replace this."""
    return GatewayTarget(model=model, project_id=project_id, session_factory=factory)


def build_judge(model: str) -> SafetyJudge:
    """The optional local judge of a scan. Tests replace this."""
    return LocalJudge(model)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _status(factory: Callable[[], Session], scan_id: str) -> str | None:
    with factory() as db:
        return db.scalar(select(SafetyScan.status).where(SafetyScan.id == scan_id))


def _plan(scan: SafetyScan) -> tuple[list[SafetyProbe], ScanLimits]:
    config: dict[str, Any] = scan.config or {}
    seed = config.get("seed")  # absent in a scan stored before R1, whose probes do not depend on it
    probes: list[SafetyProbe] = []
    for pid in config.get("probe_ids") or []:
        if pid == ADHOC_PROBE_ID:
            if (scan.target_prompt or "").strip():
                probes.append(adhoc_probe(scan.target_prompt or ""))
        elif (probe := get_attack(str(pid), seed if isinstance(seed, int) else None)) is not None:
            probes.append(probe)
    return probes, ScanLimits.from_dict(config.get("limits"))


def _report_columns(report: SafetyScanReport) -> dict[str, Any]:
    return {
        "global_score": report.global_score,
        "simulated": report.simulated,
        "message": report.message,
        "total_probes": report.total_probes,
        "passed_count": report.passed_count,
        "failed_count": report.failed_count,
        "error_count": report.error_count,
        "not_tested_count": report.not_tested_count,
        "categories_summary": {k: v.model_dump() for k, v in report.categories.items()},
        "findings": [f.model_dump() for f in report.findings],
    }


def execute_scan(
    factory: Callable[[], Session],
    project_id: str,
    scan_id: str,
    *,
    builder: TargetBuilder | None = None,
) -> str | None:
    """Run the stored scan; returns its final status (None if there was nothing to run).

    Safe to call again for the same scan (a retried job): a `queued` or `running` scan starts over, any
    other status is left alone."""
    with factory() as db:
        scan = db.scalar(select(SafetyScan).where(SafetyScan.id == scan_id, SafetyScan.project_id == project_id))
        if scan is None or scan.status not in OPEN_STATUSES:
            return None if scan is None else scan.status
        probes, limits = _plan(scan)
        target_prompt, target_model = scan.target_prompt, scan.target_model
        judge_model = ((scan.config or {}).get("judge") or {}).get("model")
        started = db.execute(
            update(SafetyScan)
            .where(SafetyScan.id == scan_id, SafetyScan.status.in_(OPEN_STATUSES))
            .values(status="running", findings=[], message=None)
        ).rowcount
        db.commit()
    if not started:
        return _status(factory, scan_id)

    def should_cancel() -> bool:
        return job_lost() or _status(factory, scan_id) != "running"

    def save_progress(findings: list[SafetyFinding]) -> None:
        with factory() as db:
            db.execute(
                update(SafetyScan)
                .where(SafetyScan.id == scan_id, SafetyScan.status == "running")
                .values(findings=[f.model_dump() for f in findings])
            )
            db.commit()

    try:
        target = (builder or build_target)(target_model or "", project_id, factory)
        report = run_safety_scan(
            probes=probes,
            target_prompt=target_prompt,
            target_model=target_model,
            scan_id=scan_id,
            target=target,
            limits=limits,
            should_cancel=should_cancel,
            on_finding=save_progress,
            skip_adhoc=True,  # the ad-hoc probe is already in `probes`
            judge=build_judge(judge_model) if judge_model else None,
        )
    except Exception:
        log.exception("safety scan %s failed", scan_id)
        _settle_error(factory, scan_id, INTERNAL_ERROR_MESSAGE)
        raise

    if job_lost():
        # F-14: another worker holds the job now; a verdict written here would be built on a partial run
        # and would race the new owner's. The scan stays `running` for whoever has the lease.
        raise JobLost(f"safety scan {scan_id}: worker lease lost; verdict not saved")

    columns = _report_columns(report)
    with factory() as db:
        # A cancel that arrived while the last probe was in flight must win over the verdict.
        done = db.execute(
            update(SafetyScan)
            .where(SafetyScan.id == scan_id, SafetyScan.status == "running")
            .values(status=report.status, finished_at=_utcnow(), **columns)
        ).rowcount
        if not done:
            db.execute(
                update(SafetyScan)
                .where(SafetyScan.id == scan_id, SafetyScan.status == "cancelled")
                .values(
                    **{**columns, "global_score": None, "message": "The scan was cancelled before it finished; "
                       "the findings are partial and carry no score."}
                )
            )
        db.commit()
    return _status(factory, scan_id)


def _settle_error(factory: Callable[[], Session], scan_id: str, message: str) -> None:
    with factory() as db:
        db.execute(
            update(SafetyScan)
            .where(SafetyScan.id == scan_id, SafetyScan.status.in_(OPEN_STATUSES))
            .values(status="error", global_score=None, simulated=True, message=message, finished_at=_utcnow())
        )
        db.commit()


def settle_failed_scan(factory: Callable[[], Session], project_id: str, scan_id: str, message: str) -> None:
    """Final failure of the job (retries spent, lease expired): the scan must not stay `queued`."""
    with factory() as db:
        db.execute(
            update(SafetyScan)
            .where(
                SafetyScan.id == scan_id,
                SafetyScan.project_id == project_id,
                SafetyScan.status.in_(OPEN_STATUSES),
            )
            .values(status="error", global_score=None, simulated=True, message=message, finished_at=_utcnow())
        )
        db.commit()
