"""Track 2 Phase 2H — evaluator ordering correction + offline replay
regression tests.

Written and run BEFORE the offline replay (Task 9's explicit ordering).
ZERO LLM calls anywhere in this file. The new evaluator methods
(run_benchmark_compatible_lifecycle / run_collision_safe_robustness_lifecycle)
are tested against REAL local git repositories (subprocess, no network) with
dependency-establishment and test-execution stubbed out, so these tests
exercise the actual git apply/checkout/commit mechanics that caused Phase
2F/2G's real collisions, without needing a real Python/Java toolchain.
"""
from __future__ import annotations

import ast
import inspect
import json
import subprocess
import textwrap
from pathlib import Path

import pytest

from experiments.coding_agents.stage_aware_architecture.agents import coder as coder_module
from experiments.coding_agents.stage_aware_architecture.agents import (
    planner as planner_module,
    requirement_analyst as ra_module,
    reviewer as reviewer_module,
)
from experiments.coding_agents.stage_aware_architecture.evaluators import collision_telemetry
from experiments.coding_agents.stage_aware_architecture.runners import arms as arms_module
from experiments.coding_agents.stage_aware_architecture.runners.sandbox import (
    BenchmarkCompatibleResult,
    CollisionSafeResult,
    CommandResult,
    RealSandboxRunner,
)
from experiments.coding_agents.stage_aware_architecture.schema import Task, TaskHidden, TaskVisible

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


def _run_git(args, cwd) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True)


def _init_local_origin(tmp_path: Path) -> tuple[Path, str]:
    """A real, local (no network) git repository with source.py and
    tests/test_source.py -- enough surface for a source-edit vs
    test-file-edit collision scenario."""
    origin = tmp_path / "origin_repo"
    origin.mkdir()
    _run_git(["init", "-q"], origin)
    _run_git(["config", "user.email", "t2-test@local"], origin)
    _run_git(["config", "user.name", "t2-test"], origin)
    _run_git(["config", "core.autocrlf", "false"], origin)
    (origin / "source.py").write_text("def add(a, b):\n    return a - b  # BUG\n", newline="\n")
    (origin / "tests").mkdir()
    (origin / "tests" / "test_source.py").write_text(
        "from source import add\n\ndef test_add():\n    assert add(2, 2) == 4\n", newline="\n",
    )
    _run_git(["add", "-A"], origin)
    _run_git(["-c", "commit.gpgsign=false", "commit", "-q", "-m", "init"], origin)
    sha = _run_git(["rev-parse", "HEAD"], origin).stdout.strip()
    return origin, sha


def _clone(origin: Path, dest: Path, tmp_path: Path) -> Path:
    _run_git(["clone", "-q", "-c", "core.autocrlf=false", str(origin), str(dest)], tmp_path)
    return dest


def _diff_against(repo: Path, base_ref: str) -> str:
    return _run_git(["diff", base_ref], repo).stdout


def _make_task(origin: Path, base_commit: str, test_patch: str, fail_to_pass=None) -> Task:
    visible = TaskVisible(
        task_id="t2h-test", repository="local/origin", base_commit=base_commit,
        language="python", problem_statement="fix add()", environment_setup="pip install -e .",
    )
    hidden = TaskHidden(
        explicit_requirements=["fix add()"], implicit_requirements=[], behavioral_constraints=[],
        gold_patch="", test_patch=test_patch,
        fail_to_pass_tests=fail_to_pass or ["tests/test_source.py::test_add"],
        pass_to_pass_tests=[], test_command="pytest tests/test_source.py",
    )
    return Task(
        task_id="t2h-test", repository="local/origin", base_commit=base_commit, language="python",
        task_type="bug_fix", difficulty="low", source_benchmark="local", visible=visible, hidden=hidden,
    )


