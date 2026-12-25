"""A/B routes of the gateway: `model: "route/<name>"` (G1, ciclo 11, AND-137).

A route splits the chat calls of a project between arms. An arm is a local model (`ollama/<name>`, `local`, an
allowed local name) or a registry reference (`matrix/<model>@<alias>`), with a weight. A paid provider never
enters a route: it is refused when the route is written and the arm is always called on the local provider.

- The draw is deterministic (`pick_arm`): the same key (the caller's `x-matrix-session-id`, else the trace of its
  `traceparent`) always gets the same arm. It is a weighted rendezvous hash, so changing one arm's weight only
  moves sessions to or from that arm; the others stay where they were.
- No silent change of arm: when the arm's model fails, the call fails and counts as an error of that arm. Each arm
  has a circuit breaker of its own, so a broken arm never blocks (or spoils the numbers of) the other.
- `route_results` compares the arms from the gateway's request log (`route_name`, `route_arm`) and the scores of the
  traces those calls belong to. An arm is counted from `added_at`: when it entered the route or last changed model.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from matrix_server.gateway.models import GatewayRequest, GatewayRoute
from matrix_server.storage.db import as_utc, utcnow

ROUTE_PREFIX = "route/"
NAME_PATTERN = r"^[a-z0-9][a-z0-9._-]{0,62}$"
_NAME_RE = re.compile(NAME_PATTERN)
MAX_ARMS = 8
MAX_ROUTES_PER_PROJECT = 100
MAX_WEIGHT = 1_000_000.0
MIN_WEIGHT = 0.001  # below this (and not zero) a weight is a typo, not a share
SAMPLE_CAP = 5000  # most recent latencies read per arm; `latency_sampled` flags truncation
RECENT_TRACES = 5  # traces listed per arm in the results, newest first


class RouteError(Exception):
    """A route that cannot be written or called. `code` maps to the HTTP status; `str()` is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class RouteArm:
    name: str
    model: str
    weight: float


@dataclass(frozen=True)
class RoutePick:
    """The arm drawn for one call, and every arm that can be drawn (what a limited key is checked against)."""

    route: str
    arm: RouteArm
    arms: tuple[RouteArm, ...]

    def as_dict(self) -> dict[str, str]:
        """`x_matrix.route` of the answer."""
        return {"name": self.route, "arm": self.arm.name}


def is_route_ref(model: str | None) -> bool:
    """Any name under `route/`, in any case, is a route (an unknown one is refused, never sent elsewhere)."""
    return bool(model) and model[: len(ROUTE_PREFIX)].lower() == ROUTE_PREFIX  # type: ignore[index]


# --------------------------------------------------------------------------- draw


def _uniform(route: str, arm: str, key: str) -> float:
    """A number in (0, 1] fixed by the three names. NUL separates them: no name can hold one."""
    digest = hashlib.sha256(f"{route}\0{arm}\0{key}".encode("utf-8", "surrogatepass")).digest()
    return (int.from_bytes(digest[:8], "big") + 1) / 2**64


def pick_arm(route: str, arms: Iterable[RouteArm], key: str) -> RouteArm:
    """The arm of `key`: the lowest `-ln(u) / weight` wins, which gives each arm its share of the keys."""
    drawable = [a for a in arms if a.weight > 0]
    if not drawable:
        raise RouteError("no_arm", f"route '{route}' has no arm with a weight above zero")
    return min(drawable, key=lambda a: (-math.log(_uniform(route, a.name, key)) / a.weight, a.name))


# --------------------------------------------------------------------------- storage


def _arms(row: GatewayRoute) -> tuple[RouteArm, ...]:
    return tuple(RouteArm(name=a["name"], model=a["model"], weight=float(a["weight"])) for a in row.arms)


def get_route(db: Session, project_id: str, name: str) -> GatewayRoute | None:
    if not _NAME_RE.fullmatch(name):
        return None
    return db.scalars(
        select(GatewayRoute).where(GatewayRoute.project_id == project_id, GatewayRoute.name == name)
    ).first()


def list_routes(db: Session, project_id: str) -> list[GatewayRoute]:
    return list(
        db.scalars(select(GatewayRoute).where(GatewayRoute.project_id == project_id).order_by(GatewayRoute.name)).all()
    )


