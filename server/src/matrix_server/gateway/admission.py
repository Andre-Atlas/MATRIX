"""Admission of a gateway call: rate windows and budgets, taken before the provider and settled after it."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from matrix_server.auth import UNAUTHORIZED_DETAIL
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.errors import _budget_exceeded
from matrix_server.gateway.providers import UNPRICED_FREE_PROVIDERS, billing_model
from matrix_server.gateway.request_log import _INSERT_LOG
from matrix_server.gateway.virtual_keys import VirtualKeyContext
from matrix_server.pricing import compute_cost

_log = logging.getLogger("matrix_server.gateway.router")  # one logger for the whole router


DEFAULT_COMPLETION_RESERVE = 256  # tokens reserved for the answer when `max_tokens` is not given


def _only_the_project_window(vkey: VirtualKeyContext | None) -> bool:
    """The admission takes nothing but a place in the project's window: no virtual key, or one without limits
    or budget of its own. Then nothing has to be undone together, and no transaction is needed."""
    return vkey is None or (
        vkey.rpm_limit is None and vkey.tpm_limit is None and vkey.budget_tokens is None and vkey.budget_usd is None
    )


class _Windows(tuple):
    """What `_admit` took (`(project_window, key_window, reserved)`), plus whether `_settle` already
    gave it back or charged it: settling twice must not charge twice (F-4), and a cancelled request
    releases only what is still unsettled (F-13)."""

    settled: bool = False


class AdmissionMixin:
    """Takes and gives back the project's and the virtual key's limits for `GatewayRouter`."""

    def _reserve_estimate(
        self,
        vkey: VirtualKeyContext | None,
        candidates: list[tuple[str, str]],
        prompt_tokens: int,
        completion_tokens: int,
    ) -> float:
        """Worst-case USD of a call over the candidates (what a USD-budget key reserves up front)."""
        if vkey is None or vkey.budget_usd is None:
            return 0.0
        return max(
            (
                compute_cost(billing_model(p, m), input_tokens=prompt_tokens, output_tokens=completion_tokens)
                for p, m in candidates
                if p not in UNPRICED_FREE_PROVIDERS
            ),
            default=0.0,
        )

    async def _admit(
        self, project_id: str, est_tokens: int, vkey: VirtualKeyContext | None, est_usd: float = 0.0
    ) -> _Windows:
        """Budget and rate limits before calling a provider: the key's (if any), then the project's.
        Returns `(project_window, key_window, reserved)` for `_settle`; `reserved` is the estimated
        spend taken from the key's budget (`(tokens, usd)`, zero for a key without a budget).

        With a shared database the whole admission is one transaction (G1, R-10): a refusal at any
        step rolls back the steps before it, so nothing has to be given back afterwards."""
        if vkey is not None:
            exhausted = vkey.budget_exhausted()
            if exhausted is not None:
                raise _budget_exceeded(exhausted)
        if self._shared_db():
            return await run_in_threadpool(self._admit_db, project_id, est_tokens, vkey, est_usd)
        key_window: int | None = None
        if vkey is not None and (vkey.rpm_limit is not None or vkey.tpm_limit is not None):
            limits = (
                vkey.rpm_limit if vkey.rpm_limit is not None else 2**31 - 1,
                vkey.tpm_limit if vkey.tpm_limit is not None else 2**62,
            )
            allowed, reason, key_window = await run_in_threadpool(
                self.rate_limiter.acquire,
                project_id,
                estimated_tokens=est_tokens,
                scope=vkey.rate_scope,
                limits=limits,
            )
            if not allowed:
                kind = "TPM" if reason and reason.startswith("TPM") else "RPM"
                raise HTTPException(
                    status_code=429,
                    detail={"code": "key_rate_limited", "message": f"{kind} limit of the virtual key exceeded."},
                )

        async def release_key_window() -> None:
            if vkey is not None and key_window is not None:
                await run_in_threadpool(
                    self.rate_limiter.reconcile_tokens,
                    project_id=project_id,
                    window_start=key_window,
                    estimated_tokens=est_tokens,
                    actual_tokens=0,
                    scope=vkey.rate_scope,
                )

        allowed, reason, window_start = await run_in_threadpool(
            self.rate_limiter.acquire,
            project_id,
            estimated_tokens=est_tokens,
        )
        if not allowed:
            await release_key_window()
            raise HTTPException(status_code=429, detail=reason or "Rate limit exceeded")
        reserved: tuple[int, float] = (0, 0.0)
        if vkey is not None and (vkey.budget_tokens is not None or vkey.budget_usd is not None):
            # one conditional UPDATE: concurrent calls cannot all pass a check made before any is paid
            taken = await run_in_threadpool(
                virtual_keys.reserve_budget, self.session_factory, vkey.id, tokens=est_tokens, usd=est_usd
            )
            if taken is not None:
                await run_in_threadpool(
                    self.rate_limiter.reconcile_tokens,
                    project_id=project_id,
                    window_start=window_start,
                    estimated_tokens=est_tokens,
                    actual_tokens=0,
                )
                await release_key_window()
                if taken == "gone":
                    raise HTTPException(status_code=401, detail=UNAUTHORIZED_DETAIL)
                raise _budget_exceeded(taken)
            reserved = (est_tokens, est_usd)
        return _Windows((window_start, key_window, reserved))

    def _shared_db(self) -> bool:
        """Router, rate limiter and key budgets all use the same database: their writes of one request
        can share a transaction."""
        return self.session_factory is not None and self.rate_limiter.session_factory is self.session_factory

    def _admit_db(
        self, project_id: str, est_tokens: int, vkey: VirtualKeyContext | None, est_usd: float
    ) -> _Windows:
        """`_admit` in one transaction: the key's window, the key's budget reservation and the project's
        window, in that order. The project's window comes last (R1 of ciclo 7, G1-L3): its row is the one
        every request of the project updates, so it stays locked only for its own statement and the commit,
        not for the budget's `UPDATE` too. The refusals keep their order (key window, project window,
        budget): when the budget refuses, the project's window is read, without counting, and refuses first
        if it is full."""
        assert self.session_factory is not None
        limiter = self.rate_limiter
        window_start = limiter.window_start_now()
        key_window: int | None = None
        reserved: tuple[int, float] = (0, 0.0)
        if _only_the_project_window(vkey):
            reason = limiter.admit_alone(project_id, est_tokens, window_start)
            if reason is not None:
                raise HTTPException(status_code=429, detail=reason)
            self._cleanup_windows(window_start)
            return _Windows((window_start, None, reserved))
        with self.session_factory() as db:
            if vkey is not None and (vkey.rpm_limit is not None or vkey.tpm_limit is not None):
                limits = (
                    vkey.rpm_limit if vkey.rpm_limit is not None else 2**31 - 1,
                    vkey.tpm_limit if vkey.tpm_limit is not None else 2**62,
                )
                reason = limiter.acquire_in(
                    db, project_id, est_tokens, scope=vkey.rate_scope, limits=limits, window_start=window_start
                )
                if reason is not None:
                    db.rollback()
                    kind = "TPM" if reason.startswith("TPM") else "RPM"
                    raise HTTPException(
                        status_code=429,
                        detail={"code": "key_rate_limited", "message": f"{kind} limit of the virtual key exceeded."},
                    )
                key_window = window_start
            if vkey is not None and (vkey.budget_tokens is not None or vkey.budget_usd is not None):
                # one conditional UPDATE: concurrent calls cannot all pass a check made before any is paid
                if not virtual_keys.reserve_budget_in(db, vkey.id, tokens=est_tokens, usd=est_usd):
                    db.rollback()
                    reason = limiter.refusal_in(db, project_id, est_tokens, window_start=window_start)
                    if reason is not None:
                        raise HTTPException(status_code=429, detail=reason)
                    taken = virtual_keys.budget_refusal(db, vkey.id)
                    if taken == "gone":
                        raise HTTPException(status_code=401, detail=UNAUTHORIZED_DETAIL)
                    raise _budget_exceeded(taken)
                reserved = (est_tokens, est_usd)
            reason = limiter.acquire_in(db, project_id, est_tokens, window_start=window_start)
            if reason is not None:
                db.rollback()
                raise HTTPException(status_code=429, detail=reason)
            db.commit()
        self._cleanup_windows(window_start)
        return _Windows((window_start, key_window, reserved))

    def _cleanup_windows(self, window_start: int) -> None:
        try:
            self.rate_limiter.maybe_cleanup(window_start)
        except Exception:  # noqa: BLE001 - housekeeping; the reservation is already committed
            # Z1 do ciclo 6 (G1-L1): raising here would leave the committed reservation without anyone to give it back.
            _log.exception("gateway: rate-window cleanup failed")

    async def _settle(
        self,
        project_id: str,
        windows: _Windows,
        est_tokens: int,
        actual_tokens: int,
        vkey: VirtualKeyContext | None,
        *,
        cost_usd: float = 0.0,
        charge: bool = True,
        log: dict[str, Any] | None = None,
    ) -> None:
        """Reconcile reserved tokens with actual usage and settle the key's spend: the real cost
        replaces what `_admit` reserved (`charge`), or the reservation is given back. `log` (the
        fields of `_record_log`) writes the request's log row too: with a shared database the
        settlement and the row are one transaction (G1, R-10)."""
        if getattr(windows, "settled", False):
            if log is not None:
                await run_in_threadpool(self._record_log, **log)
            return
        if self._shared_db():
            await run_in_threadpool(
                self._settle_db, project_id, windows, est_tokens, actual_tokens, vkey, cost_usd, charge, log
            )
            if isinstance(windows, _Windows):
                windows.settled = True
            return
        window_start, key_window, (reserved_tokens, reserved_usd) = windows
        await run_in_threadpool(
            self.rate_limiter.reconcile_tokens,
            project_id=project_id,
            window_start=window_start,
            estimated_tokens=est_tokens,
            actual_tokens=actual_tokens,
        )
        if vkey is not None:
            if key_window is not None:
                await run_in_threadpool(
                    self.rate_limiter.reconcile_tokens,
                    project_id=project_id,
                    window_start=key_window,
                    estimated_tokens=est_tokens,
                    actual_tokens=actual_tokens,
                    scope=vkey.rate_scope,
                )
            if charge:
                await run_in_threadpool(
                    self._record_key_usage,
                    vkey.id,
                    actual_tokens - reserved_tokens,
                    cost_usd - reserved_usd,
                    1,
                )
            elif reserved_tokens or reserved_usd:
                await run_in_threadpool(self._record_key_usage, vkey.id, -reserved_tokens, -reserved_usd, 0)
        if isinstance(windows, _Windows):
            windows.settled = True
        if log is not None:
            await run_in_threadpool(self._record_log, **log)

    def _budget_max_tokens(self, vkey: VirtualKeyContext | None, max_tokens: int | None) -> int | None:
        """A key with a budget and a request without `max_tokens`: the provider is asked for at most
        `max_tokens_cap` and that is what `_admit` reserves, so the reservation is a true upper bound.
        Without it, the reservation was the prompt plus 256 tokens and N concurrent calls could each
        spend thousands of tokens past the budget (Z1 do ciclo 6, G1-M2)."""
        if max_tokens is not None or vkey is None:
            return max_tokens
        if vkey.budget_tokens is None and vkey.budget_usd is None:
            return None
        return self.max_tokens_cap

    def _settle_db(
        self,
        project_id: str,
        windows: _Windows,
        est_tokens: int,
        actual_tokens: int,
        vkey: VirtualKeyContext | None,
        cost_usd: float,
        charge: bool,
        log: dict[str, Any] | None,
    ) -> None:
        """`_settle` in one transaction: both windows, the key's spend and (with `log`) the log row. When the
        admission touched only the project's window, that window is settled after the commit, by a statement of
        its own, so the row all requests share is never locked while the log row goes to disk."""
        assert self.session_factory is not None
        limiter = self.rate_limiter
        window_start, key_window, (reserved_tokens, reserved_usd) = windows
        entry = self._log_entry(**log) if log is not None else None
        if vkey is None:
            if entry is not None:
                # A row nobody else writes: its INSERT commits by itself, on disk before the answer as always.
                with limiter.autocommit_engine().connect() as conn:
                    conn.execute(_INSERT_LOG, self._log_values(entry))
            self._settle_project_window(project_id, window_start, est_tokens, actual_tokens)
            if entry is not None:
                self._remember_log(entry)
                self._maybe_cleanup_requests()
            return
        alone = _only_the_project_window(vkey)
        with self.session_factory() as db:
            if entry is not None:
                # First (R1 of ciclo 7, G1-L3): the log row's INSERT locks no row another request updates.
                db.add(self._log_row(entry))
                db.flush()
            # Rows in the order `_admit_db` locks them (key window, key, project window), so two
            # transactions of the same key never wait on each other in a cycle on PostgreSQL; the project's
            # window, shared by every request of the project, last.
            if vkey is not None and key_window is not None:
                limiter.reconcile_in(db, project_id, key_window, est_tokens, actual_tokens, scope=vkey.rate_scope)
            if vkey is not None:
                if charge:
                    virtual_keys.record_usage_in(
                        db, vkey.id, cost_usd=cost_usd - reserved_usd, tokens=actual_tokens - reserved_tokens, requests=1
                    )
                elif reserved_tokens or reserved_usd:
                    virtual_keys.record_usage_in(db, vkey.id, cost_usd=-reserved_usd, tokens=-reserved_tokens, requests=0)
            if not alone:
                limiter.reconcile_in(db, project_id, window_start, est_tokens, actual_tokens)
            db.commit()
        if alone:
            self._settle_project_window(project_id, window_start, est_tokens, actual_tokens)
        if entry is not None:
            self._remember_log(entry)
            # Z1 do ciclo 6 (G1-M1): here, in the threadpool and after the commit, never on the event loop.
            self._maybe_cleanup_requests()

    def _settle_project_window(self, project_id: str, window_start: int, est_tokens: int, actual_tokens: int) -> None:
        """After the log row and the key's spend are committed: a failure here must not reach the caller, which
        would record them a second time. The window then keeps the estimate until its minute ends."""
        try:
            self.rate_limiter.reconcile_alone(project_id, window_start, est_tokens, actual_tokens)
        except Exception:  # noqa: BLE001 - see docstring
            _log.exception("gateway: the project's rate window kept the estimate of a settled call")

    async def _settle_best_effort(self, *args: Any, log: dict[str, Any] | None = None, **kwargs: Any) -> None:
        """`_settle` after the provider already answered: the answer is delivered whatever happens to
        the accounting (a 503 here would make the client pay another provider for the same call).
        With `log`, a failed joint transaction is retried as two: the settlement alone, then the log
        row alone, so neither is lost because of the other (as before G1)."""
        if log is None:
            try:
                await self._settle(*args, **kwargs)
            except Exception:  # noqa: BLE001 - see docstring
                _log.exception("gateway: the spend of a delivered answer could not be settled")
            return
        try:
            await self._settle(*args, log=log, **kwargs)
            return
        except Exception:  # noqa: BLE001 - see docstring
            _log.exception("gateway: settlement and log of a delivered answer failed together; retrying apart")
        try:
            await self._settle(*args, **kwargs)
        except Exception:  # noqa: BLE001 - see docstring
            _log.exception("gateway: the spend of a delivered answer could not be settled")
        await self._record_log_best_effort(**log)

    async def _release_unsettled(
        self, project_id: str, windows: _Windows, est_tokens: int, vkey: VirtualKeyContext | None
    ) -> None:
        """A request that never reached its end (cancelled, or an unexpected error between admission and
        the provider): hand the reservation back, shielded so the cancellation cannot cut it short."""
        if windows.settled:
            return
        try:
            await asyncio.shield(self._settle(project_id, windows, est_tokens, 0, vkey, charge=False))
        except Exception:  # noqa: BLE001
            _log.exception("gateway: could not release the reservation of an interrupted request")

    def _record_key_usage(self, key_id: str, tokens: int, cost_usd: float, requests: int) -> None:
        virtual_keys.record_usage(self.session_factory, key_id, cost_usd=cost_usd, tokens=tokens, requests=requests)
