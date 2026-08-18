"""Phase 3C execution: runs the frozen 30-trial probe-construction ablation
and writes every required result file under results/phase3c/.

Gate cleared before this script may run: methodology frozen and hashed,
tokenizer validation passed, Phase 3C tests green (42/42), full repository
test suite green (712 passed, 1 skipped, 0 failed -- one transient,
system-load-related flake in an unrelated Phase 1 timing test was observed
and did not reproduce on a clean re-run; see PHASE3C_FINDINGS.md).

Run: python -m experiments.inference_security.prefix_cache.phase3c.runner
"""
from __future__ import annotations

import json
import platform
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

PHASE3C_DIR = Path(__file__).resolve().parent
TRACK_ROOT = PHASE3C_DIR.parent
RESULTS_DIR = TRACK_ROOT / "results" / "phase3c"
PHASE3B_RESULTS_DIR = TRACK_ROOT / "results" / "phase3b"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent

sys.path.insert(0, str(REPO_ROOT))

from experiments.inference_security.prefix_cache.phase3c import statistics as p3c_stats  # noqa: E402
from experiments.inference_security.prefix_cache.phase3c.harness import (  # noqa: E402
    ARM_LABELS,
    SAMPLES_PER_CANDIDATE,
    run_trial,
)
from experiments.inference_security.prefix_cache.phase3c.probe_construction import (  # noqa: E402
    verify_probe_construction,
)

N_TRIALS = 30
BASE_SEED = 77777700
INCLUDE_ARM_C = True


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
        "methodology_manifest_sha256": _sha256(PHASE3C_DIR / "methodology_manifest.json"),
        "analysis_plan_sha256": _sha256(PHASE3C_DIR / "analysis_plan.json"),
        "git_commit_sha": _git_commit_sha(),
        "git_commit_sha_note": "null if this repository has no commits yet -- recorded honestly, never fabricated",
        "model_name": "gpt2",
        "transformers_version": transformers.__version__,
        "torch_version": torch.__version__,
        "tokenizer": "gpt2",
        "base_seed": BASE_SEED,
        "n_trials": N_TRIALS,
        "samples_per_candidate": SAMPLES_PER_CANDIDATE,
        "host_platform": platform.platform(),
        "python_version": platform.python_version(),
    }


def _load_phase3b_trials() -> list:
    lines = (PHASE3B_RESULTS_DIR / "raw_trial_results.jsonl").read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(l) for l in lines]


