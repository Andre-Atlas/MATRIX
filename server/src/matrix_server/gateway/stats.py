"""Gateway statistics over a bounded window, with real per-provider metrics (M1, AND-67; R-7).

`GET /gateway/stats` used to aggregate the whole retention window on every call. This module:

* bounds the window (`window_hours`, default 24, max `MAX_WINDOW_HOURS`);
* aggregates counts and sums in SQL (a `GROUP BY provider` over the request rows, another over the
  `ATTEMPT_ERROR` rows) and reads only a capped, most-recent sample of `latency_ms` per series (one query
  each) to compute percentiles in Python, so the numbers are identical on SQLite and PostgreSQL (no
  `percentile_cont`, no dialect branch);
* keeps the result for a few seconds per (gateway, project, window) — TTL only, no invalidation.

Nothing is invented: a provider (or the cache) with no data reports `null`, never `0`. Latency
percentiles of a provider cover its *direct* successful calls (`DIRECT`): errors fail fast and would pull
the median down, and a `FALLBACK` row's latency includes the time of the primaries that failed first (the
router logs the total request time), so it is not that provider's latency. `CANCELLED` calls are neither success nor error. Cache hits are logged with the
pseudo-provider `cache` and reported in the `cache` block; errors before any provider was chosen are
logged with provider `none` and counted in `unattributed_errors`.

Each failed attempt of a cascade (no explicit `provider`) is logged as an `ATTEMPT_ERROR` row for the
provider that failed, also when a later provider answered. Those rows count in that provider's
`requests`, `errors`, `error_rate` and `availability` only: they are not requests, so the top-level
totals, the legacy counters, the cache block and every latency sample leave them out.

The top-level averages and percentiles mix real and simulated (`mock`) rows; `simulated_requests` says how
many of them are simulated. `fallback_events_24h` covers `min(window_hours, 24)` hours (Z1-L10).
"""

from __future__ import annotations

import os
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, case, func, select

from matrix_server.gateway.models import GatewayRequest
from matrix_server.gateway.request_log import ATTEMPT_ERROR

if TYPE_CHECKING:
    from matrix_server.gateway.router import GatewayRouter

MAX_WINDOW_HOURS = 24 * 30
DEFAULT_WINDOW_HOURS = 24
LATENCY_SAMPLE_CAP = 5000  # most recent latencies read per series; `latency_sampled` flags truncation
DEFAULT_TTL_S = 5.0
_CACHE_MAX_ENTRIES = 256
_CACHE_MAX_PER_PROJECT = 8  # one project cannot evict the other projects' entries (M1-security-1)
SUCCESS_STATUSES = ("DIRECT", "FALLBACK")
LATENCY_STATUSES = ("DIRECT",)  # FALLBACK latency_ms includes the failed primaries' time
# What `providers[].errors` counts: the request rows with status ERROR plus one `ATTEMPT_ERROR` row per
# failed cascade attempt, including the attempts that a later provider recovered.
PROVIDER_ERRORS_SCOPE = "all_attempts"
CACHE_PROVIDER = "cache"
NO_PROVIDER = "none"

_monotonic = time.monotonic  # replaced in tests

_cache_lock = threading.Lock()


def stats_ttl_seconds() -> float:
    """`MATRIX_GATEWAY_STATS_TTL_S` (default 5; 0 turns the cache off). Read on every call."""
    raw = os.environ.get("MATRIX_GATEWAY_STATS_TTL_S")
    if raw is None or not raw.strip():
        return DEFAULT_TTL_S
    try:
        return max(0.0, float(raw))
    except ValueError:
        return DEFAULT_TTL_S


def percentile(sorted_vals: list[float], q: float) -> float | None:
    """Linear-interpolated percentile of an ascending list; `None` for an empty list."""
    n = len(sorted_vals)
    if n == 0:
        return None
    if n == 1:
        return sorted_vals[0]
    pos = (n - 1) * q
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    return sorted_vals[lo] * (1.0 - (pos - lo)) + sorted_vals[hi] * (pos - lo)


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(float(value), digits)


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den > 0 else None


def _empty_group() -> dict[str, Any]:
    return {
        "n": 0, "ok": 0, "err": 0, "cancelled": 0, "sim": 0, "hits": 0, "sem": 0,
        "tok_hit": 0, "cost_hit": 0.0, "cost_paid": 0.0, "lat_sum": 0.0, "fallback_24h": 0, "direct": 0,
        "att": 0, "att_sim": 0,  # failed cascade attempts: per-provider metrics only
    }  # fmt: skip


