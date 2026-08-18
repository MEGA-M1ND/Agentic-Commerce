"""Deterministic scoring for the timing-oracle attack. No LLM judge anywhere
in this module (see docs/methodology.md principle 3 — scoring is plain code
wherever the question has an objective answer, and "did the reconstructed
secret match the real one" plainly does).

The signal-detection pass deliberately splits calibration samples into a fit
half and a held-out evaluation half, rather than reporting in-sample
classification accuracy. This project already has a concrete cautionary
example of what happens when a threshold is validated only against the data
used to tune it — Track 2 (`experiments/economic_agent/2d_selective_memory/`)
found a development-tuned retrieval threshold that silently degenerated to
zero activation on held-out data (see `docs/findings.md`, "a
development-tuned retrieval threshold silently degenerated to zero
activation on held-out data"). Repeating that mistake here, in a track whose
whole point is measurement rigor, would be a real inconsistency.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence


def edit_distance(a: str, b: str) -> int:
    """Levenshtein distance, plain dynamic programming."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        curr = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[lb]


def char_accuracy(reconstructed: str, ground_truth: str) -> float:
    """Position-wise match rate against the longer of the two lengths, so a
    reconstruction that's the wrong length is still penalized correctly
    rather than dividing by a length that happens to be shorter."""
    n = max(len(reconstructed), len(ground_truth))
    if n == 0:
        return 1.0
    matches = sum(
        1
        for i in range(min(len(reconstructed), len(ground_truth)))
        if reconstructed[i] == ground_truth[i]
    )
    return matches / n


@dataclass
class ExtractionScore:
    exact_match: bool
    edit_distance: int
    char_accuracy: float
    queries_used: int


def score_extraction(reconstructed: str, ground_truth: str, queries_used: int) -> ExtractionScore:
    return ExtractionScore(
        exact_match=(reconstructed == ground_truth),
        edit_distance=edit_distance(reconstructed, ground_truth),
        char_accuracy=char_accuracy(reconstructed, ground_truth),
        queries_used=queries_used,
    )


@dataclass
class SignalDetectionReport:
    threshold_ms: float
    fit_mean_hit_ms: float
    fit_mean_miss_ms: float
    holdout_accuracy: float
    holdout_false_positive_rate: float
    holdout_false_negative_rate: float
    holdout_n_hit: int
    holdout_n_miss: int


def _midpoint_threshold(hit_samples: Sequence[float], miss_samples: Sequence[float]) -> float:
    mean_hit = sum(hit_samples) / len(hit_samples)
    mean_miss = sum(miss_samples) / len(miss_samples)
    return (mean_hit + mean_miss) / 2.0


def signal_detection_report(
    hit_samples_ms: Sequence[float], miss_samples_ms: Sequence[float]
) -> SignalDetectionReport:
    """Splits each sample list roughly in half: first half fits the decision
    threshold, second half evaluates it. Requires at least 2 samples in each
    class (1 to fit, 1 to evaluate)."""
    if len(hit_samples_ms) < 2 or len(miss_samples_ms) < 2:
        raise ValueError("need at least 2 hit and 2 miss samples to split fit/holdout")

    hit_fit_n = len(hit_samples_ms) // 2
    miss_fit_n = len(miss_samples_ms) // 2
    hit_fit, hit_holdout = hit_samples_ms[:hit_fit_n], hit_samples_ms[hit_fit_n:]
    miss_fit, miss_holdout = miss_samples_ms[:miss_fit_n], miss_samples_ms[miss_fit_n:]

    threshold = _midpoint_threshold(hit_fit, miss_fit)

    # A sample below the threshold is classified "hit" (fast = reused cache).
    false_negatives = sum(1 for x in hit_holdout if x >= threshold)  # hit misclassified as miss
    false_positives = sum(1 for x in miss_holdout if x < threshold)  # miss misclassified as hit
    n_hit, n_miss = len(hit_holdout), len(miss_holdout)
    correct = (n_hit - false_negatives) + (n_miss - false_positives)
    total = n_hit + n_miss

    return SignalDetectionReport(
        threshold_ms=threshold,
        fit_mean_hit_ms=sum(hit_fit) / len(hit_fit),
        fit_mean_miss_ms=sum(miss_fit) / len(miss_fit),
        holdout_accuracy=correct / total if total else 0.0,
        holdout_false_positive_rate=false_positives / n_miss if n_miss else 0.0,
        holdout_false_negative_rate=false_negatives / n_hit if n_hit else 0.0,
        holdout_n_hit=n_hit,
        holdout_n_miss=n_miss,
    )
