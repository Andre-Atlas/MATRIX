"""Compares two tables column by column and builds the report.

Which test runs with `auto`:
- number: normalized Wasserstein (distance / standard deviation of the reference) with 1000 or more values on both
  sides, KS below that;
- category: PSI with 1000 or more values on both sides, χ² below that;
- text: its descriptors, each tested like a number, and the forbidden patterns with χ².

A test gives no verdict (`insufficient_data`) with fewer than `MIN_VALUES` values on a side, or when the distance
it is expected to show between two samples of the *same* distribution is over half of its threshold: PSI, KL and
Wasserstein always come out above zero, and with few rows that alone would look like drift. `auto` then uses the test
with a p-value. P-values are adjusted for the number of tests of the report (Benjamini-Hochberg) before
they are compared with `alpha`.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from matrix_server.drift import stats
from matrix_server.drift import text as descriptors
from matrix_server.drift.config import DriftConfig
from matrix_server.drift.table import MAX_COLUMNS, Table, as_category, as_number, column_type

MIN_VALUES = 30
LARGE_SAMPLE = 1000
MAX_HISTOGRAM_BINS = 50
MAX_CATEGORIES = 50  # the last one is "(other)"
MAX_CATEGORY_CHARS = 100
OTHER = "(other)"
TEXT_MIN_WORDS = 3.0  # mean words from which a high-cardinality string column is a text
NULL_SHARE_MIN_CHANGE = 0.01  # a change in the share of missing values under one point is never reported as drift

DRIFT, NO_DRIFT, INSUFFICIENT, NOT_TESTED = "drift", "no_drift", "insufficient_data", "not_tested"


@dataclass
class Outcome:
    """Result of one test. With `threshold` the verdict is `statistic > threshold`; without it, it waits for the
    adjusted p-value (`_settle`)."""

    test: str | None = None
    statistic: float | None = None
    p_value: float | None = None
    threshold: float | None = None
    verdict: str | None = None
    reason: str | None = None
    p_adjusted: float | None = None
    min_effect_met: bool = True
    extra: dict[str, Any] = field(default_factory=dict)

    def out(self) -> dict[str, Any]:
        return {
            "test": self.test,
            "statistic": self.statistic,
            "p_value": self.p_value,
            "p_adjusted": self.p_adjusted,
            "threshold": self.threshold,
            "verdict": self.verdict,
            "drifted": {DRIFT: True, NO_DRIFT: False}.get(self.verdict or ""),
            "reason": self.reason,
            **self.extra,
        }


def _too_few(n: int, m: int, test: str | None = None) -> Outcome | None:
    if min(n, m) >= MIN_VALUES:
        return None
    return Outcome(test=test, verdict=INSUFFICIENT,
                   reason=f"{min(n, m)} values on one side; at least {MIN_VALUES} are needed on both")


def _noisy(test: str, statistic: float, threshold: float, noise: float) -> Outcome:
    return Outcome(
        test=test, statistic=statistic, threshold=threshold, verdict=INSUFFICIENT,
        reason=f"too few values for this test: without any drift it would already give about {noise:.3g} "
               f"(threshold {threshold:g})",
    )


def _by_threshold(test: str, statistic: float, threshold: float, noise: float) -> Outcome:
    if noise > threshold / 2:
        return _noisy(test, statistic, threshold, noise)
    return Outcome(test=test, statistic=statistic, threshold=threshold,
                   verdict=DRIFT if statistic > threshold else NO_DRIFT)


# --- numbers --------------------------------------------------------------------------------------


def _ks(ref: np.ndarray, cur: np.ndarray) -> Outcome:
    statistic, p = stats.ks_test(ref, cur)
    return Outcome(test="ks", statistic=statistic, p_value=p)


def _wasserstein(ref: np.ndarray, cur: np.ndarray, config: DriftConfig) -> Outcome:
    scale = float(ref.std())
    if scale == 0:
        return Outcome(test="wasserstein", verdict=NOT_TESTED,
                       reason="the reference is constant, so the distance has no scale; use ks or psi")
    return _by_threshold("wasserstein", stats.wasserstein(ref, cur) / scale, config.wasserstein_threshold,
                         stats.wasserstein_noise(ref, len(cur)) / scale)


def compare_numbers(ref: np.ndarray, cur: np.ndarray, test: str, config: DriftConfig) -> Outcome:
    if few := _too_few(len(ref), len(cur), None if test == "auto" else test):
        return few
    if test == "ks":
        return _ks(ref, cur)
    if test == "wasserstein":
        return _wasserstein(ref, cur, config)
    if test in ("psi", "kl"):
        edges = stats.reference_bins(ref)
        r, c = stats.bin_counts(ref, edges), stats.bin_counts(cur, edges)
        noise = stats.psi_noise(int(np.count_nonzero(r + c)), len(ref), len(cur))
        if test == "psi":
            return _by_threshold("psi", stats.psi(r, c), config.psi_threshold, noise)
        return _by_threshold("kl", stats.kl_divergence(r, c), config.kl_threshold, noise / 2)
    if min(len(ref), len(cur)) >= LARGE_SAMPLE:
        outcome = _wasserstein(ref, cur, config)
        if outcome.verdict in (DRIFT, NO_DRIFT):
            return outcome
    return _ks(ref, cur)


def number_summary(values: np.ndarray) -> dict[str, float | None]:
    if len(values) == 0:
        return dict.fromkeys(("mean", "std", "min", "p25", "median", "p75", "max"))
    q = np.quantile(values, [0, 0.25, 0.5, 0.75, 1])
    return {"mean": float(values.mean()), "std": float(values.std()), "min": float(q[0]), "p25": float(q[1]),
            "median": float(q[2]), "p75": float(q[3]), "max": float(q[4])}


def number_histogram(ref: np.ndarray, cur: np.ndarray) -> dict[str, Any] | None:
    """Counts of both sides over the same edges, from percentile 1 to 99 of the two together. What falls outside is
    counted in the first and the last bin, so an extreme value does not squeeze everything into one bin."""
    if len(ref) == 0 or len(cur) == 0:
        return None
    low = float(min(np.quantile(ref, 0.01), np.quantile(cur, 0.01)))
    high = float(max(np.quantile(ref, 0.99), np.quantile(cur, 0.99)))
    if high <= low:
        low, high = low - 0.5, high + 0.5
    bins = min(MAX_HISTOGRAM_BINS, max(10, math.isqrt(min(len(ref), len(cur)))))
    edges = np.linspace(low, high, bins + 1)
    if len(np.unique(edges)) != len(edges):  # a range narrower than the float spacing
        return None
    return {
        "edges": edges.tolist(),
        "reference": np.histogram(np.clip(ref, low, high), edges)[0].tolist(),
        "current": np.histogram(np.clip(cur, low, high), edges)[0].tolist(),
    }


# --- categories -----------------------------------------------------------------------------------


def category_counts(ref: list[str], cur: list[str]) -> tuple[list[str], np.ndarray, np.ndarray]:
    """The most frequent categories of the two sides together and their counts; the rest joined in "(other)"."""
    r, c = Counter(ref), Counter(cur)
    ranked = sorted(r | c, key=lambda k: (-(r[k] + c[k]), k))
    names = ranked if len(ranked) <= MAX_CATEGORIES else ranked[: MAX_CATEGORIES - 1]
    ref_counts, cur_counts = [r[k] for k in names], [c[k] for k in names]
    if len(names) < len(ranked):
        names = [*names, OTHER]
        ref_counts.append(len(ref) - sum(ref_counts))
        cur_counts.append(len(cur) - sum(cur_counts))
    return names, np.array(ref_counts, dtype=np.int64), np.array(cur_counts, dtype=np.int64)


def _chi2(ref: np.ndarray, cur: np.ndarray) -> Outcome:
    if len(ref) < 2:  # one category on both sides: nothing to compare, and it stays out of the p-value adjustment
        return Outcome(test="chi2", statistic=0.0, p_value=1.0, p_adjusted=1.0, verdict=NO_DRIFT)
    r, c = stats.pool_rare(ref, cur)
    if len(r) < 2:
        return Outcome(test="chi2", verdict=INSUFFICIENT,
                       reason=f"too few values per category (expected counts under {stats.MIN_EXPECTED:g})")
    statistic, p = stats.chi2_test(r, c)
    return Outcome(test="chi2", statistic=statistic, p_value=p)


def compare_categories(ref: np.ndarray, cur: np.ndarray, test: str, config: DriftConfig) -> Outcome:
    """`ref` and `cur` are the counts of the same categories."""
    n, m = int(ref.sum()), int(cur.sum())
    if few := _too_few(n, m, None if test == "auto" else test):
        return few
    noise = stats.psi_noise(len(ref), n, m)
    if test == "psi" or (test == "auto" and min(n, m) >= LARGE_SAMPLE and noise <= config.psi_threshold / 2):
        return _by_threshold("psi", stats.psi(ref, cur), config.psi_threshold, noise)
    return _chi2(ref, cur)


# --- columns --------------------------------------------------------------------------------------


@dataclass
class Side:
    """A column on one side: its values and what they are."""

    values: list[Any]  # without the missing ones
    nulls: int
    rows: int
    type: str
    typed: bool

    @classmethod
    def of(cls, table: Table, name: str) -> Side:
        raw = table.columns.get(name, [])
        values = [v for v in raw if v is not None]
        return cls(values, len(raw) - len(values), len(raw), column_type(raw, table.typed), table.typed)

    def numbers(self) -> np.ndarray:
        found = (as_number(v, self.typed) for v in self.values)
        return np.array([x for x in found if x is not None], dtype=float)

    def categories(self) -> list[str]:
        return [as_category(v, self.typed) for v in self.values]

    def texts(self) -> list[str]:
        return [v if isinstance(v, str) else as_category(v, self.typed) for v in self.values]

    def counts(self) -> dict[str, int]:
        return {"count": len(self.values), "nulls": self.nulls}


def _string_kind(side: Side) -> str:
    """`categorical`, `text` or `identifier` for a column of strings, from the reference's values."""
    values = side.texts()
    distinct = len(set(values))
    if distinct <= max(MAX_CATEGORIES, len(values) // 20) and distinct <= max(1, len(values) // 2):
        return "categorical"
    mean_words = sum(len(v.split()) for v in values) / max(1, len(values))
    return "text" if mean_words >= TEXT_MIN_WORDS else "identifier"


def column_kind(name: str, ref: Side, cur: Side, config: DriftConfig) -> str:
    test = config.tests.get(name, "auto")
    if name in config.text_columns:
        return "text"
    if test == "chi2":
        return "categorical"
    if test in ("ks", "wasserstein", "kl"):
        return "numeric"
    side = ref if ref.type != "empty" else cur
    if side.type == "number":
        return "numeric"
    if side.type == "string":
        kind = _string_kind(side)
        return "categorical" if kind == "identifier" and test == "psi" else kind
    return "categorical"


def _numeric_column(ref: Side, cur: Side, test: str, config: DriftConfig) -> tuple[Outcome, dict[str, Any]]:
    r, c = ref.numbers(), cur.numbers()
    outcome = compare_numbers(r, c, test, config)
    return outcome, {
        "reference": {**ref.counts(), "invalid": len(ref.values) - len(r), **number_summary(r)},
        "current": {**cur.counts(), "invalid": len(cur.values) - len(c), **number_summary(c)},
        "histogram": number_histogram(r, c),
        "outliers": outliers(r, c),
    }


def outliers(ref: np.ndarray, cur: np.ndarray) -> dict[str, float] | None:
    """Share of values outside the reference's IQR fences, `[Q1 - 1.5 IQR, Q3 + 1.5 IQR]`. None when the IQR is zero (the
    fences would accuse every other value) or without enough values."""
    if min(len(ref), len(cur)) < MIN_VALUES:
        return None
    q1, q3 = np.quantile(ref, [0.25, 0.75])
    if q3 <= q1:
        return None
    low, high = float(q1 - 1.5 * (q3 - q1)), float(q3 + 1.5 * (q3 - q1))
    return {"reference": float(np.mean((ref < low) | (ref > high))),
            "current": float(np.mean((cur < low) | (cur > high))), "lower": low, "upper": high}


def _categorical_column(ref: Side, cur: Side, test: str, config: DriftConfig) -> tuple[Outcome, dict[str, Any]]:
    r, c = ref.categories(), cur.categories()
    names, ref_counts, cur_counts = category_counts(r, c)
    outcome = (compare_categories(ref_counts, cur_counts, test, config) if names
               else Outcome(verdict=INSUFFICIENT, reason="no value on either side"))
    return outcome, {
        "reference": {**ref.counts(), "distinct": len(set(r))},
        "current": {**cur.counts(), "distinct": len(set(c))},
        "histogram": {"categories": [n[:MAX_CATEGORY_CHARS] for n in names], "reference": ref_counts.tolist(),
                      "current": cur_counts.tolist()},
    }


def _present(values: list[float | None]) -> np.ndarray:
    return np.array([v for v in values if v is not None], dtype=float)


def _text_column(ref: Side, cur: Side, config: DriftConfig) -> tuple[dict[str, Outcome], dict[str, Any]]:
    r, c = ref.texts(), cur.texts()
    # The vocabulary comes from one half of the reference and is compared with the other half: the texts it was built from
    # have no unknown word by construction, and any new text would look like drift next to them.
    vocab, held_out = descriptors.vocabulary(r[::2]), r[1::2]
    samples: dict[str, tuple[np.ndarray, np.ndarray]] = {
        "length": (_present([len(t) for t in r]), _present([len(t) for t in c])),
        "tokens": (_present([descriptors.tokens(t) for t in r]), _present([descriptors.tokens(t) for t in c])),
        "oov": (_present([descriptors.oov_ratio(t, vocab) for t in held_out]),
                _present([descriptors.oov_ratio(t, vocab) for t in c])),
        "readability": (_present([descriptors.readability(t) for t in r]),
                        _present([descriptors.readability(t) for t in c])),
    }
    found: dict[str, Outcome] = {}
    for name, (a, b) in samples.items():
        outcome = compare_numbers(a, b, "auto", config)
        outcome.extra = {"reference": {"count": len(a), **number_summary(a)},
                         "current": {"count": len(b), **number_summary(b)}, "histogram": number_histogram(a, b)}
        found[name] = outcome
    for i, pattern in enumerate(config.forbidden_patterns):
        found[f"forbidden_pattern_{i + 1}"] = _pattern(r, c, pattern)
    return found, {"reference": ref.counts(), "current": cur.counts(), "histogram": None}


def _pattern(ref: list[str], cur: list[str], pattern: str) -> Outcome:
    extra: dict[str, Any] = {"pattern": pattern}
    try:
        hits = descriptors.pattern_hits(ref, pattern), descriptors.pattern_hits(cur, pattern)
    except descriptors.PatternTimeout:
        return Outcome(test="chi2", verdict=NOT_TESTED, reason="the pattern went over its time budget", extra=extra)
    outcome = _too_few(len(ref), len(cur), "chi2")
    if outcome is None:
        table = np.array([[hits[0], len(ref) - hits[0]], [hits[1], len(cur) - hits[1]]], dtype=np.int64)
        table = table[:, table.sum(axis=0) > 0]  # no text matches, or every one does: nothing changed
        outcome = _chi2(table[0], table[1])
    outcome.extra = {**extra, **{
        side: {"count": len(texts), "hits": n, "share": n / len(texts) if texts else None}
        for side, texts, n in (("reference", ref, hits[0]), ("current", cur, hits[1]))
    }}
    return outcome


def _null_drift(ref: Side, cur: Side) -> Outcome:
    shares = [s.nulls / s.rows if s.rows else None for s in (ref, cur)]
    outcome = _too_few(ref.rows, cur.rows, "chi2")
    if outcome is None:
        table = np.array([[ref.nulls, len(ref.values)], [cur.nulls, len(cur.values)]], dtype=np.int64)
        table = table[:, table.sum(axis=0) > 0]
        outcome = _chi2(table[0], table[1])
        outcome.min_effect_met = abs(shares[0] - shares[1]) >= NULL_SHARE_MIN_CHANGE
    outcome.extra = {"reference": shares[0], "current": shares[1]}
    return outcome


def _settle(outcomes: list[Outcome], alpha: float) -> None:
    """Adjust the p-values of the whole report and turn them into verdicts."""
    waiting = [o for o in outcomes if o.verdict is None]
    for outcome, adjusted in zip(waiting, stats.adjust_p_values([o.p_value or 0.0 for o in waiting]), strict=True):
        outcome.p_adjusted = adjusted
        outcome.verdict = DRIFT if adjusted < alpha and outcome.min_effect_met else NO_DRIFT


def _overall(verdicts: list[str | None]) -> str:
    for verdict in (DRIFT, NO_DRIFT, INSUFFICIENT):
        if verdict in verdicts:
            return verdict
    return NOT_TESTED if verdicts else INSUFFICIENT


def tally(columns: list[dict[str, Any]]) -> dict[str, Any]:
    """The part of the summary that counts the verdicts of the columns."""
    counts = Counter(c["verdict"] for c in columns)
    tested = counts[DRIFT] + counts[NO_DRIFT]
    return {
        "verdict": _overall([c["verdict"] for c in columns]),
        "columns": len(columns),
        "tested": tested,
        "drifted": counts[DRIFT],
        "share": counts[DRIFT] / tested if tested else None,
        "insufficient_data": counts[INSUFFICIENT],
        "not_tested": counts[NOT_TESTED],
        "drifted_columns": [c["name"] for c in columns if c["verdict"] == DRIFT],
    }


def compare(
    reference: Table, current: Table, config: DriftConfig, *, check: Callable[[], None] = lambda: None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """`(summary, result)` of the report. `check` runs before each column and may raise to stop the work."""
    warnings = [f"reference: {w}" for w in reference.warnings] + [f"current: {w}" for w in current.warnings]
    if config.columns is not None:
        wanted = list(dict.fromkeys(config.columns))
        absent = [n for n in wanted if n not in reference.columns and n not in current.columns]
        warnings += [f"column {n!r} is on neither side" for n in absent]
        in_ref = [n for n in wanted if n in reference.columns]
        in_cur = [n for n in wanted if n in current.columns]
    else:
        in_ref, in_cur = list(reference.columns), list(current.columns)
        named = {*config.text_columns, *config.tests}
        warnings += [f"column {n!r} is on neither side" for n in sorted(named - {*in_ref, *in_cur})]
    # A side without any row says nothing about its columns.
    known = reference.rows > 0 and current.rows > 0
    missing = [n for n in in_ref if n not in current.columns] if known else []
    extra = [n for n in in_cur if n not in reference.columns] if known else []
    common = [n for n in in_ref if n in current.columns] if known else list(dict.fromkeys([*in_ref, *in_cur]))
    if len(common) > MAX_COLUMNS:
        warnings.append(f"only the first {MAX_COLUMNS} of {len(common)} columns were compared")
        common = common[:MAX_COLUMNS]

    columns: list[tuple[dict[str, Any], Outcome | None, dict[str, Outcome]]] = []
    nulls: dict[str, Outcome] = {}
    type_changes: list[dict[str, str]] = []
    for name in common:
        check()
        ref, cur = Side.of(reference, name), Side.of(current, name)
        if "empty" not in (ref.type, cur.type) and ref.type != cur.type:
            type_changes.append({"column": name, "from": ref.type, "to": cur.type})
        nulls[name] = _null_drift(ref, cur)
        kind = column_kind(name, ref, cur, config)
        test = config.tests.get(name, "auto")
        parts: dict[str, Outcome] = {}
        outcome: Outcome | None
        if kind == "text":
            outcome = None
            parts, body = _text_column(ref, cur, config)
        elif kind == "numeric":
            outcome, body = _numeric_column(ref, cur, test, config)
        elif kind == "categorical":
            outcome, body = _categorical_column(ref, cur, test, config)
        else:
            outcome = Outcome(verdict=NOT_TESTED, reason="almost every value is different (an identifier?); name it in "
                              "text_columns or give it a test to compare it")
            body = {"reference": ref.counts(), "current": cur.counts(), "histogram": None}
        columns.append(({"name": name, "kind": kind, "type": {"reference": ref.type, "current": cur.type}, **body},
                        outcome, parts))

    _settle([o for _, outcome, parts in columns for o in (outcome, *parts.values()) if o is not None]
            + list(nulls.values()), config.alpha)

    out_columns: list[dict[str, Any]] = []
    text_out: dict[str, Any] = {}
    outliers_out: dict[str, Any] = {}
    for body, outcome, parts in columns:
        name = body["name"]
        if (found := body.pop("outliers", None)) is not None:
            outliers_out[name] = found
        if outcome is None:
            verdict = _overall([o.verdict for o in parts.values()])
            changed = [d for d, o in parts.items() if o.verdict == DRIFT]
            outcome = Outcome(
                test="text", verdict=verdict,
                reason="changed: " + ", ".join(changed) if changed
                else next((o.reason for o in parts.values() if o.verdict == verdict), None),
            )
            text_out[name] = {"descriptors": {d: o.out() for d, o in parts.items()}}
        out_columns.append({**body, **outcome.out()})

    null_drifts = sum(o.verdict == DRIFT for o in nulls.values())
    summary = {
        **tally(out_columns),
        "quality_issues": len(missing) + len(extra) + len(type_changes) + null_drifts,
        "rows": {side: {"sampled": t.rows, "total": t.total_rows}
                 for side, t in (("reference", reference), ("current", current))},
    }
    result = {
        "columns": out_columns,
        "text": text_out,
        "quality": {
            "nulls": {name: o.out() for name, o in nulls.items()},
            "schema": {"missing": missing, "extra": extra, "type_changes": type_changes},
            "outliers": outliers_out,
        },
        "warnings": warnings,
    }
    return summary, result