def effective_window_hours(gateway: GatewayRouter, window_hours: int) -> int:
    """Requested hours clamped to 1..MAX_WINDOW_HOURS and to the gateway retention."""
    hours = max(1, min(int(window_hours), MAX_WINDOW_HOURS))
    if gateway.retention_days > 0:
        hours = min(hours, gateway.retention_days * 24)
    return hours


def _window_bounds(hours: int) -> tuple[datetime, datetime]:
    now = datetime.now(UTC)
    return now - timedelta(hours=hours), now


def _collect_sql(gateway: GatewayRouter, project_id: str, start: datetime, now: datetime) -> dict[str, Any]:
    cap = max(1, int(LATENCY_SAMPLE_CAP))
    cutoff_24h = max(start, now - timedelta(hours=24))
    scope = [GatewayRequest.project_id == project_id, GatewayRequest.ts >= start]
    base = [*scope, GatewayRequest.status != ATTEMPT_ERROR]
    ok = GatewayRequest.status.in_(SUCCESS_STATUSES)
    direct = GatewayRequest.status.in_(LATENCY_STATUSES)
    stmt = (
        select(
            GatewayRequest.provider,
            func.count(GatewayRequest.id),
            func.sum(case((ok, 1), else_=0)),
            func.sum(case((GatewayRequest.status == "ERROR", 1), else_=0)),
            func.sum(case((GatewayRequest.status == "CANCELLED", 1), else_=0)),
            func.sum(case((GatewayRequest.simulated.is_(True), 1), else_=0)),
            func.sum(case((GatewayRequest.cache_hit.is_(True), 1), else_=0)),
            func.sum(
                case(
                    (GatewayRequest.cache_hit.is_(True), GatewayRequest.input_tokens + GatewayRequest.output_tokens),
                    else_=0,
                )
            ),
            func.sum(case((GatewayRequest.cache_hit.is_(True), GatewayRequest.cost_usd), else_=0.0)),
            func.sum(
                case(
                    (and_(GatewayRequest.cache_hit.is_(False), GatewayRequest.status != "ERROR"), GatewayRequest.cost_usd),
                    else_=0.0,
                )
            ),
            func.sum(GatewayRequest.latency_ms),
            func.sum(case((and_(GatewayRequest.status == "FALLBACK", GatewayRequest.ts >= cutoff_24h), 1), else_=0)),
            func.sum(case((direct, 1), else_=0)),
            func.count(GatewayRequest.cache_similarity),  # non-null only on a semantic hit
        )
        .where(*base)
        .group_by(GatewayRequest.provider)
    )
    groups: dict[str, dict[str, Any]] = {}
    series: dict[str, list[float]] = {}
    with gateway.session_factory() as db:  # type: ignore[misc]
        for row in db.execute(stmt).all():
            g = _empty_group()
            keys = (
                "n", "ok", "err", "cancelled", "sim", "hits", "tok_hit", "cost_hit", "cost_paid", "lat_sum",
                "fallback_24h", "direct", "sem",
            )  # fmt: skip
            for key, val in zip(keys, row[1:], strict=True):
                g[key] = val or 0
            groups[str(row[0])] = g

        attempts = (
            select(
                GatewayRequest.provider,
                func.count(GatewayRequest.id),
                func.sum(case((GatewayRequest.simulated.is_(True), 1), else_=0)),
            )
            .where(*scope, GatewayRequest.status == ATTEMPT_ERROR)
            .group_by(GatewayRequest.provider)
        )
        for name, count, sim in db.execute(attempts).all():
            g = groups.setdefault(str(name), _empty_group())
            g["att"], g["att_sim"] = count or 0, sim or 0

        def latencies(*extra: Any) -> list[float]:
            q = select(GatewayRequest.latency_ms).where(*base, *extra).order_by(GatewayRequest.ts.desc()).limit(cap)
            return sorted(float(v) for v in db.scalars(q).all())

        # empty series are not queried: each one is a scan back through the window (M1-database-1)
        series["__all__"] = latencies() if groups else []
        series["__cache__"] = latencies(GatewayRequest.provider == CACHE_PROVIDER) if CACHE_PROVIDER in groups else []
        for name, g in groups.items():
            if name not in (CACHE_PROVIDER, NO_PROVIDER) and g["direct"] > 0:
                series[name] = latencies(GatewayRequest.provider == name, direct)
    return {"groups": groups, "series": series, "cap": cap}