def route_out(row: GatewayRoute) -> dict[str, Any]:
    total = sum(float(a["weight"]) for a in row.arms) or 1.0
    return {
        "name": row.name,
        "model": f"{ROUTE_PREFIX}{row.name}",
        "description": row.description,
        "arms": [{**a, "share": round(float(a["weight"]) / total, 4)} for a in row.arms],
        "created_by": row.created_by,
        "created_at": as_utc(row.created_at),
        "updated_at": as_utc(row.updated_at),
    }


def check_arms(arms: list[RouteArm]) -> None:
    """The shape of a route: 1 to `MAX_ARMS` arms, unique names, weights that add up to something."""
    if not 1 <= len(arms) <= MAX_ARMS:
        raise RouteError("invalid", f"a route has 1 to {MAX_ARMS} arms")
    if len({a.name for a in arms}) != len(arms):
        raise RouteError("invalid", "arm names must be unique in the route")
    for a in arms:
        if not _NAME_RE.fullmatch(a.name):
            raise RouteError("invalid", "arm names are lowercase letters, digits, '.', '_' and '-' (up to 63)")
        if a.weight != 0 and not MIN_WEIGHT <= a.weight <= MAX_WEIGHT:
            raise RouteError("invalid", f"a weight is 0 (paused) or between {MIN_WEIGHT} and {MAX_WEIGHT:.0f}")
    if not any(a.weight > 0 for a in arms):
        raise RouteError("invalid", "at least one arm needs a weight above zero")


def check_arm_model(db: Session, project_id: str, model: str) -> None:
    """`model` can be an arm: a served registry reference of this project, or an allowed local model.

    Raises `RouteError`, `ServingError` (the reference) or `HTTPException` 400 (`model_not_allowed`)."""
    from matrix_server.gateway.local_catalog import resolve_local_model
    from matrix_server.gateway.served import SERVED_REF_PREFIX, is_served_ref
    from matrix_server.mlops.serving import resolve_served, validate_serving_model

    if is_route_ref(model):
        raise RouteError("invalid", "a route cannot be an arm of another route")
    if is_served_ref(model):
        target = resolve_served(db, project_id, model[len(SERVED_REF_PREFIX) :])
        validate_serving_model(target.provider, target.model)
        return
    resolve_local_model(model, "chat")


