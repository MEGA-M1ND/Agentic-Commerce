"""Track 2 Phase 2F — deterministic code-edit transport + final resmoke
regression tests.

Written and run BEFORE any real LLM call in this phase (Task 9's explicit
ordering, same discipline as Phase 2E's Task 7). Everything here is
deterministic: repo_tools.py's edit tools and sandbox.py's diff-capture/
apply-check methods are tested against REAL local git repositories (via
subprocess, no network) rather than mocked, so "the diff really reproduces
the real edits" and "the diff really applies to a fresh checkout" are
behavioral proofs, not assumptions. Every LLM API boundary is monkeypatched
exactly as in prior phases' test files.
"""
from __future__ import annotations

import inspect
import json
import subprocess
from pathlib import Path

import pytest

from experiments.coding_agents.stage_aware_architecture.agents import coder as coder_module
from experiments.coding_agents.stage_aware_architecture.agents.llm_client import (
    FROZEN_MODEL,
    MAX_TOKENS,
    RETRY_BACKOFF_SECONDS,
)
from experiments.coding_agents.stage_aware_architecture.evaluators import plan_coverage, requirement_recovery
from experiments.coding_agents.stage_aware_architecture.runners import arms as arms_module
from experiments.coding_agents.stage_aware_architecture.runners import repo_tools
from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner
from experiments.coding_agents.stage_aware_architecture.schema import (
    ArmRunRecord,
    PlannerOutput,
    ReviewerOutput,
    StageRunRecord,
    TaskVisible,
)

TRACK_ROOT = Path(__file__).resolve().parent.parent / "experiments" / "coding_agents" / "stage_aware_architecture"
TASKS_DIR = TRACK_ROOT / "tasks"


def _referenced_identifiers(obj) -> set[str]:
    """AST-based (not substring) identifier check -- mirrors the identically
    named helpers in test_track2_stage_aware.py / test_track2_phase2e.py."""
    import ast
    import textwrap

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


def _run_git(args, cwd) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True)


def _init_local_origin(tmp_path: Path) -> tuple[Path, str]:
    """A real, local (no network) git repository with one commit -- stands
    in for a GitHub base_commit checkout in these offline tests."""
    origin = tmp_path / "origin_repo"
    origin.mkdir()
    _run_git(["init", "-q"], origin)
    _run_git(["config", "user.email", "t2-test@local"], origin)
    _run_git(["config", "user.name", "t2-test"], origin)
    _run_git(["config", "core.autocrlf", "false"], origin)
    (origin / "a.txt").write_text("hello\n", newline="\n")
    (origin / "src").mkdir()
    (origin / "src" / "b.py").write_text("VALUE = 1\n", newline="\n")
    _run_git(["add", "-A"], origin)
    _run_git(["-c", "commit.gpgsign=false", "commit", "-q", "-m", "init"], origin)
    sha = _run_git(["rev-parse", "HEAD"], origin).stdout.strip()
    return origin, sha


@pytest.fixture()
def local_origin(tmp_path):
    return _init_local_origin(tmp_path)


