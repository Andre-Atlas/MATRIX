"""The log of gateway requests: its entry, the row in `gateway_requests` and how long rows stay."""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import delete, insert, select
from starlette.concurrency import run_in_threadpool

from matrix_server import metrics
from matrix_server.gateway.models import GatewayRequest
from matrix_server.gateway.providers import BaseProvider
from matrix_server.gateway.tracing import CallTrace
from matrix_server.storage.db import as_utc

_log = logging.getLogger("matrix_server.gateway.router")  # one logger for the whole router


LogStatus = Literal["CACHE_HIT", "DIRECT", "FALLBACK", "ERROR", "CANCELLED", "ATTEMPT_ERROR"]
# One failed provider attempt inside a cascade (no explicit `provider`), logged per provider so
# `GET /gateway/stats` can count it (M1 review, AND-67). It is not a request: request totals, the legacy
# counters, the request log and `/gateway/providers` counts leave it out (`_REQUEST_ROW`).
ATTEMPT_ERROR: Literal["ATTEMPT_ERROR"] = "ATTEMPT_ERROR"
_REQUEST_ROW = GatewayRequest.status != ATTEMPT_ERROR


def _status_code(status: str) -> int:
    if status == "ERROR":
        return 503
    if status == "CANCELLED":
        return 499  # client closed the stream before the end
    return 200


def _parse_iso_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return as_utc(parsed) or datetime.min.replace(tzinfo=UTC)


def _cache_kind(hit: bool, similarity: float | None) -> str | None:
    """`semantic` when the answer was of another prompt, close enough; `exact` when it was of the same one."""
    if not hit:
        return None
    return "exact" if similarity is None else "semantic"


@dataclass
class GatewayRequestLog:
    id: str
    timestamp: str
    project_id: str
    model: str
    provider: str
    status: LogStatus
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    simulated: bool = False
    route: str = "/api/v1/gateway/chat/completions"
    error_sanitized: str | None = None
    ttft_ms: float | None = None
    route_name: str | None = None
    route_arm: str | None = None
    trace_id: str | None = None
    cache_similarity: float | None = None  # only a semantic cache hit has one

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "request_id": self.id,
            "timestamp": self.timestamp,
            "project_id": self.project_id,
            "route": self.route,
            "model": self.model,
            "provider": self.provider,
            "status": self.status,
            "status_code": _status_code(self.status),
            "latency_ms": round(self.latency_ms, 2),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "tokens": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
                "prompt": self.prompt_tokens,
                "completion": self.completion_tokens,
                "total": self.total_tokens,
            },
            "cost_usd": round(self.cost_usd, 6),
            "saved_cost_usd": round(self.cost_usd, 6) if self.status == "CACHE_HIT" else 0.0,
            "cache_hit": self.status == "CACHE_HIT",
            "cache_kind": _cache_kind(self.status == "CACHE_HIT", self.cache_similarity),
            "cache_score": self.cache_similarity,
            "fallback_triggered": self.status == "FALLBACK",
            "simulated": self.simulated,
            "error_sanitized": self.error_sanitized,
            "route_name": self.route_name,
            "route_arm": self.route_arm,
            "trace_id": self.trace_id,
        }


def _row_to_log_dict(row: GatewayRequest) -> dict[str, Any]:
    utc_ts = as_utc(row.ts)
    ts_iso = utc_ts.isoformat().replace("+00:00", "Z") if utc_ts else ""
    tot = row.input_tokens + row.output_tokens
    return {
        "id": row.id,
        "request_id": row.id,
        "timestamp": ts_iso,
        "project_id": row.project_id,
        "route": row.route,
        "model": row.model,
        "provider": row.provider,
        "status": row.status,
        "status_code": _status_code(row.status),
        "latency_ms": round(row.latency_ms, 2),
        "prompt_tokens": row.input_tokens,
        "completion_tokens": row.output_tokens,
        "total_tokens": tot,
        "tokens": {
            "prompt_tokens": row.input_tokens,
            "completion_tokens": row.output_tokens,
            "total_tokens": tot,
            "prompt": row.input_tokens,
            "completion": row.output_tokens,
            "total": tot,
        },
        "cost_usd": round(row.cost_usd, 6),
        "saved_cost_usd": round(row.cost_usd, 6) if row.cache_hit else 0.0,
        "cache_hit": row.cache_hit,
        "cache_kind": _cache_kind(row.cache_hit, row.cache_similarity),
        "cache_score": row.cache_similarity,
        "fallback_triggered": row.status == "FALLBACK",
        "simulated": row.simulated,
        "error_sanitized": row.error_sanitized,
        "route_name": row.route_name,
        "route_arm": row.route_arm,
        "trace_id": row.trace_id,
    }


_INSERT_LOG = insert(GatewayRequest.__table__)