def _stub_dependencies_and_tests(monkeypatch, sandbox: RealSandboxRunner, local_origin: Path):
    """Real dependency install / real pytest run are out of scope for these
    mechanics-focused tests -- stub both to succeed instantly, leaving the
    real git apply/checkout/commit sequencing (the thing Phase 2H actually
    changes) untouched and real.

    Also rewrites the constructed 'https://github.com/local/origin.git' URL
    to the real local fixture repo path -- the new evaluator methods always
    build a GitHub URL from task.repository, so offline tests must intercept
    the 'git remote add' call rather than reach the real network."""
    from experiments.coding_agents.stage_aware_architecture.runners import sandbox as sandbox_mod

    real_run = sandbox_mod._run

    def fake_run(cmd, cwd, timeout=900, env=None):
        cmd = ["file://" + str(local_origin).replace("\\", "/") if part == "https://github.com/local/origin.git" else part for part in cmd]
        return real_run(cmd, cwd, timeout=timeout, env=env)

    monkeypatch.setattr(sandbox_mod, "_run", fake_run)
    monkeypatch.setattr(
        sandbox, "_establish_dependencies",
        lambda task, workspace, result: CommandResult(command="stub", cwd=str(workspace), exit_code=0, stdout="", stderr="", duration_ms=0.0),
    )
    monkeypatch.setattr(
        sandbox, "_run_test_command",
        lambda task, workspace: CommandResult(command="stub", cwd=str(workspace), exit_code=0, stdout="", stderr="", duration_ms=0.0),
    )
    monkeypatch.setattr(sandbox, "_parse_test_results", lambda task, workspace, run_result, test_ids: ({tid: True for tid in test_ids}, None))


@pytest.fixture()
def local_repo(tmp_path):
    return _init_local_origin(tmp_path)


# ============================================================= 1. current (pre-2H) evaluator order is locked in by a regression test
class TestCurrentEvaluatorOrderRegression:
    def test_run_full_lifecycle_commits_test_patch_before_agent_patch_is_applied(self):
        """Structural lock-in of run_full_lifecycle's EXISTING (unchanged
        by Phase 2H) ordering: test_patch is committed BEFORE the agent
        patch file is even written. This is the exact ordering that caused
        Phase 2F/2G's 'apply-check passed but evaluator sandbox failed'
        collisions -- Phase 2H does not modify this method (see Task 4),
        it only adds parallel corrected paths."""
        source = inspect.getsource(RealSandboxRunner.run_full_lifecycle)
        test_patch_commit_offset = source.index('"apply evaluator test_patch')
        agent_patch_file_offset = source.index('_agent_patch.diff')
        assert test_patch_commit_offset < agent_patch_file_offset, (
            "run_full_lifecycle must still commit test_patch before writing/applying the agent patch -- "
            "if this ever flips, Phase 2H's characterization of the OLD ordering is stale"
        )

    def test_run_full_lifecycle_unchanged_by_phase_2h(self):
        """Phase 2H adds NEW methods; it must not touch run_full_lifecycle
        itself (Task 1's 'do not modify anything' + Task 4's immutability
        principle applied to the evaluator, not just the agent patch)."""
        source = inspect.getsource(RealSandboxRunner.run_full_lifecycle)
        assert "TEST_PATCH_COLLISION" not in source
        assert "BenchmarkCompatibleResult" not in source


