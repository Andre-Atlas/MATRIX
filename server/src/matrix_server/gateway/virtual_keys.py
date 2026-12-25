"""Gateway virtual keys `mxv_<prefix>_<secret>` (ADR-011, L2): issue, list, revoke, authenticate.

Same storage rules as the project API keys (`auth.py`): the prefix is public and indexed, only the
SHA-256 of the whole key is stored and compared with `hmac.compare_digest`, unknown prefixes cost
the same hash work. A virtual key belongs to one project and is accepted only by the gateway
inference routes (`/api/v1/gateway/chat/completions`, `/api/v1/gateway/embeddings`); everywhere
else `auth.parse_prefix` rejects the `mxv` scheme, so it never reaches the data API.

Limits: `rpm_limit`/`tpm_limit` (own fixed-window counters, scope `vk:<id>`, on top of the
project's), `budget_usd`/`budget_tokens` (lifetime caps; each call reserves its estimated cost in
one conditional UPDATE before it runs, so concurrent calls cannot overshoot by more than the calls
in flight when the line is crossed, each bounded by its `max_tokens` (a call without one is capped at
the gateway's `max_tokens_cap` and reserves that), and the reservation is settled to the real spend
afterwards) and
`allowed_models`. `expires_at` and `revoked_at` end the key. `trace_mode` (X1, ciclo 10) says what the automatic
trace of the key's calls keeps: `full` (redacted content), `metadata` (no content) or `off` (no span).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, or_, select, update
from sqlalchemy.orm import Session

from matrix_server.gateway.cache import CACHE_MODES
from matrix_server.gateway.models import GatewayVirtualKey
from matrix_server.gateway.tracing import TRACE_MODES
from matrix_server.storage.db import as_utc, utcnow

log = logging.getLogger(__name__)

VIRTUAL_KEY_SCHEME = "mxv"
PREFIX_BYTES = 4  # 8 hex chars
SECRET_BYTES = 32  # 43 url-safe chars
LAST_USED_RESOLUTION = timedelta(minutes=1)
MAX_ALLOWED_MODELS = 50


def is_virtual_key(raw: str | None) -> bool:
    return bool(raw) and raw.startswith(VIRTUAL_KEY_SCHEME + "_")  # type: ignore[union-attr]


def hash_virtual_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parse_prefix(raw: str) -> str | None:
    parts = raw.split("_", 2)
    if len(parts) != 3 or parts[0] != VIRTUAL_KEY_SCHEME or not parts[1] or not parts[2]:
        return None
    if len(parts[1]) != PREFIX_BYTES * 2 or any(c not in "0123456789abcdef" for c in parts[1]):
        return None
    return parts[1]


def generate_virtual_key() -> tuple[str, str]:
    """(prefix, plaintext). The prefix is hex, so it never contains `_`."""
    prefix = secrets.token_hex(PREFIX_BYTES)
    return prefix, f"{VIRTUAL_KEY_SCHEME}_{prefix}_{secrets.token_urlsafe(SECRET_BYTES)}"


@dataclass(frozen=True)
class VirtualKeyContext:
    """What a request needs from its virtual key (detached from the DB session)."""

    id: str
    project_id: str
    prefix: str
    name: str
    rpm_limit: int | None
    tpm_limit: int | None
    budget_usd: float | None
    budget_tokens: int | None
    spent_usd: float
    spent_tokens: int
    allowed_models: tuple[str, ...] | None
    trace_mode: str = "full"  # X1, ciclo 10: full, metadata or off (`gateway.tracing`)
    cache_mode: str = "exact"  # G2, ciclo 11: off, exact or semantic (`gateway.cache`)

    @property
    def rate_scope(self) -> str:
        return f"vk:{self.id}"

    def budget_exhausted(self) -> str | None:
        """The exhausted budget (`usd` or `tokens`), or None."""
        if self.budget_usd is not None and self.spent_usd >= self.budget_usd:
            return "usd"
        if self.budget_tokens is not None and self.spent_tokens >= self.budget_tokens:
            return "tokens"
        return None

    def allows_model(self, *names: str) -> bool:
        if self.allowed_models is None:
            return True
        return any(n in self.allowed_models for n in names if n)


def _context(row: GatewayVirtualKey) -> VirtualKeyContext:
    return VirtualKeyContext(
        id=row.id,
        project_id=row.project_id,
        prefix=row.prefix,
        name=row.name,
        rpm_limit=row.rpm_limit,
        tpm_limit=row.tpm_limit,
        budget_usd=row.budget_usd,
        budget_tokens=row.budget_tokens,
        spent_usd=float(row.spent_usd or 0.0),
        spent_tokens=int(row.spent_tokens or 0),
        allowed_models=tuple(row.allowed_models) if row.allowed_models is not None else None,
        trace_mode=row.trace_mode or "full",
        cache_mode=row.cache_mode or "exact",
    )


def normalize_models(models: Iterable[str] | None) -> list[str] | None:
    if models is None:
        return None
    out = list(dict.fromkeys(m.strip() for m in models if m and m.strip()))
    if len(out) > MAX_ALLOWED_MODELS:
        raise ValueError(f"at most {MAX_ALLOWED_MODELS} allowed models")
    return out


def issue_virtual_key(
    session: Session,
    project_id: str,
    *,
    name: str,
    created_by: str | None = None,
    rpm_limit: int | None = None,
    tpm_limit: int | None = None,
    budget_usd: float | None = None,
    budget_tokens: int | None = None,
    allowed_models: Iterable[str] | None = None,
    expires_at: datetime | None = None,
    trace_mode: str = "full",
    cache_mode: str = "exact",
) -> tuple[GatewayVirtualKey, str]:
    if trace_mode not in TRACE_MODES:
        raise ValueError(f"trace_mode must be one of {', '.join(TRACE_MODES)}")
    if cache_mode not in CACHE_MODES:
        raise ValueError(f"cache_mode must be one of {', '.join(CACHE_MODES)}")
    prefix, plaintext = generate_virtual_key()
    row = GatewayVirtualKey(
        project_id=project_id,
        name=name,
        prefix=prefix,
        key_hash=hash_virtual_key(plaintext),
        created_by=created_by,
        rpm_limit=rpm_limit,
        tpm_limit=tpm_limit,
        budget_usd=budget_usd,
        budget_tokens=budget_tokens,
        spent_usd=0.0,
        spent_tokens=0,
        request_count=0,
        allowed_models=normalize_models(allowed_models),
        expires_at=expires_at,
        trace_mode=trace_mode,
        cache_mode=cache_mode,
    )
    session.add(row)
    session.flush()
    return row, plaintext


def list_virtual_keys(session: Session, project_id: str) -> list[GatewayVirtualKey]:
    return list(
        session.scalars(
            select(GatewayVirtualKey)
            .where(GatewayVirtualKey.project_id == project_id)
            .order_by(GatewayVirtualKey.created_at, GatewayVirtualKey.id)
        ).all()
    )


def get_virtual_key(session: Session, project_id: str, key_id: str) -> GatewayVirtualKey | None:
    return session.scalars(
        select(GatewayVirtualKey).where(GatewayVirtualKey.id == key_id, GatewayVirtualKey.project_id == project_id)
    ).first()


def revoke_virtual_key(session: Session, row: GatewayVirtualKey) -> bool:
    """Revoke `row`; False if it was already revoked (idempotent)."""
    if row.revoked_at is not None:
        return False
    row.revoked_at = utcnow()
    session.flush()
    return True


def set_trace_mode(session: Session, row: GatewayVirtualKey, trace_mode: str) -> bool:
    """Change what the automatic trace keeps of the key's calls (X1, ciclo 10); False when unchanged."""
    if trace_mode not in TRACE_MODES:
        raise ValueError(f"trace_mode must be one of {', '.join(TRACE_MODES)}")
    if (row.trace_mode or "full") == trace_mode:
        return False
    row.trace_mode = trace_mode
    session.flush()
    return True


