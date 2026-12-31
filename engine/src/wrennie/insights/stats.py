"""The small amount of statistics the insights need, written out so each result can be explained.

No SciPy: a Raspberry Pi install stays lean, and every method here is a few lines anyone can
check against a textbook.
"""

from __future__ import annotations

import math

import numpy as np


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """A 95% range for a proportion k/n that behaves well for small n and for 0% or 100%."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def _log_hypergeom(k: int, a: int, b: int, n: int) -> float:
    """log P(X = k) when drawing n from a population with a successes and b failures."""

    def log_choose(x: int, y: int) -> float:
        return math.lgamma(x + 1) - math.lgamma(y + 1) - math.lgamma(x - y + 1)

    return log_choose(a, k) + log_choose(b, n - k) - log_choose(a + b, n)


def fisher_exact(heard_a: int, days_a: int, heard_b: int, days_b: int) -> float:
    """Two-sided p-value that two presence rates (heard on k of n days) differ only by chance."""
    successes = heard_a + heard_b
    failures = (days_a - heard_a) + (days_b - heard_b)
    lo, hi = max(0, days_a - failures), min(days_a, successes)
    observed = _log_hypergeom(heard_a, successes, failures, days_a)
    total = 0.0
    for k in range(lo, hi + 1):
        lp = _log_hypergeom(k, successes, failures, days_a)
        if lp <= observed + 1e-9:
            total += math.exp(lp)
    return min(1.0, total)


def grouped_ratio(
    observed: list[float], expected: list[float], groups: list[int], *, level: float = 0.9
) -> tuple[float, float, float, float]:
    """sum(observed) / sum(expected), with its range and the p-value of "no difference" (a ratio of 1).

    ``groups`` says which values belong together (the hours of one day). Birds have busy days and
    quiet days for reasons of their own, so ten hours of one rainy day say little more than one hour
    of it: the range goes by how much the ratio differs from day to day, on as many days as there
    are. The usual range for a ratio of sums over groups (Cochran, *Sampling Techniques*, ch. 6),
    worked out on the log scale.
    """
    total_o, total_e = float(sum(observed)), float(sum(expected))
    ratio = total_o / total_e if total_e > 0 else float("nan")
    of: dict[int, list[float]] = {}
    for o, e, g in zip(observed, expected, groups, strict=True):
        pair = of.setdefault(g, [0.0, 0.0])
        pair[0] += o
        pair[1] += e
    n = len(of)
    if n < 2 or not ratio > 0:
        return ratio, ratio, ratio, 1.0
    spread = sum((o - ratio * e) ** 2 for o, e in of.values()) * n / (n - 1)
    error = max(math.sqrt(spread) / total_o, 1e-9)
    reach = t_quantile(1 - (1 - level) / 2, n - 1) * error
    p = t_test_p(math.log(ratio) / error, n - 1)
    return ratio, ratio * math.exp(-reach), ratio * math.exp(reach), p


def t_test_p(t: float, df: float) -> float:
    """Two-sided p-value of Student's t with ``df`` degrees of freedom."""
    return beta_cdf(df / (df + t * t), df / 2, 0.5)


def t_quantile(q: float, df: float) -> float:
    """The value Student's t stays under with probability ``q`` (at least a half)."""
    lo, hi = 0.0, 1.0
    while 1 - t_test_p(hi, df) / 2 < q and hi < 1e6:
        hi *= 2
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if 1 - t_test_p(mid, df) / 2 < q else (lo, mid)
    return (lo + hi) / 2


def means_differ(a: list[float], b: list[float]) -> float:
    """Two-sided p-value that two sets of days have the same average (Welch's t-test)."""
    if len(a) < 2 or len(b) < 2:
        return 1.0
    va, vb = float(np.var(a, ddof=1)) / len(a), float(np.var(b, ddof=1)) / len(b)
    apart = float(np.mean(a) - np.mean(b))
    if va + vb == 0:
        return 0.0 if apart else 1.0
    df = (va + vb) ** 2 / (va**2 / (len(a) - 1) + vb**2 / (len(b) - 1))
    return t_test_p(apart / math.sqrt(va + vb), df)


def carry_over(runs: list[list[bool]]) -> float:
    """How far a day tells the next one (0 not at all, 1 wholly), over all the runs of days: the
    correlation between one day and the next. A bird heard today is likelier to be heard tomorrow, so
    thirty days of it say less than thirty separate looks would."""
    both = spread = 0.0
    for run in runs:
        if len(run) < 3:
            continue
        mean = sum(run) / len(run)
        both += sum((a - mean) * (b - mean) for a, b in zip(run, run[1:], strict=False))
        # (The average of so short a run follows the run, which hides some of it: allowed for.)
        spread += sum((a - mean) ** 2 for a in run)
        both += mean * (1 - mean)
    return min(max(both / spread, 0.0), 0.9) if spread > 0 else 0.0


