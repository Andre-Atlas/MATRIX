"""What a gateway call will really call: provider candidates, served versions, A/B arms and what a virtual key allows."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from matrix_server.gateway.cache import CacheEntry
from matrix_server.gateway.errors import _SERVED_REF_ERRORS, _trace_error
from matrix_server.gateway.local_catalog import is_local_model_request, resolve_local_model
from matrix_server.gateway.providers import UNPRICED_FREE_PROVIDERS, billing_model
from matrix_server.gateway.routes import RouteError, RoutePick, draw, is_route_ref
from matrix_server.gateway.served import is_served_ref, resolve_served_ref, served_info
from matrix_server.gateway.tokens import estimate_messages_tokens
from matrix_server.gateway.tracing import CallTrace, TraceParent
from matrix_server.gateway.virtual_keys import VirtualKeyContext
from matrix_server.mlops.serving import ServedTarget, ServingError
from matrix_server.pricing import get_price


@dataclass(frozen=True)
class _Target:
    """What a chat call will really call: the model asked for, or the arm drawn when it named an A/B route."""

    model: str
    provider: str | None
    served: ServedTarget | None
    candidates: list[tuple[str, str]]
    pick: RoutePick | None = None

    def x_matrix(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.served is not None:
            out["served"] = served_info(self.model, self.served)
        if self.pick is not None:
            out["route"] = self.pick.as_dict()
        return out


def _route_log(pick: RoutePick | None, trace: CallTrace | None) -> dict[str, Any]:
    """The log fields that say which arm of which A/B route took the call, and in which trace."""
    if pick is None:
        return {}
    return {
        "route_name": pick.route,
        "route_arm": pick.arm.name,
        "trace_id": trace.trace_id if trace is not None else None,
    }


class TargetsMixin:
    """Resolves the target of a call for `GatewayRouter`."""

    def _validate_caps(self, max_tokens: int | None, kwargs: dict[str, Any]) -> None:
        if max_tokens is not None and max_tokens > self.max_tokens_cap:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "max_tokens_cap_exceeded",
                    "message": f"max_tokens ({max_tokens}) exceeds gateway cap of {self.max_tokens_cap}.",
                },
            )

        if "n" in kwargs and kwargs["n"] is not None:
            # a JSON integer only: `Infinity` overflowed int(), `true`/`2.9`/`"2"` reached the provider as is
            n_val = kwargs["n"]
            if isinstance(n_val, bool) or not isinstance(n_val, int):
                raise HTTPException(status_code=422, detail="Parameter 'n' must be an integer.")
            if n_val < 1 or n_val > self.max_n_cap:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "n_cap_exceeded",
                        "message": f"Parameter 'n' ({n_val}) must be between 1 and {self.max_n_cap}.",
                    },
                )

    def _candidates(
        self,
        model: str,
        provider: str | None,
        *,
        kind: Literal["chat", "embedding"] = "chat",
        served: ServedTarget | None = None,
    ) -> list[tuple[str, str]]:
        """`(provider_name, upstream_model)` in the order to try.

        A registry reference (`matrix/<model>@<alias>`, already resolved by `_resolve_served`) goes to
        its served tag on `ollama` only. Explicit `provider` wins. Otherwise a local model
        (`ollama/<name>`, `local`, or a name the operator allows locally) goes to `ollama` only; anything
        else follows `routing_order`."""
        if served is not None:
            return [("ollama", served.model)]
        if is_route_ref(model):  # only `_resolve_target` handles a route, for chat (a paid API must not see it)
            raise HTTPException(
                status_code=400,
                detail={"code": "route_chat_only", "message": "An A/B route (route/<name>) only takes chat completions."},
            )
        if is_served_ref(model):  # never routed without its resolution (a paid API must not see it)
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_model_ref", "message": "Registry references must be resolved first."},
            )
        if provider is not None:
            if provider not in self.providers:
                raise HTTPException(
                    status_code=400,
                    detail={"code": "unknown_provider", "message": f"Unknown provider '{provider}'."},
                )
            if provider == "ollama":
                return [("ollama", resolve_local_model(model, kind))]
            return [(provider, model)]
        if "ollama" in self.providers and is_local_model_request(model):
            return [("ollama", resolve_local_model(model, kind))]
        return [(name, model) for name in self.routing_order]

    async def _resolve_served(self, project_id: str, model: str, provider: str | None) -> ServedTarget | None:
        """`matrix/<model>@<alias>` (or `@<version>`) -> the version served on the local Ollama (G1, ciclo 9).

        `None` for any other model name. Only the local provider serves a reference; no fallback to
        another version or provider: 404 when the model, alias or version does not exist in this
        project, 409 when that version is not served."""
        if not is_served_ref(model):
            return None
        if provider is not None and provider != "ollama":
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "served_ref_local_only",
                    "message": "A registry reference (matrix/<model>@<alias>) is served only by the local provider.",
                },
            )
        if "ollama" not in self.providers or self.session_factory is None:
            raise HTTPException(
                status_code=503,
                detail={"code": "served_ref_unavailable", "message": "Registry references are not available here."},
            )
        try:
            return await run_in_threadpool(resolve_served_ref, self.session_factory, project_id, model)
        except ServingError as exc:
            status, code = _SERVED_REF_ERRORS.get(exc.code, (409, "model_version_not_served"))
            raise HTTPException(status_code=status, detail={"code": code, "message": str(exc)}) from exc

    async def _resolve_target(
        self,
        project_id: str,
        model: str,
        provider: str | None,
        vkey: VirtualKeyContext | None,
        *,
        route: str,
        messages: list[dict[str, Any]],
        sticky_key: str | None,
        trace_parent: TraceParent | None,
        trace: CallTrace | None,
    ) -> _Target:
        """The model a chat call goes to, checked against its virtual key. For `route/<name>` (G1, ciclo 11) it is
        the arm of the caller's session (`sticky_key`), else of its trace; with neither, of this call's own trace,
        so an app that sends the returned trace back stays on the same arm.

        A route has one candidate, on the local provider: nothing to fall back to. An arm that cannot be resolved
        (its alias is gone, the operator removed the model) is a failed call of that arm, logged as such."""
        if not is_route_ref(model):
            served = await self._resolve_served(project_id, model, provider)
            candidates = self._check_key_model(vkey, model, self._candidates(model, provider, served=served))
            return _Target(model, provider, served, candidates)
        if provider is not None and provider != "ollama":
            raise HTTPException(
                status_code=400,
                detail={"code": "route_local_only", "message": "An A/B route is served only by the local provider."},
            )
        if "ollama" not in self.providers or self.session_factory is None:
            raise HTTPException(
                status_code=503, detail={"code": "route_unavailable", "message": "A/B routes are not available here."}
            )
        if sticky_key:
            key = f"session:{sticky_key}"
        elif trace_parent is not None or trace is not None:
            key = f"trace:{(trace_parent or trace).trace_id}"  # type: ignore[union-attr]
        else:
            key = f"call:{secrets.token_hex(16)}"
        try:
            pick = await run_in_threadpool(self._draw, project_id, model, key)
        except RouteError as exc:
            raise HTTPException(status_code=404, detail={"code": "route_not_found", "message": str(exc)}) from exc
        await self._check_key_route(project_id, vkey, pick)
        if trace is not None:
            trace.ab(pick.route, pick.arm.name)
        try:
            served, candidates = await self._resolve_arm(project_id, pick.arm.model)
        except HTTPException as exc:
            await self._log_unresolved_arm(project_id, route, vkey, pick, exc, messages, trace)
            raise
        self._check_key_arm(vkey, pick, pick.arm.model, candidates)  # an alias may have moved since the first check
        return _Target(pick.arm.model, "ollama", served, candidates, pick)

    def _draw(self, project_id: str, model: str, key: str) -> RoutePick:
        assert self.session_factory is not None
        with self.session_factory() as db:
            return draw(db, project_id, model, key)

    async def _resolve_arm(
        self, project_id: str, model: str
    ) -> tuple[ServedTarget | None, list[tuple[str, str]]]:
        """The local tag of an arm. `ollama` is always explicit: a local name the operator no longer allows is
        refused here, never sent to the remote providers of the default cascade."""
        served = await self._resolve_served(project_id, model, "ollama")
        return served, self._candidates(model, "ollama", served=served)

    async def _check_key_route(self, project_id: str, vkey: VirtualKeyContext | None, pick: RoutePick) -> None:
        """A key limited to some models must be allowed every arm that can be drawn, by the arm's own names. The
        route's name in `allowed_models` authorizes nothing (an admin of the project can change its arms), and
        checking only the drawn arm would refuse some sessions of the same app and not others."""
        if vkey is None or vkey.allowed_models is None:
            return
        for arm in pick.arms:
            if vkey.allows_model(arm.model):  # by its own name: nothing to resolve
                continue
            try:
                _, candidates = await self._resolve_arm(project_id, arm.model)
            except HTTPException:
                candidates = []  # not callable now: only its own name could allow it
            self._check_key_arm(vkey, pick, arm.model, candidates)

    def _check_key_arm(
        self, vkey: VirtualKeyContext | None, pick: RoutePick, model: str, candidates: list[tuple[str, str]]
    ) -> None:
        """`_check_key_model` for an arm, without naming its model to a key that may not use it."""
        try:
            self._check_key_model(vkey, model, candidates)
        except HTTPException as exc:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "model_not_allowed_for_key",
                    "message": f"Route '{pick.route}' has an arm this key may not use.",
                },
            ) from exc

    async def _log_unresolved_arm(
        self,
        project_id: str,
        route: str,
        vkey: VirtualKeyContext | None,
        pick: RoutePick,
        exc: HTTPException,
        messages: list[dict[str, Any]],
        trace: CallTrace | None,
    ) -> None:
        """The `ERROR` row of an arm that no longer resolves. It goes through admission like any call, so a client
        that insists is rate limited instead of filling the log."""
        log = {
            "project_id": project_id,
            "route": route,
            "model": pick.arm.model,
            "provider": "none",
            "status": "ERROR",
            "latency_ms": 0.0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cost_usd": 0.0,
            "error_sanitized": _trace_error(exc)[1],
            **_route_log(pick, trace),
        }
        est_tokens = estimate_messages_tokens(messages)
        windows = await self._admit(project_id, est_tokens, vkey)
        if trace is not None:
            trace.record(log)
        await self._settle_best_effort(project_id, windows, est_tokens, 0, vkey, charge=False, log=log)

    def _check_key_model(
        self, vkey: VirtualKeyContext | None, model: str, candidates: list[tuple[str, str]]
    ) -> list[tuple[str, str]]:
        """The candidates a virtual key may use, or 403 when none (all of them without `allowed_models`).

        Each `(provider, model)` pair is checked on its own: the name the provider will really bill
        (a fallback to Anthropic runs Sonnet, whatever name was asked) and `provider/model`. The
        requested alias (`local`, `ollama/x`) and local model names only authorize the local
        provider, so a key limited to local models cannot send the prompt to a paid API by naming a
        local model with `provider: "openai"`. Fallback never leaves the allowed set."""
        if vkey is None or vkey.allowed_models is None:
            return candidates
        allowed: list[tuple[str, str]] = []
        for p, m in candidates:
            billed = billing_model(p, m)
            names = [f"{p}/{m}", f"{p}/{billed}"]
            if p == "ollama":
                names += [model, m]
            elif not is_local_model_request(m):
                names.append(billed)
            if vkey.allows_model(*names):
                allowed.append((p, m))
        if not allowed:
            raise HTTPException(
                status_code=403,
                detail={"code": "model_not_allowed_for_key", "message": f"Model '{model[:100]}' is not allowed for this key."},
            )
        return allowed

    @staticmethod
    def _cache_filter(
        vkey: VirtualKeyContext | None, candidates: list[tuple[str, str]]
    ) -> Callable[[CacheEntry], bool] | None:
        """For a key limited to some models, a cached answer counts only if the `(provider, model)` that
        produced it is one this key may use (`candidates` is already `_check_key_model`'s output).
        Without it, a limited key got from the cache the answer another key of the project obtained by
        fallback to a provider this one cannot use (Z1-L5). An entry of unknown origin is refused."""
        if vkey is None or vkey.allowed_models is None:
            return None
        allowed = frozenset(candidates)

        def accept(entry: CacheEntry) -> bool:
            return (entry.origin_provider, entry.origin_model) in allowed

        return accept

    def _check_key_pricing(self, vkey: VirtualKeyContext | None, candidates: list[tuple[str, str]]) -> None:
        """A key with a USD budget needs priced models: an unlisted remote model would cost 0 and
        never use the budget. Local and simulated providers are free by definition."""
        if vkey is None or vkey.budget_usd is None:
            return
        for p, m in candidates:
            prov = self.providers.get(p)
            if p in UNPRICED_FREE_PROVIDERS or (prov is not None and prov.is_simulated):
                continue
            if get_price(billing_model(p, m)) is None:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "model_unpriced_for_budget",
                        "message": "This key has a USD budget and the model has no known price; use a priced model "
                        "or a key with a token budget.",
                    },
                )