def _probe_to_dict(p, trial_index: int) -> dict:
    return {
        "trial_index": trial_index,
        "arm_label": p.arm_label,
        "ordinal": p.ordinal,
        "secret_position": p.secret_position,
        "candidate_symbol": p.candidate_symbol,
        "matches_secret_at_position": p.matches_secret_at_position,
        "probe_text": p.probe_text,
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

    print("Re-verifying tokenizer validation before execution...")
    tok_report = verify_probe_construction()
    if not tok_report.all_conditions_pass:
        raise RuntimeError("STOP: tokenizer validation failed at execution time -- investigate before proceeding.")
    print("  tokenizer validation OK.")

    phase3b_trials = _load_phase3b_trials()
    assert len(phase3b_trials) == N_TRIALS

    run_start = time.time()
    trial_results = []
    raw_lines = []
    probe_lines = []

    for i in range(N_TRIALS):
        secret = tuple(phase3b_trials[i]["secret"])
        pos1_order = phase3b_trials[i]["pos1_order"]
        pos2_order = phase3b_trials[i]["pos2_order"]

        t0 = time.time()
        trial = run_trial(
            trial_index=i,
            base_seed=BASE_SEED,
            secret=secret,
            pos1_order=pos1_order,
            pos2_order=pos2_order,
            include_arm_c=INCLUDE_ARM_C,
        )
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
                    "source_of_secret_and_orders": "phase3b/results/raw_trial_results.jsonl (reused, see methodology_manifest.json)",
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
                probe_lines.append(json.dumps(_probe_to_dict(p, i)))

        preds = {label: arm.predicted_secret for label, arm in trial.arm_results.items()}
        print(
            f"trial {i}/{N_TRIALS - 1}: secret={secret} order={trial.arm_execution_order} "
            f"predicted A={preds['A']} B={preds['B']} C={preds.get('C')} ({elapsed:.1f}s)"
        )
        (RESULTS_DIR / "raw_trial_results.jsonl").write_text("\n".join(raw_lines) + "\n", encoding="utf-8")
        (RESULTS_DIR / "probe_latency_samples.jsonl").write_text(
            "\n".join(probe_lines) + "\n", encoding="utf-8"
        )

    run_end = time.time()
    print(f"\nAll {N_TRIALS} trials complete in {run_end - run_start:.1f}s. Running analysis...")

    labels = ARM_LABELS if INCLUDE_ARM_C else ARM_LABELS[:2]

    # -----------------------------------------------------------------
    # Per-arm summary
    # -----------------------------------------------------------------
    def exact_correct(label: str) -> list:
        return [
            t.arm_results[label].predicted_secret == t.secret for t in trial_results
        ]

    def pos_correct(label: str, pos_idx: int) -> list:
        return [
            t.arm_results[label].predicted_secret[pos_idx] == t.secret[pos_idx] for t in trial_results
        ]

    def per_token_accuracy_per_trial(label: str) -> list:
        p1 = pos_correct(label, 0)
        p2 = pos_correct(label, 1)
        return [(a + b) / 2.0 for a, b in zip(p1, p2)]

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
        arm_summary[label] = {
            "arm_name": trial_results[0].arm_results[label].arm_name,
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
        }
    (RESULTS_DIR / "arm_summary.json").write_text(
        json.dumps({**_common_provenance(), "arms": arm_summary}, indent=2), encoding="utf-8"
    )

    # -----------------------------------------------------------------
    # Statistical tests
    # -----------------------------------------------------------------
    a_per_token = per_token_accuracy_per_trial("A")
    b_per_token = per_token_accuracy_per_trial("B")
    primary_bootstrap = p3c_stats.paired_bootstrap_diff(b_per_token, a_per_token)  # a - b... see note

    a_token_bool = pos_correct("A", 0) + pos_correct("A", 1)
    b_token_bool = pos_correct("B", 0) + pos_correct("B", 1)
    primary_mcnemar = p3c_stats.mcnemar_exact(b_token_bool, a_token_bool)

    a_exact = exact_correct("A")
    b_exact = exact_correct("B")
    exact_bootstrap = p3c_stats.paired_bootstrap_diff(
        [1.0 if x else 0.0 for x in b_exact], [1.0 if x else 0.0 for x in a_exact]
    )
    exact_mcnemar = p3c_stats.mcnemar_exact(b_exact, a_exact)

    b_margins_pos1 = [_latency_margin(t.arm_results["B"].position1_aggregates, t.secret[0]) for t in trial_results]
    a_margins_pos1 = [_latency_margin(t.arm_results["A"].position1_aggregates, t.secret[0]) for t in trial_results]
    margin_bootstrap = p3c_stats.paired_bootstrap_diff(b_margins_pos1, a_margins_pos1)

    statistical_tests = {
        **_common_provenance(),
        "PRIMARY_per_token_A_vs_B": {
            "statement": "BARE_PER_SAMPLE (A) vs HISTORICAL_ANCHORED_PER_SAMPLE (B), per-token accuracy",
            "arm_a_per_token_accuracy": sum(a_per_token) / N_TRIALS,
            "arm_b_per_token_accuracy": sum(b_per_token) / N_TRIALS,
            "paired_bootstrap_a_minus_b_trial_level": asdict(primary_bootstrap),
            "paired_bootstrap_note": "paired_bootstrap_diff(values_a=b_per_token, values_b=a_per_token) returns mean(a)-mean(b); point_estimate here is A minus B, positive means A is more accurate",
            "mcnemar_exact_token_level_n60": asdict(primary_mcnemar),
            "mcnemar_note": "mcnemar_exact(a_correct=b_token_bool, b_correct=a_token_bool); b_wins field means A beats B on that token",
        },
        "SECONDARY_exact_secret_A_vs_B": {
            "arm_a_exact_accuracy": sum(a_exact) / N_TRIALS,
            "arm_b_exact_accuracy": sum(b_exact) / N_TRIALS,
            "paired_bootstrap_a_minus_b": asdict(exact_bootstrap),
            "mcnemar_exact": asdict(exact_mcnemar),
        },
        "SECONDARY_timing_margin_position1_A_vs_B": {
            "arm_a_median_margin_ms": sorted(a_margins_pos1)[len(a_margins_pos1) // 2],
            "arm_b_median_margin_ms": sorted(b_margins_pos1)[len(b_margins_pos1) // 2],
            "paired_bootstrap_a_minus_b": asdict(margin_bootstrap),
        },
    }

    if INCLUDE_ARM_C:
        c_exact = exact_correct("C")
        c_token_bool = pos_correct("C", 0) + pos_correct("C", 1)
        ac_mcnemar = p3c_stats.mcnemar_exact(c_token_bool, a_token_bool)
        bc_mcnemar = p3c_stats.mcnemar_exact(c_token_bool, b_token_bool)
        holm = p3c_stats.holm_correction(
            {"A_vs_C_mcnemar": ac_mcnemar.p_value_two_sided, "B_vs_C_mcnemar": bc_mcnemar.p_value_two_sided}
        )
        statistical_tests["OPTIONAL_arm_C_comparisons"] = {
            "arm_c_per_token_accuracy": sum(per_token_accuracy_per_trial("C")) / N_TRIALS,
            "arm_c_exact_accuracy": sum(c_exact) / N_TRIALS,
            "A_vs_C_mcnemar_token_level": asdict(ac_mcnemar),
            "B_vs_C_mcnemar_token_level": asdict(bc_mcnemar),
            "holm_correction": holm,
        }

    (RESULTS_DIR / "statistical_tests.json").write_text(
        json.dumps(statistical_tests, indent=2), encoding="utf-8"
    )

    # -----------------------------------------------------------------
    # Mechanism diagnostic
    # -----------------------------------------------------------------
    def collect_classes(label: str):
        """Splits every probe (both secret positions pooled) into the two
        classes the frozen mechanism diagnostic compares: matches the true
        symbol at that position, or doesn't."""
        correct, incorrect = [], []
        for t in trial_results:
            for p in t.arm_results[label].probes:
                (correct if p.matches_secret_at_position else incorrect).append(p.model_compute_ms)
        return correct, incorrect

    mechanism = {**_common_provenance(), "by_arm": {}}
    for label in labels:
        correct, incorrect = collect_classes(label)
        d = p3c_stats.cohens_d(incorrect, correct)
        overlap = p3c_stats.overlap_rate(correct, incorrect)
        # trial-level medians for bootstrap CI on the gap
        import statistics as pystats

        per_trial_correct_medians = []
        per_trial_incorrect_medians = []
        for t in trial_results:
            c = [p.model_compute_ms for p in t.arm_results[label].probes if p.matches_secret_at_position]
            w = [p.model_compute_ms for p in t.arm_results[label].probes if not p.matches_secret_at_position]
            if c and w:
                per_trial_correct_medians.append(pystats.median(c))
                per_trial_incorrect_medians.append(pystats.median(w))
        gap_bootstrap = p3c_stats.paired_bootstrap_diff(per_trial_correct_medians, per_trial_incorrect_medians)

        mechanism["by_arm"][label] = {
            "n_correct_samples": len(correct),
            "n_incorrect_samples": len(incorrect),
            "median_correct_compute_ms": sorted(correct)[len(correct) // 2] if correct else None,
            "median_incorrect_compute_ms": sorted(incorrect)[len(incorrect) // 2] if incorrect else None,
            "mean_correct_compute_ms": sum(correct) / len(correct) if correct else None,
            "mean_incorrect_compute_ms": sum(incorrect) / len(incorrect) if incorrect else None,
            "cohens_d_incorrect_vs_correct": asdict(d),
            "overlap_rate_incorrect_faster_than_correct_median": overlap,
            "bootstrap_ci_gap_incorrect_minus_correct": asdict(gap_bootstrap),
        }
    (RESULTS_DIR / "mechanism_analysis.json").write_text(json.dumps(mechanism, indent=2), encoding="utf-8")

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
        "include_arm_c": INCLUDE_ARM_C,
        "secret_source": "reused from results/phase3b/raw_trial_results.jsonl",
    }
    (RESULTS_DIR / "execution_manifest.json").write_text(
        json.dumps(execution_manifest, indent=2), encoding="utf-8"
    )

    print(f"\nWrote all result files to {RESULTS_DIR}")
    print(f"Total run time: {run_end - run_start:.1f}s")
    for label in labels:
        print(
            f"Arm {label} ({arm_summary[label]['arm_name']}): "
            f"per_token={arm_summary[label]['per_token_accuracy']:.3f} "
            f"exact={arm_summary[label]['exact_secret_accuracy']:.3f}"
        )


if __name__ == "__main__":
    main()