# ============================================================= 1. edit tools correctness
class TestEditToolsCorrectness:
    def test_replace_in_file_requires_exact_unique_match(self, tmp_path):
        f = tmp_path / "x.txt"
        f.write_text("alpha\nbeta\nalpha\n")

        # zero matches
        _, call = repo_tools.replace_in_file(tmp_path, "x.txt", "gamma", "delta")
        assert call.error == "no_match"

        # ambiguous (2 matches)
        _, call = repo_tools.replace_in_file(tmp_path, "x.txt", "alpha", "ALPHA")
        assert call.error == "ambiguous_match"
        assert f.read_text() == "alpha\nbeta\nalpha\n"  # unchanged on ambiguity

        # unique match succeeds
        _, call = repo_tools.replace_in_file(tmp_path, "x.txt", "beta", "BETA")
        assert call.error is None
        assert f.read_text() == "alpha\nBETA\nalpha\n"
        assert call.file_sha256_after is not None

    def test_replace_in_file_records_hashes_not_full_text(self, tmp_path):
        f = tmp_path / "x.txt"
        f.write_text("secret-content-here\n")
        _, call = repo_tools.replace_in_file(tmp_path, "x.txt", "secret-content-here", "replaced")
        assert "secret-content-here" not in json.dumps(call.args)
        assert "old_text_sha256" in call.args
        assert "new_text_sha256" in call.args

    def test_replace_in_file_path_escape_rejected(self, tmp_path):
        _, call = repo_tools.replace_in_file(tmp_path, "../../etc/passwd", "a", "b")
        assert call.error == "path_escape"

    def test_replace_in_file_missing_file(self, tmp_path):
        _, call = repo_tools.replace_in_file(tmp_path, "does/not/exist.txt", "a", "b")
        assert call.error == "not_found"

    def test_create_file_creates_new_file(self, tmp_path):
        result_text, call = repo_tools.create_file(tmp_path, "new/nested/file.py", "print('hi')\n")
        assert call.error is None
        assert (tmp_path / "new" / "nested" / "file.py").read_text() == "print('hi')\n"
        assert call.file_sha256_after is not None
        assert "OK" in result_text

    def test_create_file_refuses_to_overwrite_existing(self, tmp_path):
        f = tmp_path / "existing.txt"
        f.write_text("original\n")
        _, call = repo_tools.create_file(tmp_path, "existing.txt", "clobbered\n")
        assert call.error == "already_exists"
        assert f.read_text() == "original\n"

    def test_create_file_path_escape_rejected(self, tmp_path):
        _, call = repo_tools.create_file(tmp_path, "../outside.txt", "x")
        assert call.error == "path_escape"

    def test_tool_schemas_and_dispatch_include_five_tools(self):
        names = {t["name"] for t in repo_tools.TOOL_SCHEMAS}
        assert names == {"list_tree", "read_file", "search_code", "replace_in_file", "create_file"}
        assert set(repo_tools.DISPATCH.keys()) == names

    def test_execute_tool_dispatches_edit_tools_correctly(self, tmp_path):
        (tmp_path / "f.txt").write_text("one\n")
        result_text, call = repo_tools.execute_tool(tmp_path, "replace_in_file", {"path": "f.txt", "old_text": "one", "new_text": "two"})
        assert call.tool_name == "replace_in_file"
        assert (tmp_path / "f.txt").read_text() == "two\n"

        result_text, call = repo_tools.execute_tool(tmp_path, "create_file", {"path": "g.txt", "content": "new\n"})
        assert call.tool_name == "create_file"
        assert (tmp_path / "g.txt").read_text() == "new\n"

    def test_no_delete_file_tool(self):
        """Phase 2F, Task 2's explicit scope decision -- delete_file was
        considered and not added (neither smoke task plausibly needs it);
        recorded here so the decision is checkable, not just asserted in a
        docstring."""
        assert "delete_file" not in repo_tools.DISPATCH
        assert "delete_file" not in {t["name"] for t in repo_tools.TOOL_SCHEMAS}


# ============================================================= 2. hidden data still inaccessible via the extended tool set
class TestEditToolsCannotAccessHiddenData:
    def test_replace_in_file_and_create_file_never_reference_hidden_fields(self):
        forbidden = {"TaskHidden", "gold_patch", "test_patch", "fail_to_pass_tests", "pass_to_pass_tests", "behavioral_constraints"}
        for fn in (repo_tools.replace_in_file, repo_tools.create_file):
            hit = forbidden & _referenced_identifiers(fn)
            assert not hit, f"{fn.__name__} references {hit}"

    def test_edit_tools_use_the_same_safe_join_as_read_tools(self):
        replace_src = inspect.getsource(repo_tools.replace_in_file)
        create_src = inspect.getsource(repo_tools.create_file)
        assert "_safe_join" in replace_src
        assert "_safe_join" in create_src


