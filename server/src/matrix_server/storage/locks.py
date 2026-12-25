"""Transaction-scoped per-key locks (audit S-1, S-3).

`xact_lock(session, ns, key)` holds a lock on `key` of namespace `ns` until the session's current
transaction ends (commit or rollback). On PostgreSQL it is `pg_advisory_xact_lock`, so it also holds
across API processes; on SQLite (single process, tests and dev) it is an in-process striped lock released
when the transaction ends. Use it to make "count, then insert" atomic per project, the way
`storage/jobs.py` does for the job quota and `artifacts/service.py` does for the byte quota.
"""

from __future__ import annotations

import hashlib
import threading
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.orm import Session

SCAN_LOCK_NS = 0x6D78_7363  # "mxsc": open safety scans per project
CALIBRATION_LOCK_NS = 0x6D78_6A63  # "mxjc": open judge calibrations per project
PROJECT_CREATE_LOCK_NS = 0x6D78_7072  # "mxpr": projects a user creates (key: user id, K2)
SYNTHETIC_LOCK_NS = 0x6D78_7379  # "mxsy": open synthetic dataset jobs per project (D1 of ciclo 10)
DRIFT_MONITORS_LOCK_NS = 0x6D78_646D  # "mxdm": drift monitors per project (D2 of ciclo 11)
DRIFT_MONITOR_LOCK_NS = 0x6D78_6474  # "mxdt": one drift monitor, its next job and its state (key: monitor id)

_STRIPES = 64
# Short on purpose (about SQLite's own busy timeout): a waiter holds a threadpool thread while it waits,
# and the holder's commit, which releases the lock, needs a thread from the same pool. A long wait lets a
# burst of waiters fill the pool and starve that commit until every one of them times out.
_LOCAL_TIMEOUT = 5.0
_local: dict[int, list[threading.Lock]] = {}
_registry_lock = threading.Lock()
_HELD = "matrix_keyed_xact_locks"


class LockTimeout(Exception):
    """The lock was not acquired in time (SQLite only); the caller answers 503."""


def _stripes(ns: int) -> list[threading.Lock]:
    with _registry_lock:
        return _local.setdefault(ns, [threading.Lock() for _ in range(_STRIPES)])


def xact_lock(session: Session, ns: int, key: str) -> None:
    session.connection()  # begin the transaction the lock belongs to
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:ns, hashtext(:k))"), {"ns": ns, "k": key})
        return
    lock = _stripes(ns)[int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % _STRIPES]
    held: list[threading.Lock] = session.info.setdefault(_HELD, [])
    if lock in held:
        return
    if not lock.acquire(timeout=_LOCAL_TIMEOUT):
        raise LockTimeout("busy; retry")
    held.append(lock)


@event.listens_for(Session, "after_transaction_end")
def _release(session: Session, transaction: Any) -> None:
    if transaction.parent is not None:  # savepoint: the lock outlives it
        return
    for lock in session.info.pop(_HELD, []):
        lock.release()