def set_cache_mode(session: Session, row: GatewayVirtualKey, cache_mode: str) -> bool:
    """Change how the gateway caches the key's calls (G2, ciclo 11); False when unchanged."""
    if cache_mode not in CACHE_MODES:
        raise ValueError(f"cache_mode must be one of {', '.join(CACHE_MODES)}")
    if (row.cache_mode or "exact") == cache_mode:
        return False
    row.cache_mode = cache_mode
    session.flush()
    return True


def authenticate_virtual_key(session: Session, raw: str) -> VirtualKeyContext | None:
    """The active (not revoked, not expired) key matching `raw`, or None. Updates `last_used_at` at
    most once a minute."""
    prefix = _parse_prefix(raw) if raw else None
    if prefix is None:
        hmac.compare_digest(hash_virtual_key(raw or ""), "0" * 64)
        return None
    row = session.scalar(select(GatewayVirtualKey).where(GatewayVirtualKey.prefix == prefix))
    if row is None:
        hmac.compare_digest(hash_virtual_key(raw), "0" * 64)  # comparable work for unknown prefixes
        return None
    if not hmac.compare_digest(hash_virtual_key(raw), row.key_hash):
        return None
    now = utcnow()
    if row.revoked_at is not None:
        return None
    expires = as_utc(row.expires_at)
    if expires is not None and expires <= now:
        return None
    last = as_utc(row.last_used_at)
    if last is None or now - last >= LAST_USED_RESOLUTION:
        row.last_used_at = now
        session.flush()
    return _context(row)


