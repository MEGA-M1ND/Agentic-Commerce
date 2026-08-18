"""Track 2 Phase 2G — final transport hardening + tool-budget diagnostic
regression tests.

Written and run BEFORE any real LLM call in this phase (Task 5's explicit
ordering, same discipline as Phase 2E/2F). Git network retry is tested by
monkeypatching sandbox.py's module-level `_run` (never a real network call);
the tool-budget diagnostic is tested both on synthetic inputs and against
the real, already-collected Phase 2F evidence.
"""
from __future__ import annotations

import ast
import inspect
import json
import textwrap
from pathlib import Path

import pytest

from experiments.coding_agents.stage_aware_architecture.agents import coder as coder_module
from experiments.coding_agents.stage_aware_architecture.runners import arms as arms_module
from experiments.coding_agents.stage_aware_architecture.runners import sandbox as sandbox_module
from experiments.coding_agents.stage_aware_architecture.runners._diagnose_v2f_mockito_tool_budget import (
    BROWSING_CEILING_IF_NO_PARALLELISM,
    _classify,
    build_diagnostic,
)
from experiments.coding_agents.stage_aware_architecture.runners.sandbox import CommandResult, RealSandboxRunner

TRACK_ROOT = Path(__file__).resolve().parent.parent / "experiments" / "coding_agents" / "stage_aware_architecture"
TASKS_DIR = TRACK_ROOT / "tasks"


def _referenced_identifiers(obj) -> set[str]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(obj)))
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


def _fake_result(cmd, cwd, exit_code, stderr, duration_ms=5.0) -> CommandResult:
    return CommandResult(command=" ".join(cmd), cwd=str(cwd), exit_code=exit_code, stdout="", stderr=stderr, duration_ms=duration_ms)


# ============================================================= 1. transient network failures retry
class TestGitNetworkRetryTransient:
    def test_transient_failure_retries_and_eventually_succeeds(self, monkeypatch, tmp_path):
        sandbox = RealSandboxRunner()
        calls = {"n": 0}

        def fake_run(cmd, cwd, timeout=900, env=None):
            calls["n"] += 1
            if calls["n"] < 3:
                return _fake_result(cmd, cwd, 1, "fatal: unable to access 'x': Could not resolve host: github.com")
            return _fake_result(cmd, cwd, 0, "")

        monkeypatch.setattr(sandbox_module, "_run", fake_run)
        monkeypatch.setattr(sandbox_module.time, "sleep", lambda s: None)

        result = sandbox._run_git_fetch_with_retry(["git", "fetch"], tmp_path, timeout=10)
        assert result.exit_code == 0
        assert calls["n"] == 3
        assert [a["classification"] for a in sandbox.network_retry_log] == ["transient_network", "transient_network", "success"]

    def test_connection_reset_is_classified_transient(self):
        assert sandbox_module._classify_git_error("Recv failure: Connection reset by peer") == "transient_network"

    def test_dns_failure_is_classified_transient(self):
        assert sandbox_module._classify_git_error("Could not resolve host: github.com") == "transient_network"


# ============================================================= 2. non-transient failures never retry
class TestGitNetworkRetryNonTransient:
    def test_unknown_commit_does_not_retry(self, monkeypatch, tmp_path):
        sandbox = RealSandboxRunner()
        calls = {"n": 0}

        def fake_run(cmd, cwd, timeout=900, env=None):
            calls["n"] += 1
            return _fake_result(cmd, cwd, 128, "fatal: couldn't find remote ref deadbeefdeadbeefdeadbeef")

        monkeypatch.setattr(sandbox_module, "_run", fake_run)
        result = sandbox._run_git_fetch_with_retry(["git", "fetch"], tmp_path, timeout=10)
        assert result.exit_code != 0
        assert calls["n"] == 1
        assert sandbox.network_retry_log[0]["classification"] == "non_transient"

    def test_unknown_commit_classified_non_transient(self):
        assert sandbox_module._classify_git_error("fatal: couldn't find remote ref abc123") == "non_transient"

    def test_generic_non_network_error_classified_non_transient(self):
        assert sandbox_module._classify_git_error("fatal: not a git repository") == "non_transient"

    def test_empty_stderr_classified_non_transient(self):
        assert sandbox_module._classify_git_error("") == "non_transient"


