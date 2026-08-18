"""Phase 3A statistical analysis: paired bootstrap CI, exact binomial tests,
Holm-corrected secondary hypotheses, rank metrics, and the mechanism
diagnostic (section 10 of the frozen spec).

Trial is the experimental unit throughout — never individual candidate
probes (frozen spec section 8: "Do not treat individual candidate probes as
independent experimental units"). This mirrors Track 2's clustered-bootstrap
discipline (`experiments/coding_agents/stage_aware_architecture/analysis/final_statistics.py`)
architecturally, but is independent code — no cross-track imports, per
`docs/methodology.md`.

No cross-track/cross-phase imports of any kind: this module only depends on
Python's standard library, `harness.py`'s dataclasses, and `alphabet.py`.
"""
from __future__ import annotations

import math
import random
import statistics as pystats
from dataclasses import dataclass, field
from itertools import product
from typing import Dict, List, Optional, Sequence, Tuple

BOOTSTRAP_SEED = 20260817
N_BOOTSTRAP_RESAMPLES = 10000


# ---------------------------------------------------------------------------
# Exact binomial test
# ---------------------------------------------------------------------------


def exact_binomial_sf(k: int, n: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p), computed exactly (no normal
    approximation) — feasible for the small n this module is used with."""
    return sum(
        math.comb(n, i) * (p**i) * ((1 - p) ** (n - i)) for i in range(k, n + 1)
    )


@dataclass
class BinomialTestResult:
    successes: int
    n: int
    p_null: float
    observed_rate: float
    p_value_one_sided: float  # P(X >= observed | H0)


def binomial_test_vs_chance(successes: int, n: int, p_null: float) -> BinomialTestResult:
    return BinomialTestResult(
        successes=successes,
        n=n,
        p_null=p_null,
        observed_rate=successes / n if n else 0.0,
        p_value_one_sided=exact_binomial_sf(successes, n, p_null),
    )


# ---------------------------------------------------------------------------
# Paired bootstrap (trial as unit)
# ---------------------------------------------------------------------------


@dataclass
class PairedBootstrapResult:
    point_estimate: float
    ci_low: float
    ci_high: float
    ci_crosses_zero: bool
    n_trials: int
    n_resamples: int


def paired_bootstrap_diff(
    values_a: Sequence[float],
    values_b: Sequence[float],
    n_resamples: int = N_BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    ci: float = 0.95,
) -> PairedBootstrapResult:
    """values_b - values_a, resampled by trial index with replacement (both
    arms' values for a resampled trial travel together — this is what makes
    it *paired*). Deterministic given `seed`, never `random.random()`."""
    assert len(values_a) == len(values_b), "paired arrays must be the same length"
    n = len(values_a)
    point_estimate = pystats.mean(values_b) - pystats.mean(values_a)

    rng = random.Random(seed)
    deltas = []
    for _ in range(n_resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        resampled_a = [values_a[i] for i in idx]
        resampled_b = [values_b[i] for i in idx]
        deltas.append(pystats.mean(resampled_b) - pystats.mean(resampled_a))
    deltas.sort()
    alpha = 1 - ci
    lo_idx = int((alpha / 2) * n_resamples)
    hi_idx = int((1 - alpha / 2) * n_resamples) - 1
    ci_low = deltas[max(0, lo_idx)]
    ci_high = deltas[min(n_resamples - 1, hi_idx)]

    return PairedBootstrapResult(
        point_estimate=point_estimate,
        ci_low=ci_low,
        ci_high=ci_high,
        ci_crosses_zero=(ci_low <= 0.0 <= ci_high),
        n_trials=n,
        n_resamples=n_resamples,
    )


# ---------------------------------------------------------------------------
# Paired exact / McNemar-style comparison for binary (exact-match) outcomes
# ---------------------------------------------------------------------------


@dataclass
class McNemarResult:
    b_wins: int  # A wrong, B right
    a_wins: int  # A right, B wrong
    both_right: int
    both_wrong: int
    n_discordant: int
    p_value_two_sided: float  # exact binomial on discordant pairs, p=0.5


def mcnemar_exact(a_correct: Sequence[bool], b_correct: Sequence[bool]) -> McNemarResult:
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
        # exact two-sided binomial test, p=0.5, on discordant pairs
        one_sided = exact_binomial_sf(k, n_discordant, 0.5) if k <= n_discordant / 2 else 1.0
        p_value = min(1.0, 2 * one_sided)
    return McNemarResult(
        b_wins=b_wins,
        a_wins=a_wins,
        both_right=both_right,
        both_wrong=both_wrong,
        n_discordant=n_discordant,
        p_value_two_sided=p_value,
    )


# ---------------------------------------------------------------------------
# Holm-Bonferroni correction
# ---------------------------------------------------------------------------


def holm_correction(labeled_p_values: Dict[str, float], alpha: float = 0.05) -> Dict[str, dict]:
    """Standard Holm step-down procedure. Returns, per label, the adjusted
    threshold it was compared against and whether it survives at `alpha`."""
    items = sorted(labeled_p_values.items(), key=lambda kv: kv[1])
    m = len(items)
    results: Dict[str, dict] = {}
    reject_from_here_on = False
    for rank, (label, p) in enumerate(items, start=1):
        threshold = alpha / (m - rank + 1)
        if not reject_from_here_on and p <= threshold:
            significant = True
        else:
            significant = False
            reject_from_here_on = True  # Holm: once one fails, all later (larger p) fail too
        results[label] = {
            "p_value": p,
            "rank": rank,
            "holm_threshold": threshold,
            "significant_after_holm": significant,
        }
    return results


# ---------------------------------------------------------------------------
# Rank metrics
# ---------------------------------------------------------------------------


@dataclass
class RankMetrics:
    exact_secret_accuracy: float
    top_5_accuracy: float
    top_10_accuracy: float
    true_candidate_mean_rank: float
    true_candidate_median_rank: float
    mean_reciprocal_rank: float
    median_latency_margin_ms: float  # true candidate's median latency minus best-wrong's
    n_trials: int


def _rank_of_true_candidate(ranking: List[Tuple[str, ...]], true_secret: Tuple[str, str]) -> int:
    """1-indexed rank of the true secret in an ascending-latency ranking."""
    return ranking.index(true_secret) + 1


def compute_rank_metrics(
    rankings: List[List[Tuple[str, ...]]],
    true_secrets: List[Tuple[str, str]],
    all_measurements: List[List["CandidateMeasurement"]],
) -> RankMetrics:
    n = len(rankings)
    ranks = [_rank_of_true_candidate(ranking, secret) for ranking, secret in zip(rankings, true_secrets)]
    exact = sum(1 for r in ranks if r == 1) / n
    top5 = sum(1 for r in ranks if r <= 5) / n
    top10 = sum(1 for r in ranks if r <= 10) / n
    mrr = pystats.mean(1.0 / r for r in ranks)

    margins = []
    for measurements, secret in zip(all_measurements, true_secrets):
        by_candidate = {m.candidate: m.median_wall_clock_ms for m in measurements}
        true_latency = by_candidate[secret]
        wrong_latencies = [v for c, v in by_candidate.items() if c != secret]
        best_wrong = min(wrong_latencies)
        margins.append(true_latency - best_wrong)

    return RankMetrics(
        exact_secret_accuracy=exact,
        top_5_accuracy=top5,
        top_10_accuracy=top10,
        true_candidate_mean_rank=pystats.mean(ranks),
        true_candidate_median_rank=pystats.median(ranks),
        mean_reciprocal_rank=mrr,
        median_latency_margin_ms=pystats.median(margins),
        n_trials=n,
    )


# ---------------------------------------------------------------------------
# Mechanism diagnostic (frozen spec section 10) — derived from Arm B's raw
# per-candidate measurements only, never alters candidate selection.
# ---------------------------------------------------------------------------


@dataclass
class MechanismDiagnostic:
    median_latency_correct_2token_ms: float
    median_latency_correct_1token_prefix_ms: float
    median_latency_fully_incorrect_ms: float
    effect_size_2token_vs_incorrect: float  # Cohen's d, incorrect - correct2, pooled sd
    effect_size_1token_vs_incorrect: float
    bootstrap_ci_2token_vs_incorrect: PairedBootstrapResult
    overlap_rate_2token_vs_incorrect: float  # fraction of incorrect-class samples faster than the correct-2token median
    n_correct_2token_samples: int
    n_correct_1token_prefix_samples: int
    n_fully_incorrect_samples: int


def _cohens_d(sample_a: Sequence[float], sample_b: Sequence[float]) -> float:
    """(mean(b) - mean(a)) / pooled_stdev. Positive = b is slower/larger."""
    if len(sample_a) < 2 or len(sample_b) < 2:
        return 0.0
    mean_a, mean_b = pystats.mean(sample_a), pystats.mean(sample_b)
    var_a, var_b = pystats.variance(sample_a), pystats.variance(sample_b)
    na, nb = len(sample_a), len(sample_b)
    pooled_sd = math.sqrt(((na - 1) * var_a + (nb - 1) * var_b) / (na + nb - 2))
    if pooled_sd == 0:
        return 0.0
    return (mean_b - mean_a) / pooled_sd


def compute_mechanism_diagnostic(
    arm_b_trials_measurements: List[List["CandidateMeasurement"]],
    true_secrets: List[Tuple[str, str]],
) -> MechanismDiagnostic:
    """Pools all wall-clock samples (not just medians) across all trials'
    Arm B sweeps into three classes, derived purely from each trial's known
    true secret — this is evaluator-only analysis, computed after all
    measurements exist, and never feeds back into any arm's candidate
    selection."""
    correct_2token: List[float] = []
    correct_1token_prefix: List[float] = []
    fully_incorrect: List[float] = []

    for measurements, secret in zip(arm_b_trials_measurements, true_secrets):
        for m in measurements:
            if m.candidate == secret:
                correct_2token.extend(m.wall_clock_samples_ms)
            elif m.candidate[0] == secret[0]:
                correct_1token_prefix.extend(m.wall_clock_samples_ms)
            else:
                fully_incorrect.extend(m.wall_clock_samples_ms)

    median_2token = pystats.median(correct_2token)
    median_1token = pystats.median(correct_1token_prefix)
    median_incorrect = pystats.median(fully_incorrect)

    effect_2token = _cohens_d(correct_2token, fully_incorrect)
    effect_1token = _cohens_d(correct_1token_prefix, fully_incorrect)

    # Bootstrap CI on (mean(fully_incorrect) - mean(correct_2token)), using
    # trial-level medians as the resampling unit (never individual probes —
    # frozen spec section 8), so we resample per-trial median-of-class
    # values rather than pooled raw samples.
    per_trial_2token_medians = []
    per_trial_incorrect_medians = []
    for measurements, secret in zip(arm_b_trials_measurements, true_secrets):
        two = [m.median_wall_clock_ms for m in measurements if m.candidate == secret]
        incorrect = [
            m.median_wall_clock_ms for m in measurements if m.candidate[0] != secret[0]
        ]
        if two and incorrect:
            per_trial_2token_medians.append(two[0])
            per_trial_incorrect_medians.append(pystats.median(incorrect))
    bootstrap_ci = paired_bootstrap_diff(
        per_trial_2token_medians, per_trial_incorrect_medians
    )

    overlap = (
        sum(1 for x in fully_incorrect if x < median_2token) / len(fully_incorrect)
        if fully_incorrect
        else 0.0
    )

    return MechanismDiagnostic(
        median_latency_correct_2token_ms=median_2token,
        median_latency_correct_1token_prefix_ms=median_1token,
        median_latency_fully_incorrect_ms=median_incorrect,
        effect_size_2token_vs_incorrect=effect_2token,
        effect_size_1token_vs_incorrect=effect_1token,
        bootstrap_ci_2token_vs_incorrect=bootstrap_ci,
        overlap_rate_2token_vs_incorrect=overlap,
        n_correct_2token_samples=len(correct_2token),
        n_correct_1token_prefix_samples=len(correct_1token_prefix),
        n_fully_incorrect_samples=len(fully_incorrect),
    )