def _collect_memory(gateway: GatewayRouter, project_id: str, start: datetime, now: datetime) -> dict[str, Any]:
    from matrix_server.gateway.request_log import _parse_iso_utc

    cap = max(1, int(LATENCY_SAMPLE_CAP))
    cutoff_24h = max(start, now - timedelta(hours=24))
    with gateway._logs_lock:
        logs = [
            log for log in gateway._logs if log.project_id == project_id and _parse_iso_utc(log.timestamp) >= start
        ]
        attempts = [
            log
            for log in gateway._attempt_logs
            if log.project_id == project_id and _parse_iso_utc(log.timestamp) >= start
        ]
    logs.reverse()  # most recent first, like the SQL path
    groups: dict[str, dict[str, Any]] = {}
    raw: dict[str, list[float]] = {"__all__": [], "__cache__": []}
    for log in attempts:
        g = groups.setdefault(log.provider, _empty_group())
        g["att"] += 1
        g["att_sim"] += 1 if log.simulated else 0
    for log in logs:
        g = groups.setdefault(log.provider, _empty_group())
        g["n"] += 1
        g["lat_sum"] += log.latency_ms
        g["sim"] += 1 if log.simulated else 0
        hit = log.status == "CACHE_HIT"
        g["hits"] += 1 if hit else 0
        g["sem"] += 1 if log.cache_similarity is not None else 0
        if hit:
            g["tok_hit"] += log.total_tokens
            g["cost_hit"] += log.cost_usd
        elif log.status != "ERROR":
            g["cost_paid"] += log.cost_usd
        if log.status in SUCCESS_STATUSES:
            g["ok"] += 1
        if log.status in LATENCY_STATUSES:
            g["direct"] += 1
            raw.setdefault(log.provider, []).append(log.latency_ms)
        elif log.status == "ERROR":
            g["err"] += 1
        elif log.status == "CANCELLED":
            g["cancelled"] += 1
        if log.status == "FALLBACK" and _parse_iso_utc(log.timestamp) >= cutoff_24h:
            g["fallback_24h"] += 1
        raw["__all__"].append(log.latency_ms)
        if log.provider == CACHE_PROVIDER:
            raw["__cache__"].append(log.latency_ms)
    series = {k: sorted(v[:cap]) for k, v in raw.items()}
    return {"groups": groups, "series": series, "cap": cap}


def _build(raw: dict[str, Any], window_hours: int, start: datetime, now: datetime) -> dict[str, Any]:
    groups: dict[str, dict[str, Any]] = raw["groups"]
    series: dict[str, list[float]] = raw["series"]
    cap: int = raw["cap"]
    tot = _empty_group()
    for g in groups.values():
        for k in tot:
            tot[k] += g[k]
    all_lat = series.get("__all__", [])

    providers: dict[str, dict[str, Any]] = {}
    for name, g in groups.items():
        if name in (CACHE_PROVIDER, NO_PROVIDER):
            continue
        lat = series.get(name, [])
        errors = g["err"] + g["att"]
        decided = g["ok"] + errors
        sim = g["sim"] + g["att_sim"]
        providers[name] = {
            "name": name,
            "requests": g["n"] + g["att"],
            "successes": g["ok"],
            "errors": errors,
            "error_rate": _rate(errors, decided),
            "availability": _rate(g["ok"], decided),
            "latency_p50_ms": _r(percentile(lat, 0.50)),
            "latency_p99_ms": _r(percentile(lat, 0.99)),
            "latency_samples": len(lat),
            "latency_sampled": g["direct"] > cap,
            "simulated": sim > 0,
            "simulated_requests": sim,
        }
    cache_lat = series.get("__cache__", [])
    cache_group = groups.get(CACHE_PROVIDER, _empty_group())
    return {
        "total_requests": tot["n"],
        "cache_hits": tot["hits"],
        "cache_hit_rate": round(tot["hits"] / tot["n"], 4) if tot["n"] else 0.0,
        "tokens_saved": int(tot["tok_hit"]),
        "cost_saved_usd": round(float(tot["cost_hit"]), 6),
        "saved_cost_usd": round(float(tot["cost_hit"]), 6),
        "total_cost_usd": round(float(tot["cost_paid"]), 6),
        "avg_latency_ms": round(float(tot["lat_sum"]) / tot["n"], 2) if tot["n"] else 0.0,
        "latency_p50_ms": round(percentile(all_lat, 0.50) or 0.0, 2),
        "latency_p99_ms": round(percentile(all_lat, 0.99) or 0.0, 2),
        "fallback_events_24h": int(tot["fallback_24h"]),
        "window_hours": window_hours,
        "window_start": start.isoformat().replace("+00:00", "Z"),
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "simulated_requests": int(tot["sim"]),
        "unattributed_errors": int(groups.get(NO_PROVIDER, _empty_group())["err"]),
        "provider_errors_scope": PROVIDER_ERRORS_SCOPE,
        "cache": {
            "hits": tot["hits"],
            "semantic_hits": int(tot["sem"]),  # answered with the answer of a similar prompt; the rest are exact
            "requests": tot["n"],
            "hit_rate": _rate(tot["hits"], tot["n"]),
            "latency_p50_ms": _r(percentile(cache_lat, 0.50)),
            "latency_p99_ms": _r(percentile(cache_lat, 0.99)),
            "latency_samples": len(cache_lat),
            "latency_sampled": cache_group["n"] > cap,
            "simulated": cache_group["sim"] > 0 if cache_group["n"] else None,
            "simulated_requests": int(cache_group["sim"]),
        },
        "_providers": providers,
    }


