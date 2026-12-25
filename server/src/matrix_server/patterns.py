"""Regular expressions written by a user: refused before they are compiled when compiling them alone would exhaust memory.

The `regex` engine has a timeout for searching, not for compiling, and expands counted repeats while it compiles:
the 13 characters of `a{1000000000}` take more memory than the machine has and kill the process, API or worker.
"""

from __future__ import annotations

import re

import regex

MAX_PATTERN_SIZE = 20_000  # compiled size bound, see `pattern_size`

_COUNTED_REPEAT_RE = re.compile(r"\{(\d*)(?:,(\d*))?\}")


def pattern_size(pattern: str) -> int:
    """Upper bound of the compiled size of `pattern`, where each counted repeat `{m,n}` multiplies the
    size of what it repeats. Compiling a 30-character `(?:(?:a{500}){500}){500}` takes gigabytes in
    the `regex` engine, so the check must happen before any compile, on the text (this is not a
    parser: it only needs to over-estimate, and unknown syntax counts as one unit per character)."""
    stack: list[int] = [0]  # cost of the open sequences, innermost last
    last = 1  # cost of the element a following quantifier applies to
    i, n = 0, len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "\\":
            stack[-1] += 1
            last = 1
            i += 2
            continue
        if ch == "[":  # a character class is one unit; `]` first or after `^` is literal
            j = i + 1
            if j < n and pattern[j] == "^":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 2 if pattern[j] == "\\" else 1
            stack[-1] += 1
            last = 1
            i = j + 1
            continue
        if ch == "(":
            stack.append(0)
            i += 1
            continue
        if ch == ")":
            inner = stack.pop() if len(stack) > 1 else 0
            if not stack:
                stack = [0]
            inner = max(inner, 1)
            stack[-1] += inner
            last = inner
            i += 1
            continue
        if ch == "{":
            m = _COUNTED_REPEAT_RE.match(pattern, i)
            if m and (m.group(1) or m.group(2)):
                high = m.group(2) if m.group(2) is not None else m.group(1)
                count = int(m.group(1) or 0) if high == "" else int(high)
                count = max(count, int(m.group(1) or 0))
                stack[-1] += last * max(count - 1, 0)
                last *= max(count, 1)
                i = m.end()
                if last > 10**12:  # saturate: the caller only compares with a small limit
                    return 10**12
                continue
        stack[-1] += 1
        last = 1
        i += 1
    return sum(stack)


def compile_pattern(pattern: str) -> regex.Pattern:
    """`regex.compile`, or `ValueError` for a pattern that is invalid or too large to compile."""
    if pattern_size(pattern) > MAX_PATTERN_SIZE:
        raise ValueError("too large once its repetitions are expanded")
    try:
        return regex.compile(pattern)
    except (regex.error, ValueError, OverflowError, MemoryError) as exc:
        raise ValueError(str(exc)) from exc
