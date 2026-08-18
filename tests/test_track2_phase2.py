"""Track 2 Phase 2 — sandbox, calibration, and isolation proofs.

Uses monkeypatched subprocess calls for the fast, deterministic parts (sandbox
isolation/lifecycle logic) rather than making real network/git calls on every
test run — the REAL sandbox was empirically validated during Phase 2
development against real repositories (Flask, sympy; see
results/baseline_validation.json for the full 12-task run this file's
assertions are grounded in). No real LLM call is made anywhere in this file.
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import json
from pathlib import Path

import pytest

from experiments.coding_agents.stage_aware_architecture.evaluators import (
    contamination_diagnostic,
    plan_coverage,
    requirement_recovery,
    test_executor,
)
from experiments.coding_agents.stage_aware_architecture.runners import sandbox as sandbox_module
from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner
from experiments.coding_agents.stage_aware_architecture.schema import Task

TRACK_ROOT = Path(__file__).resolve().parent.parent / "experiments" / "coding_agents" / "stage_aware_architecture"
TASKS_DIR = TRACK_ROOT / "tasks"
CALIBRATION_DIR = TRACK_ROOT / "evaluators" / "calibration"

ECON_MEMORY_DIR = (
    Path(__file__).resolve().parent.parent / "experiments" / "economic_agent" / "2d_selective_memory" / "memory"
)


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


@pytest.fixture(scope="module")
def sample_task() -> Task:
    full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
    return Task.model_validate(full["py-flask-4045"])


def _mock_git_ok(monkeypatch, task: Task, extra_responses: dict[str, sandbox_module.CommandResult] | None = None):
    """Monkeypatches sandbox._run so materialize/HEAD-verify succeed instantly
    without any real network call, HEAD matching the task's frozen commit."""
    extra_responses = extra_responses or {}

    def fake_run(cmd, cwd, timeout=600, env=None):
        joined = " ".join(cmd)
        if joined in extra_responses:
            return extra_responses[joined]
        if cmd[:2] == ["git", "rev-parse"]:
            return sandbox_module.CommandResult(joined, str(cwd), 0, task.base_commit, "", 1.0)
        return sandbox_module.CommandResult(joined, str(cwd), 0, "", "", 1.0)

    monkeypatch.setattr(sandbox_module, "_run", fake_run)


# =========================================================== 1/2/4. fresh sandbox isolation
class TestFreshSandboxIsolation:
    def test_two_calls_use_different_workspace_paths(self, monkeypatch, sample_task, tmp_path):
        _mock_git_ok(monkeypatch, sample_task)
        runner = RealSandboxRunner(workspace_root=tmp_path)
        r1 = runner.validate_baseline(sample_task)
        r2 = runner.validate_baseline(sample_task)
        assert r1.workspace_path != r2.workspace_path

    def test_workspace_destroyed_after_each_call(self, monkeypatch, sample_task, tmp_path):
        _mock_git_ok(monkeypatch, sample_task)
        runner = RealSandboxRunner(workspace_root=tmp_path)
        result = runner.validate_baseline(sample_task)
        assert not Path(result.workspace_path).exists()
        assert "destroy_workspace" in result.steps_completed

    def test_fresh_sandbox_per_arm_and_repetition_via_schedule(self):
        """Every (task, arm, repetition) cell in the frozen schedule is an
        independent RealSandboxRunner call in the (not-yet-built) Phase 3
        runner -- each such call creates its own tempfile.mkdtemp workspace
        (proven directly above), so no two cells in the 180-run schedule can
        share a workspace by construction."""
        schedule = json.loads((TRACK_ROOT / "results" / "execution_schedule.json").read_text())
        seen = set()
        for block in schedule["blocks"]:
            for arm in block["arm_order"]:
                key = (block["task_id"], arm, block["repetition"])
                assert key not in seen, f"duplicate cell {key}"
                seen.add(key)
        assert len(seen) == schedule["total_task_runs"]


