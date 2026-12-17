"""Exceptions shared by the benchmark runner and the real engines (kept apart to avoid import cycles)."""

from __future__ import annotations


class EngineUnavailable(RuntimeError):
    """A real benchmark engine cannot run (package missing, local model server down, model not
    pulled, task without a local fixture). `reason` is safe to show to users."""

    non_retryable: bool = True

    def __init__(self, reason: str = "install the real engine") -> None:
        super().__init__(reason)
        self.reason = reason


class RealEngineError(RuntimeError):
    """A real engine started and then failed (timeout, server error, malformed answer). The run
    fails; nothing is replaced by simulated numbers."""

    non_retryable: bool = True


class BenchmarkCancelled(Exception):
    """The run was cancelled through the API while the engine was running."""
