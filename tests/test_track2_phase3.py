"""Track 2 Phase 3 — final benchmark pre-flight and analysis-pipeline tests.

Written and run BEFORE the first Benchmark V2 LLM call. ZERO LLM calls
anywhere in this file.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments.coding_agents.stage_aware_architecture.analysis import build_final_analysis as build
from experiments.coding_agents.stage_aware_architecture.analysis import final_statistics as stats
from experiments.coding_agents.stage_aware_architecture.evaluators import requirement_recovery

TRACK_ROOT = Path(__file__).resolve().parent.parent / "experiments" / "coding_agents" / "stage_aware_architecture"
TASKS_DIR = TRACK_ROOT / "tasks"
ANALYSIS_DIR = TRACK_ROOT / "analysis"


# ============================================================= 1. pre-flight bug fix: eligible_hidden_requirements covers all 12 V2 tasks
class TestEligibleHiddenRequirementsCoversAllV2Tasks:
    def test_audit_path_points_at_v2_audit_file(self):
        assert requirement_recovery.AUDIT_PATH.name == "hidden_requirement_audit_v2.json"

    def test_every_v2_task_id_has_at_least_one_audit_entry(self):
        v2_tasks = json.loads((TASKS_DIR / "tasks_v2.json").read_text())
        audit = json.loads(requirement_recovery.AUDIT_PATH.read_text())
        audit_ids = {e["task_id"] for e in audit["entries"]}
        missing = set(v2_tasks.keys()) - audit_ids
        assert not missing, f"tasks with zero audit coverage: {missing}"

    def test_replacement_java_tasks_specifically_now_resolve(self):
        """java-dubbo-11781 and java-logstash-14058 (Phase 2C's V1->V2
        replacements) were the two task_ids missing from the stale V1 audit
        file this bug pointed at -- confirm they now return real entries."""
        for task_id in ("java-dubbo-11781", "java-logstash-14058"):
            eligible = requirement_recovery.eligible_hidden_requirements(task_id)
            assert isinstance(eligible, list)
            # Not asserting non-empty unconditionally (a task could legitimately
            # have zero scoring-eligible items) -- asserting the LOOKUP ITSELF
            # succeeds against real entries, i.e. the task_id is present in the audit.
            audit = json.loads(requirement_recovery.AUDIT_PATH.read_text())
            assert any(e["task_id"] == task_id for e in audit["entries"])

    def test_v1_audit_file_still_preserved_unmodified(self):
        """The stale file this bug used to point at is preserved as historical
        evidence, never deleted -- only requirement_recovery.py's AUDIT_PATH changed."""
        assert (TASKS_DIR / "hidden_requirement_audit.json").exists()


# ============================================================= 2. frozen analysis plan
class TestFrozenAnalysisPlan:
    def test_plan_files_exist(self):
        assert (ANALYSIS_DIR / "final_analysis_plan.json").exists()
        assert (ANALYSIS_DIR / "final_analysis_plan.md").exists()

    def test_plan_is_frozen_and_has_hash(self):
        plan = json.loads((ANALYSIS_DIR / "final_analysis_plan.json").read_text())
        assert plan["frozen"] is True
        assert plan["created_before_first_benchmark_v2_llm_call"] is True
        assert plan["final_analysis_plan_sha256"]

    def test_plan_declares_all_four_primary_contrasts(self):
        plan = json.loads((ANALYSIS_DIR / "final_analysis_plan.json").read_text())
        contrasts = {c["contrast"] for c in plan["primary_causal_contrasts"]}
        assert contrasts == {
            "B_PLAN_CODE - A_SINGLE",
            "C_PLAN_CODE_REVIEW - B_PLAN_CODE",
            "D_REQUIREMENTS_PLAN_CODE - B_PLAN_CODE",
            "E_REQUIREMENTS_PLAN_CODE_REVIEW - D_REQUIREMENTS_PLAN_CODE",
        }

    def test_plan_declares_bootstrap_10000_resamples_task_level(self):
        plan = json.loads((ANALYSIS_DIR / "final_analysis_plan.json").read_text())
        stats = plan["primary_statistics"]
        assert stats["resamples"] == 10000
        assert stats["resample_unit"] == "TASK ID, with replacement"
        assert plan["experimental_unit"]["unit"].startswith("TASK")

    def test_plan_declares_17_core_questions(self):
        plan = json.loads((ANALYSIS_DIR / "final_analysis_plan.json").read_text())
        assert len(plan["core_questions"]) == 17

    def test_plan_declares_failure_taxonomy_including_unexplained_divergence(self):
        plan = json.loads((ANALYSIS_DIR / "final_analysis_plan.json").read_text())
        cats = set(plan["failure_taxonomy"]["categories"])
        assert "TEST_PATCH_COLLISION" in cats
        assert "AGENT_PATCH_INVALID" in cats
        assert plan["failure_taxonomy"]["unexplained_evaluator_divergence"]["category"] == "UNEXPLAINED_EVALUATOR_DIVERGENCE"


