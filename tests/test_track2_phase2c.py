"""Track 2 Phase 2C — Benchmark V2 replacement + final qualification proofs.

Everything here is checkable WITHOUT any real sandbox execution or LLM call
EXCEPT the gold-round-trip-derived tests, which assert against
results/gold_roundtrip_v2.json -- a REAL, already-executed, zero-LLM-call
artifact (see runners/_run_gold_roundtrip_v2.py), not a mock.
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
TRACK_ROOT = REPO_ROOT / "experiments" / "coding_agents" / "stage_aware_architecture"
TASKS_DIR = TRACK_ROOT / "tasks"
RESULTS_DIR = TRACK_ROOT / "results"
CALIBRATION_DIR = TRACK_ROOT / "evaluators" / "calibration"

ECON_MEMORY_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory" / "memory"

REMOVED_TASK_IDS = {"java-jackson-databind-3666", "java-jib-4144"}
ADDED_TASK_IDS = {"java-dubbo-11781", "java-logstash-14058"}
RETAINED_TASK_IDS = {
    "py-django-11179", "py-django-14997", "py-flask-4045",
    "py-pytest-7168", "py-pytest-7373", "py-sympy-15345",
    "java-mockito-3129", "java-jackson-core-183", "java-gson-1093",
    "java-logstash-16579",
}

FROZEN_V1_TASK_DATASET_SHA256 = "afa319f551f8577d02193964bfab905c7cf65c3c8c38c12c7d03d72019884c25"
FROZEN_V1_SCHEDULE_SHA256 = "829fc44ade8e95e8e8c67cbffebfd29c11fb41076e5c5cd09dc256d551f6b6a4"
FROZEN_V1_REQUIREMENT_THRESHOLD = 0.4

FROZEN_LESSONS_V2_SHA256 = "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9"
FROZEN_EMBEDDING_ARTIFACT_SHA256 = "089c59eddb9df41b27dbf9807eaffff33d5b7e4a5cf1f67a8e17f9dda7ae49da"
FROZEN_ARM_E_THRESHOLD = 0.6
FROZEN_METHODOLOGY_FROZEN_AT = "2026-08-14T10:12:39Z"

ARMS = {"A_SINGLE", "B_PLAN_CODE", "C_PLAN_CODE_REVIEW", "D_REQUIREMENTS_PLAN_CODE", "E_REQUIREMENTS_PLAN_CODE_REVIEW"}


def _referenced_identifiers(module) -> set[str]:
    tree = ast.parse(inspect.getsource(module))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[-1])
    return names


# ============================================================= 1. calibration tie correction
class TestCalibrationTieCorrection:
    def test_v1_and_v2_thresholds_tie_on_every_metric_in_calibration_results(self):
        results = json.loads((CALIBRATION_DIR / "calibration_results.json").read_text())
        by_threshold = {r["threshold"]: r for r in results}
        r40, r45 = by_threshold[0.4], by_threshold[0.45]
        for key in ("precision", "recall", "f1", "tp", "fp", "tn", "fn"):
            assert r40[key] == r45[key], f"{key} differs: {r40[key]} vs {r45[key]}"

    def test_v1_manifest_precision_claim_is_not_actually_supported_by_the_data(self):
        """The bug being fixed: v1 claimed 0.40 won on higher precision. Prove
        that claim has no support in the underlying results."""
        v1 = json.loads((CALIBRATION_DIR / "calibration_manifest.json").read_text())
        assert "higher precision" in v1["selection_reason"]
        results = json.loads((CALIBRATION_DIR / "calibration_results.json").read_text())
        by_threshold = {r["threshold"]: r for r in results}
        assert by_threshold[0.4]["precision"] == by_threshold[0.45]["precision"]

    def test_v2_manifest_selects_045_via_explicit_tie_break_rule(self):
        v2 = json.loads((CALIBRATION_DIR / "calibration_manifest_v2.json").read_text())
        assert v2["selected_threshold"] == 0.45
        assert len(v2["tie_break_rule_v2"]) == 4

    def test_v1_calibration_manifest_untouched(self):
        v1 = json.loads((CALIBRATION_DIR / "calibration_manifest.json").read_text())
        assert v1["selected_threshold"] == FROZEN_V1_REQUIREMENT_THRESHOLD


# ============================================================= 2. live threshold is 0.45
class TestLiveThresholdIsV2:
    def test_requirement_recovery_module_loads_045(self):
        from experiments.coding_agents.stage_aware_architecture.evaluators import requirement_recovery
        assert requirement_recovery.MATCH_THRESHOLD == 0.45

    def test_requirement_recovery_reads_v2_manifest_path(self):
        from experiments.coding_agents.stage_aware_architecture.evaluators import requirement_recovery
        assert requirement_recovery.CALIBRATION_MANIFEST_PATH.name == "calibration_manifest_v2.json"


# ============================================================= 3. V1 preserved
class TestV1Preserved:
    def test_v1_task_dataset_hash_unchanged(self):
        tm = json.loads((TASKS_DIR / "task_manifest.json").read_text())
        assert tm["dataset_sha256"] == FROZEN_V1_TASK_DATASET_SHA256

    def test_v1_execution_schedule_hash_unchanged(self):
        sched = json.loads((RESULTS_DIR / "execution_schedule.json").read_text())
        assert sched["schedule_sha256"] == FROZEN_V1_SCHEDULE_SHA256

    def test_v1_status_documents_pre_treatment_environment_invalid(self):
        status = json.loads((TASKS_DIR / "v1_status.json").read_text())
        assert status["status"] == "PRE_TREATMENT_ENVIRONMENT_INVALID"
        assert "no agents" in status["clarification"].lower() or "no coding-agent" in status["clarification"].lower()

    def test_v1_status_explicitly_denies_being_a_failed_agent_experiment(self):
        status = json.loads((TASKS_DIR / "v1_status.json").read_text())
        blob = json.dumps(status).lower()
        assert "is not a failed agent experiment" in blob
        assert "no coding-agent" in blob or "no agents" in blob

    def test_v1_environment_manifest_was_never_frozen(self):
        """V1 never reached 12/12 READY (10/12), so per the Phase 2B strict
        gate, environment_manifest.json was correctly never written -- there
        is nothing to preserve here because nothing was ever produced."""
        assert not (TASKS_DIR / "environment_manifest.json").exists()


# ============================================================= 4. exactly 2 task IDs replaced
class TestOnlyTwoTasksReplaced:
    def test_v2_task_count_is_12(self):
        full_v2 = json.loads((TASKS_DIR / "tasks_v2.json").read_text())
        assert len(full_v2) == 12

    def test_removed_and_added_are_disjoint_and_size_2(self):
        assert len(REMOVED_TASK_IDS) == 2
        assert len(ADDED_TASK_IDS) == 2
        assert REMOVED_TASK_IDS.isdisjoint(ADDED_TASK_IDS)

    def test_v2_task_ids_equal_retained_plus_added(self):
        full_v2 = json.loads((TASKS_DIR / "tasks_v2.json").read_text())
        assert set(full_v2.keys()) == RETAINED_TASK_IDS | ADDED_TASK_IDS

    def test_v2_does_not_contain_removed_task_ids(self):
        full_v2 = json.loads((TASKS_DIR / "tasks_v2.json").read_text())
        assert not (set(full_v2.keys()) & REMOVED_TASK_IDS)


# ============================================================= 5. 10 retained tasks byte-identical
class TestRetainedTasksByteIdentical:
    def test_10_retained_tasks_field_identical_to_v1(self):
        full_v1 = json.loads((TASKS_DIR / "tasks_full.json").read_text())
        full_v2 = json.loads((TASKS_DIR / "tasks_v2.json").read_text())
        assert len(RETAINED_TASK_IDS) == 10
        for tid in RETAINED_TASK_IDS:
            assert full_v1[tid] == full_v2[tid], f"{tid} differs between V1 and V2"

    def test_retained_tasks_serialize_byte_identical(self):
        full_v1 = json.loads((TASKS_DIR / "tasks_full.json").read_text())
        full_v2 = json.loads((TASKS_DIR / "tasks_v2.json").read_text())
        for tid in RETAINED_TASK_IDS:
            p1 = json.dumps(full_v1[tid], sort_keys=True)
            p2 = json.dumps(full_v2[tid], sort_keys=True)
            assert p1 == p2


# ============================================================= 6. replacement selection never used model output
class TestReplacementSelectionNoModelOutput:
    def test_v2_build_scripts_reference_no_agent_or_provider_identifiers(self):
        from experiments.coding_agents.stage_aware_architecture.tasks import _build_v2, _v2_replacement_task_data
        for mod in (_build_v2, _v2_replacement_task_data):
            identifiers = _referenced_identifiers(mod)
            for forbidden in ("RequirementAnalyst", "Planner", "Coder", "Reviewer", "openai", "anthropic", "arms"):
                assert forbidden not in identifiers, f"{mod.__name__} references {forbidden}"

    def test_candidate_screening_doc_states_metadata_only_selection(self):
        doc = (TASKS_DIR / "v2_candidate_screening.md").read_text()
        assert "No model output of any kind was used" in doc


# ============================================================= 7. both replacements have successful gold round-trips
class TestReplacementsGoldRoundtripSuccessful:
    @pytest.mark.skipif(not (RESULTS_DIR / "gold_roundtrip_v2.json").exists(), reason="V2 gold round-trip not yet run")
    def test_dubbo_and_logstash14058_are_ready(self):
        data = json.loads((RESULTS_DIR / "gold_roundtrip_v2.json").read_text())
        by_id = {r["task_id"]: r for r in data["records"]}
        for tid in ADDED_TASK_IDS:
            assert by_id[tid]["qualification_status"] == "READY", f"{tid}: {by_id[tid]['qualification_status']}"

    @pytest.mark.skipif(not (RESULTS_DIR / "gold_roundtrip_v2.json").exists(), reason="V2 gold round-trip not yet run")
    def test_dubbo_and_logstash14058_fail_to_pass_all_true(self):
        data = json.loads((RESULTS_DIR / "gold_roundtrip_v2.json").read_text())
        by_id = {r["task_id"]: r for r in data["records"]}
        for tid in ADDED_TASK_IDS:
            f2p = by_id[tid]["fail_to_pass_results"]
            assert f2p and all(f2p.values())

    @pytest.mark.skipif(not (RESULTS_DIR / "gold_roundtrip_v2.json").exists(), reason="V2 gold round-trip not yet run")
    def test_dubbo_and_logstash14058_pass_to_pass_all_true(self):
        data = json.loads((RESULTS_DIR / "gold_roundtrip_v2.json").read_text())
        by_id = {r["task_id"]: r for r in data["records"]}
        for tid in ADDED_TASK_IDS:
            p2p = by_id[tid]["pass_to_pass_results"]
            assert p2p and all(p2p.values())


# ============================================================= 8. all 12 V2 tasks READY
class TestAll12V2TasksReady:
    @pytest.mark.skipif(not (RESULTS_DIR / "gold_roundtrip_v2.json").exists(), reason="V2 gold round-trip not yet run")
    def test_12_of_12_ready(self):
        data = json.loads((RESULTS_DIR / "gold_roundtrip_v2.json").read_text())
        assert len(data["records"]) == 12
        ready = [r for r in data["records"] if r["qualification_status"] == "READY"]
        assert len(ready) == 12

    @pytest.mark.skipif(not (RESULTS_DIR / "gold_roundtrip_v2.json").exists(), reason="V2 gold round-trip not yet run")
    def test_all_task_ids_covered(self):
        data = json.loads((RESULTS_DIR / "gold_roundtrip_v2.json").read_text())
        ids = {r["task_id"] for r in data["records"]}
        assert ids == RETAINED_TASK_IDS | ADDED_TASK_IDS


# ============================================================= 9. env manifest freezes only at 12/12
class TestEnvironmentManifestGate:
    def test_environment_manifest_v2_exists_and_all_ready(self):
        assert (TASKS_DIR / "environment_manifest_v2.json").exists()
        manifest = json.loads((TASKS_DIR / "environment_manifest_v2.json").read_text())
        assert manifest["all_ready"] is True
        assert manifest["task_count"] == 12

    def test_build_script_gate_source_checks_all_ready_before_writing(self):
        from experiments.coding_agents.stage_aware_architecture.runners import _build_environment_manifest_v2 as mod
        source = inspect.getsource(mod.build_manifest)
        assert "non_ready" in source
        assert "raise SystemExit" in source


# ============================================================= 10. zero coding-agent calls during V2 construction
class TestZeroLLMCallsDuringV2Construction:
    def test_run_gold_roundtrip_v2_references_no_agent_identifiers(self):
        from experiments.coding_agents.stage_aware_architecture.runners import _run_gold_roundtrip_v2 as mod
        identifiers = _referenced_identifiers(mod)
        for forbidden in ("RequirementAnalyst", "Planner", "Coder", "Reviewer", "openai", "anthropic"):
            assert forbidden not in identifiers

    def test_build_environment_manifest_v2_references_no_agent_identifiers(self):
        from experiments.coding_agents.stage_aware_architecture.runners import _build_environment_manifest_v2 as mod
        identifiers = _referenced_identifiers(mod)
        for forbidden in ("RequirementAnalyst", "Planner", "Coder", "Reviewer", "openai", "anthropic"):
            assert forbidden not in identifiers

    def test_methodology_manifest_v2_confirms_zero_calls(self):
        m = json.loads((TRACK_ROOT / "methodology_manifest_v2.json").read_text())
        assert "zero calls" in m["zero_coding_agent_calls_confirmation"]


# ============================================================= 11. schedule_v2 structure
class TestScheduleV2Structure:
    def test_schedule_v2_has_exactly_180_task_arm_repetition_entries(self):
        sched = json.loads((RESULTS_DIR / "execution_schedule_v2.json").read_text())
        total = sum(len(b["arm_order"]) for b in sched["blocks"])
        assert total == 180
        assert sched["total_task_runs"] == 180

    def test_schedule_v2_has_36_blocks(self):
        sched = json.loads((RESULTS_DIR / "execution_schedule_v2.json").read_text())
        assert len(sched["blocks"]) == 36  # 12 tasks x 3 repetitions

    def test_every_block_contains_all_five_arms_exactly_once(self):
        sched = json.loads((RESULTS_DIR / "execution_schedule_v2.json").read_text())
        for block in sched["blocks"]:
            assert set(block["arm_order"]) == ARMS
            assert len(block["arm_order"]) == 5

    def test_schedule_v2_covers_all_12_v2_task_ids_three_times_each(self):
        sched = json.loads((RESULTS_DIR / "execution_schedule_v2.json").read_text())
        from collections import Counter
        counts = Counter(b["task_id"] for b in sched["blocks"])
        assert set(counts.keys()) == RETAINED_TASK_IDS | ADDED_TASK_IDS
        assert all(c == 3 for c in counts.values())

    def test_schedule_v2_differs_from_v1(self):
        v1 = json.loads((RESULTS_DIR / "execution_schedule.json").read_text())
        v2 = json.loads((RESULTS_DIR / "execution_schedule_v2.json").read_text())
        assert v1["schedule_sha256"] != v2["schedule_sha256"]
        assert v1["experiment_seed"] != v2["experiment_seed"]


# ============================================================= 12. V2 distribution
class TestV2Distribution:
    def test_language_split_6_6(self):
        manifest = json.loads((TASKS_DIR / "task_manifest_v2.json").read_text())
        assert manifest["language_counts"] == {"python": 6, "java": 6}

    def test_difficulty_split_4_4_4(self):
        manifest = json.loads((TASKS_DIR / "task_manifest_v2.json").read_text())
        assert manifest["difficulty_counts"] == {"low": 4, "medium": 4, "high": 4}

    def test_task_type_split_matches_v1_9_3(self):
        manifest = json.loads((TASKS_DIR / "task_manifest_v2.json").read_text())
        assert manifest["task_type_counts"] == {"bug_fix": 9, "feature": 3}

    def test_no_task_difficulty_relabeled_to_force_the_split(self):
        """The two removed tasks' difficulties (jib=medium, jackson-databind=high)
        must be matched exactly by the two added tasks, not achieved by
        relabeling any RETAINED task's difficulty."""
        full_v1 = json.loads((TASKS_DIR / "tasks_full.json").read_text())
        full_v2 = json.loads((TASKS_DIR / "tasks_v2.json").read_text())
        for tid in RETAINED_TASK_IDS:
            assert full_v1[tid]["difficulty"] == full_v2[tid]["difficulty"]
        assert full_v2["java-dubbo-11781"]["difficulty"] == "medium"
        assert full_v2["java-logstash-14058"]["difficulty"] == "high"


