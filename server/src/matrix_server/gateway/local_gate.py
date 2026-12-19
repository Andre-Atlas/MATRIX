"""Admission gate for blocking calls to the local model server (audit R-1, residual gaps a to c).

Every call that waits on the local model from inside the API process passes here: the gateway's
non-streaming chat and embeddings (`OllamaProvider`), its streams (Ciclo 5, D2) and the vector routes
that embed with the local model (`/vectors/projection`, `/vectors/drift`). The gate gives:

- a global cap (`MATRIX_LOCAL_MODEL_CONCURRENCY`, default 8) of calls running at once, each in a thread
  counted apart from the shared pool, so a slow model never starves `/health` or the sync routes;
- a per-project cap (`MATRIX_LOCAL_MODEL_PER_PROJECT`, default 4, always below the global cap when that
  is above 1): one project's surplus waits on its own queue, never in front of other projects in the
  global queue;
- a bounded wait: at most `MATRIX_LOCAL_MODEL_MAX_WAITING` (default 64) callers wait, at most a quarter
  of them from one project, each for at most `MATRIX_LOCAL_MODEL_QUEUE_SECONDS` (default 30; 0 = never
  wait). Beyond any of these, `ProviderBusyError` (HTTP 429 with `Retry-After`). The model call's own
  timeout only starts once it has a slot;
- lanes: the vector routes hold their slot for the whole computation (span reads, projection and the
  embedding batches), so they also take a `vectors` lane capped at one per project.

Streams take a slot too (`lease()`), held from the open until the stream is closed: they hold no
thread, but they keep the model just as busy, so they count against the same global and per-project
caps and wait in the same bounded queue (a full gate answers 429 before the stream opens). The lease
is released by whichever task closes the stream.

The caps are per API process: the gate's primitives belong to an event loop, so there is one gate per
running loop (a single one in the API process; several API replicas each have their own). Settings are
read when a loop first uses the gate.

The wait's deadline is injectable (audit T-16): `fail_after` defaults to `anyio.fail_after` (the event
loop's clock), and tests pass a manual clock so the deadline is tested without real waiting.
"""

from __future__ import annotations

import asyncio
import math
import threading
import weakref
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import anyio
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from matrix_server.gateway.router import ProviderBusyError

DEFAULT_CONCURRENCY = 8


class LocalModelGateSettings(BaseSettings):
    """Operator settings of the local model admission gate. Never derived from request data."""

    model_config = SettingsConfigDict(env_prefix="MATRIX_LOCAL_MODEL_")

    concurrency: int = Field(default=DEFAULT_CONCURRENCY, ge=1)
    per_project: int = Field(default=4, ge=1)
    queue_seconds: float = Field(default=30.0, ge=0)
    max_waiting: int = Field(default=64, ge=0)


@dataclass
class _Queue:
    limiter: anyio.CapacityLimiter
    users: int = 0
    waiting: int = 0


class GateLease:
    """One slot of the gate, held on behalf of a token rather than a task, so any task of the loop can
    give it back. `release()` is synchronous and idempotent."""

    def __init__(self, release: Callable[[], None]) -> None:
        self._release: Callable[[], None] | None = release

    @property
    def released(self) -> bool:
        return self._release is None

    def release(self) -> None:
        release, self._release = self._release, None
        if release is not None:
            release()


