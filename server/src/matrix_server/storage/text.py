"""Text that every store accepts: PostgreSQL `text`/`jsonb` refuse NUL, and a lone UTF-16 surrogate
(e.g. from a `\\ud800` JSON escape in a model's answer) cannot be encoded as UTF-8 (review L1)."""

from __future__ import annotations


def storable_text(value: str | None) -> str | None:
    """`value` without NUL characters and with lone surrogates replaced; None stays None."""
    if value is None:
        return None
    return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


__all__ = ["storable_text"]
