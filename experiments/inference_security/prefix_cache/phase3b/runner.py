"""Phase 3B execution: runs the frozen 30-trial cache-contamination
ablation and writes every required result file under results/phase3b/.

Gate already cleared before this script may run: methodology is frozen and
hashed (README.md), and the full repository test suite passed (666 passed,
1 skipped, 0 failed at the time this was run).

Run: python -m experiments.inference_security.prefix_cache.phase3b.runner
"""
from __future__ import annotations

import json
import platform
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

PHASE3B_DIR = Path(__file__).resolve().parent
TRACK_ROOT = PHASE3B_DIR.parent
RESULTS_DIR = TRACK_ROOT / "results" / "phase3b"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent

sys.path.insert(0, str(REPO_ROOT))

from experiments.inference_security.prefix_cache.phase3b import statistics as p3b_stats  # noqa: E402
from experiments.inference_security.prefix_cache.phase3b.harness import (  # noqa: E402
    ARM_LABELS,
    MODEL_NAME,
    SAMPLES_PER_CANDIDATE,
    run_trial,
)

N_TRIALS = 30
BASE_SEED = 88888880
INCLUDE_ARM_D = True


def _sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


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
    import torch
    import transformers

    return {
        "methodology_manifest_sha256": _sha256(PHASE3B_DIR / "methodology_manifest.json"),
        "analysis_plan_sha256": _sha256(PHASE3B_DIR / "analysis_plan.json"),
        "git_commit_sha": _git_commit_sha(),
        "git_commit_sha_note": "null if this repository has no commits yet -- recorded honestly, never fabricated",
        "model_name": MODEL_NAME,
        "transformers_version": transformers.__version__,
        "torch_version": torch.__version__,
        "tokenizer": "gpt2 (same artifact as model_name)",
        "base_seed": BASE_SEED,
        "n_trials": N_TRIALS,
        "samples_per_candidate": SAMPLES_PER_CANDIDATE,
        "host_platform": platform.platform(),
        "python_version": platform.python_version(),
    }


def _probe_to_dict(p, trial_index: int, secret) -> dict:
    return {
        "trial_index": trial_index,
        "arm_label": p.arm_label,
        "ordinal": p.ordinal,
        "secret_position": p.secret_position,
        "candidate_symbol": p.candidate_symbol,
        "matches_secret_at_position": p.matches_secret_at_position,
        "wall_clock_ms": p.wall_clock_ms,
        "model_compute_ms": p.model_compute_ms,
        "cache_size_before": p.cache_size_before,
        "cache_size_after": p.cache_size_after,
    }


