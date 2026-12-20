"""Relational tables for AI Gateway shared state: rate windows and request audit logs (T8), virtual
keys `mxv_` (L2), with the trace mode of each key (X1, ciclo 10)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from matrix_server.storage.db import Base, new_id, utcnow


class GatewayRateWindow(Base):
    """Fixed 60-second rate-limit counter window shared across gateway workers."""

    __tablename__ = "gateway_rate_windows"
    __table_args__ = (
        Index("ix_gateway_rate_windows_window_start", "window_start"),
    )

    project_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    scope: Mapped[str] = mapped_column(String(64), primary_key=True, default="default")
    window_start: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class GatewayRequest(Base):
    """Persistent per-project audit log and telemetry source for gateway requests."""

    __tablename__ = "gateway_requests"
    __table_args__ = (
        Index("ix_gateway_requests_project_ts", "project_id", "ts"),
        Index("ix_gateway_requests_ts", "ts"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    route: Mapped[str] = mapped_column(String(128), nullable=False, default="/api/v1/gateway/chat/completions")
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_sanitized: Mapped[str | None] = mapped_column(String(500), nullable=True)


class GatewayVirtualKey(Base):
    """Project-scoped gateway credential `mxv_<prefix>_<secret>` (ADR-011, L2). Only the SHA-256 of the
    full key is stored; the secret is shown once at creation. A virtual key reaches only the gateway
    inference routes, never the data API. Limits are optional (NULL = the project's limits only);
    the budget is a lifetime cap on `spent_usd` / `spent_tokens`, updated atomically after each call."""

    __tablename__ = "gateway_virtual_keys"
    __table_args__ = (
        Index("ix_gateway_virtual_keys_project_created", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    prefix: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rpm_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tpm_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    budget_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    budget_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    spent_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default=text("0"))
    spent_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default=text("0"))
    request_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default=text("0"))
    allowed_models: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # X1, ciclo 10: `full` (span with redacted content), `metadata` (span without content) or `off` (no span).
    trace_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="full", server_default=text("'full'")
    )