# ============================================================= 3. statistics pipeline (synthetic data, hand-verified)
class TestTaskLevelMeans:
    def test_averages_across_repetitions_and_excludes_none(self):
        runs = [
            {"task_id": "t1", "arm": "A_SINGLE", "repetition": 0},
            {"task_id": "t1", "arm": "A_SINGLE", "repetition": 1},
            {"task_id": "t1", "arm": "A_SINGLE", "repetition": 2},
            {"task_id": "t2", "arm": "A_SINGLE", "repetition": 0},
        ]
        values = {0: 1.0, 1: None, 2: 1.0}  # t1's rep1 excluded (e.g. infra failure)
        counter = {"n": -1}

        def metric_fn(r):
            counter["n"] += 1
            return [1.0, None, 1.0, 0.0][counter["n"]]

        result = stats.task_level_means(runs, arm="A_SINGLE", metric_fn=metric_fn)
        assert result["t1"] == 1.0  # mean of [1.0, 1.0], rep1's None excluded, never coerced to 0
        assert result["t2"] == 0.0

    def test_wrong_arm_excluded(self):
        runs = [{"task_id": "t1", "arm": "B_PLAN_CODE"}]
        result = stats.task_level_means(runs, arm="A_SINGLE", metric_fn=lambda r: 1.0)
        assert result == {}


class TestPairedTaskIdsAndDeltas:
    def test_only_intersection_is_usable(self):
        means_a = {"t1": 0.5, "t2": 0.5}
        means_b = {"t1": 0.8, "t3": 0.8}
        assert stats.paired_task_ids(means_a, means_b) == ["t1"]

    def test_b_minus_a_direction(self):
        means_a = {"t1": 0.3}
        means_b = {"t1": 0.7}
        deltas = stats.paired_deltas(means_a, means_b)
        assert deltas["t1"] == pytest.approx(0.4)


class TestClusteredPairedBootstrap:
    def test_constant_positive_delta_gives_tight_ci_not_crossing_zero(self):
        means_a = {f"t{i}": 0.0 for i in range(12)}
        means_b = {f"t{i}": 1.0 for i in range(12)}  # every task: B always wins by exactly 1.0
        result = stats.clustered_paired_bootstrap(means_a, means_b)
        assert result["usable_task_count"] == 12
        assert result["point_estimate"] == 1.0
        assert result["ci_low"] == 1.0
        assert result["ci_high"] == 1.0
        assert result["ci_crosses_zero"] is False

    def test_zero_delta_crosses_zero(self):
        means_a = {f"t{i}": 0.5 for i in range(12)}
        means_b = {f"t{i}": 0.5 for i in range(12)}
        result = stats.clustered_paired_bootstrap(means_a, means_b)
        assert result["point_estimate"] == 0.0
        assert result["ci_crosses_zero"] is True

    def test_deterministic_across_repeated_calls(self):
        means_a = {"t1": 0.2, "t2": 0.5, "t3": 0.9}
        means_b = {"t1": 0.6, "t2": 0.4, "t3": 0.95}
        r1 = stats.clustered_paired_bootstrap(means_a, means_b)
        r2 = stats.clustered_paired_bootstrap(means_a, means_b)
        assert r1 == r2

    def test_no_usable_tasks_returns_none_not_zero(self):
        result = stats.clustered_paired_bootstrap({"t1": 1.0}, {"t2": 1.0})
        assert result["usable_task_count"] == 0
        assert result["point_estimate"] is None
        assert result["ci_crosses_zero"] is None

    def test_uses_10000_resamples_by_default(self):
        result = stats.clustered_paired_bootstrap({"t1": 1.0, "t2": 0.0}, {"t1": 1.0, "t2": 1.0})
        assert result["n_resamples"] == 10000
        assert result["confidence_level"] == 0.95


