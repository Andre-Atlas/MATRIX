"""Descriptors of a text: one number per text, compared between the two sides like any numeric column."""

from __future__ import annotations

import re
import time
from collections.abc import Iterable, Sequence

from matrix_server.gateway.tokens import estimate_text_tokens
from matrix_server.patterns import compile_pattern

_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.UNICODE)
_SENTENCE_END = re.compile(r"[.!?…]+(?=\s|$)|\n+")
_VOWELS = re.compile(r"[aeiouyáàâãäéèêëíìîïóòôõöúùûü]+")

MAX_VOCABULARY = 200_000
MAX_PATTERN_INPUT = 20_000
PATTERN_TIMEOUT_S = 0.25  # one text
PATTERN_BUDGET_S = 20.0  # one pattern over every text of one column


class PatternTimeout(Exception):
    """A forbidden pattern took longer than its time budget."""


def words(text: str) -> list[str]:
    return [w.casefold() for w in _WORD.findall(text)]


def tokens(text: str) -> int:
    """Estimated tokens, the gateway's estimate (no tokenizer is installed)."""
    return estimate_text_tokens(text)


def readability(text: str) -> float | None:
    """Flesch reading ease with the constants adapted to Portuguese (Martins et al., 1996):
    `248.835 - 1.015 * words/sentence - 84.6 * syllables/word`; higher reads easier. Syllables are counted as groups of
    vowels, so the value is an approximation and only useful to compare the two sides. None without words."""
    found = words(text)
    if not found:
        return None
    # A closing mark or line break with nothing after it does not open another sentence.
    sentences = max(1, sum(1 for part in _SENTENCE_END.split(text) if _WORD.search(part)))
    syllables = sum(max(1, len(_VOWELS.findall(w))) for w in found)
    return 248.835 - 1.015 * len(found) / sentences - 84.6 * syllables / len(found)


def vocabulary(texts: Iterable[str]) -> frozenset[str]:
    """Distinct words of the texts, up to `MAX_VOCABULARY`."""
    seen: set[str] = set()
    for text in texts:
        seen.update(words(text))
        if len(seen) >= MAX_VOCABULARY:
            break
    return frozenset(seen)


def oov_ratio(text: str, vocab: frozenset[str]) -> float | None:
    """Share of the text's words that are not in the vocabulary. None without words."""
    found = words(text)
    if not found:
        return None
    return sum(w not in vocab for w in found) / len(found)


def pattern_hits(texts: Sequence[str], pattern: str, *, budget: float = PATTERN_BUDGET_S) -> int:
    """How many texts match the pattern. The pattern comes from a user: each search and the whole pass are timed."""
    compiled = compile_pattern(pattern)
    deadline = time.monotonic() + budget
    hits = 0
    for text in texts:
        left = deadline - time.monotonic()
        if left <= 0:
            raise PatternTimeout
        try:
            hits += compiled.search(text[:MAX_PATTERN_INPUT], timeout=min(PATTERN_TIMEOUT_S, left)) is not None
        except TimeoutError:
            raise PatternTimeout from None
    return hits