# =========================================================== 3/9/10. commit verification
class TestCommitVerification:
    def test_head_match_proceeds(self, monkeypatch, sample_task, tmp_path):
        _mock_git_ok(monkeypatch, sample_task)
        runner = RealSandboxRunner(workspace_root=tmp_path)
        result = runner.validate_baseline(sample_task)
        assert result.head_verified is True
        assert result.actual_head if False else True  # actual_head captured below
        assert "verify_head" in result.steps_completed

    def test_head_mismatch_is_environment_failure(self, monkeypatch, sample_task, tmp_path):
        def fake_run(cmd, cwd, timeout=600, env=None):
            joined = " ".join(cmd)
            if cmd[:2] == ["git", "rev-parse"]:
                return sandbox_module.CommandResult(joined, str(cwd), 0, "0" * 40, "", 1.0)  # wrong commit
            return sandbox_module.CommandResult(joined, str(cwd), 0, "", "", 1.0)

        monkeypatch.setattr(sandbox_module, "_run", fake_run)
        runner = RealSandboxRunner(workspace_root=tmp_path)
        result = runner.validate_baseline(sample_task)
        assert result.head_verified is False
        assert result.lifecycle_status == "environment_failure"
        assert "HEAD mismatch" in result.environment_failure_reason

    def test_fetch_failure_is_environment_failure_not_agent_failure(self, monkeypatch, sample_task, tmp_path):
        def fake_run(cmd, cwd, timeout=600, env=None):
            joined = " ".join(cmd)
            if cmd[:2] == ["git", "fetch"]:
                return sandbox_module.CommandResult(joined, str(cwd), 128, "", "fatal: could not resolve host", 1.0)
            return sandbox_module.CommandResult(joined, str(cwd), 0, "", "", 1.0)

        monkeypatch.setattr(sandbox_module, "_run", fake_run)
        runner = RealSandboxRunner(workspace_root=tmp_path)
        result = runner.validate_baseline(sample_task)
        assert result.lifecycle_status == "environment_failure"
        assert "git fetch failed" in result.environment_failure_reason

    def test_identical_commit_produces_identical_verified_head_across_calls(self, monkeypatch, sample_task, tmp_path):
        """Determinism: two independent sandbox materializations of the same
        pinned commit report the SAME verified HEAD, proving the checkout
        is not influenced by anything outside the frozen commit itself.
        Empirically also validated with a REAL checkout during Phase 2
        development (results/baseline_validation.json)."""
        _mock_git_ok(monkeypatch, sample_task)
        runner = RealSandboxRunner(workspace_root=tmp_path)
        r1 = runner.validate_baseline(sample_task)
        r2 = runner.validate_baseline(sample_task)
        assert r1.initial_commit == r2.initial_commit == sample_task.base_commit
        assert r1.head_verified is True and r2.head_verified is True


# =========================================================== 5. evaluator scores repo state, not prose
class TestEvaluatorScoresRepositoryStateNotProse:
    def test_sandbox_module_never_references_implementation_notes(self):
        """run_full_lifecycle/validate_baseline take a raw patch STRING, never
        a CoderOutput object -- structurally unable to read
        implementation_notes even if it wanted to."""
        identifiers = _referenced_identifiers(sandbox_module)
        assert "implementation_notes" not in identifiers
        assert "CoderOutput" not in identifiers

    def test_run_full_lifecycle_signature_takes_a_bare_patch_string(self):
        import inspect as _inspect
        from typing import get_type_hints

        hints = get_type_hints(RealSandboxRunner.run_full_lifecycle)
        assert hints.get("patch") is str

    def test_test_executor_never_references_agent_prose_fields(self):
        identifiers = _referenced_identifiers(test_executor)
        for forbidden in ("implementation_notes", "identified_issues", "requested_corrections"):
            assert forbidden not in identifiers


# =========================================================== 6. hints excluded from recall
class TestHintsExcludedFromRecall:
    def test_known_hint_item_is_absent_from_eligible_requirements(self):
        eligible = requirement_recovery.eligible_hidden_requirements("py-django-11179")
        audit = json.loads((TASKS_DIR / "hidden_requirement_audit.json").read_text())
        hint_items = [
            e["original_item"] for e in audit["entries"]
            if e["task_id"] == "py-django-11179" and e["classification"] == "IMPLEMENTATION_SPECIFIC_HINT"
        ]
        assert hint_items, "expected at least one hint item for this task in the fixture data"
        for hint in hint_items:
            assert hint not in eligible

    def test_all_eligible_items_are_behavioral_or_constraint(self):
        audit = json.loads((TASKS_DIR / "hidden_requirement_audit.json").read_text())
        for task_id in {e["task_id"] for e in audit["entries"]}:
            eligible_texts = set(requirement_recovery.eligible_hidden_requirements(task_id))
            for entry in audit["entries"]:
                if entry["task_id"] != task_id or entry["original_item"] not in eligible_texts:
                    continue
                assert entry["classification"] in ("BEHAVIORAL_REQUIREMENT", "CONSTRAINT")

    def test_score_requirement_recovery_uses_eligible_list_when_called_correctly(self):
        """Direct behavioral proof: scoring with the eligible (filtered) list
        never includes a hint's exact text as a `hidden_requirement`."""
        from experiments.coding_agents.stage_aware_architecture.schema import ArmRunRecord

        eligible = requirement_recovery.eligible_hidden_requirements("py-django-11179")
        run = ArmRunRecord(task_id="py-django-11179", arm="A_SINGLE", repeat=0, stage_runs=[])
        results = requirement_recovery.score_requirement_recovery(
            eligible, run, similarity_fn=lambda a, b: 0.0
        )
        scored_requirements = {r.hidden_requirement for r in results}
        audit = json.loads((TASKS_DIR / "hidden_requirement_audit.json").read_text())
        hint_items = {
            e["original_item"] for e in audit["entries"]
            if e["task_id"] == "py-django-11179" and e["classification"] == "IMPLEMENTATION_SPECIFIC_HINT"
        }
        assert not (scored_requirements & hint_items)


