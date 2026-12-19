"""A clock that only moves when the test says so (audit T-16).

Concurrency tests used `sleep` to let things settle and the real clock to check deadlines, so a slow
machine could fail them and a broken deadline could still pass. `ManualClock` replaces both:

- `clock()` is a `time.monotonic` stand-in (for `evals.budget.use_clock`);
- `clock.fail_after(seconds)` is an `anyio.fail_after` stand-in (for `LocalModelGate(fail_after=...)`):
  the block is cancelled, and `TimeoutError` raised, only when `advance` moves the clock past its
  deadline;
- `until(predicate)` waits for a state instead of a duration. Its iteration bound only stops a broken
  test from hanging; no assertion depends on how long anything took.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import anyio


class ManualClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start
        self.entered = 0  # how many `fail_after` blocks were opened (i.e. how many callers waited)
        self._deadlines: list[tuple[float, anyio.CancelScope]] = []

    def __call__(self) -> float:
        return self.now

    @property
    def pending(self) -> int:
        """Blocks still waiting on a deadline."""
        return len(self._deadlines)

    def advance(self, seconds: float) -> None:
        self.now += seconds
        for deadline, scope in list(self._deadlines):
            if deadline <= self.now:
                scope.cancel()

    @contextmanager
    def fail_after(self, seconds: float) -> Iterator[anyio.CancelScope]:
        self.entered += 1
        scope = anyio.CancelScope()
        entry = (self.now + seconds, scope)
        self._deadlines.append(entry)
        try:
            with scope:
                yield scope
        finally:
            self._deadlines.remove(entry)
        if scope.cancelled_caught:
            raise TimeoutError


async def until(predicate: Callable[[], bool], what: str = "condition", rounds: int = 10_000) -> None:
    """Yield to the loop (and to worker threads) until `predicate()` holds."""
    for _ in range(rounds):
        if predicate():
            return
        await asyncio.sleep(0.001)
    raise AssertionError(f"never reached: {what}")


class WorkerPasses:
    """Wakes a test each time a worker slot ends a `run_once` pass (W1, Z1-L5 of cycle 5).

    The worker tests used to poll the database with `time.sleep` until a deadline on the real clock.
    `passes.until(predicate)` waits on a condition instead: it re-checks `predicate` only when a slot
    has just claimed, finished or skipped a job, so it waits for a state of the queue, not for a
    duration. `guard` only stops a broken test from hanging; no assertion depends on it.

    Install it with `monkeypatch.setattr(runner, "run_once", passes.wrap(runner.run_once))`.
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self.count = 0

    def wrap(self, run_once: Callable[..., bool]) -> Callable[..., bool]:
        def wrapped(*args, **kwargs) -> bool:
            try:
                return run_once(*args, **kwargs)
            finally:
                with self._cond:
                    self.count += 1
                    self._cond.notify_all()

        return wrapped

    def until(self, predicate: Callable[[], bool], what: str = "condition", guard: float = 60.0) -> None:
        with self._cond:
            if not self._cond.wait_for(predicate, timeout=guard):
                raise AssertionError(f"never reached: {what}")