# ============================================================= 3. failed attempts remain logged
class TestFailedAttemptsLogged:
    def test_every_attempt_records_required_fields(self, monkeypatch, tmp_path):
        sandbox = RealSandboxRunner()

        def fake_run(cmd, cwd, timeout=900, env=None):
            return _fake_result(cmd, cwd, 1, "Connection timed out")

        monkeypatch.setattr(sandbox_module, "_run", fake_run)
        monkeypatch.setattr(sandbox_module.time, "sleep", lambda s: None)

        sandbox._run_git_fetch_with_retry(["git", "fetch"], tmp_path, timeout=10)
        assert len(sandbox.network_retry_log) > 0
        for attempt in sandbox.network_retry_log:
            assert set(attempt.keys()) >= {"attempt", "stderr", "latency_ms", "classification"}
            assert attempt["classification"] in ("transient_network", "non_transient", "success")

    def test_retry_log_reset_between_calls(self, monkeypatch, tmp_path):
        """network_retry_log reflects only the MOST RECENT fetch -- a
        second, clean call must not carry over a prior failing call's log."""
        sandbox = RealSandboxRunner()
        state = {"first": True}

        def fake_run(cmd, cwd, timeout=900, env=None):
            if state["first"]:
                state["first"] = False
                return _fake_result(cmd, cwd, 1, "Connection timed out")
            return _fake_result(cmd, cwd, 0, "")

        monkeypatch.setattr(sandbox_module, "_run", fake_run)
        monkeypatch.setattr(sandbox_module.time, "sleep", lambda s: None)
        sandbox._run_git_fetch_with_retry(["git", "fetch"], tmp_path, timeout=10)
        assert len(sandbox.network_retry_log) == 2  # 1 failure + 1 success

        def fake_run_clean(cmd, cwd, timeout=900, env=None):
            return _fake_result(cmd, cwd, 0, "")

        monkeypatch.setattr(sandbox_module, "_run", fake_run_clean)
        sandbox._run_git_fetch_with_retry(["git", "fetch"], tmp_path, timeout=10)
        assert len(sandbox.network_retry_log) == 1  # reset, only this call's single clean attempt


# ============================================================= 4. maximum retry count is bounded
class TestRetryCountBounded:
    def test_retry_policy_is_small_and_frozen(self):
        assert sandbox_module.GIT_NETWORK_RETRY_MAX_ATTEMPTS == 3
        assert sandbox_module.GIT_NETWORK_RETRY_BACKOFF_SECONDS == (2, 4)
        assert len(sandbox_module.GIT_NETWORK_RETRY_BACKOFF_SECONDS) == sandbox_module.GIT_NETWORK_RETRY_MAX_ATTEMPTS - 1

    def test_persistent_transient_failure_stops_at_max_attempts(self, monkeypatch, tmp_path):
        sandbox = RealSandboxRunner()
        calls = {"n": 0}

        def fake_run(cmd, cwd, timeout=900, env=None):
            calls["n"] += 1
            return _fake_result(cmd, cwd, 1, "Could not resolve host: github.com")

        monkeypatch.setattr(sandbox_module, "_run", fake_run)
        monkeypatch.setattr(sandbox_module.time, "sleep", lambda s: None)

        result = sandbox._run_git_fetch_with_retry(["git", "fetch"], tmp_path, timeout=10)
        assert result.exit_code != 0
        assert calls["n"] == sandbox_module.GIT_NETWORK_RETRY_MAX_ATTEMPTS
        assert len(sandbox.network_retry_log) == sandbox_module.GIT_NETWORK_RETRY_MAX_ATTEMPTS
        assert all(a["classification"] == "transient_network" for a in sandbox.network_retry_log)


# ============================================================= 5. tool-budget diagnostic distinguishes saturation from voluntary stop
class TestToolBudgetDiagnosticClassification:
    def test_at_ceiling_zero_edit_classified_saturated(self):
        label, evidence = _classify(BROWSING_CEILING_IF_NO_PARALLELISM, 0, True, "")
        assert label == "A"

    def test_exceeds_ceiling_zero_edit_classified_saturated(self):
        label, evidence = _classify(BROWSING_CEILING_IF_NO_PARALLELISM + 5, 0, True, "")
        assert label == "A"

    def test_well_below_ceiling_with_explicit_rationale_classified_voluntary(self):
        label, evidence = _classify(2, 0, True, "No change needed -- already correctly implemented in this commit.")
        assert label == "B"

    def test_stage_not_ok_classified_structured_output_failure(self):
        label, evidence = _classify(0, 0, False, "")
        assert label == "C"

    def test_any_successful_edit_call_is_not_a_zero_edit_case(self):
        label, evidence = _classify(3, 1, True, "")
        assert label == "D"

    def test_does_not_infer_saturation_solely_from_absence_of_edit(self):
        """A call well below the ceiling with NO rationale is ambiguous
        (classified D, not forced into A) -- absence of edit alone must
        never be sufficient for a SATURATED verdict."""
        label, evidence = _classify(1, 0, True, "")
        assert label != "A"