def reserve_budget(
    session_factory: Callable[[], Session] | None, key_id: str, *, tokens: int, usd: float = 0.0
) -> str | None:
    """Atomically reserve the estimated spend of an admitted call, only while no budget is exhausted.

    One conditional `UPDATE` (`spent < budget`), so concurrent calls cannot all pass a check made
    before any of them is paid: once the reservations reach the budget the next call is refused.
    The reservation is replaced by the real spend (`record_usage` with the difference) or given
    back (`record_usage` with the negative amount) when the call ends. Returns None when reserved,
    else the exhausted budget (`usd` or `tokens`), or `gone` if the key no longer exists."""
    if session_factory is None:
        return None
    with session_factory() as db:
        if reserve_budget_in(db, key_id, tokens=tokens, usd=usd):
            db.commit()
            return None
        db.rollback()
        return budget_refusal(db, key_id)


def reserve_budget_in(db: Session, key_id: str, *, tokens: int, usd: float = 0.0) -> bool:
    """`reserve_budget` inside the caller's transaction (G1): the conditional `UPDATE`, no commit.
    True when reserved; on False the caller explains the refusal with `budget_refusal`."""
    tokens = max(0, int(tokens))
    usd = max(0.0, float(usd))
    res = db.execute(
        update(GatewayVirtualKey)
        .where(
            GatewayVirtualKey.id == key_id,
            or_(GatewayVirtualKey.budget_tokens.is_(None), GatewayVirtualKey.spent_tokens < GatewayVirtualKey.budget_tokens),
            or_(GatewayVirtualKey.budget_usd.is_(None), GatewayVirtualKey.spent_usd < GatewayVirtualKey.budget_usd),
        )
        .values(
            spent_tokens=GatewayVirtualKey.spent_tokens + tokens,
            spent_usd=GatewayVirtualKey.spent_usd + usd,
        )
    )
    return bool(res.rowcount)


def budget_refusal(db: Session, key_id: str) -> str:
    """Why a reservation was refused: the exhausted budget (`usd` or `tokens`), or `gone`."""
    row = db.get(GatewayVirtualKey, key_id)
    if row is None:
        return "gone"
    return _context(row).budget_exhausted() or "tokens"