class TestExactSignFlipPermutation:
    def test_matches_hand_computed_p_value_n3(self):
        """n=3, all deltas=+1: 8 sign patterns; only all-positive and
        all-negative reach |mean|=1 (the observed magnitude) -> p=2/8=0.25."""
        means_a = {"t1": 0.0, "t2": 0.0, "t3": 0.0}
        means_b = {"t1": 1.0, "t2": 1.0, "t3": 1.0}
        result = stats.exact_sign_flip_permutation(means_a, means_b)
        assert result["usable_task_count"] == 3
        assert result["total_sign_patterns_enumerated"] == 8
        assert result["p_value_two_sided"] == pytest.approx(0.25)

    def test_all_zero_deltas_p_value_is_1(self):
        means_a = {f"t{i}": 0.5 for i in range(4)}
        means_b = {f"t{i}": 0.5 for i in range(4)}
        result = stats.exact_sign_flip_permutation(means_a, means_b)
        assert result["p_value_two_sided"] == pytest.approx(1.0)

    def test_exact_enumeration_for_n12_is_4096_patterns(self):
        means_a = {f"t{i}": 0.0 for i in range(12)}
        means_b = {f"t{i}": float(i % 2) for i in range(12)}
        result = stats.exact_sign_flip_permutation(means_a, means_b)
        assert result["total_sign_patterns_enumerated"] == 4096
        assert result["method"] == "exact_full_enumeration"


def _make_run(
    *, run_id, task_id, arm, language="python", difficulty="low", resolved=None, robustness_resolved=None,
    terminal_status="RESOLVED", patch_present=True, input_tokens=1000, output_tokens=100, wall_ms=1000.0,
    tool_calls=3, collision=False, contamination="LOW", recall=None, repetition=0,
    files_inspected=None, files_edited=None,
):
    primary = None
    robustness = None
    collision_telemetry = None
    requirement_recovery_block = None
    if patch_present:
        primary = {"resolved": resolved, "agent_changed_files": ["a.py"], "fail_to_pass_results": {"t1": bool(resolved)}, "pass_to_pass_results": {"t2": True}}
        robustness = {"resolved": robustness_resolved}
        collision_telemetry = {"test_patch_collision": collision, "overlap_count": 1 if collision else 0, "overlapping_files": ["a.py"] if collision else []}
        requirement_recovery_block = {"recall": recall, "results": []}
    return {
        "run_id": run_id, "task_id": task_id, "arm": arm, "language": language, "difficulty": difficulty,
        "repetition": repetition, "final_patch_present": patch_present,
        "total_input_tokens": input_tokens, "total_output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens, "estimated_cost_usd": input_tokens * 3e-6 + output_tokens * 15e-6,
        "run_wall_clock_ms": wall_ms, "total_repo_tool_calls": tool_calls,
        "reviewer_issues": None, "coder_v1_diff": None, "final_revision_diff": None,
        "repo_interaction_summary": {
            "list_tree_calls": 0, "read_file_calls": tool_calls, "search_code_calls": 0,
            "replace_in_file_calls": 0, "create_file_calls": 0, "total_repo_tool_calls": tool_calls,
            "files_inspected": files_inspected or ["a.py"], "files_edited": files_edited or [],
            "source_bytes_inspected": 100,
            "total_repo_tool_latency_ms": 10.0,
        },
        "evaluation": {
            "patch_present": patch_present, "primary": primary, "robustness": robustness,
            "collision_telemetry": collision_telemetry, "requirement_recovery": requirement_recovery_block,
            "plan_coverage": None,
            "contamination_diagnostic": {"classification": contamination, "overall_suspicion_score": 0.1} if patch_present else None,
            "terminal_status": terminal_status, "diagnostic_flags": [terminal_status] if terminal_status else [],
        },
    }


class TestBuildFinalAnalysisMetricFunctions:
    def test_primary_resolved_metric_true_false_and_infra_excluded(self):
        assert build.primary_resolved_metric(_make_run(run_id="r1", task_id="t1", arm="A_SINGLE", resolved=True)) == 1.0
        assert build.primary_resolved_metric(_make_run(run_id="r2", task_id="t1", arm="A_SINGLE", resolved=False)) == 0.0
        assert build.primary_resolved_metric(_make_run(run_id="r3", task_id="t1", arm="A_SINGLE", terminal_status="ENVIRONMENT_FAILURE")) is None

    def test_no_patch_counts_as_unresolved_not_excluded(self):
        run = _make_run(run_id="r1", task_id="t1", arm="A_SINGLE", patch_present=False, terminal_status="NO_EDIT")
        assert build.primary_resolved_metric(run) == 0.0

    def test_network_failure_exhausted_is_infra_excluded(self):
        run = _make_run(run_id="r1", task_id="t1", arm="A_SINGLE", terminal_status="NETWORK_FAILURE_EXHAUSTED", patch_present=False)
        assert build.is_infra_excluded(run) is True
        assert build.primary_resolved_metric(run) is None


