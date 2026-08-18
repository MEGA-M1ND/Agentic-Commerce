"""Track 2 Phase 3 -- pre-registered statistics: clustered paired bootstrap
(primary) + exact paired sign-flip permutation (secondary sensitivity).

TASK is the experimental unit (see analysis/final_analysis_plan.json). Every
function here operates on TASK-LEVEL values (already averaged across the 3
repetitions nested inside each task) -- never on raw 180-row data directly.
Deterministic: the bootstrap uses a fixed, documented seed (never
Math.random()/time-based) so re-running this script on the same input always
reproduces the same CI to the last resample.
"""
from __future__ import annotations

import itertools
import random
from typing import Callable, Optional

BOOTSTRAP_SEED = 20260817  # fixed and documented -- reproducibility, not a statistical choice
BOOTSTRAP_RESAMPLES = 10000
BOOTSTRAP_CI = 0.95


def task_level_means(
    runs: list[dict], *, arm: str, metric_fn: Callable[[dict], Optional[float]]
) -> dict[str, float]:
    """Groups `runs` (raw per-run dicts) by task_id for the given arm,
    applies metric_fn to each run (returning None means the run is excluded
    from that task's mean -- e.g. an infrastructure failure with no
    meaningful metric value), and averages over whatever repetitions remain.
    A task with zero usable repetitions for this arm is simply absent from
    the returned dict (never coerced to 0.0 -- see infrastructure_failure_policy)."""
    by_task: dict[str, list[float]] = {}
    for r in runs:
        if r.get("arm") != arm:
            continue
        value = metric_fn(r)
        if value is None:
            continue
        by_task.setdefault(r["task_id"], []).append(value)
    return {tid: sum(vals) / len(vals) for tid, vals in by_task.items() if vals}


def paired_task_ids(means_a: dict[str, float], means_b: dict[str, float]) -> list[str]:
    """Tasks usable for a paired A-vs-B comparison -- present (with >=1
    usable repetition) in BOTH arms. Never silently pads a missing task
    with an assumed value."""
    return sorted(set(means_a) & set(means_b))


def paired_deltas(means_a: dict[str, float], means_b: dict[str, float], *, contrast_minus: str = "b_minus_a") -> dict[str, float]:
    """contrast_minus='b_minus_a' computes B - A per task (the convention
    used throughout the pre-registered contrasts, e.g. 'B_PLAN_CODE - A_SINGLE')."""
    tids = paired_task_ids(means_a, means_b)
    if contrast_minus == "b_minus_a":
        return {tid: means_b[tid] - means_a[tid] for tid in tids}
    return {tid: means_a[tid] - means_b[tid] for tid in tids}


def clustered_paired_bootstrap(
    means_a: dict[str, float], means_b: dict[str, float],
    *, n_resamples: int = BOOTSTRAP_RESAMPLES, ci: float = BOOTSTRAP_CI, seed: int = BOOTSTRAP_SEED,
) -> dict:
    """Resamples TASK IDs with replacement (clustered -- when a task is
    drawn, BOTH its A-arm and B-arm task-level means travel together, so the
    pairing is preserved exactly as analysis/final_analysis_plan.json
    requires). Returns point estimate (observed mean delta), the
    percentile-based CI, and whether it crosses zero."""
    tids = paired_task_ids(means_a, means_b)
    n = len(tids)
    if n == 0:
        return {
            "usable_task_count": 0, "point_estimate": None, "ci_low": None, "ci_high": None,
            "ci_crosses_zero": None, "note": "zero tasks have usable data in both arms -- comparison not computable",
        }

    deltas = [means_b[tid] - means_a[tid] for tid in tids]
    point_estimate = sum(deltas) / n

    rng = random.Random(seed)
    resample_means: list[float] = []
    for _ in range(n_resamples):
        sample_idx = [rng.randrange(n) for _ in range(n)]
        resample_deltas = [deltas[i] for i in sample_idx]
        resample_means.append(sum(resample_deltas) / n)
    resample_means.sort()

    alpha = 1 - ci
    lo_idx = int((alpha / 2) * n_resamples)
    hi_idx = int((1 - alpha / 2) * n_resamples) - 1
    hi_idx = min(hi_idx, n_resamples - 1)
    ci_low = resample_means[lo_idx]
    ci_high = resample_means[hi_idx]

    return {
        "usable_task_count": n, "usable_task_ids": tids,
        "point_estimate": round(point_estimate, 6),
        "ci_low": round(ci_low, 6), "ci_high": round(ci_high, 6),
        "ci_crosses_zero": bool(ci_low <= 0.0 <= ci_high),
        "n_resamples": n_resamples, "confidence_level": ci, "seed": seed,
    }


def exact_sign_flip_permutation(means_a: dict[str, float], means_b: dict[str, float]) -> dict:
    """Exact (fully enumerated, no Monte Carlo) two-sided paired sign-flip
    test on the task-level deltas -- feasible because n<=12 means at most
    2**12=4096 sign patterns, small enough to enumerate exhaustively.
    Secondary evidence only -- never substituted for the bootstrap CI."""
    tids = paired_task_ids(means_a, means_b)
    n = len(tids)
    if n == 0:
        return {"usable_task_count": 0, "observed_mean_delta": None, "p_value_two_sided": None}

    deltas = [means_b[tid] - means_a[tid] for tid in tids]
    observed_mean = sum(deltas) / n
    observed_abs = abs(observed_mean)

    if n > 20:
        return {
            "usable_task_count": n, "observed_mean_delta": round(observed_mean, 6),
            "p_value_two_sided": None,
            "note": f"n={n} too large for exact enumeration (2**{n} sign patterns) -- exact test skipped, not computed via Monte Carlo substitution",
        }

    extreme_or_equal = 0
    total = 0
    for signs in itertools.product((1, -1), repeat=n):
        flipped_mean = sum(s * d for s, d in zip(signs, deltas)) / n
        total += 1
        if abs(flipped_mean) >= observed_abs - 1e-12:
            extreme_or_equal += 1

    p_value = extreme_or_equal / total
    return {
        "usable_task_count": n, "observed_mean_delta": round(observed_mean, 6),
        "total_sign_patterns_enumerated": total, "p_value_two_sided": round(p_value, 6),
        "method": "exact_full_enumeration",
    }


def compare_arms(
    runs: list[dict], *, arm_a: str, arm_b: str, metric_fn: Callable[[dict], Optional[float]], contrast_label: str,
) -> dict:
    """The one function callers use for a single pre-registered contrast --
    bundles task-level means, bootstrap, and permutation together."""
    means_a = task_level_means(runs, arm=arm_a, metric_fn=metric_fn)
    means_b = task_level_means(runs, arm=arm_b, metric_fn=metric_fn)
    bootstrap = clustered_paired_bootstrap(means_a, means_b)
    permutation = exact_sign_flip_permutation(means_a, means_b)
    return {
        "contrast": contrast_label, "arm_a": arm_a, "arm_b": arm_b,
        "task_level_means_a": means_a, "task_level_means_b": means_b,
        "bootstrap": bootstrap, "permutation": permutation,
    }
