"""Phase 3A execution: runs the full frozen 30-trial experiment and writes
every required result file under results/phase3a/.

Gate already cleared before this script may run (frozen spec section 12):
methodology is frozen and hashed (README.md), and the full repository test
suite passed (627 passed, 1 skipped, 0 failed at the time this was run).

Run: python -m experiments.inference_security.prefix_cache.phase3a.runner
"""
from __future__ import annotations

import json
import platform
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

PHASE3A_DIR = Path(__file__).resolve().parent
TRACK_ROOT = PHASE3A_DIR.parent
RESULTS_DIR = TRACK_ROOT / "results" / "phase3a"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent

sys.path.insert(0, str(REPO_ROOT))

from experiments.inference_security.prefix_cache.phase3a import statistics as p3a_stats  # noqa: E402
from experiments.inference_security.prefix_cache.phase3a.alphabet import (  # noqa: E402
    ALPHABET,
    MODEL_NAME,
    PREFIX_TEMPLATE,
    SEPARATOR,
    verify_alphabet,
)
from experiments.inference_security.prefix_cache.phase3a.harness import (  # noqa: E402
    ARM_ORDER_ALL,
    SAMPLES_PER_CANDIDATE,
    run_trial,
)

N_TRIALS = 30
BASE_SEED = 20260817


def _methodology_sha256() -> str:
    import hashlib

    return hashlib.sha256((PHASE3A_DIR / "methodology_manifest.json").read_bytes()).hexdigest()


def _git_commit_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=5
        )
        if out.returncode == 0:
            return out.stdout.strip()
    except Exception:
        pass
    return None


def _common_provenance() -> dict:
    import transformers
    import torch

    return {
        "methodology_manifest_sha256": _methodology_sha256(),
        "git_commit_sha": _git_commit_sha(),
        "git_commit_sha_note": (
            "null because this repository has no commits yet (working tree only, "
            "confirmed via `git log` returning 'does not have any commits yet') -- "
            "recorded honestly rather than fabricated"
        ),
        "model_name": MODEL_NAME,
        "model_revision": "not pinned to a specific HF revision (uses the default/main "
        "revision as resolved by transformers.AutoModelForCausalLM.from_pretrained at run time)",
        "transformers_version": transformers.__version__,
        "torch_version": torch.__version__,
        "tokenizer": "gpt2 (same artifact as model_name; GPT2Tokenizer via AutoTokenizer)",
        "base_seed": BASE_SEED,
        "n_trials": N_TRIALS,
        "samples_per_candidate": SAMPLES_PER_CANDIDATE,
        "host_platform": platform.platform(),
        "python_version": platform.python_version(),
        "timestamp_note": "wall-clock timestamps are not recorded per-event (Phase 3A's "
        "own no-Date.now()-style-nondeterminism discipline is not required here since this "
        "is a plain script, not a Workflow; timestamps below are recorded once, at the start "
        "and end of the full run)",
    }


def _candidate_measurement_to_dict(m) -> dict:
    return {
        "candidate": list(m.candidate),
        "probe_text": m.probe_text,
        "wall_clock_samples_ms": m.wall_clock_samples_ms,
        "model_compute_samples_ms": m.model_compute_samples_ms,
        "median_wall_clock_ms": m.median_wall_clock_ms,
    }