class RequestLogMixin:
    """The request log of `GatewayRouter`: in memory without a `session_factory`, else in the database."""

    async def _record_attempt_error(
        self,
        project_id: str,
        route: str,
        explicit_provider: str | None,
        provider_name: str,
        upstream_model: str,
        prov: BaseProvider,
        started: float,
        sanitized_error: str,
        trace: CallTrace | None = None,
    ) -> None:
        """Logs one failed cascade attempt for its provider (`ATTEMPT_ERROR`, M1 review). With an
        explicit `provider` the request's own `ERROR` row already names that provider, so nothing is
        logged here (it would count the failure twice). The attempt is also an event on the call's span (X1)."""
        if explicit_provider is not None:
            return
        if trace is not None:
            trace.attempt(provider_name, upstream_model, sanitized_error)
        await self._record_log_best_effort(
            project_id=project_id,
            route=route,
            model=upstream_model,
            provider=provider_name,
            status=ATTEMPT_ERROR,
            latency_ms=(time.monotonic() - started) * 1000.0,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            cost_usd=0.0,
            simulated=bool(prov.is_simulated or provider_name == "mock"),
            error_sanitized=sanitized_error[:500] or None,
        )

    async def _record_log_best_effort(self, **fields: Any) -> None:
        try:
            await run_in_threadpool(self._record_log, **fields)
        except Exception:  # noqa: BLE001 - the answer was delivered; the log is the lesser loss
            _log.exception("gateway: the request log of a delivered answer could not be written")

    def _log_entry(
        self,
        *,
        project_id: str,
        route: str,
        model: str,
        provider: str,
        status: LogStatus,
        latency_ms: float,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        cost_usd: float,
        simulated: bool = False,
        error_sanitized: str | None = None,
        ttft_ms: float | None = None,
        route_name: str | None = None,
        route_arm: str | None = None,
        trace_id: str | None = None,
        cache_similarity: float | None = None,
        log_id: str | None = None,  # the id its span already carries (`CallTrace.record`)
    ) -> GatewayRequestLog:
        now_dt = datetime.now(UTC)
        return GatewayRequestLog(
            id=log_id or f"gw-{uuid.uuid4().hex[:12]}",
            timestamp=now_dt.isoformat().replace("+00:00", "Z"),
            project_id=project_id,
            route=route,
            model=model,
            provider=provider,
            status=status,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost_usd=cost_usd,
            simulated=simulated,
            error_sanitized=error_sanitized,
            ttft_ms=ttft_ms,
            route_name=route_name,
            route_arm=route_arm,
            trace_id=trace_id,
            cache_similarity=cache_similarity,
        )

    @staticmethod
    def _log_values(log: GatewayRequestLog) -> dict[str, Any]:
        return {
            "id": log.id,
            "project_id": log.project_id,
            "ts": _parse_iso_utc(log.timestamp),
            "route": log.route,
            "model": log.model,
            "provider": log.provider,
            "status": log.status,
            "latency_ms": log.latency_ms,
            "input_tokens": log.prompt_tokens,
            "output_tokens": log.completion_tokens,
            "cost_usd": log.cost_usd,
            "cache_hit": (log.status == "CACHE_HIT"),
            "simulated": log.simulated,
            "error_sanitized": log.error_sanitized,
            "ttft_ms": log.ttft_ms,
            "route_name": log.route_name,
            "route_arm": log.route_arm,
            "trace_id": log.trace_id,
            "cache_similarity": log.cache_similarity,
        }

    @classmethod
    def _log_row(cls, log: GatewayRequestLog) -> GatewayRequest:
        return GatewayRequest(**cls._log_values(log))

    def _remember_log(self, log: GatewayRequestLog) -> None:
        with self._logs_lock:
            (self._attempt_logs if log.status == ATTEMPT_ERROR else self._logs).append(log)
        # Every request and every failed cascade attempt passes here once (M1, ciclo 7): no project or model.
        metrics.record_gateway_log(log.route, log.provider, log.status, log.latency_ms)

    def _record_log(self, **fields: Any) -> None:
        """Keeps the log in memory and, with a database, writes its row in a transaction of its own."""
        log = self._log_entry(**fields)
        self._remember_log(log)
        if self.session_factory is not None:
            with self.session_factory() as db:
                db.add(self._log_row(log))
                db.commit()
            self._maybe_cleanup_requests()

    def _maybe_cleanup_requests(self) -> None:
        if self.session_factory is None:
            return
        with self._cleanup_lock:
            self._write_counter += 1
            should_clean = (self._write_counter % max(1, self.cleanup_interval_requests)) == 0
        if should_clean:
            try:
                self.cleanup_expired_requests()
            except Exception:  # noqa: BLE001 - housekeeping must never fail (or re-log) a request already written
                _log.exception("gateway: cleanup of expired request logs failed")

    def cleanup_expired_requests(self) -> int:
        """Bounded opportunistic cleanup of `gateway_requests` older than `retention_days`."""
        if self.session_factory is None or self.retention_days <= 0:
            return 0
        cutoff = datetime.now(UTC) - timedelta(days=self.retention_days)
        with self.session_factory() as db:
            stale_ids = db.scalars(
                select(GatewayRequest.id)
                .where(GatewayRequest.ts < cutoff)
                .limit(self.cleanup_batch_size)
            ).all()
            if not stale_ids:
                return 0
            res = db.execute(delete(GatewayRequest).where(GatewayRequest.id.in_(stale_ids)))
            db.commit()
            return int(res.rowcount or 0)

    def get_logs(
        self, limit: int = 50, project_id: str | None = None, request_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Returns the most recent request audit logs (strictly filtered by project_id), or only the one asked for."""
        safe_limit = max(1, min(int(limit), 1000))
        if self.session_factory is not None:
            with self.session_factory() as db:
                stmt = select(GatewayRequest).where(_REQUEST_ROW)
                if project_id is not None:
                    stmt = stmt.where(GatewayRequest.project_id == project_id)
                if request_id is not None:
                    stmt = stmt.where(GatewayRequest.id == request_id)
                stmt = stmt.order_by(GatewayRequest.ts.desc()).limit(safe_limit)
                rows = db.scalars(stmt).all()
            return [_row_to_log_dict(r) for r in rows]

        with self._logs_lock:
            all_logs = list(self._logs)
        if project_id is not None:
            all_logs = [log for log in all_logs if log.project_id == project_id]
        if request_id is not None:
            all_logs = [log for log in all_logs if log.id == request_id]
        all_logs.reverse()
        return [log.to_dict() for log in all_logs[:safe_limit]]