# ============================================================= 3. system-generated diff reproduces real edits
class TestSystemGeneratedDiffCapture:
    def test_capture_system_diff_reflects_real_replace_in_file_edit(self, local_origin, tmp_path):
        origin, base_commit = local_origin
        ws = tmp_path / "coder_ws"
        _run_git(["clone", "-q", "-c", "core.autocrlf=false", str(origin), str(ws)], tmp_path)
        _run_git(["config", "core.autocrlf", "false"], ws)

        repo_tools.replace_in_file(ws, "a.txt", "hello", "hello-edited")

        sandbox = RealSandboxRunner()
        diff = sandbox.capture_system_diff(ws, base_commit)
        assert diff.base_commit == base_commit
        assert "a.txt" in diff.changed_files
        assert "hello-edited" in diff.diff
        assert diff.diff_sha256  # non-empty for a non-empty diff

        import hashlib
        assert diff.diff_sha256 == hashlib.sha256(diff.diff.encode("utf-8")).hexdigest()

    def test_capture_system_diff_reflects_real_create_file(self, local_origin, tmp_path):
        origin, base_commit = local_origin
        ws = tmp_path / "coder_ws2"
        _run_git(["clone", "-q", "-c", "core.autocrlf=false", str(origin), str(ws)], tmp_path)
        _run_git(["config", "core.autocrlf", "false"], ws)

        repo_tools.create_file(ws, "src/new_module.py", "def f():\n    return 1\n")

        sandbox = RealSandboxRunner()
        diff = sandbox.capture_system_diff(ws, base_commit)
        assert "src/new_module.py" in diff.diff or "new_module.py" in diff.diff

    def test_capture_system_diff_empty_when_no_edits(self, local_origin, tmp_path):
        origin, base_commit = local_origin
        ws = tmp_path / "coder_ws3"
        _run_git(["clone", "-q", "-c", "core.autocrlf=false", str(origin), str(ws)], tmp_path)
        _run_git(["config", "core.autocrlf", "false"], ws)

        sandbox = RealSandboxRunner()
        diff = sandbox.capture_system_diff(ws, base_commit)
        assert diff.diff == ""
        assert diff.changed_files == []
        assert diff.diff_sha256 == ""

    def test_finish_editing_tool_has_no_patch_field(self):
        props = coder_module._FINISH_TOOL["input_schema"]["properties"]
        assert "patch" not in props
        assert "diff" not in props

    def test_coder_module_source_never_reads_a_patch_field_from_model_output(self):
        """The model's own words are never treated as the patch (Task 3) --
        coder.py's run_coder/run_coder_revision only ever return `raw`
        (the finish_editing input) untouched; they never construct a
        CoderOutput or reference raw['patch'] themselves."""
        src = inspect.getsource(coder_module)
        assert "raw[\"patch\"]" not in src
        assert "raw['patch']" not in src


