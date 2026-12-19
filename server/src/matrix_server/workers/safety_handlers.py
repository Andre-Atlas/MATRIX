"""Safety scan jobs: `safety.scan` sends the probes of a stored scan to the real target (L6)."""

from __future__ import annotations

from sqlalchemy.orm import Session, sessionmaker

from matrix_server.safety import service
from matrix_server.storage import jobs
from matrix_server.storage.models import Job
from matrix_server.workers.context import JobLost
from matrix_server.workers.runner import NonRetryableJobError, on_final_failure, register

LEASE_EXPIRED_MESSAGE = "the worker lost the scan job before it finished"


@register(service.JOB_KIND)
def run_safety_scan_job(session: Session, job: Job) -> None:
    scan_id = (job.payload or {}).get("scan_id")
    if not isinstance(scan_id, str) or not scan_id.strip():
        raise NonRetryableJobError("missing scan_id in job payload")
    project_id = job.project_id
    session.rollback()  # the scan runs for minutes: no transaction stays open meanwhile
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    try:
        service.execute_scan(factory, project_id, scan_id)
    except JobLost:
        raise  # the runner leaves a job whose lease is gone to its new owner
    except Exception as exc:  # the scan row is already `error`; retrying would only call the target again
        raise NonRetryableJobError(f"safety scan {scan_id} failed: {type(exc).__name__}") from exc


@on_final_failure(service.JOB_KIND)
def settle_failed_scan(session_factory: sessionmaker[Session], job: Job) -> None:
    scan_id = (job.payload or {}).get("scan_id")
    if not isinstance(scan_id, str):
        return
    message = LEASE_EXPIRED_MESSAGE if job.error == jobs.LEASE_EXPIRED_ERROR else "internal error: scan job failed"
    service.settle_failed_scan(session_factory, job.project_id, scan_id, message)