# ============================================================= 13. selected threshold matches calibration_v2
class TestThresholdMatchesCalibrationV2:
    def test_methodology_manifest_v2_threshold_matches_calibration_v2_manifest(self):
        methodology = json.loads((TRACK_ROOT / "methodology_manifest_v2.json").read_text())
        calibration = json.loads((CALIBRATION_DIR / "calibration_manifest_v2.json").read_text())
        assert methodology["selected_recovery_threshold"] == calibration["selected_threshold"]

    def test_methodology_manifest_v2_calibration_hash_matches_file(self):
        methodology = json.loads((TRACK_ROOT / "methodology_manifest_v2.json").read_text())
        calibration = json.loads((CALIBRATION_DIR / "calibration_manifest_v2.json").read_text())
        assert methodology["requirement_recovery_calibration_sha256"] == calibration["calibration_manifest_v2_sha256"]


# ============================================================= 14. all Track 1 artifacts untouched
class TestTrack1Untouched:
    def test_track1_lessons_v2_hash_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["lessons_v2_sha256"] == FROZEN_LESSONS_V2_SHA256

    def test_track1_embedding_artifact_hash_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["embedding"]["artifact_sha256"] == FROZEN_EMBEDDING_ARTIFACT_SHA256

    def test_track1_arm_e_threshold_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["arm_e_threshold"]["selected"] == FROZEN_ARM_E_THRESHOLD

    def test_track1_methodology_frozen_at_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["frozen_at"] == FROZEN_METHODOLOGY_FROZEN_AT


# ============================================================= 15. sandbox fixes documented and generic
class TestGenericSandboxFixesDocumented:
    def test_autocrlf_fix_present_at_both_materialization_sites(self):
        from experiments.coding_agents.stage_aware_architecture.runners import sandbox as sandbox_module
        source = inspect.getsource(sandbox_module)
        assert source.count('core.autocrlf') >= 2

    def test_patch_writes_use_explicit_lf_newline(self):
        from experiments.coding_agents.stage_aware_architecture.runners import sandbox as sandbox_module
        source = inspect.getsource(sandbox_module)
        assert source.count('newline="\\n"') >= 3

    def test_environment_manifest_v2_documents_the_fixes(self):
        manifest = json.loads((TASKS_DIR / "environment_manifest_v2.json").read_text())
        assert len(manifest["sandbox_fixes_applied_globally"]) >= 2

    def test_maven_reactor_scope_fix_applies_only_to_dubbo(self):
        from experiments.coding_agents.stage_aware_architecture.runners import toolchain
        assert set(toolchain.JAVA_TASK_MAVEN_REACTOR_SCOPE.keys()) == {"java-dubbo-11781"}