# ============================================================= 4. patch validity invariant (apply-check)
class TestPatchValidityInvariant:
    def test_apply_check_succeeds_for_a_real_valid_diff(self, local_origin, tmp_path, monkeypatch):
        origin, base_commit = local_origin
        ws = tmp_path / "coder_ws"
        _run_git(["clone", "-q", "-c", "core.autocrlf=false", str(origin), str(ws)], tmp_path)
        _run_git(["config", "core.autocrlf", "false"], ws)
        repo_tools.replace_in_file(ws, "a.txt", "hello", "hello-edited")

        sandbox = RealSandboxRunner()
        diff = sandbox.capture_system_diff(ws, base_commit)

        def fake_materialize(task_visible):
            fresh = tmp_path / "fresh_checkout"
            _run_git(["clone", "-q", "-c", "core.autocrlf=false", str(origin), str(fresh)], tmp_path)
            _run_git(["config", "core.autocrlf", "false"], fresh)
            return fresh, None

        monkeypatch.setattr(sandbox, "materialize_coder_workspace", fake_materialize)
        task_visible = TaskVisible(
            task_id="t", repository="whatever/repo", base_commit=base_commit,
            language="python", problem_statement="x", environment_setup="x",
        )
        ok, err = sandbox.apply_check_against_fresh_checkout(task_visible, diff.diff)
        assert ok is True
        assert err is None

    def test_apply_check_fails_for_a_diff_generated_against_different_content(self, local_origin, tmp_path, monkeypatch):
        origin, base_commit = local_origin
        malformed_diff = (
            "diff --git a/a.txt b/a.txt\n"
            "index 0000000..1111111 100644\n"
            "--- a/a.txt\n"
            "+++ b/a.txt\n"
            "@@ -1,1 +1,1 @@\n"
            "-this line does not exist in the real file\n"
            "+replacement\n"
        )
        sandbox = RealSandboxRunner()

        def fake_materialize(task_visible):
            fresh = tmp_path / "fresh_checkout2"
            _run_git(["clone", "-q", "-c", "core.autocrlf=false", str(origin), str(fresh)], tmp_path)
            _run_git(["config", "core.autocrlf", "false"], fresh)
            return fresh, None

        monkeypatch.setattr(sandbox, "materialize_coder_workspace", fake_materialize)
        task_visible = TaskVisible(
            task_id="t", repository="whatever/repo", base_commit=base_commit,
            language="python", problem_statement="x", environment_setup="x",
        )
        ok, err = sandbox.apply_check_against_fresh_checkout(task_visible, malformed_diff)
        assert ok is False
        assert err  # non-empty error message preserved as evidence

    def test_apply_check_short_circuits_true_for_empty_diff_without_materializing(self, tmp_path, monkeypatch):
        sandbox = RealSandboxRunner()
        called = {"n": 0}

        def fake_materialize(task_visible):
            called["n"] += 1
            return tmp_path, None

        monkeypatch.setattr(sandbox, "materialize_coder_workspace", fake_materialize)
        task_visible = TaskVisible(
            task_id="t", repository="whatever/repo", base_commit="deadbeef" * 5,
            language="python", problem_statement="x", environment_setup="x",
        )
        ok, err = sandbox.apply_check_against_fresh_checkout(task_visible, "")
        assert ok is True
        assert err is None
        assert called["n"] == 0  # never materialized a workspace for a no-op diff

    def test_apply_check_uses_a_fresh_checkout_not_the_generating_workspace(self):
        """Structural: apply_check_against_fresh_checkout must call
        materialize_coder_workspace itself (a NEW checkout), never reuse a
        workspace path passed in -- otherwise 'apply-check against a fresh
        checkout' would be a tautology (of course a diff applies to the
        exact tree it was generated from)."""
        src = inspect.getsource(RealSandboxRunner.apply_check_against_fresh_checkout)
        assert "self.materialize_coder_workspace(" in src