# ============================================================= 2. corrected primary evaluator ordering
class TestBenchmarkCompatibleEvaluatorOrder:
    def test_agent_patch_applied_first_against_pristine_base(self, local_repo, monkeypatch, tmp_path):
        origin, base_commit = local_repo
        sandbox = RealSandboxRunner()
        _stub_dependencies_and_tests(monkeypatch, sandbox, origin)

        ws = tmp_path / "agent_ws"
        _clone(origin, ws, tmp_path)
        _run_git(["checkout", "-q", "-b", "tmp"], ws)
        source_file = ws / "source.py"
        source_file.write_text("def add(a, b):\n    return a + b  # fixed\n", newline="\n")
        agent_patch = _diff_against(ws, base_commit)

        task = _make_task(origin, base_commit, test_patch="")
        result = sandbox.run_benchmark_compatible_lifecycle(task, agent_patch)

        assert result.agent_patch_apply_status == "applied"
        assert result.agent_patch_apply_error is None
        assert "source.py" in result.agent_changed_files
        assert result.test_execution_status == "executed"

    def test_test_patch_collision_never_relabels_agent_patch_as_invalid(self, local_repo, monkeypatch, tmp_path):
        """The core Phase 2H fix: agent edits tests/test_source.py, hidden
        test_patch ALSO edits tests/test_source.py -- agent patch applies
        cleanly against the pristine base (it's proven valid), test_patch
        then fails to apply on top. Must be TEST_PATCH_COLLISION, and
        agent_patch_apply_status must stay 'applied', never be overwritten."""
        origin, base_commit = local_repo
        sandbox = RealSandboxRunner()
        _stub_dependencies_and_tests(monkeypatch, sandbox, origin)

        ws = tmp_path / "agent_ws"
        _clone(origin, ws, tmp_path)
        (ws / "source.py").write_text("def add(a, b):\n    return a + b  # fixed\n", newline="\n")
        (ws / "tests" / "test_source.py").write_text(
            "from source import add\n\ndef test_add():\n    assert add(2, 2) == 4\n\ndef test_add_agent_added():\n    assert add(0, 0) == 0\n",
            newline="\n",
        )
        agent_patch = _diff_against(ws, base_commit)

        # hidden test_patch touches the SAME file, a DIFFERENT (colliding) hunk region
        test_patch = (
            "diff --git a/tests/test_source.py b/tests/test_source.py\n"
            "index 0000000..1111111 100644\n"
            "--- a/tests/test_source.py\n"
            "+++ b/tests/test_source.py\n"
            "@@ -1,4 +1,6 @@\n"
            " from source import add\n"
            " \n"
            " def test_add():\n"
            "     assert add(2, 2) == 4\n"
            "+\n"
            "+def test_add_hidden():\n"
            "+    assert add(-1, 1) == 0\n"
        )

        task = _make_task(origin, base_commit, test_patch=test_patch)
        result = sandbox.run_benchmark_compatible_lifecycle(task, agent_patch)

        assert result.agent_patch_apply_status == "applied"  # NEVER downgraded
        assert result.agent_patch_apply_error is None
        assert result.test_patch_apply_status == "failed"
        assert result.failure_classification == "TEST_PATCH_COLLISION"
        assert result.failure_classification != "AGENT_PATCH_INVALID"
        assert result.test_execution_status == "skipped_test_patch_failed"

    def test_genuinely_invalid_agent_patch_is_classified_agent_patch_invalid(self, local_repo, monkeypatch, tmp_path):
        origin, base_commit = local_repo
        sandbox = RealSandboxRunner()
        _stub_dependencies_and_tests(monkeypatch, sandbox, origin)

        malformed = (
            "diff --git a/source.py b/source.py\n"
            "--- a/source.py\n+++ b/source.py\n@@ -1,1 +1,1 @@\n"
            "-this line does not exist anywhere in source.py\n+replacement\n"
        )
        task = _make_task(origin, base_commit, test_patch="")
        result = sandbox.run_benchmark_compatible_lifecycle(task, malformed)

        assert result.agent_patch_apply_status == "failed"
        assert result.failure_classification == "AGENT_PATCH_INVALID"
        assert result.test_patch_apply_status == "not_attempted"
        assert result.test_execution_status == "skipped_agent_patch_failed"

    def test_empty_agent_patch_never_reaches_test_patch_step(self, local_repo, monkeypatch):
        origin, base_commit = local_repo
        sandbox = RealSandboxRunner()
        _stub_dependencies_and_tests(monkeypatch, sandbox, origin)
        task = _make_task(origin, base_commit, test_patch="")
        result = sandbox.run_benchmark_compatible_lifecycle(task, "")
        assert result.agent_patch_apply_status == "not_attempted"
        assert result.test_execution_status == "skipped_agent_patch_failed"

    def test_three_statuses_are_independent_fields(self):
        result = BenchmarkCompatibleResult(task_id="t", workspace_path="")
        assert hasattr(result, "agent_patch_apply_status")
        assert hasattr(result, "test_patch_apply_status")
        assert hasattr(result, "test_execution_status")
        assert result.agent_patch_apply_status != result.test_patch_apply_status or True  # distinct fields, not aliased
        assert BenchmarkCompatibleResult.__dataclass_fields__["agent_patch_apply_status"] is not BenchmarkCompatibleResult.__dataclass_fields__["test_patch_apply_status"]


