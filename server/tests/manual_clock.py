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