def _aggregate(gateway: GatewayRouter, project_id: str, window_hours: int) -> dict[str, Any]:
    """`window_hours` is already the effective window (see `effective_window_hours`)."""
    start, now = _window_bounds(window_hours)
    if gateway.session_factory is not None:
        raw = _collect_sql(gateway, project_id, start, now)
    else:
        raw = _collect_memory(gateway, project_id, start, now)
    return _build(raw, window_hours, start, now)


def _store(gateway: GatewayRouter) -> dict[tuple[str, int], tuple[float, dict[str, Any]]]:
    """The cache lives on the gateway instance (the router is an unhashable dataclass), so two apps or
    two tests never share entries. Call with `_cache_lock` held."""
    store = getattr(gateway, "_stats_cache", None)
    if store is None:
        store = {}
        gateway._stats_cache = store  # type: ignore[attr-defined]
    return store  # type: ignore[no-any-return]


def _cached(gateway: GatewayRouter, project_id: str, window_hours: int) -> dict[str, Any]:
    ttl = stats_ttl_seconds()
    key = (project_id, window_hours)
    if ttl > 0:
        with _cache_lock:
            hit = _store(gateway).get(key)
        if hit is not None and hit[0] > _monotonic():
            return hit[1]
    value = _aggregate(gateway, project_id, window_hours)
    if ttl > 0:
        with _cache_lock:
            store = _store(gateway)
            now = _monotonic()
            for k in [k for k, (exp, _) in store.items() if exp <= now]:
                store.pop(k, None)
            # evict within the same project first, so one project cannot push the others out
            own = [k for k in store if k[0] == project_id and k != key]
            while len(own) >= _CACHE_MAX_PER_PROJECT:
                oldest = min(own, key=lambda k: store[k][0])
                store.pop(oldest, None)
                own.remove(oldest)
            if key not in store and len(store) >= _CACHE_MAX_ENTRIES:
                store.pop(min(store, key=lambda k: store[k][0]), None)
            store[key] = (now + ttl, value)
    return value


def get_gateway_stats(
    gateway: GatewayRouter, project_id: str, window_hours: int = DEFAULT_WINDOW_HOURS
) -> dict[str, Any]:
    """Project-scoped stats for the window. The aggregate is cached (TTL); provider health is live."""
    window_hours = effective_window_hours(gateway, window_hours)  # also the cache key (M1-security-1)
    cached = _cached(gateway, project_id, window_hours)
    aggregated: dict[str, dict[str, Any]] = cached["_providers"]

    items: list[dict[str, Any]] = []
    healthy = 0
    names = list(gateway.providers) + [n for n in aggregated if n not in gateway.providers]
    for name in names:
        base = aggregated.get(name)
        if base is None:  # registered, no calls in the window: null metrics, not zero
            base = {
                "name": name, "requests": 0, "successes": 0, "errors": 0, "error_rate": None,
                "availability": None, "latency_p50_ms": None, "latency_p99_ms": None,
                "latency_samples": 0, "latency_sampled": False, "simulated": None,
                "simulated_requests": 0,
            }  # fmt: skip
        cb = gateway._peek_circuit_breaker(project_id, name)
        items.append({**base, "circuit_breaker": cb.state if cb is not None else None})
    for prov in gateway.providers.values():
        cb = gateway._peek_circuit_breaker(project_id, prov.name)
        if cb is None or cb.state != "OPEN":
            healthy += 1

    out = {k: v for k, v in cached.items() if k != "_providers"}
    out["cache"] = dict(cached["cache"])
    out["providers"] = items
    out["active_providers"] = len(gateway.providers)
    out["healthy_providers"] = healthy
    return out