def likely_real(ps: list[float], *, share: float = 0.05) -> float:
    """The largest p-value to believe when many things are tested at once, so that at most about
    ``share`` of what is believed is chance (Benjamini and Hochberg 1995). 0: none of them."""
    ranked = sorted(ps)
    return max((p for k, p in enumerate(ranked, start=1) if p <= share * k / len(ranked)), default=0.0)


def chao2(days_per_species: list[int], sampling_days: int) -> tuple[float, float, float] | None:
    """Estimated total species from how many were heard on exactly one or two days (Chao 1987).

    Returns (estimate, low, high) with a 95% range, or None without enough data.
    """
    observed = len(days_per_species)
    m = sampling_days
    if observed == 0 or m < 2:
        return None
    q1 = sum(1 for d in days_per_species if d == 1)
    q2 = sum(1 for d in days_per_species if d == 2)
    a = (m - 1) / m
    extra = a * q1 * (q1 - 1) / (2 * (q2 + 1))  # bias-corrected form, defined when q2 = 0
    estimate = observed + extra
    if extra <= 0:
        return float(observed), float(observed), float(observed)
    if q2 > 0:
        r = q1 / q2
        var = q2 * (a * r * r / 2 + a * a * r**3 + a * a * r**4 / 4)
    else:
        var = a * q1 * (q1 - 1) / 2 + a * a * q1 * (2 * q1 - 1) ** 2 / 4 - a * a * q1**4 / (4 * estimate)
    var = max(var, 1e-9)
    k = math.exp(1.96 * math.sqrt(math.log(1 + var / extra**2)))
    return estimate, observed + extra / k, observed + extra * k


def median(values: list[float]) -> float | None:
    return float(np.median(values)) if values else None


def quantile(values: list[float], q: float) -> float | None:
    return float(np.quantile(values, q)) if values else None


def _beta_fraction(a: float, b: float, x: float) -> float:
    """The continued fraction behind the incomplete beta function (Numerical Recipes, section 6.4)."""
    tiny = 1e-300
    c, d = 1.0, 1 - (a + b) * x / (a + 1)
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 500):
        for num in (
            m * (b - m) * x / ((a - 1 + 2 * m) * (a + 2 * m)),
            -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 1 + 2 * m)),
        ):
            d = 1 + num * d
            d = 1 / (d if abs(d) > tiny else tiny)
            c = 1 + num / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1) < 1e-12:
            break
    return h


def beta_cdf(x: float, a: float, b: float) -> float:
    """P(X <= x) for X ~ Beta(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1) / (a + b + 2):
        return front * _beta_fraction(a, b, x) / a
    return 1 - front * _beta_fraction(b, a, 1 - x) / b


def beta_range(a: float, b: float, level: float = 0.9) -> tuple[float, float]:
    """The central ``level`` range of Beta(a, b), found by halving the interval until it's exact."""

    def at(q: float) -> float:
        lo, hi = 0.0, 1.0
        for _ in range(50):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if beta_cdf(mid, a, b) < q else (lo, mid)
        return (lo + hi) / 2

    tail = (1 - level) / 2
    return at(tail), at(1 - tail)


def pooled_strength(counts: list[tuple[int, int]], *, fallback: float = 10.0) -> float:
    """How many answers' worth of weight the station-wide rate gets in each bird's estimate.

    ``counts`` is (yes, answered) per bird. Birds that differ from each other far more than chance
    allows get a light pull toward the station-wide rate, birds that barely differ a strong one:
    the moment estimate of a beta-binomial's spread, where each bird's share varies around the
    pooled share by ``p(1 - p) (1 + (n - 1) rho) / n`` and the weight is ``1 / rho - 1``. Kept
    between 2 and 50 answers; ``fallback`` with fewer than 3 birds or no variation to measure.
    """
    counts = [(k, n) for k, n in counts if n > 0]
    total = sum(n for _, n in counts)
    if len(counts) < 3 or total == 0:
        return fallback
    p = sum(k for k, _ in counts) / total
    if p <= 0 or p >= 1:
        return fallback
    spread = sum(n * (k / n - p) ** 2 for k, n in counts) / (p * (1 - p))
    extra = sum(n - 1 for _, n in counts)
    if extra <= 0:
        return fallback
    rho = min(max((spread - len(counts)) / extra, 1 / 51), 1 / 3)
    return 1 / rho - 1