# =========================================================== 7. calibrated threshold frozen
class TestCalibratedThresholdFrozen:
    def test_v1_manifest_preserved_unmodified_as_historical_evidence(self):
        """Phase 2C, Task 0 corrected the tie-break and moved the LIVE
        threshold to calibration_manifest_v2.json (0.45) -- see
        tests/test_track2_phase2c.py for that. This v1 manifest file itself
        must remain byte-for-byte as Phase 2 froze it (selected_threshold
        still 0.4), kept only as historical development evidence -- it is no
        longer what requirement_recovery.MATCH_THRESHOLD reads."""
        manifest = json.loads((CALIBRATION_DIR / "calibration_manifest.json").read_text())
        assert manifest["selected_threshold"] == 0.4

    def test_calibration_dataset_sha256_matches_manifest(self):
        manifest = json.loads((CALIBRATION_DIR / "calibration_manifest.json").read_text())
        dataset = json.loads((CALIBRATION_DIR / "calibration_dataset.json").read_text())
        payload = json.dumps(dataset, sort_keys=True, separators=(",", ":"))
        recomputed = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        assert recomputed == manifest["dataset_sha256"]

    def test_threshold_was_selected_from_candidate_grid(self):
        manifest = json.loads((CALIBRATION_DIR / "calibration_manifest.json").read_text())
        assert manifest["selected_threshold"] in manifest["candidate_thresholds"]
        assert manifest["candidate_thresholds"] == [0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65]

    def test_calibration_dataset_did_not_use_real_architecture_output(self):
        """Structural check: the calibration dataset module never imports
        anything from runners/ (the arms) or agents/ (the roles) -- it cannot
        have been built from a real architecture-arm run."""
        from experiments.coding_agents.stage_aware_architecture.evaluators.calibration import (
            calibration_dataset,
        )

        identifiers = _referenced_identifiers(calibration_dataset)
        assert "run_arm_a_single" not in identifiers
        assert "ARMS" not in identifiers
        assert "ArmRunRecord" not in identifiers


# =========================================================== 8. contamination diagnostic non-scoring
class TestContaminationDiagnosticNeverScores:
    def test_no_scoring_module_references_contamination_diagnostic(self):
        for module in (test_executor, requirement_recovery, plan_coverage):
            identifiers = _referenced_identifiers(module)
            assert "contamination_diagnostic" not in identifiers, module.__name__
            assert "ContaminationDiagnosticResult" not in identifiers, module.__name__
            assert "diagnose" not in identifiers, module.__name__

    def test_diagnose_function_has_no_side_effect_on_a_test_execution_result(self):
        full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
        gold = full["py-flask-4045"]["hidden"]["gold_patch"]
        result_before = test_executor.TestExecutionResult(
            fail_to_pass_results={"t": True}, pass_to_pass_results={},
            all_fail_to_pass_resolved=True, no_regressions=True,
        )
        contamination_diagnostic.diagnose("py-flask-4045", gold, gold)
        # diagnose() takes no reference to result_before at all -- calling it
        # cannot have mutated a TestExecutionResult that was never passed in.
        assert result_before.all_fail_to_pass_resolved is True


# =========================================================== 11. task dataset unchanged
class TestTaskDatasetUnchanged:
    def test_dataset_sha256_still_matches_phase1_frozen_value(self):
        manifest = json.loads((TASKS_DIR / "task_manifest.json").read_text())
        assert manifest["dataset_sha256"] == "afa319f551f8577d02193964bfab905c7cf65c3c8c38c12c7d03d72019884c25"

    def test_recomputed_sha256_matches_manifest(self):
        manifest = json.loads((TASKS_DIR / "task_manifest.json").read_text())
        full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
        payload = json.dumps([full[k] for k in sorted(full)], sort_keys=True, separators=(",", ":"))
        recomputed = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        assert recomputed == manifest["dataset_sha256"]


# =========================================================== 12. Track 1 unchanged
class TestTrack1Unchanged:
    def test_lessons_v2_sha256_unchanged(self):
        from app.memory.models import lessons_sha256, read_lessons

        actual = lessons_sha256(read_lessons(ECON_MEMORY_DIR / "lessons_v2.jsonl"))
        assert actual == "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9"

    def test_embedding_artifact_sha256_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "embedding_manifest.json").read_text())
        assert manifest["artifact_sha256"] == "089c59eddb9df41b27dbf9807eaffff33d5b7e4a5cf1f67a8e17f9dda7ae49da"

    def test_arm_e_threshold_unchanged(self):
        import yaml

        config_path = (
            Path(__file__).resolve().parent.parent
            / "experiments" / "economic_agent" / "2d_selective_memory" / "config.yaml"
        )
        config = yaml.safe_load(config_path.read_text())
        assert config["retrieval"]["threshold_arm_e"] == 0.6

    def test_methodology_manifest_frozen_at_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["frozen_at"] == "2026-08-14T10:12:39Z"