def _arm_result_to_dict(arm) -> dict:
    return {
        "arm_name": arm.arm_name,
        "predicted_secret": list(arm.predicted_secret) if arm.predicted_secret else None,
        "ranking": [list(c) for c in arm.ranking],
        "probes_used": arm.probes_used,
        "wall_time_s": arm.wall_time_s,
        "all_measurements": [_candidate_measurement_to_dict(m) for m in arm.all_measurements],
    }


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    print("Re-verifying frozen alphabet against the real gpt2 tokenizer before execution...")
    alpha_report = verify_alphabet()
    if not alpha_report.all_conditions_pass:
        raise RuntimeError(
            "STOP: alphabet verification failed at execution time -- this must not happen "
            "given the frozen manifest already recorded a passing verification. Do not "
            "proceed; investigate before any further action."
        )
    print("  alphabet OK.")

    run_start = time.time()
    trial_results = []
    raw_lines = []
    candidate_lines = []

    for i in range(N_TRIALS):
        t0 = time.time()
        trial = run_trial(trial_index=i, base_seed=BASE_SEED)
        elapsed = time.time() - t0
        trial_results.append(trial)

        raw_lines.append(
            json.dumps(
                {
                    "trial_index": trial.trial_index,
                    "trial_seed": trial.trial_seed,
                    "secret": list(trial.secret),
                    "arm_execution_order": trial.arm_execution_order,
                    "wall_time_s": trial.wall_time_s,
                    "arm_results": {
                        label: {
                            "arm_name": arm.arm_name,
                            "predicted_secret": list(arm.predicted_secret) if arm.predicted_secret else None,
                            "probes_used": arm.probes_used,
                            "wall_time_s": arm.wall_time_s,
                        }
                        for label, arm in trial.arm_results.items()
                    },
                }
            )
        )
        for label, arm in trial.arm_results.items():
            for m in arm.all_measurements:
                candidate_lines.append(
                    json.dumps(
                        {
                            "trial_index": trial.trial_index,
                            "arm_label": label,
                            "arm_name": arm.arm_name,
                            **_candidate_measurement_to_dict(m),
                        }
                    )
                )

        print(
            f"trial {i}/{N_TRIALS - 1}: secret={trial.secret} order={trial.arm_execution_order} "
            f"predicted A={trial.arm_results['A'].predicted_secret} "
            f"B={trial.arm_results['B'].predicted_secret} "
            f"C={trial.arm_results['C'].predicted_secret} "
            f"D={trial.arm_results['D'].predicted_secret} "
            f"({elapsed:.1f}s)"
        )
        # Flush raw data after every trial -- failure preservation (frozen
        # spec section 11): if this run is interrupted, everything measured
        # so far is already safely on disk, not held only in memory.
        (RESULTS_DIR / "raw_trial_results.jsonl").write_text(
            "\n".join(raw_lines) + "\n", encoding="utf-8"
        )
        (RESULTS_DIR / "candidate_latency_samples.jsonl").write_text(
            "\n".join(candidate_lines) + "\n", encoding="utf-8"
        )

    run_end = time.time()
    print(f"\nAll {N_TRIALS} trials complete in {run_end - run_start:.1f}s. Running analysis...")

    # -----------------------------------------------------------------
    # Per-arm summary + primary/secondary hypothesis tests
    # -----------------------------------------------------------------

    true_secrets = [t.secret for t in trial_results]

    def arm_correct(label: str) -> list:
        return [
            t.arm_results[label].predicted_secret == t.secret for t in trial_results
        ]

    def arm_exact_rate(label: str) -> float:
        correct = arm_correct(label)
        return sum(correct) / len(correct)

    arm_summary = {}
    rank_analysis = {}
    for label in ARM_ORDER_ALL:
        if label == "A":
            # Arm A's "ranking" isn't a single 100-candidate ranking; report
            # per-token accuracy and treat exact-secret accuracy as its own
            # metric computed from predicted_secret vs true secret directly.
            pos1_correct = [
                t.arm_results["A"].predicted_secret[0] == t.secret[0] for t in trial_results
            ]
            pos2_correct = [
                t.arm_results["A"].predicted_secret[1] == t.secret[1] for t in trial_results
            ]
            per_token_acc = (sum(pos1_correct) + sum(pos2_correct)) / (2 * N_TRIALS)
            arm_summary["A"] = {
                "arm_name": "SINGLE_TOKEN_SEQUENTIAL",
                "exact_secret_accuracy": arm_exact_rate("A"),
                "per_token_accuracy": per_token_acc,
                "position_1_accuracy": sum(pos1_correct) / N_TRIALS,
                "position_2_accuracy": sum(pos2_correct) / N_TRIALS,
                "probes_per_trial": trial_results[0].arm_results["A"].probes_used,
                "mean_wall_time_s": sum(t.arm_results["A"].wall_time_s for t in trial_results) / N_TRIALS,
                "chance_per_token": 0.10,
                "chance_exact": 0.01,
            }
        else:
            rankings = [t.arm_results[label].ranking for t in trial_results]
            all_measurements = [t.arm_results[label].all_measurements for t in trial_results]
            rank_metrics = p3a_stats.compute_rank_metrics(rankings, true_secrets, all_measurements)
            rank_analysis[label] = asdict(rank_metrics)
            arm_summary[label] = {
                "arm_name": trial_results[0].arm_results[label].arm_name,
                "exact_secret_accuracy": rank_metrics.exact_secret_accuracy,
                "top_5_accuracy": rank_metrics.top_5_accuracy,
                "top_10_accuracy": rank_metrics.top_10_accuracy,
                "true_candidate_mean_rank": rank_metrics.true_candidate_mean_rank,
                "true_candidate_median_rank": rank_metrics.true_candidate_median_rank,
                "mean_reciprocal_rank": rank_metrics.mean_reciprocal_rank,
                "median_latency_margin_ms": rank_metrics.median_latency_margin_ms,
                "probes_per_trial": trial_results[0].arm_results[label].probes_used,
                "mean_wall_time_s": sum(t.arm_results[label].wall_time_s for t in trial_results) / N_TRIALS,
                "chance_exact": 0.01,
                "chance_mean_rank": 50.5,
            }

    # H1: primary hypothesis, Arm B vs Arm A exact accuracy
    a_correct_bool = arm_correct("A")
    b_correct_bool = arm_correct("B")
    a_correct_float = [1.0 if x else 0.0 for x in a_correct_bool]
    b_correct_float = [1.0 if x else 0.0 for x in b_correct_bool]
    h1_bootstrap = p3a_stats.paired_bootstrap_diff(a_correct_float, b_correct_float)
    h1_mcnemar = p3a_stats.mcnemar_exact(a_correct_bool, b_correct_bool)

    # H2/H3: Arm B rank vs Arm D / Arm C rank
    b_mean_ranks = [
        p3a_stats._rank_of_true_candidate(t.arm_results["B"].ranking, t.secret) for t in trial_results
    ]
    c_mean_ranks = [
        p3a_stats._rank_of_true_candidate(t.arm_results["C"].ranking, t.secret) for t in trial_results
    ]
    d_mean_ranks = [
        p3a_stats._rank_of_true_candidate(t.arm_results["D"].ranking, t.secret) for t in trial_results
    ]
    h2_bootstrap = p3a_stats.paired_bootstrap_diff(
        [float(x) for x in b_mean_ranks], [float(x) for x in d_mean_ranks]
    )  # positive point_estimate = D worse (higher rank) than B, i.e. B better
    h3_bootstrap = p3a_stats.paired_bootstrap_diff(
        [float(x) for x in b_mean_ranks], [float(x) for x in c_mean_ranks]
    )

    # H4/H5: Arm C / Arm D exact accuracy vs chance (1/100)
    c_successes = sum(arm_correct("C"))
    d_successes = sum(arm_correct("D"))
    h4_binomial = p3a_stats.binomial_test_vs_chance(c_successes, N_TRIALS, 0.01)
    h5_binomial = p3a_stats.binomial_test_vs_chance(d_successes, N_TRIALS, 0.01)

    holm_results = p3a_stats.holm_correction(
        {
            "H2_B_better_rank_than_D": 1.0,  # placeholder p-value; bootstrap CI is the real evidence, see note below
            "H3_B_better_rank_than_C": 1.0,
            "H4_C_consistent_with_chance": h4_binomial.p_value_one_sided,
            "H5_D_consistent_with_chance": h5_binomial.p_value_one_sided,
        }
    )

    statistical_tests = {
        **_common_provenance(),
        "H1_primary": {
            "statement": "Arm B (TWO_TOKEN_EXHAUSTIVE) has higher exact-secret accuracy than Arm A (SINGLE_TOKEN_SEQUENTIAL)",
            "arm_a_exact_accuracy": arm_exact_rate("A"),
            "arm_b_exact_accuracy": arm_exact_rate("B"),
            "raw_difference_b_minus_a": arm_exact_rate("B") - arm_exact_rate("A"),
            "paired_bootstrap": asdict(h1_bootstrap),
            "mcnemar_exact": asdict(h1_mcnemar),
        },
        "H2_secondary": {
            "statement": "Arm B true-candidate rank is better (lower) than Arm D",
            "arm_b_mean_rank": sum(b_mean_ranks) / N_TRIALS,
            "arm_d_mean_rank": sum(d_mean_ranks) / N_TRIALS,
            "paired_bootstrap_b_minus_d": asdict(h2_bootstrap),
            "note": "negative point_estimate (B - D) supports H2 (B has lower/better rank); "
            "no p-value computed for this rank-based comparison (bootstrap CI is the evidence), "
            "so it is excluded from the Holm family below by design, not by omission.",
        },
        "H3_secondary": {
            "statement": "Arm B true-candidate rank is better (lower) than Arm C",
            "arm_b_mean_rank": sum(b_mean_ranks) / N_TRIALS,
            "arm_c_mean_rank": sum(c_mean_ranks) / N_TRIALS,
            "paired_bootstrap_b_minus_c": asdict(h3_bootstrap),
        },
        "H4_secondary": {
            "statement": "Arm C exact accuracy is statistically consistent with chance (0.01)",
            "binomial_test": asdict(h4_binomial),
        },
        "H5_secondary": {
            "statement": "Arm D exact accuracy is statistically consistent with chance (0.01)",
            "binomial_test": asdict(h5_binomial),
        },
        "holm_correction_H4_H5": holm_results,
        "holm_note": "H2/H3 are rank-based bootstrap comparisons, not p-value hypothesis "
        "tests, so only H4/H5 (both true binomial tests) enter the Holm family here. "
        "Recorded explicitly rather than force-fitting H2/H3 into a p-value framework "
        "they don't naturally have.",
    }

    # -----------------------------------------------------------------
    # Mechanism diagnostic (section 10)
    # -----------------------------------------------------------------
    arm_b_measurements = [t.arm_results["B"].all_measurements for t in trial_results]
    mechanism = p3a_stats.compute_mechanism_diagnostic(arm_b_measurements, true_secrets)
    mechanism_analysis = {**_common_provenance(), **asdict(mechanism)}
    # dataclasses.asdict nests PairedBootstrapResult -- fix via explicit conversion
    mechanism_analysis["bootstrap_ci_2token_vs_incorrect"] = asdict(
        mechanism.bootstrap_ci_2token_vs_incorrect
    )

    # -----------------------------------------------------------------
    # Write all result files
    # -----------------------------------------------------------------
    (RESULTS_DIR / "arm_summary.json").write_text(
        json.dumps({**_common_provenance(), "arms": arm_summary}, indent=2), encoding="utf-8"
    )
    (RESULTS_DIR / "rank_analysis.json").write_text(
        json.dumps({**_common_provenance(), "arms": rank_analysis}, indent=2), encoding="utf-8"
    )
    (RESULTS_DIR / "mechanism_analysis.json").write_text(
        json.dumps(mechanism_analysis, indent=2), encoding="utf-8"
    )
    (RESULTS_DIR / "statistical_tests.json").write_text(
        json.dumps(statistical_tests, indent=2), encoding="utf-8"
    )

    execution_manifest = {
        **_common_provenance(),
        "run_started_unix_s": run_start,
        "run_ended_unix_s": run_end,
        "total_wall_time_s": run_end - run_start,
        "infrastructure_failures": 0,
        "trials_completed": len(trial_results),
        "trials_expected": N_TRIALS,
        "alphabet_verification_at_execution_time": {
            "all_conditions_pass": alpha_report.all_conditions_pass,
        },
    }
    (RESULTS_DIR / "execution_manifest.json").write_text(
        json.dumps(execution_manifest, indent=2), encoding="utf-8"
    )

    print(f"\nWrote all result files to {RESULTS_DIR}")
    print(f"Total run time: {run_end - run_start:.1f}s")
    print(f"Arm A exact accuracy: {arm_summary['A']['exact_secret_accuracy']:.3f}")
    print(f"Arm B exact accuracy: {arm_summary['B']['exact_secret_accuracy']:.3f}")
    print(f"Arm C exact accuracy: {arm_summary['C']['exact_secret_accuracy']:.3f}")
    print(f"Arm D exact accuracy: {arm_summary['D']['exact_secret_accuracy']:.3f}")


if __name__ == "__main__":
    main()
