"""D1 (ciclo 11): each drift statistic against `scipy.stats` or a value worked out by hand."""

from __future__ import annotations

import math

import numpy as np
import pytest

from matrix_server.drift import stats
from matrix_server.drift import text as descriptors

scipy_stats = pytest.importorskip("scipy.stats")  # the `vectors-engines` extra; the server itself does without it

SIZES = [(5, 7), (30, 30), (30, 97), (100, 100), (400, 250), (1000, 1000), (1500, 40)]


@pytest.fixture
def rng():
    return np.random.default_rng(7)


@pytest.mark.parametrize(("n", "m"), SIZES)
@pytest.mark.parametrize("shift", [0.0, 0.2, 1.5])
def test_ks_matches_scipy_exact(rng, n, m, shift):
    a, b = rng.normal(size=n), rng.normal(shift, size=m)
    want = scipy_stats.ks_2samp(a, b, method="exact")
    d, p = stats.ks_test(a, b)
    assert d == pytest.approx(want.statistic, abs=1e-12)
    assert p == pytest.approx(want.pvalue, rel=1e-6, abs=1e-13)


def test_ks_with_ties_matches_scipy(rng):
    a, b = rng.integers(0, 6, 200).astype(float), rng.integers(0, 7, 150).astype(float)
    want = scipy_stats.ks_2samp(a, b, method="exact")
    assert stats.ks_test(a, b) == (pytest.approx(want.statistic), pytest.approx(want.pvalue, rel=1e-6))


def test_ks_by_hand():
    # {1,2} against {3,4}: D = 1; 2 of the 6 interleavings (aabb, bbaa) reach it.
    assert stats.ks_test(np.array([1.0, 2.0]), np.array([3.0, 4.0])) == (1.0, pytest.approx(1 / 3))
    same = np.arange(50.0)
    assert stats.ks_test(same, same) == (0.0, 1.0)


def test_ks_large_samples_use_the_limiting_distribution(rng):
    a, b = rng.normal(size=20_000), rng.normal(0.02, size=15_000)
    d, p = stats.ks_test(a, b)
    root = math.sqrt(20_000 * 15_000 / 35_000)
    assert d == pytest.approx(scipy_stats.ks_2samp(a, b, method="asymp").statistic)
    assert p == pytest.approx(scipy_stats.kstwobign.sf(root * d), rel=1e-9)
    assert p == pytest.approx(scipy_stats.ks_2samp(a, b, method="asymp").pvalue, rel=0.03)


def test_ks_is_continuous_where_it_skips_the_path_count(rng):
    a, b = rng.normal(size=5000), rng.normal(3, size=5000)
    assert stats.ks_test(a, b)[1] < 1e-30


@pytest.mark.parametrize("x", [0.05, 0.3, 0.7, 0.99, 1.0, 1.01, 1.36, 2.5, 5.0])
def test_kolmogorov_sf_matches_scipy(x):
    assert stats.kolmogorov_sf(x) == pytest.approx(scipy_stats.kstwobign.sf(x), rel=1e-9, abs=1e-14)


@pytest.mark.parametrize(("n", "m"), SIZES)
def test_wasserstein_matches_scipy(rng, n, m):
    a, b = rng.lognormal(size=n), rng.lognormal(0.3, size=m)
    assert stats.wasserstein(a, b) == pytest.approx(scipy_stats.wasserstein_distance(a, b), rel=1e-12)


def test_wasserstein_by_hand():
    assert stats.wasserstein(np.array([0.0, 1.0, 3.0]), np.array([5.0, 6.0, 8.0])) == pytest.approx(5.0)


@pytest.mark.parametrize(("n", "m"), [(200, 200), (1000, 3000)])
def test_wasserstein_noise_is_what_unchanged_data_gives(rng, n, m):
    seen = [stats.wasserstein(rng.normal(size=n), rng.normal(size=m)) for _ in range(300)]
    assert stats.wasserstein_noise(rng.normal(size=n), m) == pytest.approx(np.mean(seen), rel=0.15)


def test_psi_and_kl_match_scipy_entropy(rng):
    a, b = rng.normal(size=2000), rng.normal(0.5, 1.3, size=3000)
    edges = stats.reference_bins(a)
    assert len(edges) == 9
    r, c = stats.bin_counts(a, edges), stats.bin_counts(b, edges)
    assert (r.sum(), c.sum()) == (2000, 3000)
    assert r.tolist() == [200] * 10  # deciles of the reference
    p, q = c / c.sum(), r / r.sum()
    assert stats.kl_divergence(r, c) == pytest.approx(scipy_stats.entropy(p, q))
    assert stats.psi(r, c) == pytest.approx(scipy_stats.entropy(p, q) + scipy_stats.entropy(q, p))