# ============================================================= 5. coder_v1 -> coder_revision workspace continuity
class TestCoderV1RevisionWorkspaceContinuity:
    def test_run_arm_c_materializes_a_coder_workspace_exactly_once(self):
        src = inspect.getsource(arms_module.run_arm_c_plan_code_review)
        assert src.count("materialize_coder_workspace(") == 1

    def test_run_arm_e_materializes_a_coder_workspace_exactly_once(self):
        src = inspect.getsource(arms_module.run_arm_e_requirements_plan_code_review)
        assert src.count("materialize_coder_workspace(") == 1

    def test_coder_v1_and_revision_receive_the_identical_workspace_object(self, monkeypatch):
        """Behavioral: capture the `workspace` kwarg passed to run_coder and
        run_coder_revision within run_arm_c -- must be the SAME object,
        never a second materialize call's result."""
        seen = {}

        def fake_run_coder(task, *, workspace, **kw):
            seen["v1_ws"] = workspace
            return {"implementation_notes": ""}, {}, []

        def fake_run_coder_revision(task, *, workspace, coder_v1, review, **kw):
            seen["revision_ws"] = workspace
            return {"implementation_notes": ""}, {}, []

        class _FakeSandboxDiff:
            def materialize_coder_workspace(self, task_visible):
                return Path("/fake-ws-continuity"), None

            def destroy_coder_workspace(self, workspace):
                pass

            def capture_system_diff(self, workspace, base_commit):
                from experiments.coding_agents.stage_aware_architecture.schema import SystemGeneratedDiff
                return SystemGeneratedDiff(base_commit=base_commit, changed_files=[], diff="x", diff_sha256="s")

        monkeypatch.setattr(arms_module, "run_planner", lambda task, **kw: (PlannerOutput(items=[]), {}))
        monkeypatch.setattr(arms_module, "run_coder", fake_run_coder)
        monkeypatch.setattr(arms_module, "run_reviewer", lambda task, **kw: (ReviewerOutput(issues=[]), {}))
        monkeypatch.setattr(arms_module, "run_coder_revision", fake_run_coder_revision)

        task = TaskVisible(
            task_id="t", repository="r", base_commit="deadbeef" * 5,
            language="python", problem_statement="x", environment_setup="x",
        )
        arms_module.run_arm_c_plan_code_review(task, _FakeSandboxDiff())
        assert seen["v1_ws"] == seen["revision_ws"]

    def test_final_revision_diff_is_cumulative_over_real_edits(self, local_origin, tmp_path, monkeypatch):
        """End-to-end with REAL git: coder_v1 edits a.txt, coder_revision
        (on the SAME workspace) edits it again -- coder_v1_diff must reflect
        only the first edit; final_revision_diff must reflect BOTH edits
        cumulatively against the ORIGINAL base_commit, and be what
        final_patch equals."""
        origin, base_commit = local_origin
        ws = tmp_path / "shared_ws"
        _run_git(["clone", "-q", "-c", "core.autocrlf=false", str(origin), str(ws)], tmp_path)
        _run_git(["config", "core.autocrlf", "false"], ws)

        sandbox = RealSandboxRunner()
        monkeypatch.setattr(sandbox, "materialize_coder_workspace", lambda task_visible: (ws, None))
        monkeypatch.setattr(sandbox, "destroy_coder_workspace", lambda workspace: None)

        def fake_run_coder(task, *, workspace, **kw):
            repo_tools.replace_in_file(workspace, "a.txt", "hello", "hello-v1")
            return {"implementation_notes": "v1 edit"}, {}, []

        def fake_run_coder_revision(task, *, workspace, coder_v1, review, **kw):
            repo_tools.replace_in_file(workspace, "a.txt", "hello-v1", "hello-v1-revised")
            return {"implementation_notes": "revision edit"}, {}, []

        monkeypatch.setattr(arms_module, "run_planner", lambda task, **kw: (PlannerOutput(items=[]), {}))
        monkeypatch.setattr(arms_module, "run_coder", fake_run_coder)
        monkeypatch.setattr(arms_module, "run_reviewer", lambda task, **kw: (ReviewerOutput(issues=[]), {}))
        monkeypatch.setattr(arms_module, "run_coder_revision", fake_run_coder_revision)

        task = TaskVisible(
            task_id="t", repository="whatever/repo", base_commit=base_commit,
            language="python", problem_statement="x", environment_setup="x",
        )
        record: ArmRunRecord = arms_module.run_arm_c_plan_code_review(task, sandbox)

        assert "hello-v1" in record.coder_v1_diff
        assert "hello-v1-revised" not in record.coder_v1_diff  # v1's own diff predates the revision
        assert "hello-v1-revised" in record.final_revision_diff
        assert record.final_patch == record.final_revision_diff
        assert record.coder_v1_diff != record.final_revision_diff


# ============================================================= 6. flattened planner schema
class TestFlattenedPlannerSchema:
    def test_planner_output_parses_tagged_items(self):
        out = PlannerOutput(items=[
            "FILE | src/x.py",
            "ACTION | fix the off-by-one bug",
            "TEST | tests/test_x.py::test_bug",
            "CONSTRAINT | must not regress the cache",
        ])
        assert out.files() == ["src/x.py"]
        assert out.actions() == ["fix the off-by-one bug"]
        assert out.tests() == ["tests/test_x.py::test_bug"]
        assert out.constraints() == ["must not regress the cache"]

    def test_planner_output_tolerant_of_case_and_whitespace(self):
        out = PlannerOutput(items=["  file   |   trimmed.py  "])
        assert out.files() == ["trimmed.py"]

    def test_planner_output_is_materially_flatter_than_before(self):
        """The whole point (Task 6): 1 array field now, not 3 arrays plus a dict."""
        assert set(PlannerOutput.model_fields.keys()) == {"items"}

    def test_planner_tool_schema_has_single_items_field(self):
        from experiments.coding_agents.stage_aware_architecture.agents import planner as planner_module
        props = planner_module._TOOL["input_schema"]["properties"]
        assert set(props.keys()) == {"items"}


