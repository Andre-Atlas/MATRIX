"""Time budget and cancellation for judge work (E2).

The worker wraps each unit of judge work (an experiment cell, an online-eval job) in `judge_budget`.
The judge checks it before every model call, and the local providers shorten their HTTP timeout to
the time left, so a slow or hung model cannot hold a job past its budget. A lost job lease is the
same check: no further call is made. The budget is a context variable: set it in the thread that runs
the judge (pool threads do not inherit it).

The clock is injectable (audit T-16): `use_clock` swaps `time.monotonic` for a test clock, so the
budget logic is tested without waiting on the real clock.
"""

from __future__ import annotations

import contextvars
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

__all__ = [
    "JudgeCancelled",
    "JudgeTimeout",
    "call_timeout",
    "check_budget",
    "expired",
    "judge_budget",
    "monotonic",
    "use_clock",
]

_MIN_CALL_TIMEOUT_S = 0.001


class JudgeCancelled(Exception):
    """The caller no longer wants the result (job lease lost): stop, record nothing."""


class JudgeTimeout(Exception):
    """The time budget for this judge work is used up: the metric is `not_evaluated`."""


@dataclass(frozen=True)
class _Budget:
    deadline: float | None
    cancel: threading.Event | None


_clock: Callable[[], float] = time.monotonic


def monotonic() -> float:
    """The budget's clock (`time.monotonic()` unless a test swapped it with `use_clock`)."""
    return _clock()


@contextmanager
def use_clock(clock: Callable[[], float]) -> Iterator[None]:
    """Use `clock` instead of `time.monotonic` for every budget in this process (tests only)."""
    global _clock
    previous, _clock = _clock, clock
    try:
        yield
    finally:
        _clock = previous


_current: contextvars.ContextVar[_Budget | None] = contextvars.ContextVar("matrix_judge_budget", default=None)


@contextmanager
def judge_budget(
    seconds: float | None = None,
    *,
    deadline: float | None = None,
    cancel: threading.Event | None = None,
) -> Iterator[None]:
    """Bound the judge work of this block: at most `seconds` from now and/or until `deadline`
    (the `monotonic()` clock), and stop as soon as `cancel` is set."""
    if seconds is not None:
        own = monotonic() + seconds
        deadline = own if deadline is None else min(own, deadline)
    token = _current.set(_Budget(deadline, cancel))
    try:
        yield
    finally:
        _current.reset(token)


def _remaining() -> float | None:
    budget = _current.get()
    if budget is None or budget.deadline is None:
        return None
    return budget.deadline - monotonic()


def expired() -> bool:
    left = _remaining()
    return left is not None and left <= 0


def check_budget() -> None:
    """Raise `JudgeCancelled` or `JudgeTimeout` when no further judge call should be made."""
    budget = _current.get()
    if budget is not None and budget.cancel is not None and budget.cancel.is_set():
        raise JudgeCancelled("judge work cancelled")
    if expired():
        raise JudgeTimeout("judge time budget exceeded")


def call_timeout(default: float) -> float:
    """The timeout for one model call: `default`, shortened to the time left in the budget."""
    left = _remaining()
    return default if left is None else max(min(default, left), _MIN_CALL_TIMEOUT_S)
