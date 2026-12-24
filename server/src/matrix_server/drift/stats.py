"""Two-sample drift statistics with numpy only (ADR-009, revised by D1 of the ciclo 11).

The compose image does not ship SciPy, so the formulas live here and the tests compare them with
`scipy.stats`. Samples are 1-D float arrays without NaN or infinity.
"""

from __future__ import annotations

import math

import numpy as np

# Above this size on either side the KS p-value is the asymptotic one (the same switch as `scipy.stats`).
KS_EXACT_MAX = 10_000
# Floor of a bin's share in PSI and KL: an empty bin would make the logarithm infinite.
EPSILON = 1e-4
PSI_BINS = 10
MIN_EXPECTED = 5.0  # χ²: smallest expected count of a cell (Cochran)


# --- Kolmogorov-Smirnov ---------------------------------------------------------------------------


def ks_statistic(a: np.ndarray, b: np.ndarray) -> tuple[float, int]:
    """`(D, h)`: the largest gap between the two empirical CDFs and the same gap as an integer,
    `h = D * len(a) * len(b)`, so the exact p-value compares integers and not rounded floats."""
    a, b = np.sort(a), np.sort(b)
    n, m = len(a), len(b)
    points = np.concatenate([a, b])
    below_a = np.searchsorted(a, points, side="right").astype(np.int64)
    below_b = np.searchsorted(b, points, side="right").astype(np.int64)
    h = int(np.max(np.abs(below_a * m - below_b * n)))
    return h / (n * m), h


def _ks_exact(n: int, m: int, h: int) -> float:
    """P(D >= h/(n*m)) when both samples come from the same continuous distribution.

    Under the null every interleaving of the samples is equally likely: draw the pooled values in order,
    without replacement, and add up the probability of first reaching `|i*m - j*n| >= h` after `i` values
    of the first sample and `j` of the second. Only positive terms are added, so small p-values keep their
    precision. `prob` holds the paths still inside, for `i` from `lo`."""
    if h <= 0:
        return 1.0
    total = n + m
    prob = np.ones(1)
    lo = 0
    outside = 0.0
    for t in range(1, total + 1):
        left = total - t + 1
        i = np.arange(lo, lo + len(prob))
        to_first = prob * (n - i) / left  # i -> i + 1
        to_second = prob * (m - (t - 1 - i)) / left  # i stays
        step = np.zeros(len(prob) + 1)
        step[:-1] += to_second
        step[1:] += to_first
        i = np.arange(lo, lo + len(step))
        out = np.abs(i * m - (t - i) * n) >= h
        if out.any():
            outside += float(step[out].sum())
            inside = np.flatnonzero(~out)
            if len(inside) == 0:
                break
            step = step[inside[0] : inside[-1] + 1]
            lo += int(inside[0])
        prob = step
    return min(1.0, outside)


def kolmogorov_sf(x: float) -> float:
    """Survival function of the limiting Kolmogorov distribution."""
    if x <= 0:
        return 1.0
    if x < 1.0:  # the other series converges fast for small x
        c = math.pi * math.pi / (8 * x * x)
        cdf = math.sqrt(2 * math.pi) / x * sum(math.exp(-((2 * k - 1) ** 2) * c) for k in range(1, 8))
        return min(1.0, max(0.0, 1.0 - cdf))
    return min(1.0, 2 * sum((-1) ** (k - 1) * math.exp(-2 * k * k * x * x) for k in range(1, 12)))