def record_usage(
    session_factory: Callable[[], Session] | None,
    key_id: str,
    *,
    cost_usd: float,
    tokens: int,
    requests: int = 1,
) -> None:
    """Add to the key's spend, atomically (no read-modify-write race). The amounts are deltas: they
    may be negative (the real spend is below what `reserve_budget` took), never below zero overall."""
    if session_factory is None:
        return
    with session_factory() as db:
        record_usage_in(db, key_id, cost_usd=cost_usd, tokens=tokens, requests=requests)
        db.commit()


def record_usage_in(db: Session, key_id: str, *, cost_usd: float, tokens: int, requests: int = 1) -> None:
    """`record_usage` inside the caller's transaction (G1), no commit. A negative delta tries the plain
    `UPDATE` guarded by "stays at or above zero" first, so the usual settlement is one statement; only
    when that guard fails is the spend read (for the F-17 warning) and clamped at zero."""
    cost_usd = float(cost_usd)
    tokens = int(tokens)
    added_requests = GatewayVirtualKey.request_count + max(0, int(requests))
    if cost_usd < 0 or tokens < 0:
        res = db.execute(
            update(GatewayVirtualKey)
            .where(
                GatewayVirtualKey.id == key_id,
                GatewayVirtualKey.spent_usd + cost_usd >= 0,
                GatewayVirtualKey.spent_tokens + tokens >= 0,
            )
            .values(
                spent_usd=GatewayVirtualKey.spent_usd + cost_usd,
                spent_tokens=GatewayVirtualKey.spent_tokens + tokens,
                request_count=added_requests,
            )
        )
        if res.rowcount:
            return
        current = db.execute(
            select(GatewayVirtualKey.spent_usd, GatewayVirtualKey.spent_tokens).where(GatewayVirtualKey.id == key_id)
        ).first()
        if current is None:
            return  # the key is gone: nothing to settle
        # F-17: the spend would go below zero (a reservation given back twice, or a stale one);
        # clamping hides an accounting drift unless it is said.
        log.warning("virtual key %s: a spend adjustment (%s USD, %s tokens) was clamped at zero", key_id, cost_usd, tokens)
    spent_usd = GatewayVirtualKey.spent_usd + cost_usd
    spent_tokens = GatewayVirtualKey.spent_tokens + tokens
    db.execute(
        update(GatewayVirtualKey)
        .where(GatewayVirtualKey.id == key_id)
        .values(
            spent_usd=case((spent_usd < 0, 0.0), else_=spent_usd),
            spent_tokens=case((spent_tokens < 0, 0), else_=spent_tokens),
            request_count=added_requests,
        )
    )


def key_out(row: GatewayVirtualKey) -> dict[str, Any]:
    """Public view of a key: never the hash nor the secret."""

    def iso(value: datetime | None) -> str | None:
        v = as_utc(value)
        return v.isoformat().replace("+00:00", "Z") if v is not None else None

    now = utcnow()
    expires = as_utc(row.expires_at)
    if row.revoked_at is not None:
        status = "revoked"
    elif expires is not None and expires <= now:
        status = "expired"
    else:
        status = "active"
    return {
        "id": row.id,
        "name": row.name,
        "prefix": row.prefix,
        "display": f"{VIRTUAL_KEY_SCHEME}_{row.prefix}_…",
        "status": status,
        "created_at": iso(row.created_at),
        "created_by": row.created_by,
        "last_used_at": iso(row.last_used_at),
        "revoked_at": iso(row.revoked_at),
        "expires_at": iso(row.expires_at),
        "limits": {
            "rpm": row.rpm_limit,
            "tpm": row.tpm_limit,
            "budget_usd": row.budget_usd,
            "budget_tokens": row.budget_tokens,
        },
        "usage": {
            "spent_usd": round(float(row.spent_usd or 0.0), 6),
            "spent_tokens": int(row.spent_tokens or 0),
            "requests": int(row.request_count or 0),
        },
        "allowed_models": row.allowed_models,
        "trace_mode": row.trace_mode or "full",
        "cache_mode": row.cache_mode or "exact",
    }