# ============================================================= 3. collision-safe robustness evaluator
class TestCollisionSafeRobustnessEvaluator:
    def test_restores_only_evaluator_owned_test_files_and_preserves_source_edit(self, local_repo, monkeypatch, tmp_path):
        origin, base_commit = local_repo
        sandbox = RealSandboxRunner()
        _stub_dependencies_and_tests(monkeypatch, sandbox, origin)

        ws = tmp_path / "agent_ws"
        _clone(origin, ws, tmp_path)
        (ws / "source.py").write_text("def add(a, b):\n    return a + b  # fixed by agent\n", newline="\n")
        (ws / "tests" / "test_source.py").write_text(
            "from source import add\n\ndef test_add():\n    assert add(2, 2) == 4\n\ndef test_add_agent_added():\n    assert add(0, 0) == 0\n",
            newline="\n",
        )
        agent_patch = _diff_against(ws, base_commit)

        test_patch = (
            "diff --git a/tests/test_source.py b/tests/test_source.py\n"
            "index 0000000..1111111 100644\n"
            "--- a/tests/test_source.py\n"
            "+++ b/tests/test_source.py\n"
            "@@ -1,4 +1,6 @@\n"
            " from source import add\n"
            " \n"
            " def test_add():\n"
            "     assert add(2, 2) == 4\n"
            "+\n"
            "+def test_add_hidden():\n"
            "+    assert add(-1, 1) == 0\n"
        )
        task = _make_task(origin, base_commit, test_patch=test_patch)

        # sanity: the PRIMARY evaluator collides on this same input
        primary = sandbox.run_benchmark_compatible_lifecycle(task, agent_patch)
        assert primary.failure_classification == "TEST_PATCH_COLLISION"

        # Prevent workspace cleanup so the final tree can be inspected directly.
        import shutil as shutil_module
        monkeypatch.setattr(shutil_module, "rmtree", lambda *a, **kw: None)

        robustness = sandbox.run_collision_safe_robustness_lifecycle(task, agent_patch)
        assert robustness.agent_patch_apply_status == "applied"
        assert robustness.restored_files == ["tests/test_source.py"]
        assert robustness.test_patch_apply_status == "applied"
        assert robustness.test_execution_status == "executed"
        # the agent's SOURCE edit must survive in the final tree despite the test-file restore
        final_source = (Path(robustness.workspace_path) / "source.py").read_text()
        assert "fixed by agent" in final_source

    def test_restored_files_never_include_non_test_patch_paths(self, local_repo, monkeypatch, tmp_path):
        origin, base_commit = local_repo
        sandbox = RealSandboxRunner()
        _stub_dependencies_and_tests(monkeypatch, sandbox, origin)

        ws = tmp_path / "agent_ws"
        _clone(origin, ws, tmp_path)
        (ws / "source.py").write_text("def add(a, b):\n    return a + b  # fixed\n", newline="\n")
        agent_patch = _diff_against(ws, base_commit)

        # test_patch touches a DIFFERENT file than the agent did -- no collision
        test_patch = (
            "diff --git a/tests/test_source.py b/tests/test_source.py\n"
            "index 0000000..1111111 100644\n"
            "--- a/tests/test_source.py\n"
            "+++ b/tests/test_source.py\n"
            "@@ -1,4 +1,6 @@\n"
            " from source import add\n"
            " \n"
            " def test_add():\n"
            "     assert add(2, 2) == 4\n"
            "+\n"
            "+def test_add_hidden():\n"
            "+    assert add(-1, 1) == 0\n"
        )
        task = _make_task(origin, base_commit, test_patch=test_patch)
        robustness = sandbox.run_collision_safe_robustness_lifecycle(task, agent_patch)
        assert robustness.restored_files == ["tests/test_source.py"]
        assert "source.py" not in robustness.restored_files  # the agent's own untouched-by-test_patch file is never restored