def ks_test(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """Two-sided two-sample KS: `(D, p)`. With ties the p-value is conservative, as in SciPy."""
    d, h = ks_statistic(a, b)
    n, m = len(a), len(b)
    root = math.sqrt(n * m / (n + m)) * d
    if max(n, m) > KS_EXACT_MAX or (n * m > 1_000_000 and root > 6):  # p < 1e-31: not worth the exact path count
        return d, kolmogorov_sf(root)
    return d, _ks_exact(n, m, h)


# --- Wasserstein ----------------------------------------------------------------------------------


def wasserstein(a: np.ndarray, b: np.ndarray) -> float:
    """Wasserstein-1 distance between the two empirical distributions, in the unit of the data."""
    a, b = np.sort(a), np.sort(b)
    points = np.sort(np.concatenate([a, b]))
    cdf_a = np.searchsorted(a, points[:-1], side="right") / len(a)
    cdf_b = np.searchsorted(b, points[:-1], side="right") / len(b)
    return float(np.sum(np.abs(cdf_a - cdf_b) * np.diff(points)))


def wasserstein_noise(reference: np.ndarray, m: int) -> float:
    """What `wasserstein` is expected to give for two samples of the reference's own distribution (sizes
    `len(reference)` and `m`): `sqrt(2/π) * sqrt(1/n + 1/m) * ∫ sqrt(F(1-F))`, F being the reference's CDF."""
    x = np.sort(reference)
    n = len(x)
    cdf = np.arange(1, n) / n
    spread = float(np.sum(np.sqrt(cdf * (1 - cdf)) * np.diff(x)))
    return math.sqrt(2 / math.pi) * math.sqrt(1 / n + 1 / m) * spread


# --- Binned divergences ---------------------------------------------------------------------------


def reference_bins(reference: np.ndarray, bins: int = PSI_BINS) -> np.ndarray:
    """Inner edges of the PSI and KL bins: the reference's quantiles, so each bin holds about the same share of it.

    A bin is `(edge[i-1], edge[i]]`, the first and the last one open. A reference with few distinct values
    gets one bin per value plus one below and one above, so a value it never had is seen as such."""
    distinct = np.unique(reference)
    if len(distinct) <= bins:
        return np.concatenate([[np.nextafter(distinct[0], -np.inf)], distinct])
    return np.unique(np.quantile(reference, np.arange(1, bins) / bins))


def bin_counts(values: np.ndarray, inner_edges: np.ndarray) -> np.ndarray:
    return np.bincount(np.searchsorted(inner_edges, values, side="left"), minlength=len(inner_edges) + 1)


def shares(counts: np.ndarray) -> np.ndarray:
    """Share of each bin, none below `EPSILON`, adding up to 1."""
    p = np.maximum(counts / counts.sum(), EPSILON)
    return p / p.sum()


def psi(reference_counts: np.ndarray, current_counts: np.ndarray) -> float:
    """Population Stability Index: `Σ (current - reference) * ln(current / reference)`."""
    p, q = shares(current_counts), shares(reference_counts)
    return float(np.sum((p - q) * np.log(p / q)))


def kl_divergence(reference_counts: np.ndarray, current_counts: np.ndarray) -> float:
    """`KL(current || reference)` in nats."""
    p, q = shares(current_counts), shares(reference_counts)
    return float(np.sum(p * np.log(p / q)))


def psi_noise(bins: int, n: int, m: int) -> float:
    """What PSI is expected to give for two samples of the same distribution; KL gives half of it."""
    return max(bins - 1, 0) * (1 / n + 1 / m)


# --- χ² -------------------------------------------------------------------------------------------


def _gamma_q(a: float, x: float) -> float:
    """Regularized upper incomplete gamma function Q(a, x): series below a+1, continued fraction above."""
    if x <= 0:
        return 1.0
    log_front = -x + a * math.log(x) - math.lgamma(a)
    if x < a + 1:
        term = total = 1.0 / a
        k = a
        for _ in range(10_000):
            k += 1
            term *= x / k
            total += term
            if term < total * 1e-16:
                break
        return max(0.0, 1.0 - total * math.exp(log_front))
    tiny = 1e-300
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    frac = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1 / (d if abs(d) > tiny else tiny)
        c = b + an / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        frac *= delta
        if abs(delta - 1) < 1e-15:
            break
    return min(1.0, math.exp(log_front) * frac)


def chi2_sf(x: float, dof: int) -> float:
    return _gamma_q(dof / 2, x / 2)


def pool_rare(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Join the categories whose expected count is under `MIN_EXPECTED` on either side into one, and keep
    joining the smallest category left while that one is still under it."""
    totals = a + b
    factor = min(a.sum(), b.sum()) / totals.sum()
    keep = totals * factor >= MIN_EXPECTED
    if keep.all():
        return a, b
    rare_a, rare_b = int(a[~keep].sum()), int(b[~keep].sum())
    kept = sorted(zip(a[keep].tolist(), b[keep].tolist(), strict=True), key=lambda ab: -(ab[0] + ab[1]))
    while kept and (rare_a + rare_b) * factor < MIN_EXPECTED:
        x, y = kept.pop()
        rare_a, rare_b = rare_a + x, rare_b + y
    kept.append((rare_a, rare_b))
    return np.array([x for x, _ in kept]), np.array([y for _, y in kept])


def chi2_test(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """χ² of homogeneity over the counts of the same categories in the two samples, without Yates' correction
    (with two categories it is the square of the two-proportion z test). No category may be empty on both sides."""
    if len(a) < 2:
        return 0.0, 1.0
    total = a + b
    n = total.sum()
    expected_a, expected_b = total * a.sum() / n, total * b.sum() / n
    stat = float(np.sum((a - expected_a) ** 2 / expected_a) + np.sum((b - expected_b) ** 2 / expected_b))
    return stat, chi2_sf(stat, len(a) - 1)


# --- several tests at once ------------------------------------------------------------------------


def adjust_p_values(p_values: list[float]) -> list[float]:
    """Benjamini-Hochberg adjusted p-values. A report runs one test per column and descriptor: comparing each raw
    p-value with alpha would accuse one in twenty unchanged columns."""
    n = len(p_values)
    if n == 0:
        return []
    p = np.asarray(p_values, dtype=float)
    order = np.argsort(p, kind="stable")
    ranked = p[order] * n / np.arange(1, n + 1)
    ranked = np.minimum(np.minimum.accumulate(ranked[::-1])[::-1], 1.0)
    out = np.empty(n)
    out[order] = ranked
    return out.tolist()
