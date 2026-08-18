"""Phase 4 execution: runs the frozen 30-trial 5-arm defense evaluation
against the credible attacker, plus the independent legitimate-workload
utility benchmark, and writes every required result file under
results/phase4/.

Gate cleared before this script may run: methodology frozen and hashed,
Phase 4 tests green, full repository test suite green.

Run: python -m experiments.inference_security.prefix_cache.phase4.runner
"""
from __future__ import annotations

import json
import platform
import statistics as pystats
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

PHASE4_DIR = Path(__file__).resolve().parent
TRACK_ROOT = PHASE4_DIR.parent
RESULTS_DIR = TRACK_ROOT / "results" / "phase4"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent

sys.path.insert(0, str(REPO_ROOT))

from experiments.inference_security.prefix_cache.phase4 import statistics as p4_stats  # noqa: E402
from experiments.inference_security.prefix_cache.phase4.harness import (  # noqa: E402
    DEFENSE_ARM_LABELS,
    DEFENSE_ARM_NAMES,
    run_trial,
)
from experiments.inference_security.prefix_cache.phase4.utility_benchmark import (  # noqa: E402
    run_isolation_cross_tenant_check,
    run_utility_baseline,
    run_utility_isolation,
    run_utility_noise,
)

N_TRIALS = 30
BASE_SEED = 60606060
NOISE_AMPLITUDES_MS = {"NL": 5.0, "NM": 15.0, "NH": 40.0}
UTILITY_SEED = 70707070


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
        "methodology_manifest_sha256": _sha256(PHASE4_DIR / "methodology_manifest.json"),
        "analysis_plan_sha256": _sha256(PHASE4_DIR / "analysis_plan.json"),
        "git_commit_sha": _git_commit_sha(),
        "git_commit_sha_note": "null if this repository has no commits yet -- recorded honestly, never fabricated",
        "model_name": "gpt2",
        "transformers_version": transformers.__version__,
        "torch_version": torch.__version__,
        "tokenizer": "gpt2",
        "base_seed": BASE_SEED,
        "n_trials": N_TRIALS,
        "host_platform": platform.platform(),
        "python_version": platform.python_version(),
    }


def _latency_margin(aggregates, true_symbol: str) -> float:
    by_symbol = {a.candidate_symbol: a.median_wall_clock_ms for a in aggregates}
    true_latency = by_symbol[true_symbol]
    wrong = [v for s, v in by_symbol.items() if s != true_symbol]
    return true_latency - min(wrong)