class LocalModelGate:
    def __init__(
        self,
        settings: LocalModelGateSettings | None = None,
        *,
        fail_after: Callable[[float], AbstractContextManager[Any]] = anyio.fail_after,
    ) -> None:
        s = settings or LocalModelGateSettings()
        self._fail_after = fail_after
        self.capacity = s.concurrency
        # With more than one slot, a project never holds them all (review M1).
        self.per_project = 1 if s.concurrency == 1 else min(s.per_project, s.concurrency - 1)
        self.queue_seconds = s.queue_seconds
        self.max_waiting = s.max_waiting
        # One project's waiters fill at most a quarter of the waiting queue (review M1).
        self.max_waiting_per_project = max(1, s.max_waiting // 4) if s.max_waiting else 0
        self._global = anyio.CapacityLimiter(self.capacity)
        # Threads that run the calls; always available to a caller holding a global token.
        self._threads = anyio.CapacityLimiter(self.capacity)
        # Per-project queues, and per-(lane, project) queues for callers with a tighter cap.
        self._projects: dict[str, _Queue] = {}
        self.waiting = 0

    @property
    def running(self) -> int:
        return int(self._global.borrowed_tokens)

    def _busy(self, why: str) -> ProviderBusyError:
        retry = math.ceil(self.queue_seconds) if self.queue_seconds > 0 else 1
        return ProviderBusyError(f"local model busy: {why}", retry_after=min(max(retry, 1), 60))

    @staticmethod
    def _try(limiter: anyio.CapacityLimiter, borrower: object) -> bool:
        try:
            limiter.acquire_on_behalf_of_nowait(borrower)
        except anyio.WouldBlock:
            return False
        return True

    def _queue(self, key: str, cap: int) -> _Queue:
        queue = self._projects.get(key)
        if queue is None:
            queue = self._projects[key] = _Queue(anyio.CapacityLimiter(cap))
        queue.users += 1
        return queue

    def _drop(self, key: str, queue: _Queue) -> None:
        queue.users -= 1
        if queue.users == 0 and self._projects.get(key) is queue:
            del self._projects[key]

    async def _take(self, project_id: str | None, lane: str | None, lane_cap: int) -> GateLease:
        key = project_id or ""
        borrower = object()  # tokens are held by this object, not by the task that took them
        queues: list[tuple[str, _Queue]] = []
        if lane is not None:
            lane_key = f"{lane}\x00{key}"
            queues.append((lane_key, self._queue(lane_key, max(1, min(lane_cap, self.per_project)))))
        project = self._queue(key, self.per_project)
        queues.append((key, project))
        limiters = [q.limiter for _, q in queues] + [self._global]
        held: list[anyio.CapacityLimiter] = []

        def give_back() -> None:
            for limiter in reversed(held):
                limiter.release_on_behalf_of(borrower)
            held.clear()
            for qkey, queue in queues:
                self._drop(qkey, queue)

        try:
            for limiter in limiters:
                if not self._try(limiter, borrower):
                    break
                held.append(limiter)
            if len(held) < len(limiters):
                if self.queue_seconds <= 0:
                    raise self._busy("no free slot and waiting is disabled")
                if self.waiting >= self.max_waiting:
                    raise self._busy(f"{self.waiting} calls already waiting")
                if project.waiting >= self.max_waiting_per_project:
                    raise self._busy(f"{project.waiting} calls of this project already waiting")
                self.waiting += 1
                project.waiting += 1
                try:
                    with self._fail_after(self.queue_seconds):
                        for limiter in limiters[len(held):]:
                            await limiter.acquire_on_behalf_of(borrower)
                            held.append(limiter)
                except TimeoutError:
                    raise self._busy(f"no slot within {self.queue_seconds:g} s") from None
                finally:
                    self.waiting -= 1
                    project.waiting -= 1
        except BaseException:
            give_back()
            raise
        return GateLease(give_back)

    @asynccontextmanager
    async def slot(
        self, project_id: str | None, *, lane: str | None = None, lane_cap: int = 1
    ) -> AsyncIterator[None]:
        """Hold one slot of the gate for `project_id` (None: calls made outside a project).

        With `lane`, the caller also holds one of `lane_cap` slots kept for that kind of call in this
        project (the vector routes use it so a project runs at most one of them at once)."""
        lease = await self._take(project_id, lane, lane_cap)
        try:
            yield
        finally:
            lease.release()

    async def lease(self, project_id: str | None) -> GateLease:
        """Take one slot for a call that runs no gate thread (a stream) and hold it until `release()`.

        Same caps, queue and 429 as `slot()`; the caller must release it once the call is over, from
        any task of this loop (the stream's `aclose()` does)."""
        return await self._take(project_id, None, 1)

    async def run_sync[T](self, fn: Callable[..., T], *args: Any) -> T:
        """Run `fn(*args)` in a gate thread; call it while holding `slot()`."""
        return await anyio.to_thread.run_sync(fn, *args, limiter=self._threads)

    async def call[T](
        self, project_id: str | None, fn: Callable[..., T], *args: Any, lane: str | None = None, lane_cap: int = 1
    ) -> T:
        async with self.slot(project_id, lane=lane, lane_cap=lane_cap):
            return await self.run_sync(fn, *args)


_GATES: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, LocalModelGate] = weakref.WeakKeyDictionary()
_GATES_LOCK = threading.Lock()


def local_model_gate() -> LocalModelGate:
    """The gate of the running event loop (created with the current settings on first use)."""
    loop = asyncio.get_running_loop()
    with _GATES_LOCK:
        gate = _GATES.get(loop)
        if gate is None:
            gate = _GATES[loop] = LocalModelGate()
        return gate


__all__ = ["DEFAULT_CONCURRENCY", "GateLease", "LocalModelGate", "LocalModelGateSettings", "local_model_gate"]