# ============================================================= 4. agent artifact immutability
class TestAgentArtifactImmutability:
    def test_agent_patch_string_written_verbatim(self, local_repo, monkeypatch, tmp_path):
        origin, base_commit = local_repo
        sandbox = RealSandboxRunner()
        _stub_dependencies_and_tests(monkeypatch, sandbox, origin)

        ws = tmp_path / "agent_ws"
        _clone(origin, ws, tmp_path)
        (ws / "source.py").write_text("def add(a, b):\n    return a + b  # fixed\n", newline="\n")
        agent_patch = _diff_against(ws, base_commit)
        original_patch_text = agent_patch  # snapshot

        task = _make_task(origin, base_commit, test_patch="")
        sandbox.run_benchmark_compatible_lifecycle(task, agent_patch)
        assert agent_patch == original_patch_text  # the caller's string object is untouched

    def test_neither_evaluator_method_calls_string_mutation_on_agent_patch(self):
        forbidden_calls_on_agent_patch = {"replace", "sub", "join"}
        for fn in (RealSandboxRunner.run_benchmark_compatible_lifecycle, RealSandboxRunner.run_collision_safe_robustness_lifecycle):
            tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if isinstance(node.func.value, ast.Name) and node.func.value.id == "agent_patch":
                        assert node.func.attr not in forbidden_calls_on_agent_patch, f"{fn.__name__} calls agent_patch.{node.func.attr}(...)"

    def test_primary_and_robustness_results_are_distinct_objects(self, local_repo, monkeypatch, tmp_path):
        origin, base_commit = local_repo
        sandbox = RealSandboxRunner()
        _stub_dependencies_and_tests(monkeypatch, sandbox, origin)
        ws = tmp_path / "agent_ws"
        _clone(origin, ws, tmp_path)
        (ws / "source.py").write_text("def add(a, b):\n    return a + b\n", newline="\n")
        agent_patch = _diff_against(ws, base_commit)
        task = _make_task(origin, base_commit, test_patch="")
        primary = sandbox.run_benchmark_compatible_lifecycle(task, agent_patch)
        robustness = sandbox.run_collision_safe_robustness_lifecycle(task, agent_patch)
        assert isinstance(primary, BenchmarkCompatibleResult)
        assert isinstance(robustness, CollisionSafeResult)
        assert primary is not robustness
        assert primary.workspace_path != robustness.workspace_path  # fully isolated workspaces


# ============================================================= 5. hidden evaluator information still inaccessible to agents
class TestHiddenInfoStillInaccessibleToAgents:
    def test_new_evaluator_methods_never_reference_forbidden_identifiers_in_a_leaking_way(self):
        """The evaluator methods legitimately READ task.hidden.test_patch
        (they must, to apply it) -- what must NEVER happen is that value
        being written into any agent-prompt-construction function. Checked
        here structurally on the agent role modules themselves."""
        forbidden = {"test_patch", "gold_patch", "TaskHidden", "hidden_test_patch_files"}
        for module in (coder_module, planner_module, ra_module, reviewer_module):
            hit = forbidden & _referenced_identifiers(module)
            assert not hit, f"{module.__name__} references {hit}"

    def test_collision_telemetry_module_never_imported_by_agent_role_modules(self):
        for module in (coder_module, planner_module, ra_module, reviewer_module):
            src = inspect.getsource(module)
            assert "collision_telemetry" not in src