# ============================================================= 7. plan-coverage scoring still works, semantics preserved
class TestPlanCoverageWithFlattenedSchema:
    @staticmethod
    def _loose_similarity(a: str, b: str) -> float:
        return 1.0 if a.lower() in b.lower() or b.lower() in a.lower() else 0.0

    def test_plan_coverage_scores_all_four_dimensions_from_flat_items(self):
        plan = PlannerOutput(items=[
            "FILE | src/x.py",
            "ACTION | fix the bug in x.py",
            "TEST | tests/test_x.py::test_bug",
            "CONSTRAINT | must not regress the cache",
        ])
        result = plan_coverage.score_plan_coverage(
            plan,
            required_files=["src/x.py"],
            required_actions=["fix the bug in x.py"],
            required_tests=["tests/test_x.py::test_bug"],
            known_constraints=["must not regress the cache"],
            similarity_fn=self._loose_similarity,
        )
        assert result.covers_required_files
        assert result.covers_required_actions
        assert result.covers_required_tests
        assert result.covers_known_constraints
        assert result.coverage_score == 1.0

    def test_plan_coverage_reports_missing_elements_when_absent(self):
        plan = PlannerOutput(items=["FILE | unrelated.py"])
        result = plan_coverage.score_plan_coverage(
            plan,
            required_files=["src/x.py"],
            required_actions=["fix the bug"],
            required_tests=["tests/test_x.py::test_bug"],
            known_constraints=["must not regress"],
            similarity_fn=self._loose_similarity,
        )
        assert not result.covers_required_files
        assert not result.covers_required_actions
        assert any(m.startswith("file:") for m in result.missing_elements)

    def test_files_touched_by_patch_still_works_unaffected_by_planner_change(self):
        patch = "diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n"
        assert plan_coverage.files_touched_by_patch(patch) == ["src/x.py"]


# ============================================================= 8. requirement-recovery reads flattened planner items
class TestRequirementRecoveryReadsFlattenedPlanner:
    def test_extract_candidate_statements_reads_action_and_constraint_tagged_items(self):
        planner_stage = StageRunRecord(
            stage="planner", task_id="t", arm="B_PLAN_CODE", repeat=0, model=FROZEN_MODEL,
            upstream_stage_outputs=[],
            output={"items": ["FILE | x.py", "ACTION | address the null check", "CONSTRAINT | keep backwards compat", "TEST | test_x"]},
        )
        run = ArmRunRecord(task_id="t", arm="B_PLAN_CODE", repeat=0, stage_runs=[planner_stage])
        statements = requirement_recovery.extract_candidate_statements(run)
        assert "address the null check" in statements
        assert "keep backwards compat" in statements
        assert "x.py" not in statements  # FILE-tagged items are not requirement-style statements
        assert "test_x" not in statements


# ============================================================= 9. evaluator sandbox remains structurally separate
class TestEvaluatorSandboxRemainsSeparate:
    def test_coder_workspace_and_evaluator_sandbox_use_different_temp_prefixes(self):
        coder_src = inspect.getsource(RealSandboxRunner.materialize_coder_workspace)
        lifecycle_src = inspect.getsource(RealSandboxRunner.run_full_lifecycle)
        assert "t2coder_" in coder_src
        assert "t2sandbox_" in lifecycle_src
        assert "t2coder_" not in lifecycle_src

    def test_run_full_lifecycle_is_the_only_caller_of_apply_test_patch_gold_patch(self):
        """Structural: capture_system_diff/apply_check_against_fresh_checkout
        (the coder-workspace-facing methods) never reference test_patch or
        gold_patch -- only run_full_lifecycle (the evaluator path) does."""
        forbidden = {"test_patch", "gold_patch"}
        for fn in (RealSandboxRunner.capture_system_diff, RealSandboxRunner.apply_check_against_fresh_checkout):
            hit = forbidden & _referenced_identifiers(fn)
            assert not hit, f"{fn.__name__} references {hit}"