def test_psi_and_kl_by_hand():
    r, c = np.array([50, 50]), np.array([25, 75])
    assert stats.psi(r, c) == pytest.approx(0.25 * math.log(3))
    assert stats.kl_divergence(r, c) == pytest.approx(0.25 * math.log(0.5) + 0.75 * math.log(1.5))
    assert stats.psi(r, r) == 0
    # An empty bin counts as EPSILON (0.0001) of the sample, so the value is finite.
    e = 1e-4 / (1 + 1e-4)
    f = 1 - e
    assert stats.psi(np.array([100, 0]), np.array([0, 100])) == pytest.approx(2 * (f - e) * math.log(f / e))


def test_bins_of_a_reference_with_few_values_see_new_values():
    edges = stats.reference_bins(np.array([5.0] * 40))
    assert stats.bin_counts(np.array([5.0, 5.0, 4.9, 5.1]), edges).tolist() == [1, 2, 1]
    edges = stats.reference_bins(np.array([0.0, 1.0] * 20))
    assert stats.bin_counts(np.array([-1.0, 0.0, 0.5, 1.0, 2.0]), edges).tolist() == [1, 1, 2, 1]


def test_psi_noise_is_what_unchanged_data_gives(rng):
    values = []
    for _ in range(300):
        a, b = rng.normal(size=500), rng.normal(size=700)
        edges = stats.reference_bins(a)
        values.append(stats.psi(stats.bin_counts(a, edges), stats.bin_counts(b, edges)))
    assert stats.psi_noise(10, 500, 700) == pytest.approx(np.mean(values), rel=0.15)


@pytest.mark.parametrize("dof", [1, 2, 3, 9, 49])
@pytest.mark.parametrize("x", [0.0, 0.01, 0.5, 3.84, 20.0, 60.0, 400.0])
def test_chi2_sf_matches_scipy(x, dof):
    assert stats.chi2_sf(x, dof) == pytest.approx(scipy_stats.chi2.sf(x, dof), rel=1e-9, abs=1e-14)


@pytest.mark.parametrize("k", [2, 3, 8, 30])
def test_chi2_matches_scipy(rng, k):
    a, b = rng.integers(20, 200, k), rng.integers(20, 200, k)
    want = scipy_stats.chi2_contingency(np.array([a, b]), correction=False)
    statistic, p = stats.chi2_test(a, b)
    assert statistic == pytest.approx(want.statistic)
    assert p == pytest.approx(want.pvalue, rel=1e-8, abs=1e-14)


def test_chi2_by_hand():
    # Expected 25 and 25 in both columns: 4 * 10² / 25 = 16... with 15/35 against 35/15.
    statistic, _ = stats.chi2_test(np.array([15, 35]), np.array([35, 15]))
    assert statistic == pytest.approx(16.0)


def test_rare_categories_are_pooled():
    a, b = stats.pool_rare(np.array([80, 15, 3, 2]), np.array([78, 16, 2, 4]))
    assert (a.tolist(), b.tolist()) == ([80, 15, 5], [78, 16, 6])
    a, b = stats.pool_rare(np.array([80, 19, 1]), np.array([75, 24, 1]))  # the rare one alone stays under 5
    assert (a.tolist(), b.tolist()) == ([80, 20], [75, 25])
    a, b = stats.pool_rare(np.array([50, 50]), np.array([40, 60]))
    assert a.tolist() == [50, 50]


def test_adjusted_p_values_match_scipy(rng):
    p = rng.uniform(size=25) ** 3
    assert stats.adjust_p_values(p.tolist()) == pytest.approx(scipy_stats.false_discovery_control(p).tolist())
    assert stats.adjust_p_values([]) == []


# --- text -----------------------------------------------------------------------------------------


def test_readability_by_hand():
    # "O gato dorme." + "A casa caiu.": 6 words, 2 sentences, syllables (vowel groups) o|ga-to|dor-me|a|ca-sa|caiu = 9.
    assert descriptors.readability("O gato dorme. A casa caiu.") == pytest.approx(248.835 - 1.015 * 3 - 84.6 * 9 / 6)
    assert descriptors.readability("123 ... !!") is None
    easy = "O sol saiu. A lua foi. O rio vai."
    hard = "A institucionalização interdisciplinar pressupõe responsabilidades administrativas extraordinariamente complexas"
    assert descriptors.readability(easy) > descriptors.readability(hard)


def test_oov_ratio():
    vocab = descriptors.vocabulary(["O gato dorme", "a Casa"])
    assert vocab == {"o", "gato", "dorme", "a", "casa"}
    assert descriptors.oov_ratio("O GATO voou", vocab) == pytest.approx(1 / 3)
    assert descriptors.oov_ratio("42 !", vocab) is None


def test_forbidden_pattern_and_its_time_budget():
    assert descriptors.pattern_hits(["cpf 123", "nada", "CPF 9"], r"(?i)cpf \d+") == 2
    with pytest.raises(descriptors.PatternTimeout):
        descriptors.pattern_hits(["a" * 60 + "!"] * 50, r"(a|aa)+$", budget=0.5)
