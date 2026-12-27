"""What the gateway screens read from `GatewayRouter`: totals, providers and rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, func, select

from matrix_server.egress.local_models import get_local_model_settings
from matrix_server.gateway.circuit_breaker import CircuitState
from matrix_server.gateway.models import GatewayRequest
from matrix_server.gateway.request_log import _REQUEST_ROW, _parse_iso_utc


def _percentile_from_sorted(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


class RouterStatsMixin:
    """Read-only views of `GatewayRouter`."""

    def get_stats(self, project_id: str | None = None) -> dict[str, Any]:
        """Returns aggregate gateway telemetry, strictly scoped to `project_id` when provided."""
        active_providers = len(self.providers)
        if project_id is not None:
            healthy_providers = sum(
                1
                for p in self.providers.values()
                if (cb := self._peek_circuit_breaker(project_id, p.name)) is None
                or cb.state != CircuitState.OPEN.value
            )
        else:
            healthy_providers = sum(
                1 for p in self.providers.values() if p.circuit_breaker.state != CircuitState.OPEN.value
            )

        if self.session_factory is not None:
            now_dt = datetime.now(UTC)
            cutoff_24h = now_dt - timedelta(hours=24)
            filters = [_REQUEST_ROW]
            if project_id is not None:
                filters.append(GatewayRequest.project_id == project_id)
            if self.retention_days > 0:
                filters.append(GatewayRequest.ts >= (now_dt - timedelta(days=self.retention_days)))

            with self.session_factory() as db:
                dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
                agg_cols: list[Any] = [
                    func.count(GatewayRequest.id),
                    func.coalesce(
                        func.sum(case((GatewayRequest.cache_hit.is_(True), 1), else_=0)),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    GatewayRequest.cache_hit.is_(True),
                                    GatewayRequest.input_tokens + GatewayRequest.output_tokens,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (GatewayRequest.cache_hit.is_(True), GatewayRequest.cost_usd),
                                else_=0.0,
                            )
                        ),
                        0.0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    and_(
                                        GatewayRequest.cache_hit.is_(False),
                                        GatewayRequest.status != "ERROR",
                                    ),
                                    GatewayRequest.cost_usd,
                                ),
                                else_=0.0,
                            )
                        ),
                        0.0,
                    ),
                    func.coalesce(func.avg(GatewayRequest.latency_ms), 0.0),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    and_(
                                        GatewayRequest.status == "FALLBACK",
                                        GatewayRequest.ts >= cutoff_24h,
                                    ),
                                    1,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                ]
                if dialect == "postgresql":
                    agg_cols.extend(
                        [
                            func.coalesce(
                                func.percentile_cont(0.50).within_group(GatewayRequest.latency_ms),
                                0.0,
                            ),
                            func.coalesce(
                                func.percentile_cont(0.99).within_group(GatewayRequest.latency_ms),
                                0.0,
                            ),
                        ]
                    )

                agg_stmt = select(*agg_cols)
                if filters:
                    agg_stmt = agg_stmt.where(*filters)
                agg_row = db.execute(agg_stmt).one()

                total_requests = int(agg_row[0] or 0)
                cache_hits = int(agg_row[1] or 0)
                tokens_saved = int(agg_row[2] or 0)
                cost_saved = round(float(agg_row[3] or 0.0), 6)
                total_cost = round(float(agg_row[4] or 0.0), 6)
                avg_latency = round(float(agg_row[5] or 0.0), 2)
                fallback_events = int(agg_row[6] or 0)
                hit_rate = round(cache_hits / total_requests, 4) if total_requests > 0 else 0.0

                if dialect == "postgresql":
                    p50_latency = round(float(agg_row[7] or 0.0), 2)
                    p99_latency = round(float(agg_row[8] or 0.0), 2)
                elif total_requests > 0:
                    lat_stmt = select(GatewayRequest.latency_ms)
                    if filters:
                        lat_stmt = lat_stmt.where(*filters)
                    lat_stmt = lat_stmt.order_by(GatewayRequest.ts.desc()).limit(
                        max(1, int(self.stats_percentile_sample_size))
                    )
                    sample_latencies = sorted(float(v) for v in db.scalars(lat_stmt).all())
                    p50_latency = round(_percentile_from_sorted(sample_latencies, 0.50), 2)
                    p99_latency = round(_percentile_from_sorted(sample_latencies, 0.99), 2)
                else:
                    p50_latency = 0.0
                    p99_latency = 0.0
        else:
            now_dt = datetime.now(UTC)
            cutoff_24h = now_dt - timedelta(hours=24)
            with self._logs_lock:
                logs = [log for log in self._logs if project_id is None or log.project_id == project_id]
            total_requests = len(logs)
            cache_hits = sum(1 for log in logs if log.status == "CACHE_HIT")
            tokens_saved = sum(log.total_tokens for log in logs if log.status == "CACHE_HIT")
            cost_saved = round(sum(log.cost_usd for log in logs if log.status == "CACHE_HIT"), 6)
            total_cost = round(
                sum(log.cost_usd for log in logs if log.status not in ("CACHE_HIT", "ERROR")), 6
            )
            latencies = sorted(log.latency_ms for log in logs)
            fallback_events = sum(
                1
                for log in logs
                if log.status == "FALLBACK" and _parse_iso_utc(log.timestamp) >= cutoff_24h
            )
            hit_rate = round(cache_hits / total_requests, 4) if total_requests > 0 else 0.0
            avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
            p50_latency = round(_percentile_from_sorted(latencies, 0.50), 2) if latencies else 0.0
            p99_latency = round(_percentile_from_sorted(latencies, 0.99), 2) if latencies else 0.0

        return {
            "total_requests": total_requests,
            "cache_hits": cache_hits,
            "cache_hit_rate": hit_rate,
            "tokens_saved": tokens_saved,
            "cost_saved_usd": cost_saved,
            "saved_cost_usd": cost_saved,
            "total_cost_usd": total_cost,
            "avg_latency_ms": avg_latency,
            "latency_p50_ms": p50_latency,
            "latency_p99_ms": p99_latency,
            "active_providers": active_providers,
            "healthy_providers": healthy_providers,
            "fallback_events_24h": fallback_events,
        }

    def get_providers_status(self, project_id: str | None = None) -> list[dict[str, Any]]:
        """Returns health and per-project performance status of registered providers."""
        if project_id is None:
            return [provider.to_dict() for provider in self.providers.values()]

        # Compute per-project request counts and latencies in SQL so tenants never see each other's metrics
        counts: dict[str, int] = {}
        avg_latencies: dict[str, float] = {}
        if self.session_factory is not None:
            stmt = select(
                GatewayRequest.provider,
                func.count(GatewayRequest.id),
                func.coalesce(func.avg(GatewayRequest.latency_ms), 0.0),
            ).where(GatewayRequest.project_id == project_id, _REQUEST_ROW)
            if self.retention_days > 0:
                cutoff = datetime.now(UTC) - timedelta(days=self.retention_days)
                stmt = stmt.where(GatewayRequest.ts >= cutoff)
            stmt = stmt.group_by(GatewayRequest.provider)
            with self.session_factory() as db:
                for prov_name, cnt, avg_lat in db.execute(stmt).all():
                    counts[str(prov_name)] = int(cnt or 0)
                    avg_latencies[str(prov_name)] = float(avg_lat or 0.0)
        else:
            latency_sums: dict[str, float] = {}
            with self._logs_lock:
                logs_snapshot = list(self._logs)
            for log in logs_snapshot:
                if log.project_id == project_id:
                    counts[log.provider] = counts.get(log.provider, 0) + 1
                    latency_sums[log.provider] = latency_sums.get(log.provider, 0.0) + log.latency_ms
            for prov_name, cnt in counts.items():
                avg_latencies[prov_name] = (latency_sums[prov_name] / cnt) if cnt > 0 else 0.0

        result: list[dict[str, Any]] = []
        for provider in self.providers.values():
            c = counts.get(provider.name, 0)
            avg_lat = avg_latencies.get(provider.name, 0.0)
            cb = self._peek_circuit_breaker(project_id, provider.name)
            result.append(
                provider.to_dict(
                    total_requests=c,
                    avg_latency_ms=avg_lat,
                    circuit_breaker=cb,
                    scoped=True,
                )
            )
        return result

    def get_rules(self, project_id: str | None = None) -> list[dict[str, Any]]:
        """Returns active gateway routing rules scoped to the project's rate limits."""
        rpm_limit = (
            self.rate_limiter.get_limits(project_id)[0]
            if project_id is not None
            else self.rate_limiter.default_rpm
        )
        return [
            {
                "id": "rule-tier-frontier",
                "name": "Frontier Production Cascade",
                "description": (
                    "Primary OpenAI GPT-4o routing with automatic Anthropic Claude 3.5 Sonnet "
                    "failover and project-isolated caching."
                ),
                "match_pattern": "gpt-4*",
                "primary_provider": "openai",
                "primary_model": "gpt-4o",
                "fallback_chain": ["anthropic/claude-3-5-sonnet-20241022"],
                "normalized_cache_enabled": self.cache.enable_normalized_cache,
                "cache_similarity_threshold": 0.95,
                "rate_limit_rpm": rpm_limit,
                "retry_count": 2,
                "timeout_ms": 30000,
                "is_active": True,
            },
            {
                "id": "rule-tier-claude",
                "name": "Anthropic Direct & Failover",
                "description": (
                    "Routes Claude model family requests to Anthropic with OpenAI GPT-4o "
                    "cascading fallback."
                ),
                "match_pattern": "claude-*",
                "primary_provider": "anthropic",
                "primary_model": "claude-3-5-sonnet-20241022",
                "fallback_chain": ["openai/gpt-4o"],
                "normalized_cache_enabled": self.cache.enable_normalized_cache,
                "cache_similarity_threshold": 0.95,
                "rate_limit_rpm": rpm_limit,
                "retry_count": 2,
                "timeout_ms": 30000,
                "is_active": True,
            },
            {
                "id": "rule-local-ollama",
                "name": "Local models (Ollama)",
                "description": (
                    "Local model names (ollama/<name>, 'local', or a model the operator allows locally) "
                    "go to the local server only, never to a paid API; no cross-provider fallback."
                ),
                "match_pattern": "ollama/*",
                "primary_provider": "ollama",
                "primary_model": get_local_model_settings().local_chat_model,
                "fallback_chain": [],
                "normalized_cache_enabled": self.cache.enable_normalized_cache,
                "cache_similarity_threshold": 0.95,
                "rate_limit_rpm": rpm_limit,
                "retry_count": 0,
                "timeout_ms": 300000,
                "is_active": "ollama" in self.providers,
            },
        ]