# ============================================================= 6. Phase 2F Mockito evidence: majority verification (real data, no new LLM calls)
class TestV2FMockitoDiagnosticRealEvidence:
    def test_majority_of_completing_mockito_coder_calls_are_saturated(self):
        diag = build_diagnostic()
        assert diag["total_calls_analyzed"] >= 5
        assert diag["majority_is_tool_budget_saturated"] is True
        assert diag["counts_by_classification"]["A"] > diag["total_calls_analyzed"] / 2

    def test_diagnostic_never_classifies_solely_on_empty_patch(self):
        diag = build_diagnostic()
        for row in diag["rows"]:
            if row["classification"] == "A":
                assert "ceiling" in row["classification_evidence"].lower() or "budget" in row["classification_evidence"].lower()


# ============================================================= 7. final turn limit identical across every arm/language/stage
class TestToolBudgetUniform:
    def test_shared_constant_is_12(self):
        assert coder_module.MAX_TOOL_ITERATIONS == 12

    def test_run_coder_and_run_coder_revision_default_to_the_shared_constant(self):
        sig_coder = inspect.signature(coder_module.run_coder)
        sig_revision = inspect.signature(coder_module.run_coder_revision)
        assert sig_coder.parameters["max_tool_iterations"].default == coder_module.MAX_TOOL_ITERATIONS
        assert sig_revision.parameters["max_tool_iterations"].default == coder_module.MAX_TOOL_ITERATIONS

    def test_no_arm_overrides_the_shared_tool_budget(self):
        arms_src = inspect.getsource(arms_module)
        assert "max_tool_iterations" not in arms_src


# ============================================================= 8. hidden evaluator information remains inaccessible
class TestHiddenInfoStillInaccessible:
    def test_git_retry_machinery_never_references_hidden_fields(self):
        forbidden = {"TaskHidden", "gold_patch", "test_patch", "fail_to_pass_tests", "pass_to_pass_tests"}
        for fn in (RealSandboxRunner._run_git_fetch_with_retry, sandbox_module._classify_git_error):
            hit = forbidden & _referenced_identifiers(fn)
            assert not hit, f"{fn.__name__} references {hit}"


# ============================================================= 9. system-generated diffs remain authoritative
class TestSystemDiffStillAuthoritative:
    def test_finish_tool_still_has_no_patch_field_after_budget_change(self):
        props = coder_module._FINISH_TOOL["input_schema"]["properties"]
        assert "patch" not in props

    def test_coder_module_still_never_reads_a_model_authored_patch(self):
        src = inspect.getsource(coder_module)
        assert "raw[\"patch\"]" not in src
        assert "raw['patch']" not in src


# ============================================================= 10. Benchmark V2 integrity
class TestBenchmarkV2StillUnchanged:
    def test_task_dataset_v2_hash_unchanged(self):
        manifest = json.loads((TASKS_DIR / "task_manifest_v2.json").read_text())
        assert manifest["dataset_sha256"] == "dae9c0069544f5cb952cf10b0773a9665ee82a8f3795c033460efeda7235cf9c"

    def test_environment_manifest_v2_hash_unchanged(self):
        manifest = json.loads((TASKS_DIR / "environment_manifest_v2.json").read_text())
        assert manifest["manifest_sha256"] == "f504d2662a5ee6f33ae9d9ca12423e5dc564f3e29f2c969ab6209d601a21cabd"

    def test_methodology_v3_and_v4_preserved_unmodified(self):
        v3 = json.loads((TRACK_ROOT / "methodology_manifest_v3.json").read_text())
        assert v3["methodology_manifest_v3_sha256"] == "75b2122e83eb603246b030e2b68785214d289eee8ccb0351f2f1a3c7d8dcc159"
        v4 = json.loads((TRACK_ROOT / "methodology_manifest_v4.json").read_text())
        assert v4["methodology_manifest_v4_sha256"] == "f7385e2c95ef1f2de5aa96b8efb9b0524157c03e96ebdae0f4242429a096c1c9"

    def test_requirement_recovery_threshold_still_045(self):
        from experiments.coding_agents.stage_aware_architecture.evaluators import requirement_recovery
        assert requirement_recovery.MATCH_THRESHOLD == 0.45


# ============================================================= 11. methodology v5 manifest
class TestMethodologyV5Manifest:
    def test_v5_manifest_exists_and_is_frozen(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v5.json").read_text())
        assert manifest["frozen"] is True
        assert manifest["architecture_version"] == "v5"

    def test_v5_stage_call_counts_match_arms_module(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v5.json").read_text())
        for arm_id, expected_calls in arms_module.CALLS_PER_ARM.items():
            assert manifest["stage_call_counts"][arm_id] == expected_calls

    def test_v5_repo_tool_max_iterations_matches_code(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v5.json").read_text())
        assert manifest["repository_tools"]["max_tool_iterations"] == coder_module.MAX_TOOL_ITERATIONS

    def test_v5_threshold_still_045(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v5.json").read_text())
        assert manifest["selected_recovery_threshold"] == 0.45
