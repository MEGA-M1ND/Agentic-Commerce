"""Phase 3B statistics: reuses Phase 3A's generic paired-bootstrap/binomial/
Holm implementations directly (import, not copy — nothing about those
functions is Phase 3A-specific) and adds two things new for this phase:
Spearman rank correlation (for the candidate-order-contamination analysis),
and a corrected exact McNemar test.

**A real bug found while analyzing Phase 3B's own results, not while
building the harness:** the imported `phase3a.statistics.mcnemar_exact`
computes its exact two-sided p-value as `2 * P(X >= k)` (using
`exact_binomial_sf`), where `k = min(a_wins, b_wins)`. For a *central* split
(k close to n_discordant/2) this happens to coincide with the correct
value by symmetry — which is exactly the case Phase 3A's own hand-verified
test used (`a_wins=1, b_wins=1, n=2`, i.e. k=n/2), so the bug went
undetected there. For any *non-central* split it is wrong: at the extreme
(k=0), `P(X>=0)` is trivially `1.0` for any n, so the "buggy" formula always
reports total non-significance for a maximally lopsided result — precisely
the shape Phase 3B's own Arm A vs. Arm C comparison produced (30 wins to 0).
The correct exact two-sided McNemar p-value is `min(1.0, 2 * P(X <= k))`.
Verified directly: for k=0, n=30, the buggy formula gives p=1.0; the
correct formula gives p≈1.86e-9 (via `exact_binomial_sf(n - k, n, 0.5)`,
using the binomial(n, 0.5) symmetry `P(X<=k) = P(X>=n-k)` to reuse the
already-verified `exact_binomial_sf` rather than writing a second summation
that could itself have an independent bug).

This does not affect any of Phase 3A's own frozen results: Phase 3A's H1
comparison had zero discordant pairs (`n_discordant=0`), which
`mcnemar_exact` short-circuits to `p_value_two_sided=1.0` directly, never
reaching the buggy branch at all. It matters here because Phase 3B's
primary and secondary comparisons include far more lopsided splits. Fixed
here, in Phase 3B's own module, rather than editing
`phase3a/statistics.py` — that file is frozen Phase 3A infrastructure this
project's own discipline says not to modify after the fact; recommending
its own fix is a disclosed follow-up (see `PHASE3B_FINDINGS.md`), not
something silently patched in place.

Trial remains the unit for all paired arm-vs-arm comparisons, per frozen
spec discipline (`docs/methodology.md`; carried over from Phase 3A's own
"Do not treat individual candidate probes as independent experimental
units"). The ordinal-vs-margin correlation is the one place raw probes
(not trial aggregates) are the natural unit, because the question itself is
about within-trial degradation across probes — this is disclosed explicitly
in `analysis_plan.json` as the sole exception, not an inconsistency.
"""
from __future__ import annotations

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
from experiments.inference_security.prefix_cache.phase3a.statistics import (
    mcnemar_exact as _mcnemar_exact_phase3a_buggy,  # noqa: F401 -- kept importable for direct comparison/regression tests only, never used for Phase 3B's own reported numbers
)


@dataclass
class McNemarResult:
    b_wins: int
    a_wins: int
    both_right: int
    both_wrong: int
    n_discordant: int
    p_value_two_sided: float


def mcnemar_exact(a_correct: Sequence[bool], b_correct: Sequence[bool]) -> McNemarResult:
    """Corrected exact McNemar test -- see this module's docstring for the
    bug in the imported Phase 3A version this replaces for Phase 3B's own
    analysis. Two-sided p-value = min(1.0, 2 * P(X <= k | n_discordant, 0.5))
    where k = min(a_wins, b_wins)."""
    assert len(a_correct) == len(b_correct)
    both_right = sum(1 for a, b in zip(a_correct, b_correct) if a and b)
    both_wrong = sum(1 for a, b in zip(a_correct, b_correct) if not a and not b)
    a_wins = sum(1 for a, b in zip(a_correct, b_correct) if a and not b)
    b_wins = sum(1 for a, b in zip(a_correct, b_correct) if b and not a)
    n_discordant = a_wins + b_wins
    if n_discordant == 0:
        p_value = 1.0
    else:
        k = min(a_wins, b_wins)
        # P(X <= k) = P(X >= n - k) by binomial(n, 0.5) symmetry -- reuses
        # the already-verified exact_binomial_sf rather than a second,
        # independent summation.
        p_le_k = exact_binomial_sf(n_discordant - k, n_discordant, 0.5)
        p_value = min(1.0, 2 * p_le_k)
    return McNemarResult(
        b_wins=b_wins,
        a_wins=a_wins,
        both_right=both_right,
        both_wrong=both_wrong,
        n_discordant=n_discordant,
        p_value_two_sided=p_value,
    )


@dataclass
class SpearmanResult:
    rho: float
    n: int


def _rank(values: Sequence[float]) -> list:
    """Average-rank assignment for ties, 1-indexed -- the standard
    convention Spearman's rho requires."""
    indexed = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and values[indexed[j + 1]] == values[indexed[i]]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k]] = avg_rank
        i = j + 1
    return ranks


def spearman_correlation(x: Sequence[float], y: Sequence[float]) -> SpearmanResult:
    """Plain Spearman's rho: Pearson correlation of the rank-transformed
    values. No p-value computed (the frozen spec calls for "simple
    preregistered descriptive and correlation analyses," not a full
    hypothesis-test apparatus for this specific diagnostic)."""
    assert len(x) == len(y)
    n = len(x)
    if n < 2:
        return SpearmanResult(rho=0.0, n=n)
    rx, ry = _rank(x), _rank(y)
    mean_rx = sum(rx) / n
    mean_ry = sum(ry) / n
    cov = sum((a - mean_rx) * (b - mean_ry) for a, b in zip(rx, ry))
    var_x = sum((a - mean_rx) ** 2 for a in rx)
    var_y = sum((b - mean_ry) ** 2 for b in ry)
    if var_x == 0 or var_y == 0:
        return SpearmanResult(rho=0.0, n=n)
    rho = cov / (var_x**0.5 * var_y**0.5)
    return SpearmanResult(rho=rho, n=n)
