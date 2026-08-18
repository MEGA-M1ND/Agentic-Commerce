"""Phase 4 statistics: pure re-export chain (import, not copy). The
corrected McNemar test traces back to Phase 3B's fix, never Phase 3A's
buggy `P(X>=k)` version -- enforced by a dedicated regression test, as in
every phase since 3B. `binomial_test_vs_chance` (Phase 3A's own function)
is the "statistically distinguishable from the 10% chance baseline" test
this phase's defense-success interpretation requires."""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Sequence

from experiments.inference_security.prefix_cache.phase3a.statistics import (  # noqa: F401
    BinomialTestResult,
    binomial_test_vs_chance,
    exact_binomial_sf,
    holm_correction,
    paired_bootstrap_diff,
)
from experiments.inference_security.prefix_cache.phase3c.statistics import (  # noqa: F401
    CohensD,
    cohens_d,
    overlap_rate,
)
from experiments.inference_security.prefix_cache.phase3c_replication.statistics import (  # noqa: F401
    McNemarResult,
    mcnemar_exact,
)

UTILITY_BOOTSTRAP_SEED = 60606060
UTILITY_BOOTSTRAP_RESAMPLES = 10000


@dataclass
class UnpairedPercentileBootstrapResult:
    percentile: float
    point_estimate: float  # percentile(sample_b) - percentile(sample_a)
    ci_low: float
    ci_high: float
    ci_crosses_zero: bool
    n_a: int
    n_b: int
    n_resamples: int


def _percentile(sorted_values: Sequence[float], p: float) -> float:
    if not sorted_values:
        return 0.0
    n = len(sorted_values)
    idx = min(n - 1, max(0, int(round((p / 100.0) * (n - 1)))))
    return sorted_values[idx]


def unpaired_percentile_bootstrap(
    sample_a: Sequence[float],
    sample_b: Sequence[float],
    percentile: float = 50.0,
    n_resamples: int = UTILITY_BOOTSTRAP_RESAMPLES,
    seed: int = UTILITY_BOOTSTRAP_SEED,
    ci: float = 0.95,
) -> UnpairedPercentileBootstrapResult:
    """CI on percentile(sample_b) - percentile(sample_a), each resampled
    independently with replacement (unpaired -- utility latency samples
    from two different arms are not linked per-trial the way attack
    outcomes are). Deterministic given `seed`, never random.random()."""
    na, nb = len(sample_a), len(sample_b)
    point_estimate = _percentile(sorted(sample_b), percentile) - _percentile(sorted(sample_a), percentile)

    rng = random.Random(seed)
    deltas = []
    for _ in range(n_resamples):
        resample_a = sorted(sample_a[rng.randrange(na)] for _ in range(na))
        resample_b = sorted(sample_b[rng.randrange(nb)] for _ in range(nb))
        deltas.append(_percentile(resample_b, percentile) - _percentile(resample_a, percentile))
    deltas.sort()
    alpha = 1 - ci
    lo_idx = int((alpha / 2) * n_resamples)
    hi_idx = int((1 - alpha / 2) * n_resamples) - 1
    ci_low = deltas[max(0, lo_idx)]
    ci_high = deltas[min(n_resamples - 1, hi_idx)]

    return UnpairedPercentileBootstrapResult(
        percentile=percentile,
        point_estimate=point_estimate,
        ci_low=ci_low,
        ci_high=ci_high,
        ci_crosses_zero=(ci_low <= 0.0 <= ci_high),
        n_a=na,
        n_b=nb,
        n_resamples=n_resamples,
    )