# ============================================================= 10. no performance-tuning (Task 12)
class TestNoPerformanceTuning:
    def test_frozen_model_constants_unchanged(self):
        assert FROZEN_MODEL == "claude-sonnet-5"
        assert MAX_TOKENS == 4096
        assert RETRY_BACKOFF_SECONDS == (2, 4, 8, 16, 32)

    def test_requirement_recovery_threshold_still_045(self):
        assert requirement_recovery.MATCH_THRESHOLD == 0.45

    def test_call_counts_per_arm_unchanged_from_v3(self):
        assert arms_module.CALLS_PER_ARM == {
            "A_SINGLE": 1, "B_PLAN_CODE": 2, "C_PLAN_CODE_REVIEW": 4,
            "D_REQUIREMENTS_PLAN_CODE": 3, "E_REQUIREMENTS_PLAN_CODE_REVIEW": 5,
        }

    def test_task_v2_manifest_still_12_tasks(self):
        manifest = json.loads((TASKS_DIR / "task_manifest_v2.json").read_text())
        assert manifest["dataset_sha256"] == "dae9c0069544f5cb952cf10b0773a9665ee82a8f3795c033460efeda7235cf9c"


# ============================================================= 11. Benchmark V2 integrity (re-checked directly in this phase's own suite)
class TestBenchmarkV2StillUnchanged:
    def test_task_dataset_v2_hash_unchanged(self):
        manifest = json.loads((TASKS_DIR / "task_manifest_v2.json").read_text())
        assert manifest["dataset_sha256"] == "dae9c0069544f5cb952cf10b0773a9665ee82a8f3795c033460efeda7235cf9c"

    def test_environment_manifest_v2_hash_unchanged(self):
        manifest = json.loads((TASKS_DIR / "environment_manifest_v2.json").read_text())
        assert manifest["manifest_sha256"] == "f504d2662a5ee6f33ae9d9ca12423e5dc564f3e29f2c969ab6209d601a21cabd"

    def test_methodology_v3_manifest_preserved_unmodified(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v3.json").read_text())
        assert manifest["methodology_manifest_v3_sha256"] == "75b2122e83eb603246b030e2b68785214d289eee8ccb0351f2f1a3c7d8dcc159"


# ============================================================= 12. repository-interaction telemetry (Task 8, non-scoring)
class TestRepositoryInteractionTelemetry:
    def test_summarize_tool_calls_counts_by_tool_and_tracks_files(self, tmp_path):
        (tmp_path / "a.py").write_text("X = 1\n")
        calls = []
        _, c1 = repo_tools.list_tree(tmp_path, ".")
        calls.append(c1)
        _, c2 = repo_tools.read_file(tmp_path, "a.py")
        calls.append(c2)
        _, c3 = repo_tools.replace_in_file(tmp_path, "a.py", "X = 1", "X = 2")
        calls.append(c3)
        _, c4 = repo_tools.create_file(tmp_path, "b.py", "Y = 1\n")
        calls.append(c4)

        summary = repo_tools.summarize_tool_calls(calls)
        assert summary["list_tree_calls"] == 1
        assert summary["read_file_calls"] == 1
        assert summary["edit_calls"] == 2
        assert summary["replace_in_file_calls"] == 1
        assert summary["create_file_calls"] == 1
        assert summary["files_edited_count"] == 2
        assert "a.py" in summary["files_inspected"]
        assert summary["total_repo_tool_calls"] == 4
        assert summary["source_bytes_inspected"] > 0

    def test_summarize_tool_calls_never_scores_anything(self):
        """Non-scoring telemetry (Task 8's explicit framing) -- must never be
        referenced by any scoring module."""
        forbidden = {"summarize_tool_calls"}
        for module in (requirement_recovery, plan_coverage):
            hit = forbidden & _referenced_identifiers(module)
            assert not hit, f"{module.__name__} references {hit}"