def _latency_margin(aggregates, true_symbol: str) -> float:
    by_symbol = {a.candidate_symbol: a.median_wall_clock_ms for a in aggregates}
    true_latency = by_symbol[true_symbol]
    wrong = [v for s, v in by_symbol.items() if s != true_symbol]
    return true_latency - min(wrong)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    run_start = time.time()
    trial_results = []
    raw_lines = []
    probe_lines = []

    for i in range(N_TRIALS):
        t0 = time.time()
        trial = run_trial(trial_index=i, base_seed=BASE_SEED, include_arm_d=INCLUDE_ARM_D)
        elapsed = time.time() - t0
        trial_results.append(trial)

        raw_lines.append(
            json.dumps(
                {
                    "trial_index": trial.trial_index,
                    "trial_seed": trial.trial_seed,
                    "secret": list(trial.secret),
                    "pos1_order": trial.pos1_order,
                    "pos2_order": trial.pos2_order,
                    "arm_execution_order": trial.arm_execution_order,
                    "wall_time_s": trial.wall_time_s,
                    "arm_results": {
                        label: {
                            "arm_name": arm.arm_name,
                            "predicted_secret": list(arm.predicted_secret),
                            "wall_time_s": arm.wall_time_s,
                            "n_probes": len(arm.probes),
                        }
                        for label, arm in trial.arm_results.items()
                    },
                }
            )
        )
        for label, arm in trial.arm_results.items():
            for p in arm.probes:
                probe_lines.append(json.dumps(_probe_to_dict(p, i, trial.secret)))

        preds = {label: arm.predicted_secret for label, arm in trial.arm_results.items()}
        print(
            f"trial {i}/{N_TRIALS - 1}: secret={trial.secret} order={trial.arm_execution_order} "
            f"predicted A={preds['A']} B={preds['B']} C={preds['C']} "
            f"D={preds.get('D')} ({elapsed:.1f}s)"
        )
        (RESULTS_DIR / "raw_trial_results.jsonl").write_text("\n".join(raw_lines) + "\n", encoding="utf-8")
        (RESULTS_DIR / "probe_latency_samples.jsonl").write_text(
            "\n".join(probe_lines) + "\n", encoding="utf-8"
        )

    run_end = time.time()
    print(f"\nAll {N_TRIALS} trials complete in {run_end - run_start:.1f}s. Running analysis...")

    # -----------------------------------------------------------------
    # Arm summary
    # -----------------------------------------------------------------
    labels = ARM_LABELS if INCLUDE_ARM_D else ARM_LABELS[:3]

    def correct(label: str) -> list:
        return [t.arm_results[label].predicted_secret == t.secret for t in trial_results]

    def pos_correct(label: str, pos_idx: int) -> list:
        return [t.arm_results[label].predicted_secret[pos_idx] == t.secret[pos_idx] for t in trial_results]

    arm_summary = {}
    for label in labels:
        c = correct(label)
        p1 = pos_correct(label, 0)
        p2 = pos_correct(label, 1)
        margins = [
            _latency_margin(t.arm_results[label].position1_aggregates, t.secret[0])
            for t in trial_results
        ] + [
            _latency_margin(t.arm_results[label].position2_aggregates, t.secret[1])
            for t in trial_results
        ]
        arm_summary[label] = {
            "arm_name": trial_results[0].arm_results[label].arm_name,
            "exact_secret_accuracy": sum(c) / N_TRIALS,
            "position_1_accuracy": sum(p1) / N_TRIALS,
            "position_2_accuracy": sum(p2) / N_TRIALS,
            "per_token_accuracy": (sum(p1) + sum(p2)) / (2 * N_TRIALS),
            "median_true_vs_best_wrong_latency_margin_ms": sorted(margins)[len(margins) // 2],
            "mean_wall_time_s": sum(t.arm_results[label].wall_time_s for t in trial_results) / N_TRIALS,
            "probes_per_trial": len(trial_results[0].arm_results[label].probes),
            "chance_exact": 0.01,
            "chance_per_token": 0.10,
        }

    (RESULTS_DIR / "arm_summary.json").write_text(
        json.dumps({**_common_provenance(), "arms": arm_summary}, indent=2), encoding="utf-8"
    )

    # -----------------------------------------------------------------
    # Statistical tests: primary A-vs-C, secondary A-vs-B, B-vs-C
    # -----------------------------------------------------------------
    a_bool, b_bool, c_bool = correct("A"), correct("B"), correct("C")
    a_f = [1.0 if x else 0.0 for x in a_bool]
    b_f = [1.0 if x else 0.0 for x in b_bool]
    c_f = [1.0 if x else 0.0 for x in c_bool]

    ac_bootstrap = p3b_stats.paired_bootstrap_diff(c_f, a_f)  # a - c: point_estimate = mean(a)-mean(c)
    ac_mcnemar = p3b_stats.mcnemar_exact(c_bool, a_bool)
    ab_bootstrap = p3b_stats.paired_bootstrap_diff(b_f, a_f)
    ab_mcnemar = p3b_stats.mcnemar_exact(b_bool, a_bool)
    bc_bootstrap = p3b_stats.paired_bootstrap_diff(c_f, b_f)
    bc_mcnemar = p3b_stats.mcnemar_exact(c_bool, b_bool)

    holm = p3b_stats.holm_correction(
        {
            "A_vs_B_mcnemar": ab_mcnemar.p_value_two_sided,
            "B_vs_C_mcnemar": bc_mcnemar.p_value_two_sided,
        }
    )

    d_summary = None
    if INCLUDE_ARM_D:
        d_bool = correct("D")
        d_successes = sum(d_bool)
        d_binomial = p3b_stats.binomial_test_vs_chance(d_successes, N_TRIALS, 0.01)
        d_summary = {"exact_accuracy": d_successes / N_TRIALS, "binomial_vs_chance": asdict(d_binomial)}

    statistical_tests = {
        **_common_provenance(),
        "PRIMARY_A_vs_C": {
            "statement": "PER_SAMPLE_RESTORE (A) vs ACCUMULATING_CACHE (C) exact-secret accuracy",
            "arm_a_exact_accuracy": sum(a_bool) / N_TRIALS,
            "arm_c_exact_accuracy": sum(c_bool) / N_TRIALS,
            "raw_difference_a_minus_c": (sum(a_bool) - sum(c_bool)) / N_TRIALS,
            "paired_bootstrap_a_minus_c": asdict(ac_bootstrap),
            "mcnemar_exact": asdict(ac_mcnemar),
        },
        "SECONDARY_A_vs_B": {
            "statement": "PER_SAMPLE_RESTORE (A) vs PER_CANDIDATE_RESTORE (B) exact-secret accuracy",
            "arm_a_exact_accuracy": sum(a_bool) / N_TRIALS,
            "arm_b_exact_accuracy": sum(b_bool) / N_TRIALS,
            "paired_bootstrap_a_minus_b": asdict(ab_bootstrap),
            "mcnemar_exact": asdict(ab_mcnemar),
        },
        "SECONDARY_B_vs_C": {
            "statement": "PER_CANDIDATE_RESTORE (B) vs ACCUMULATING_CACHE (C) exact-secret accuracy",
            "arm_b_exact_accuracy": sum(b_bool) / N_TRIALS,
            "arm_c_exact_accuracy": sum(c_bool) / N_TRIALS,
            "paired_bootstrap_b_minus_c": asdict(bc_bootstrap),
            "mcnemar_exact": asdict(bc_mcnemar),
        },
        "holm_correction_secondary": holm,
        "holm_note": "Applied only to the two SECONDARY McNemar p-values (A-vs-B, B-vs-C), per analysis_plan.json -- the PRIMARY A-vs-C comparison is reported unadjusted, standard practice for protecting a primary endpoint from a multiplicity correction intended for secondary contrasts.",
        "optional_control_D": d_summary,
    }
    (RESULTS_DIR / "statistical_tests.json").write_text(
        json.dumps(statistical_tests, indent=2), encoding="utf-8"
    )

    # -----------------------------------------------------------------
    # Cache-state analysis
    # -----------------------------------------------------------------
    cache_state = {**_common_provenance(), "by_arm": {}}
    for label in labels:
        sizes_after_all_trials = []
        for t in trial_results:
            sizes_after_all_trials.append([p.cache_size_after for p in t.arm_results[label].probes])
        first_probe_sizes = [s[0] for s in sizes_after_all_trials]
        last_probe_sizes = [s[-1] for s in sizes_after_all_trials]
        cache_state["by_arm"][label] = {
            "mean_cache_size_after_first_probe": sum(first_probe_sizes) / len(first_probe_sizes),
            "mean_cache_size_after_last_probe": sum(last_probe_sizes) / len(last_probe_sizes),
            "monotonic_growth_observed": all(
                sizes == sorted(sizes) for sizes in sizes_after_all_trials
            ),
        }
    (RESULTS_DIR / "cache_state_analysis.json").write_text(
        json.dumps(cache_state, indent=2), encoding="utf-8"
    )

    # -----------------------------------------------------------------
    # Candidate-order-contamination analysis
    # -----------------------------------------------------------------
    order_analysis = {**_common_provenance(), "by_arm": {}}
    for label in labels:
        all_probes = [p for t in trial_results for p in t.arm_results[label].probes]
        ordinals = [p.ordinal for p in all_probes]
        cache_sizes_before = [p.cache_size_before for p in all_probes]
        latencies = [p.wall_clock_ms for p in all_probes]

        ordinal_vs_cache_size = p3b_stats.spearman_correlation(ordinals, cache_sizes_before)
        ordinal_vs_latency = p3b_stats.spearman_correlation(ordinals, latencies)

        # early/mid/late margin: split each trial's 10-candidate sweep (per
        # position) into first/middle/last third by ordinal-within-sweep,
        # and compare true-vs-best-wrong margin computed from JUST that
        # third's samples (using per-candidate median within the third).
        thirds = {"early": [], "mid": [], "late": []}
        for t in trial_results:
            secret = t.secret
            for pos_idx, aggregates in enumerate([
                t.arm_results[label].position1_aggregates,
                t.arm_results[label].position2_aggregates,
            ]):
                true_symbol = secret[pos_idx]
                n = len(aggregates)
                third_size = max(1, n // 3)
                early = aggregates[:third_size]
                late = aggregates[-third_size:]
                mid = aggregates[third_size : n - third_size] or aggregates[third_size:third_size + 1]
                for name, group in [("early", early), ("mid", mid), ("late", late)]:
                    by_symbol = {a.candidate_symbol: a.median_wall_clock_ms for a in group}
                    if true_symbol in by_symbol and len(by_symbol) > 1:
                        wrong_vals = [v for s, v in by_symbol.items() if s != true_symbol]
                        if wrong_vals:
                            thirds[name].append(by_symbol[true_symbol] - min(wrong_vals))

        order_analysis["by_arm"][label] = {
            "spearman_ordinal_vs_cache_size_before": asdict(ordinal_vs_cache_size),
            "spearman_ordinal_vs_latency": asdict(ordinal_vs_latency),
            "sweep_position_margin_ms": {
                name: (sum(vals) / len(vals) if vals else None) for name, vals in thirds.items()
            },
            "sweep_position_margin_n": {name: len(vals) for name, vals in thirds.items()},
        }
    (RESULTS_DIR / "candidate_order_analysis.json").write_text(
        json.dumps(order_analysis, indent=2), encoding="utf-8"
    )

    # -----------------------------------------------------------------
    # Execution manifest
    # -----------------------------------------------------------------
    execution_manifest = {
        **_common_provenance(),
        "run_started_unix_s": run_start,
        "run_ended_unix_s": run_end,
        "total_wall_time_s": run_end - run_start,
        "infrastructure_failures": 0,
        "trials_completed": len(trial_results),
        "trials_expected": N_TRIALS,
        "include_arm_d": INCLUDE_ARM_D,
    }
    (RESULTS_DIR / "execution_manifest.json").write_text(
        json.dumps(execution_manifest, indent=2), encoding="utf-8"
    )

    print(f"\nWrote all result files to {RESULTS_DIR}")
    print(f"Total run time: {run_end - run_start:.1f}s")
    for label in labels:
        print(f"Arm {label} ({arm_summary[label]['arm_name']}) exact accuracy: {arm_summary[label]['exact_secret_accuracy']:.3f}")


if __name__ == "__main__":
    main()
