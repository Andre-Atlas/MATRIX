"""Per-project RPM and TPM Rate Limiter for MATRIX Gateway (Layer 2 / T8).

Enforces:
- Requests Per Minute (RPM) fixed 60-second window
- Tokens Per Minute (TPM) fixed 60-second window
- Shared persistent state via `gateway_rate_windows` (atomic Postgres / SQLite upsert)
  when `session_factory` is provided, with in-memory fallback for standalone unit tests
- Check-and-reserve before calling the provider, then reconcile actual tokens afterward
- Per-project custom threshold overrides
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from sqlalchemy import BigInteger, and_, bindparam, case, delete, func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.gateway.models import GatewayRateWindow


def _current_window_start(window_seconds: float, now: float | None = None) -> int:
    ts = int(now if now is not None else time.time())
    w = max(1, int(window_seconds))
    return (ts // w) * w


def _no_disk_wait(dialect: str) -> tuple[Any, ...]:
    """A condition, always true, that turns `synchronous_commit` off for the statement's own transaction
    (PostgreSQL; nothing elsewhere). A window's counters live for a minute: losing the last fraction of a second of
    them if the server crashes costs nothing, and without it each count waits for the disk with the row locked.
    Only for statements that write nothing but a window."""
    if dialect != "postgresql":
        return ()
    return (func.set_config("synchronous_commit", "off", True) == "off",)


# The two statements every gateway call runs are built once per dialect: putting them together with SQLAlchemy cost
# more processor time than running them, a third of a call's.
@cache
def _admit_statement(dialect: str) -> Any:
    window = GatewayRateWindow.__table__
    est = bindparam("est", type_=BigInteger)
    insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert
    return (
        insert_fn(window)
        .values(
            project_id=bindparam("pid"),
            scope="default",
            window_start=bindparam("win"),
            request_count=1,
            token_count=est,
        )
        .on_conflict_do_update(
            index_elements=["project_id", "scope", "window_start"],
            set_={"request_count": window.c.request_count + 1, "token_count": window.c.token_count + est},
            where=and_(
                window.c.request_count < bindparam("rpm", type_=BigInteger),
                window.c.token_count + est <= bindparam("tpm", type_=BigInteger),
                *_no_disk_wait(dialect),
            ),
        )
        .returning(window.c.request_count)
    )


@cache
def _reconcile_statement(dialect: str) -> Any:
    window = GatewayRateWindow.__table__
    settled = window.c.token_count + bindparam("delta", type_=BigInteger)
    return (
        update(window)
        .where(
            window.c.project_id == bindparam("pid"),
            window.c.scope == "default",
            window.c.window_start == bindparam("win"),
            *_no_disk_wait(dialect),
        )
        .values(token_count=case((settled < 0, 0), else_=settled))
    )


@dataclass
class _MemoryWindow:
    window_start: int
    request_count: int = 0
    token_count: int = 0


@dataclass
class GatewayRateLimiter:
    default_rpm: int = 60
    default_tpm: int = 100_000
    window_seconds: float = 60.0
    session_factory: sessionmaker[Session] | None = None
    window_retention_seconds: int = 3600
    cleanup_interval: int = 100
    cleanup_batch_size: int = 500
    # Wall clock of the windows; injectable so a test never straddles a window boundary (audit T-16).
    clock: Callable[[], float] = time.time

    _project_limits: dict[str, tuple[int, int]] = field(default_factory=dict)  # project_id -> (rpm, tpm)
    _memory_windows: dict[tuple[str, str], _MemoryWindow] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _op_counter: int = 0
    _engine: tuple[Engine, Engine] | None = None  # (the factory's engine, the same one in autocommit)

    def set_project_limits(self, project_id: str, rpm: int, tpm: int) -> None:
        """Sets custom RPM and TPM limits for a project."""
        with self._lock:
            self._project_limits[project_id] = (rpm, tpm)

    def get_limits(self, project_id: str) -> tuple[int, int]:
        """Gets (rpm, tpm) limits for a project."""
        with self._lock:
            return self._project_limits.get(project_id, (self.default_rpm, self.default_tpm))

    def acquire(
        self,
        project_id: str,
        estimated_tokens: int = 0,
        scope: str = "default",
        limits: tuple[int, int] | None = None,
    ) -> tuple[bool, str | None, int]:
        """Atomically checks and reserves 1 request and `estimated_tokens` in the current 60s window.

        Must be called BEFORE dispatching to an LLM provider. `limits=(rpm, tpm)` overrides the
        project's limits for this `scope` (virtual keys count in their own scope `vk:<id>`).
        Returns `(allowed, reason_if_blocked, window_start)`.
        """
        est = max(0, int(estimated_tokens))
        window_start = _current_window_start(self.window_seconds, self.clock())
        rpm_limit, tpm_limit = limits if limits is not None else self.get_limits(project_id)

        if self.session_factory is not None:
            return self._acquire_db(project_id, scope, window_start, est, rpm_limit, tpm_limit)
        return self._acquire_memory(project_id, scope, window_start, est, rpm_limit, tpm_limit)

    def window_start_now(self) -> int:
        """Start of the current fixed window, by the limiter's clock."""
        return _current_window_start(self.window_seconds, self.clock())

    def acquire_in(
        self,
        db: Session,
        project_id: str,
        estimated_tokens: int = 0,
        scope: str = "default",
        limits: tuple[int, int] | None = None,
        window_start: int | None = None,
    ) -> str | None:
        """`acquire` inside the caller's transaction (G1): one upsert, no commit. Returns None when
        admitted, else the reason. On a refusal the caller must roll the transaction back (the upsert
        already counted the request); on success it commits, together with its other statements."""
        est = max(0, int(estimated_tokens))
        start = window_start if window_start is not None else self.window_start_now()
        rpm_limit, tpm_limit = limits if limits is not None else self.get_limits(project_id)
        new_rpm, new_tpm = self._upsert_window(db, project_id, scope, start, est)
        if new_rpm > rpm_limit:
            return f"RPM limit of {rpm_limit} exceeded for project {project_id} (current: {new_rpm - 1})"
        if new_tpm > tpm_limit:
            return (
                f"TPM limit of {tpm_limit} exceeded for project {project_id} "
                f"(current: {new_tpm - est}, requested: {est})"
            )
        return None

    def autocommit_engine(self) -> Engine:
        """The session factory's engine (same pool) with every statement committing by itself."""
        assert self.session_factory is not None
        engine = self.session_factory.kw["bind"]
        if self._engine is None or self._engine[0] is not engine:
            self._engine = (engine, engine.execution_options(isolation_level="AUTOCOMMIT"))
        return self._engine[1]

    def admit_alone(self, project_id: str, estimated_tokens: int, window_start: int) -> str | None:
        """Check and count one request in the project's window with one statement and no transaction around it.
        None when admitted, else the reason (and nothing was counted).

        Every request of a project updates the same row. In a transaction the row stays locked until the client
        sends the COMMIT and the server writes it to disk, and the other requests queue behind it: with 16 clients
        that wait was most of a call's time on the Mac. Here PostgreSQL commits as soon as the statement ends, and
        without waiting for the disk (`_no_disk_wait`)."""
        est = max(0, int(estimated_tokens))
        rpm_limit, tpm_limit = self.get_limits(project_id)
        engine = self.autocommit_engine()
        if rpm_limit >= 1 and est <= tpm_limit:  # else not even an empty window has room, and the insert has no check
            row = {"pid": project_id, "win": window_start, "est": est, "rpm": rpm_limit, "tpm": tpm_limit}
            with engine.connect() as conn:
                if conn.execute(_admit_statement(engine.dialect.name), row).first() is not None:
                    return None
        assert self.session_factory is not None
        with self.session_factory() as db:
            reason = self.refusal_in(db, project_id, est, window_start=window_start)
        # None: tokens were given back between the two statements. The request was refused all the same.
        return reason or f"Rate limit exceeded for project {project_id}"

    def reconcile_alone(self, project_id: str, window_start: int, estimated_tokens: int, actual_tokens: int) -> None:
        """`reconcile_tokens` of the project's window as `admit_alone` counts it: one statement (none when the
        estimate was exact), no transaction."""
        delta = max(0, int(actual_tokens)) - max(0, int(estimated_tokens))
        if delta == 0:
            return
        engine = self.autocommit_engine()
        with engine.connect() as conn:
            conn.execute(_reconcile_statement(engine.dialect.name), {"pid": project_id, "win": window_start, "delta": delta})

    def refusal_in(
        self,
        db: Session,
        project_id: str,
        estimated_tokens: int = 0,
        scope: str = "default",
        limits: tuple[int, int] | None = None,
        window_start: int | None = None,
    ) -> str | None:
        """The reason `acquire_in` would refuse now, read without counting the request or locking the row
        (None when it would admit). For the gateway's refusal order after a refused budget (R1 of ciclo 7)."""
        est = max(0, int(estimated_tokens))
        start = window_start if window_start is not None else self.window_start_now()
        rpm_limit, tpm_limit = limits if limits is not None else self.get_limits(project_id)
        row = db.execute(
            select(GatewayRateWindow.request_count, GatewayRateWindow.token_count).where(
                GatewayRateWindow.project_id == project_id,
                GatewayRateWindow.scope == scope,
                GatewayRateWindow.window_start == start,
            )
        ).first()
        rpm, tpm = (int(row[0]), int(row[1])) if row is not None else (0, 0)
        if rpm + 1 > rpm_limit:
            return f"RPM limit of {rpm_limit} exceeded for project {project_id} (current: {rpm})"
        if tpm + est > tpm_limit:
            return f"TPM limit of {tpm_limit} exceeded for project {project_id} (current: {tpm}, requested: {est})"
        return None

    def _upsert_window(
        self, db: Session, project_id: str, scope: str, window_start: int, estimated_tokens: int
    ) -> tuple[int, int]:
        dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
        insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert
        stmt = (
            insert_fn(GatewayRateWindow)
            .values(
                project_id=project_id,
                scope=scope,
                window_start=window_start,
                request_count=1,
                token_count=estimated_tokens,
            )
            .on_conflict_do_update(
                index_elements=["project_id", "scope", "window_start"],
                set_={
                    "request_count": GatewayRateWindow.request_count + 1,
                    "token_count": GatewayRateWindow.token_count + estimated_tokens,
                },
            )
            .returning(GatewayRateWindow.request_count, GatewayRateWindow.token_count)
        )
        row = db.execute(stmt).one()
        return int(row[0]), int(row[1])

    def _acquire_db(
        self,
        project_id: str,
        scope: str,
        window_start: int,
        estimated_tokens: int,
        rpm_limit: int,
        tpm_limit: int,
    ) -> tuple[bool, str | None, int]:
        assert self.session_factory is not None
        with self.session_factory() as db:
            reason = self.acquire_in(
                db, project_id, estimated_tokens, scope, (rpm_limit, tpm_limit), window_start=window_start
            )
            if reason is not None:
                db.rollback()
                return False, reason, window_start
            db.commit()

        self.maybe_cleanup(window_start)
        return True, None, window_start

    def _acquire_memory(
        self,
        project_id: str,
        scope: str,
        window_start: int,
        estimated_tokens: int,
        rpm_limit: int,
        tpm_limit: int,
    ) -> tuple[bool, str | None, int]:
        key = (project_id, scope)
        with self._lock:
            win = self._memory_windows.get(key)
            if win is None or win.window_start != window_start:
                win = _MemoryWindow(window_start=window_start)
                self._memory_windows[key] = win

            if win.request_count >= rpm_limit:
                return (
                    False,
                    f"RPM limit of {rpm_limit} exceeded for project {project_id} (current: {win.request_count})",
                    window_start,
                )
            if (win.token_count + estimated_tokens) > tpm_limit:
                return (
                    False,
                    (
                        f"TPM limit of {tpm_limit} exceeded for project {project_id} "
                        f"(current: {win.token_count}, requested: {estimated_tokens})"
                    ),
                    window_start,
                )

            win.request_count += 1
            win.token_count += estimated_tokens
            return True, None, window_start

    def reconcile_tokens(
        self,
        project_id: str,
        window_start: int,
        estimated_tokens: int,
        actual_tokens: int,
        scope: str = "default",
    ) -> None:
        """Adjusts the window's token count after provider execution with actual usage."""
        delta = max(0, int(actual_tokens)) - max(0, int(estimated_tokens))
        if delta == 0:
            return

        if self.session_factory is not None:
            with self.session_factory() as db:
                self.reconcile_in(db, project_id, window_start, estimated_tokens, actual_tokens, scope)
                db.commit()
            return

        key = (project_id, scope)
        with self._lock:
            win = self._memory_windows.get(key)
            if win is not None and win.window_start == window_start:
                win.token_count = max(0, win.token_count + delta)

    def reconcile_in(
        self,
        db: Session,
        project_id: str,
        window_start: int,
        estimated_tokens: int,
        actual_tokens: int,
        scope: str = "default",
    ) -> None:
        """`reconcile_tokens` inside the caller's transaction (G1): one `UPDATE` (none when the
        estimate was exact), no commit."""
        delta = max(0, int(actual_tokens)) - max(0, int(estimated_tokens))
        if delta == 0:
            return
        expr = GatewayRateWindow.token_count + delta
        db.execute(
            update(GatewayRateWindow)
            .where(
                GatewayRateWindow.project_id == project_id,
                GatewayRateWindow.scope == scope,
                GatewayRateWindow.window_start == window_start,
            )
            .values(token_count=case((expr < 0, 0), else_=expr))
        )

    def maybe_cleanup(self, current_window_start: int) -> None:
        """Every `cleanup_interval` admissions, delete a batch of expired windows (own transaction)."""
        self._maybe_cleanup_db(current_window_start)

    def _maybe_cleanup_db(self, current_window_start: int) -> None:
        if self.session_factory is None:
            return
        with self._lock:
            self._op_counter += 1
            should_clean = (self._op_counter % max(1, self.cleanup_interval)) == 0
        if not should_clean:
            return
        self.cleanup_expired_windows(current_window_start)

    def cleanup_expired_windows(self, current_window_start: int | None = None) -> int:
        """Bounded single-statement batched cleanup of expired rate-limit window rows."""
        if self.session_factory is None or self.cleanup_batch_size <= 0:
            return 0
        now_win = (
            current_window_start
            if current_window_start is not None
            else _current_window_start(self.window_seconds, self.clock())
        )
        cutoff = now_win - self.window_retention_seconds
        subq = (
            select(
                GatewayRateWindow.project_id,
                GatewayRateWindow.scope,
                GatewayRateWindow.window_start,
            )
            .where(GatewayRateWindow.window_start < cutoff)
            .limit(self.cleanup_batch_size)
        )
        with self.session_factory() as db:
            res = db.execute(
                delete(GatewayRateWindow).where(
                    tuple_(
                        GatewayRateWindow.project_id,
                        GatewayRateWindow.scope,
                        GatewayRateWindow.window_start,
                    ).in_(subq)
                )
            )
            db.commit()
            return int(res.rowcount or 0)

    def check_rate_limit(
        self,
        project_id: str,
        estimated_tokens: int = 0,
        scope: str = "default",
    ) -> tuple[bool, str | None]:
        """Non-mutating check of whether a request can proceed under the project's RPM and TPM limits."""
        usage = self.get_usage(project_id, scope=scope)
        rpm_limit = usage["rpm_limit"]
        tpm_limit = usage["tpm_limit"]
        current_rpm = usage["rpm_current"]
        current_tpm = usage["tpm_current"]

        if current_rpm >= rpm_limit:
            return (
                False,
                f"RPM limit of {rpm_limit} exceeded for project {project_id} (current: {current_rpm})",
            )
        if (current_tpm + estimated_tokens) > tpm_limit:
            return (
                False,
                (
                    f"TPM limit of {tpm_limit} exceeded for project {project_id} "
                    f"(current: {current_tpm}, requested: {estimated_tokens})"
                ),
            )
        return True, None

    def record_request(self, project_id: str, tokens: int = 0, scope: str = "default") -> None:
        """Records a request and token usage in the current fixed window."""
        window_start = _current_window_start(self.window_seconds, self.clock())
        tok = max(0, int(tokens))
        if self.session_factory is not None:
            with self.session_factory() as db:
                dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
                insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert
                stmt = (
                    insert_fn(GatewayRateWindow)
                    .values(
                        project_id=project_id,
                        scope=scope,
                        window_start=window_start,
                        request_count=1,
                        token_count=tok,
                    )
                    .on_conflict_do_update(
                        index_elements=["project_id", "scope", "window_start"],
                        set_={
                            "request_count": GatewayRateWindow.request_count + 1,
                            "token_count": GatewayRateWindow.token_count + tok,
                        },
                    )
                )
                db.execute(stmt)
                db.commit()
            return

        key = (project_id, scope)
        with self._lock:
            win = self._memory_windows.get(key)
            if win is None or win.window_start != window_start:
                win = _MemoryWindow(window_start=window_start)
                self._memory_windows[key] = win
            win.request_count += 1
            win.token_count += tok

    def get_usage(self, project_id: str, scope: str = "default") -> dict[str, Any]:
        """Returns the current usage stats and remaining quotas for a project."""
        window_start = _current_window_start(self.window_seconds, self.clock())
        rpm_limit, tpm_limit = self.get_limits(project_id)

        if self.session_factory is not None:
            with self.session_factory() as db:
                row = db.scalar(
                    select(GatewayRateWindow).where(
                        GatewayRateWindow.project_id == project_id,
                        GatewayRateWindow.scope == scope,
                        GatewayRateWindow.window_start == window_start,
                    )
                )
                current_rpm = int(row.request_count) if row is not None else 0
                current_tpm = int(row.token_count) if row is not None else 0
        else:
            key = (project_id, scope)
            with self._lock:
                win = self._memory_windows.get(key)
                if win is None or win.window_start != window_start:
                    current_rpm = 0
                    current_tpm = 0
                else:
                    current_rpm = win.request_count
                    current_tpm = win.token_count

        return {
            "project_id": project_id,
            "rpm_current": current_rpm,
            "rpm_limit": rpm_limit,
            "rpm_remaining": max(0, rpm_limit - current_rpm),
            "tpm_current": current_tpm,
            "tpm_limit": tpm_limit,
            "tpm_remaining": max(0, tpm_limit - current_tpm),
        }

    def reset(self) -> None:
        """Resets all usage counters and project limit overrides."""
        with self._lock:
            self._memory_windows.clear()
            self._project_limits.clear()
        if self.session_factory is not None:
            with self.session_factory() as db:
                db.execute(delete(GatewayRateWindow))
                db.commit()