def _percentile(values, p):
    s = sorted(values)
    if not s:
        return 0.0
    idx = min(len(s) - 1, max(0, round((p / 100.0) * (len(s) - 1))))
    return s[idx]


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    # -----------------------------------------------------------------
    # Attack trials
    # -----------------------------------------------------------------
    run_start = time.time()
    trial_results = []
    raw_lines = []
    probe_lines = []

    for i in range(N_TRIALS):
        t0 = time.time()
        trial = run_trial(trial_index=i, base_seed=BASE_SEED, noise_amplitudes_ms=NOISE_AMPLITUDES_MS)
        elapsed = time.time() - t0
        trial_results.append(trial)

        raw_lines.append(
            json.dumps(
                {
                    "trial_index": trial.trial_index,
                    "secret": list(trial.secret),
                    "pos1_order": trial.pos1_order,
                    "pos2_order": trial.pos2_order,
                    "arm_execution_order": trial.arm_execution_order,
                    "wall_time_s": trial.wall_time_s,
                    "source_of_secret_and_orders": "freshly generated this phase, seed 'phase4-...' -- NOT reused from any prior phase",
                    "arm_results": {
                        label: {
                            "arm_name": arm.arm_name,
                            "predicted_secret": list(arm.predicted_secret),
                            "true_candidate_rank_pos1": arm.true_candidate_rank_pos1,
                            "true_candidate_rank_pos2": arm.true_candidate_rank_pos2,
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
                probe_lines.append(
                    json.dumps(
                        {
                            "trial_index": i,
                            "defense_arm": label,
                            "ordinal": p.ordinal,
                            "secret_position": p.secret_position,
                            "candidate_symbol": p.candidate_symbol,
                            "matches_secret_at_position": p.matches_secret_at_position,
                            "wall_clock_ms": p.wall_clock_ms,
                            "model_compute_ms": p.model_compute_ms,
                            "cache_size_before": p.cache_size_before,
                            "cache_size_after": p.cache_size_after,
                        }
                    )
                )

        preds = {label: arm.predicted_secret for label, arm in trial.arm_results.items()}
        print(
            f"trial {i}/{N_TRIALS - 1}: secret={trial.secret} order={trial.arm_execution_order} "
            f"A={preds['A']} ISO={preds['ISO']} NL={preds['NL']} NM={preds['NM']} NH={preds['NH']} "
            f"({elapsed:.1f}s)"
        )
        (RESULTS_DIR / "raw_attack_trials.jsonl").write_text("\n".join(raw_lines) + "\n", encoding="utf-8")
        (RESULTS_DIR / "probe_latency_samples.jsonl").write_text("\n".join(probe_lines) + "\n", encoding="utf-8")

    attack_run_end = time.time()
    print(f"\nAll {N_TRIALS} trials complete in {attack_run_end - run_start:.1f}s. Running security analysis...")

    labels = DEFENSE_ARM_LABELS

    def exact_correct(label: str) -> list:
        return [t.arm_results[label].predicted_secret == t.secret for t in trial_results]

    def pos_correct(label: str, pos_idx: int) -> list:
        return [t.arm_results[label].predicted_secret[pos_idx] == t.secret[pos_idx] for t in trial_results]

    def per_token_accuracy_per_trial(label: str) -> list:
        p1 = pos_correct(label, 0)
        p2 = pos_correct(label, 1)
        return [(a + b) / 2.0 for a, b in zip(p1, p2)]

    def token_bool(label: str) -> list:
        return pos_correct(label, 0) + pos_correct(label, 1)

    # -----------------------------------------------------------------
    # Per-arm summary
    # -----------------------------------------------------------------
    arm_summary = {}
    for label in labels:
        exact = exact_correct(label)
        p1 = pos_correct(label, 0)
        p2 = pos_correct(label, 1)
        per_token = per_token_accuracy_per_trial(label)
        margins = [
            _latency_margin(t.arm_results[label].position1_aggregates, t.secret[0]) for t in trial_results
        ] + [
            _latency_margin(t.arm_results[label].position2_aggregates, t.secret[1]) for t in trial_results
        ]
        ranks1 = [t.arm_results[label].true_candidate_rank_pos1 for t in trial_results]
        ranks2 = [t.arm_results[label].true_candidate_rank_pos2 for t in trial_results]
        tokens = token_bool(label)
        n_correct_tokens = sum(tokens)
        vs_chance = p4_stats.binomial_test_vs_chance(successes=n_correct_tokens, n=len(tokens), p_null=0.10)
        arm_summary[label] = {
            "arm_name": DEFENSE_ARM_NAMES[label],
            "exact_secret_accuracy": sum(exact) / N_TRIALS,
            "per_token_accuracy": sum(per_token) / N_TRIALS,
            "position_1_accuracy": sum(p1) / N_TRIALS,
            "position_2_accuracy": sum(p2) / N_TRIALS,
            "mean_true_candidate_rank_pos1": sum(ranks1) / N_TRIALS,
            "mean_true_candidate_rank_pos2": sum(ranks2) / N_TRIALS,
            "median_true_vs_best_wrong_latency_margin_ms": sorted(margins)[len(margins) // 2],
            "mean_wall_time_s": sum(t.arm_results[label].wall_time_s for t in trial_results) / N_TRIALS,
            "probes_per_trial": len(trial_results[0].arm_results[label].probes),
            "chance_exact": 0.01,
            "chance_per_token": 0.10,
            "binomial_test_vs_chance_token_level": asdict(vs_chance),
        }
    (RESULTS_DIR / "arm_summary.json").write_text(
        json.dumps({**_common_provenance(), "arms": arm_summary}, indent=2), encoding="utf-8"
    )

    # -----------------------------------------------------------------
    # Primary statistical tests: baseline vs each defense
    # -----------------------------------------------------------------
    a_per_token = per_token_accuracy_per_trial("A")
    a_exact = exact_correct("A")
    a_tokens = token_bool("A")

    primary_results = {}
    mcnemar_p_values = {}
    for label in ["ISO", "NL", "NM", "NH"]:
        d_per_token = per_token_accuracy_per_trial(label)
        d_exact = exact_correct(label)
        d_tokens = token_bool(label)

        bootstrap = p4_stats.paired_bootstrap_diff(a_per_token, d_per_token)  # mean(d)-mean(a)
        mcnemar = p4_stats.mcnemar_exact(a_tokens, d_tokens)  # b_wins = defense beats baseline
        exact_bootstrap = p4_stats.paired_bootstrap_diff(
            [1.0 if x else 0.0 for x in a_exact], [1.0 if x else 0.0 for x in d_exact]
        )
        exact_mcnemar = p4_stats.mcnemar_exact(a_exact, d_exact)

        d_ranks1 = [t.arm_results[label].true_candidate_rank_pos1 for t in trial_results]
        a_ranks1 = [t.arm_results["A"].true_candidate_rank_pos1 for t in trial_results]
        rank_bootstrap = p4_stats.paired_bootstrap_diff([float(x) for x in a_ranks1], [float(x) for x in d_ranks1])

        mcnemar_p_values[f"A_vs_{label}"] = mcnemar.p_value_two_sided
        primary_results[f"PRIMARY_A_vs_{label}"] = {
            "statement": f"SHARED_CACHE_BASELINE (A) vs {DEFENSE_ARM_NAMES[label]} ({label}), per-token accuracy",
            "arm_a_per_token_accuracy": sum(a_per_token) / N_TRIALS,
            "defense_per_token_accuracy": sum(d_per_token) / N_TRIALS,
            "paired_bootstrap_defense_minus_baseline": asdict(bootstrap),
            "paired_bootstrap_note": "paired_bootstrap_diff(values_a=a_per_token, values_b=defense_per_token) returns mean(defense)-mean(baseline); negative means the defense reduced accuracy",
            "mcnemar_exact_token_level_n60": asdict(mcnemar),
            "mcnemar_note": "mcnemar_exact(a_correct=a_tokens, b_correct=defense_tokens); b_wins means defense beats baseline on that token, a_wins means baseline beats defense",
            "SECONDARY_exact_secret": {
                "arm_a_exact_accuracy": sum(a_exact) / N_TRIALS,
                "defense_exact_accuracy": sum(d_exact) / N_TRIALS,
                "paired_bootstrap_defense_minus_baseline": asdict(exact_bootstrap),
                "mcnemar_exact": asdict(exact_mcnemar),
            },
            "SECONDARY_true_candidate_rank_position1": {
                "arm_a_mean_rank": sum(a_ranks1) / N_TRIALS,
                "defense_mean_rank": sum(d_ranks1) / N_TRIALS,
                "paired_bootstrap_baseline_minus_defense": asdict(rank_bootstrap),
            },
        }

    holm = p4_stats.holm_correction(mcnemar_p_values)
    statistical_tests = {**_common_provenance(), **primary_results, "holm_correction_primary_mcnemar": holm}
    (RESULTS_DIR / "statistical_tests.json").write_text(json.dumps(statistical_tests, indent=2), encoding="utf-8")

    # -----------------------------------------------------------------
    # Security diagnostics / mechanism analysis
    # -----------------------------------------------------------------
    security_analysis = {**_common_provenance(), "by_arm": {}}
    for label in labels:
        correct, incorrect = [], []
        for t in trial_results:
            for p in t.arm_results[label].probes:
                (correct if p.matches_secret_at_position else incorrect).append(p.model_compute_ms)
        d = p4_stats.cohens_d(incorrect, correct)
        overlap = p4_stats.overlap_rate(correct, incorrect)

        per_trial_correct_medians, per_trial_incorrect_medians = [], []
        for t in trial_results:
            c = [p.model_compute_ms for p in t.arm_results[label].probes if p.matches_secret_at_position]
            w = [p.model_compute_ms for p in t.arm_results[label].probes if not p.matches_secret_at_position]
            if c and w:
                per_trial_correct_medians.append(pystats.median(c))
                per_trial_incorrect_medians.append(pystats.median(w))
        gap_bootstrap = p4_stats.paired_bootstrap_diff(per_trial_incorrect_medians, per_trial_correct_medians)

        security_analysis["by_arm"][label] = {
            "n_correct_samples": len(correct),
            "n_incorrect_samples": len(incorrect),
            "median_correct_compute_ms": sorted(correct)[len(correct) // 2] if correct else None,
            "median_incorrect_compute_ms": sorted(incorrect)[len(incorrect) // 2] if incorrect else None,
            "cohens_d_incorrect_vs_correct": asdict(d),
            "overlap_rate_incorrect_faster_than_correct_median": overlap,
            "bootstrap_ci_gap_correct_minus_incorrect": asdict(gap_bootstrap),
        }

    isolation_check = run_isolation_cross_tenant_check(seed=UTILITY_SEED)
    security_analysis["isolation_mechanical_verification"] = asdict(isolation_check)
    (RESULTS_DIR / "security_analysis.json").write_text(json.dumps(security_analysis, indent=2), encoding="utf-8")

    # -----------------------------------------------------------------
    # Utility benchmark
    # -----------------------------------------------------------------
    print("\nRunning legitimate-workload utility benchmark...")
    utility_start = time.time()
    utility_results = {
        "A": run_utility_baseline(seed=UTILITY_SEED),
        "ISO": run_utility_isolation(seed=UTILITY_SEED),
        "NL": run_utility_noise("NL", DEFENSE_ARM_NAMES["NL"], NOISE_AMPLITUDES_MS["NL"], seed=UTILITY_SEED),
        "NM": run_utility_noise("NM", DEFENSE_ARM_NAMES["NM"], NOISE_AMPLITUDES_MS["NM"], seed=UTILITY_SEED),
        "NH": run_utility_noise("NH", DEFENSE_ARM_NAMES["NH"], NOISE_AMPLITUDES_MS["NH"], seed=UTILITY_SEED),
    }
    utility_end = time.time()

    legit_lines = []
    for label, r in utility_results.items():
        for i, ms in enumerate(r.uncached_latencies_ms):
            legit_lines.append(json.dumps({"defense_arm": label, "kind": "uncached", "index": i, "wall_clock_ms": ms}))
        for i, ms in enumerate(r.cached_latencies_ms):
            legit_lines.append(json.dumps({"defense_arm": label, "kind": "cached", "index": i, "wall_clock_ms": ms}))
    (RESULTS_DIR / "legitimate_workload_results.jsonl").write_text("\n".join(legit_lines) + "\n", encoding="utf-8")

    baseline_uncached = utility_results["A"].uncached_latencies_ms
    baseline_cached = utility_results["A"].cached_latencies_ms

    utility_analysis = {**_common_provenance(), "by_arm": {}}
    for label, r in utility_results.items():
        uncached_p50 = _percentile(r.uncached_latencies_ms, 50)
        uncached_p95 = _percentile(r.uncached_latencies_ms, 95)
        cached_p50 = _percentile(r.cached_latencies_ms, 50)
        cached_p95 = _percentile(r.cached_latencies_ms, 95)
        overhead_p50 = p4_stats.unpaired_percentile_bootstrap(baseline_uncached, r.uncached_latencies_ms, percentile=50.0)
        overhead_p95 = p4_stats.unpaired_percentile_bootstrap(baseline_uncached, r.uncached_latencies_ms, percentile=95.0)
        utility_analysis["by_arm"][label] = {
            "arm_name": DEFENSE_ARM_NAMES[label],
            "uncached_p50_ms": uncached_p50,
            "uncached_p95_ms": uncached_p95,
            "cached_p50_ms": cached_p50,
            "cached_p95_ms": cached_p95,
            "cache_hit_speedup_p50": (uncached_p50 - cached_p50) / uncached_p50 if uncached_p50 else None,
            "cache_hit_speedup_p95": (uncached_p95 - cached_p95) / uncached_p95 if uncached_p95 else None,
            "overhead_vs_baseline_uncached_p50_ms": asdict(overhead_p50),
            "overhead_vs_baseline_uncached_p95_ms": asdict(overhead_p95),
            "overhead_vs_baseline_uncached_p50_relative_pct": (
                (overhead_p50.point_estimate / uncached_p50 * 100.0) if uncached_p50 else None
            ),
        }
    utility_analysis["isolation_cross_tenant_check"] = asdict(isolation_check)
    (RESULTS_DIR / "utility_analysis.json").write_text(json.dumps(utility_analysis, indent=2), encoding="utf-8")

    # -----------------------------------------------------------------
    # Defense frontier table
    # -----------------------------------------------------------------
    frontier = {**_common_provenance(), "table": []}
    for label in labels:
        frontier["table"].append(
            {
                "defense": DEFENSE_ARM_NAMES[label],
                "attack_per_token_accuracy": arm_summary[label]["per_token_accuracy"],
                "attack_exact_accuracy": arm_summary[label]["exact_secret_accuracy"],
                "statistically_distinguishable_from_chance": (
                    arm_summary[label]["binomial_test_vs_chance_token_level"]["p_value_one_sided"] < 0.05
                ),
                "legit_uncached_p50_overhead_ms": utility_analysis["by_arm"][label]["overhead_vs_baseline_uncached_p50_ms"]["point_estimate"],
                "legit_uncached_p95_overhead_ms": utility_analysis["by_arm"][label]["overhead_vs_baseline_uncached_p95_ms"]["point_estimate"],
                "same_tenant_caching_preserved": (
                    None if label != "ISO" else (isolation_check.same_tenant_second_request_cache_hit)
                ),
            }
        )
    (RESULTS_DIR / "defense_frontier.json").write_text(json.dumps(frontier, indent=2), encoding="utf-8")

    # -----------------------------------------------------------------
    # Execution manifest
    # -----------------------------------------------------------------
    execution_manifest = {
        **_common_provenance(),
        "attack_run_started_unix_s": run_start,
        "attack_run_ended_unix_s": attack_run_end,
        "attack_total_wall_time_s": attack_run_end - run_start,
        "utility_run_started_unix_s": utility_start,
        "utility_run_ended_unix_s": utility_end,
        "utility_total_wall_time_s": utility_end - utility_start,
        "infrastructure_failures": 0,
        "trials_completed": len(trial_results),
        "trials_expected": N_TRIALS,
        "arms_run": labels,
        "noise_amplitudes_ms": NOISE_AMPLITUDES_MS,
        "utility_seed": UTILITY_SEED,
        "secret_source": "freshly generated this phase (base_seed 60606060) -- not reused from any prior phase",
    }
    (RESULTS_DIR / "execution_manifest.json").write_text(json.dumps(execution_manifest, indent=2), encoding="utf-8")

    print(f"\nWrote all result files to {RESULTS_DIR}")
    print(f"Attack run time: {attack_run_end - run_start:.1f}s, utility run time: {utility_end - utility_start:.1f}s")
    for label in labels:
        s = arm_summary[label]
        print(f"Arm {label} ({s['arm_name']}): per_token={s['per_token_accuracy']:.3f} exact={s['exact_secret_accuracy']:.3f}")


if __name__ == "__main__":
    main()