class TestBuildArmSummary:
    def test_resolved_rate_and_costs_computed_correctly(self):
        runs = [
            _make_run(run_id="r1", task_id="t1", arm="A_SINGLE", resolved=True, robustness_resolved=True),
            _make_run(run_id="r2", task_id="t2", arm="A_SINGLE", resolved=False, robustness_resolved=False),
        ]
        summary = build.build_arm_summary(runs)
        a = summary["A_SINGLE"]
        assert a["runs_scheduled"] == 2
        assert a["benchmark_compatible_resolved_rate"] == 0.5
        assert a["collision_safe_resolved_rate"] == 0.5
        assert a["valid_system_generated_patch_rate"] == 1.0
        assert a["empty_patch_no_edit_rate"] == 0.0

    def test_infra_excluded_runs_never_count_as_unresolved(self):
        runs = [
            _make_run(run_id="r1", task_id="t1", arm="A_SINGLE", resolved=True),
            _make_run(run_id="r2", task_id="t2", arm="A_SINGLE", terminal_status="ENVIRONMENT_FAILURE", patch_present=False),
        ]
        summary = build.build_arm_summary(runs)
        a = summary["A_SINGLE"]
        assert a["runs_scheduled"] == 2
        assert a["runs_usable_after_infra_exclusion"] == 1
        assert a["infra_excluded_count"] == 1
        assert a["benchmark_compatible_resolved_rate"] == 1.0  # denominator excludes the infra-failed run


class TestBuildFailureAnalysis:
    def test_counts_terminal_statuses_per_arm(self):
        runs = [
            _make_run(run_id="r1", task_id="t1", arm="A_SINGLE", terminal_status="RESOLVED"),
            _make_run(run_id="r2", task_id="t2", arm="A_SINGLE", terminal_status="NO_EDIT", patch_present=False),
            _make_run(run_id="r3", task_id="t3", arm="A_SINGLE", terminal_status="NO_EDIT", patch_present=False),
        ]
        analysis = build.build_failure_analysis(runs)
        assert analysis["per_arm"]["A_SINGLE"]["terminal_status_counts"]["NO_EDIT"] == 2
        assert analysis["overall_terminal_status_counts"]["NO_EDIT"] == 2


class TestBuildCollisionAnalysis:
    def test_detects_overlap_runs(self):
        runs = [
            _make_run(run_id="r1", task_id="t1", arm="C_PLAN_CODE_REVIEW", resolved=False, collision=True),
            _make_run(run_id="r2", task_id="t2", arm="C_PLAN_CODE_REVIEW", resolved=True, collision=False),
        ]
        analysis = build.build_collision_analysis(runs)
        assert analysis["per_arm"]["C_PLAN_CODE_REVIEW"]["runs_with_hidden_test_patch_overlap"] == 1
        assert analysis["per_arm"]["C_PLAN_CODE_REVIEW"]["overlap_rate"] == 0.5


class TestBuildContaminationAnalysis:
    def test_excludes_high_suspicion_in_secondary_summary_only(self):
        runs = [
            _make_run(run_id="r1", task_id="t1", arm="A_SINGLE", resolved=True, contamination="HIGH"),
            _make_run(run_id="r2", task_id="t2", arm="A_SINGLE", resolved=False, contamination="LOW"),
        ]
        analysis = build.build_contamination_analysis(runs)
        assert analysis["classification_counts"]["HIGH"] == 1
        assert analysis["high_suspicion_count"] == 1
        assert "r1" in analysis["high_suspicion_run_ids"]
        # secondary summary excludes the HIGH run -- only r2 remains
        secondary = analysis["secondary_robustness_summary_excluding_high"]["arm_summary"]
        assert secondary["A_SINGLE"]["runs_scheduled"] == 1


class TestCompareArmsBundling:
    def test_bundles_bootstrap_and_permutation_together(self):
        runs = [
            {"task_id": "t1", "arm": "A_SINGLE"}, {"task_id": "t1", "arm": "B_PLAN_CODE"},
            {"task_id": "t2", "arm": "A_SINGLE"}, {"task_id": "t2", "arm": "B_PLAN_CODE"},
        ]

        def metric_fn(r):
            return 1.0 if r["arm"] == "B_PLAN_CODE" else 0.0

        result = stats.compare_arms(runs, arm_a="A_SINGLE", arm_b="B_PLAN_CODE", metric_fn=metric_fn, contrast_label="B - A")
        assert result["contrast"] == "B - A"
        assert result["bootstrap"]["point_estimate"] == 1.0
        assert result["permutation"]["p_value_two_sided"] is not None