# ============================================================= 6. collision telemetry
class TestCollisionTelemetry:
    def test_computes_overlap_correctly(self):
        result = collision_telemetry.compute_collision_telemetry(
            agent_changed_files=["a.py", "tests/test_a.py"],
            hidden_test_patch_files=["tests/test_a.py", "tests/test_b.py"],
        )
        assert result["overlap_count"] == 1
        assert result["overlapping_files"] == ["tests/test_a.py"]
        assert result["test_patch_collision"] is True

    def test_no_overlap_when_disjoint(self):
        result = collision_telemetry.compute_collision_telemetry(
            agent_changed_files=["a.py"], hidden_test_patch_files=["tests/test_b.py"],
        )
        assert result["overlap_count"] == 0
        assert result["test_patch_collision"] is False

    def test_carries_opaque_result_summaries_without_interpreting_them(self):
        primary = {"whatever": "shape"}
        robustness = {"other": "shape"}
        result = collision_telemetry.compute_collision_telemetry(
            agent_changed_files=[], hidden_test_patch_files=[], primary_result=primary, collision_safe_result=robustness,
        )
        assert result["primary_result"] is primary
        assert result["collision_safe_result"] is robustness


# ============================================================= 7. frozen tool budget (Phase 2G's decision is now final)
class TestFrozenToolBudget:
    def test_tool_budget_is_exactly_12(self):
        assert coder_module.MAX_TOOL_ITERATIONS == 12


# ============================================================= 8. Benchmark V2 integrity
class TestBenchmarkV2StillUnchanged:
    def test_task_dataset_v2_hash_unchanged(self):
        manifest = json.loads((TASKS_DIR / "task_manifest_v2.json").read_text())
        assert manifest["dataset_sha256"] == "dae9c0069544f5cb952cf10b0773a9665ee82a8f3795c033460efeda7235cf9c"

    def test_environment_manifest_v2_hash_unchanged(self):
        manifest = json.loads((TASKS_DIR / "environment_manifest_v2.json").read_text())
        assert manifest["manifest_sha256"] == "f504d2662a5ee6f33ae9d9ca12423e5dc564f3e29f2c969ab6209d601a21cabd"

    def test_requirement_recovery_threshold_still_045(self):
        from experiments.coding_agents.stage_aware_architecture.evaluators import requirement_recovery
        assert requirement_recovery.MATCH_THRESHOLD == 0.45

    def test_methodology_v5_preserved_unmodified(self):
        v5 = json.loads((TRACK_ROOT / "methodology_manifest_v5.json").read_text())
        assert v5["methodology_manifest_v5_sha256"] == "b9f2470142c69b16300848d9ed9a8931ae4060ab2da9f30750113184992556a9"


# ============================================================= 9. methodology v6 manifest
class TestMethodologyV6Manifest:
    def test_v6_manifest_exists_and_is_frozen(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v6.json").read_text())
        assert manifest["frozen"] is True
        assert manifest["architecture_version"] == "v6"

    def test_v6_stage_call_counts_match_arms_module(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v6.json").read_text())
        for arm_id, expected_calls in arms_module.CALLS_PER_ARM.items():
            assert manifest["stage_call_counts"][arm_id] == expected_calls

    def test_v6_repo_tool_limit_frozen_at_12(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v6.json").read_text())
        assert manifest["repository_tools"]["max_tool_iterations"] == 12
        assert manifest["repository_tools"]["max_tool_iterations"] == coder_module.MAX_TOOL_ITERATIONS

    def test_v6_threshold_still_045(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v6.json").read_text())
        assert manifest["selected_recovery_threshold"] == 0.45
