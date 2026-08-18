"""Phase 3C statistics: reuses Phase 3B's *corrected* McNemar implementation
directly (import, not copy, and specifically NOT Phase 3A's buggy version —
see phase3b/statistics.py's module docstring for the P(X>=k) vs P(X<=k) bug
this deliberately avoids re-entering). Also reuses the generic paired-
bootstrap/binomial/Holm functions Phase 3A originally defined (those were
never buggy — only the McNemar function was) and Phase 3B's Spearman
correlation.

Adds one new thing for this phase: Cohen's d for the mechanism diagnostic
(is the correct-candidate-vs-wrong-candidate timing separation still large
under an anchored probe, the way it was — trivially, degenerately — under
Phase 3B's bare probes?).

Primary endpoint for this phase is per-token accuracy, not exact-secret
accuracy (per the frozen spec: exact-match floors too quickly to be
informative, as both Phase 2 and Phase 3B already demonstrated). Two
different units are used for two different tests, deliberately, per the
frozen spec's own suggested approach:
- paired bootstrap operates on TRIAL-level per-token accuracy (0, 0.5, or 1
  per trial: fraction of the 2 secret positions correctly recovered) --
  trial remains the unit, per this project's standing discipline.
- exact McNemar operates on PAIRED TOKEN outcomes (60 observations: 30
  trials x 2 positions each) -- the frozen spec's own explicit suggestion
  ("exact McNemar on paired token outcomes"), disclosed here as a
  deliberate exception to trial-as-unit, not an inconsistency with it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from experiments.inference_security.prefix_cache.phase3a.statistics import (  # noqa: F401
    BinomialTestResult,
    PairedBootstrapResult,
    binomial_test_vs_chance,
    exact_binomial_sf,
    holm_correction,
    paired_bootstrap_diff,
)
from experiments.inference_security.prefix_cache.phase3b.statistics import (  # noqa: F401
    McNemarResult,
    mcnemar_exact,
    spearman_correlation,
)


@dataclass
class CohensD:
    d: float
    mean_a: float
    mean_b: float
    n_a: int
    n_b: int


def cohens_d(sample_a: Sequence[float], sample_b: Sequence[float]) -> CohensD:
    """(mean(b) - mean(a)) / pooled_stdev. Positive = b is slower/larger.
    Same formula Phase 2's mechanism diagnostic used
    (results/PHASE2_NOISE_FLOOR_INVESTIGATION.md), reimplemented here (not
    imported) since it was never factored into a shared module at the time."""
    na, nb = len(sample_a), len(sample_b)
    if na < 2 or nb < 2:
        return CohensD(d=0.0, mean_a=0.0, mean_b=0.0, n_a=na, n_b=nb)
    mean_a = sum(sample_a) / na
    mean_b = sum(sample_b) / nb
    var_a = sum((x - mean_a) ** 2 for x in sample_a) / (na - 1)
    var_b = sum((x - mean_b) ** 2 for x in sample_b) / (nb - 1)
    pooled_sd = math.sqrt(((na - 1) * var_a + (nb - 1) * var_b) / (na + nb - 2))
    if pooled_sd == 0:
        return CohensD(d=0.0, mean_a=mean_a, mean_b=mean_b, n_a=na, n_b=nb)
    return CohensD(d=(mean_b - mean_a) / pooled_sd, mean_a=mean_a, mean_b=mean_b, n_a=na, n_b=nb)


def overlap_rate(sample_a_faster_class: Sequence[float], sample_b_slower_class: Sequence[float]) -> float:
    """Fraction of sample_b (expected slower) that is actually faster than
    the median of sample_a (expected faster) -- 0.0 means perfect
    separation, matching the metric Phase 2's mechanism diagnostic used."""
    if not sample_a_faster_class or not sample_b_slower_class:
        return 0.0
    median_a = sorted(sample_a_faster_class)[len(sample_a_faster_class) // 2]
    return sum(1 for x in sample_b_slower_class if x < median_a) / len(sample_b_slower_class)