def _stored_arms(arms: list[RouteArm], before: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Arms as stored. An arm that keeps its name and model keeps its `added_at`; any other starts now."""
    known = {(a["name"], a["model"]): a["added_at"] for a in before}
    return [
        {
            "name": a.name,
            "model": a.model,
            "weight": a.weight,
            "added_at": known.get((a.name, a.model)) or now.isoformat(),
        }
        for a in arms
    ]


def create_route(
    db: Session,
    project_id: str,
    *,
    name: str,
    arms: list[RouteArm],
    description: str | None = None,
    created_by: str | None = None,
) -> GatewayRoute:
    if not _NAME_RE.fullmatch(name):
        raise RouteError("invalid", "a route name is lowercase letters, digits, '.', '_' and '-' (up to 63)")
    check_arms(arms)
    if get_route(db, project_id, name) is not None:
        raise RouteError("conflict", f"route '{name}' already exists")
    count = db.scalar(select(func.count()).select_from(GatewayRoute).where(GatewayRoute.project_id == project_id))
    if (count or 0) >= MAX_ROUTES_PER_PROJECT:
        raise RouteError("conflict", f"a project has at most {MAX_ROUTES_PER_PROJECT} routes")
    for model in {a.model for a in arms}:
        check_arm_model(db, project_id, model)
    row = GatewayRoute(
        project_id=project_id,
        name=name,
        description=description,
        arms=_stored_arms(arms, [], utcnow()),
        created_by=created_by,
    )
    db.add(row)
    db.flush()
    return row


def replace_arms(db: Session, row: GatewayRoute, arms: list[RouteArm]) -> bool:
    """The new list of arms (whole). Only models new to the route are checked, so the weights of a route with an
    arm that stopped being served can still be changed. False when nothing changed."""
    check_arms(arms)
    if list(_arms(row)) == arms:
        return False
    for model in {a.model for a in arms} - {a["model"] for a in row.arms}:
        check_arm_model(db, row.project_id, model)
    row.arms = _stored_arms(arms, row.arms, utcnow())
    row.updated_at = utcnow()
    db.flush()
    return True


def draw(db: Session, project_id: str, model: str, key: str) -> RoutePick:
    """`route/<name>` -> the arm of `key` in `project_id`, or `RouteError` (`not_found`)."""
    name = model[len(ROUTE_PREFIX) :]
    row = get_route(db, project_id, name)
    if row is None:
        raise RouteError("not_found", "route not found")
    arms = tuple(a for a in _arms(row) if a.weight > 0)
    return RoutePick(route=row.name, arm=pick_arm(row.name, arms, key), arms=arms)


# --------------------------------------------------------------------------- results


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def route_results(db: Session, row: GatewayRoute, window_hours: int, *, now: datetime | None = None) -> dict[str, Any]:
    """Per arm: volume, errors, p50/p95 of latency and TTFT, tokens and the mean of each score, with sample counts.

    Counts come from SQL; percentiles are computed here over the most recent `SAMPLE_CAP` answers of each arm, as in
    `gateway.stats` (same numbers on SQLite and PostgreSQL). Latency, TTFT and tokens cover answers of the model
    (`DIRECT`): a cache hit says nothing about it and errors fail fast. Scores of one name judged by different judges
    are not averaged together (ADR-021), simulated scores are only counted, and a trace that went through more than
    one arm of the route is left out of every mean (`mixed_traces`): its score belongs to no single arm.
    `recent_traces` are the last `RECENT_TRACES` traces of the arm's calls, to open them in the inspector."""
    from matrix_server.gateway.stats import _r, _rate, percentile
    from matrix_server.storage.models import Score

    now = now or datetime.now(UTC)
    start = now - timedelta(hours=window_hours)
    since = {a["name"]: max(start, _parse(a["added_at"])) for a in row.arms}
    R = GatewayRequest
    scope = [
        R.project_id == row.project_id,
        R.route_name == row.name,
        R.ts >= min(since.values()),
        or_(*(and_(R.route_arm == arm, R.ts >= ts) for arm, ts in since.items())),
    ]
    answered = R.status == "DIRECT"

    def total(condition: Any, value: Any = 1) -> Any:
        return func.sum(case((condition, value), else_=0))

    counts = {
        r.arm: r
        for r in db.execute(
            select(
                R.route_arm.label("arm"),
                func.count(R.id).label("requests"),
                total(answered).label("successes"),
                total(R.status == "CACHE_HIT").label("cache_hits"),
                total(R.status == "ERROR").label("errors"),
                total(and_(R.status == "ERROR", R.provider == "none")).label("not_called"),
                total(R.status == "CANCELLED").label("cancelled"),
                total(answered, R.input_tokens).label("input_tokens"),
                total(answered, R.output_tokens).label("output_tokens"),
            )
            .where(*scope)
            .group_by(R.route_arm)
        )
    }
    models: dict[str, list[dict[str, Any]]] = {}
    for arm, model, n in db.execute(
        select(R.route_arm, R.model, func.count(R.id)).where(*scope).group_by(R.route_arm, R.model).order_by(R.model)
    ):
        models.setdefault(arm, []).append({"model": model, "requests": n})

    ranked = (
        select(
            R.route_arm.label("arm"),
            R.latency_ms.label("latency"),
            R.ttft_ms.label("ttft"),
            func.row_number().over(partition_by=R.route_arm, order_by=R.ts.desc()).label("rank"),
        )
        .where(*scope, answered)
        .subquery()
    )
    latency: dict[str, list[float]] = {}
    ttft: dict[str, list[float]] = {}
    for arm, lat, first in db.execute(
        select(ranked.c.arm, ranked.c.latency, ranked.c.ttft).where(ranked.c.rank <= SAMPLE_CAP)
    ):
        latency.setdefault(arm, []).append(float(lat))
        if first is not None:
            ttft.setdefault(arm, []).append(float(first))

    arms_per_trace = func.count(R.route_arm.distinct())
    traces = (
        select(R.trace_id.label("trace_id"), func.min(R.route_arm).label("arm"), arms_per_trace.label("arms"))
        .where(*scope, R.trace_id.is_not(None))
        .group_by(R.trace_id)
        .subquery()
    )
    mixed = db.scalar(select(func.count()).select_from(traces).where(traces.c.arms > 1)) or 0
    scores: dict[str, list[dict[str, Any]]] = {}
    simulated: dict[str, int] = {}
    for arm, name, judge, sim, mean, n in db.execute(
        select(traces.c.arm, Score.name, Score.judge_model, Score.simulated, func.avg(Score.value), func.count(Score.id))
        .join(traces, traces.c.trace_id == Score.trace_id)
        .where(Score.project_id == row.project_id, traces.c.arms == 1)
        .group_by(traces.c.arm, Score.name, Score.judge_model, Score.simulated)
        .order_by(Score.name, Score.judge_model)
    ):
        if sim:
            simulated[arm] = simulated.get(arm, 0) + n
        else:
            scores.setdefault(arm, []).append(
                {"name": name, "judge_model": judge, "mean": round(float(mean), 4), "samples": n}
            )

    last_call = (
        select(R.route_arm.label("arm"), R.trace_id.label("trace_id"), func.max(R.ts).label("ts"))
        .where(*scope, R.trace_id.is_not(None))
        .group_by(R.route_arm, R.trace_id)
        .subquery()
    )
    newest = select(
        last_call,
        func.row_number()
        .over(partition_by=last_call.c.arm, order_by=(last_call.c.ts.desc(), last_call.c.trace_id))
        .label("rank"),
    ).subquery()
    recent: dict[str, list[dict[str, Any]]] = {}
    for arm, trace_id, ts in db.execute(
        select(newest.c.arm, newest.c.trace_id, newest.c.ts)
        .where(newest.c.rank <= RECENT_TRACES)
        .order_by(newest.c.arm, newest.c.rank)
    ):
        recent.setdefault(arm, []).append({"trace_id": trace_id, "ts": as_utc(ts)})

    weights = sum(float(a["weight"]) for a in row.arms) or 1.0
    out = []
    for a in row.arms:
        arm = a["name"]
        c = counts.get(arm)
        successes, errors = (c.successes, c.errors) if c else (0, 0)
        lat, first = sorted(latency.get(arm, [])), sorted(ttft.get(arm, []))
        out.append(
            {
                "arm": arm,
                "model": a["model"],
                "weight": a["weight"],
                "share": round(float(a["weight"]) / weights, 4),
                "since": _iso(since[arm]),
                "requests": c.requests if c else 0,
                "successes": successes,
                "cache_hits": c.cache_hits if c else 0,
                "errors": errors,
                "errors_not_called": c.not_called if c else 0,
                "cancelled": c.cancelled if c else 0,
                "error_rate": _rate(errors, successes + errors),
                "latency_p50_ms": _r(percentile(lat, 0.50)),
                "latency_p95_ms": _r(percentile(lat, 0.95)),
                "latency_samples": len(lat),
                "latency_sampled": successes > len(lat),
                "ttft_p50_ms": _r(percentile(first, 0.50)),
                "ttft_p95_ms": _r(percentile(first, 0.95)),
                "ttft_samples": len(first),
                "input_tokens": int(c.input_tokens) if c else 0,
                "output_tokens": int(c.output_tokens) if c else 0,
                "models": models.get(arm, []),
                "scores": scores.get(arm, []),
                "simulated_scores": simulated.get(arm, 0),
                "recent_traces": recent.get(arm, []),
            }
        )
    return {
        "route": row.name,
        "window_hours": window_hours,
        "window_start": _iso(start),
        "generated_at": _iso(now),
        "mixed_traces": mixed,
        "arms": out,
    }


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


__all__ = [
    "MAX_ARMS",
    "NAME_PATTERN",
    "ROUTE_PREFIX",
    "RouteArm",
    "RouteError",
    "RoutePick",
    "create_route",
    "draw",
    "get_route",
    "is_route_ref",
    "list_routes",
    "pick_arm",
    "replace_arms",
    "route_out",
    "route_results",
]
