"""Track 2 Phase 1 — architecture-control tests.

No real LLM call is made anywhere in this file (all stage functions are
monkeypatched) and no task is run through any arm for real — this file
proves the STRUCTURAL and SCHEMA-LEVEL guarantees Phase 1 is responsible for,
per the phase's own stop condition ("do NOT run the full API benchmark yet").
"""
from __future__ import annotations

import ast
import copy
import hashlib
import inspect
import json
from pathlib import Path
from typing import get_type_hints

import pytest

from experiments.coding_agents.stage_aware_architecture.agents import (
    coder as coder_module,
    llm_client,
    planner as planner_module,
    requirement_analyst as ra_module,
    reviewer as reviewer_module,
)
from experiments.coding_agents.stage_aware_architecture.evaluators import test_executor
from experiments.coding_agents.stage_aware_architecture.runners import arms as arms_module
from experiments.coding_agents.stage_aware_architecture.schema import (
    CoderOutput,
    PlannerOutput,
    RequirementAnalystOutput,
    ReviewerOutput,
    SystemGeneratedDiff,
    Task,
    TaskHidden,
    TaskVisible,
)

TRACK_ROOT = Path(__file__).resolve().parent.parent / "experiments" / "coding_agents" / "stage_aware_architecture"
TASKS_DIR = TRACK_ROOT / "tasks"


class _FakeSandbox:
    """Phase 2E, renamed+extended Phase 2F -- a hermetic stand-in for
    RealSandboxRunner in this structural test file: no real git clone, no
    real network I/O. Every arm now materializes a writable coder workspace
    before calling coder/coder_revision; these tests care about STAGE
    SEQUENCING and UPSTREAM DATA FLOW, not real repository content, so a
    fake path that is never actually touched by repo_tools (because the
    monkeypatched run_coder/run_coder_revision below never call the real
    tool_executor) is sufficient and keeps this file fast and offline.

    Phase 2F, Task 3: arms.py now always calls capture_system_diff after a
    coding stage's loop returns, regardless of what the (stubbed) coder
    function itself returned -- this fake produces "x" on a workspace's
    FIRST diff capture and "x-revised" on its SECOND, which is exactly what
    a real coder_v1 -> coder_revision sequence on the SAME workspace looks
    like (one real diff, then a cumulative revised one), and lets every
    existing patch-value assertion below keep working unchanged."""

    def __init__(self):
        self._workspace_seq = 0
        self._diff_call_count: dict[str, int] = {}

    def materialize_coder_workspace(self, task_visible):
        self._workspace_seq += 1
        return Path(f"/fake-coder-workspace-{self._workspace_seq}"), None

    def destroy_coder_workspace(self, workspace):
        pass

    def capture_system_diff(self, workspace, base_commit):
        key = str(workspace)
        n = self._diff_call_count.get(key, 0)
        self._diff_call_count[key] = n + 1
        diff_text = "x" if n == 0 else "x-revised"
        return SystemGeneratedDiff(
            base_commit=base_commit, changed_files=["x.py"], diff=diff_text, diff_sha256="fake-sha256",
        )


def _coder_stub(patch="x"):
    """Phase 2E: run_coder/run_coder_revision now return (raw_dict, usage,
    tool_call_log) -- validation happens in arms.py via validate_or_raise,
    not inside coder.py itself -- so a stub must match that 3-tuple shape.

    Phase 2F: `patch` is accepted for backward-compatible call sites but no
    longer flows into the final CoderOutput.patch -- arms.py always derives
    that from _FakeSandbox.capture_system_diff now (Task 3's "the model's
    textual explanation is not authoritative" applies to raw['patch'] just
    as much in tests as in the real pipeline). `raw` therefore carries only
    implementation_notes, matching coder.py's real return shape."""
    def stub(task, *, workspace=None, **kw):
        return {"implementation_notes": ""}, {}, []
    return stub


def _coder_revision_stub(patch="x-revised"):
    def stub(task, *, workspace=None, coder_v1=None, review=None, **kw):
        return {"implementation_notes": ""}, {}, []
    return stub


def _referenced_identifiers(module) -> set[str]:
    """All Name/Attribute/import identifiers actually used in a module's
    code — excludes string literals (docstrings, prose) so documentation
    explaining what is NOT done isn't mistaken for the thing being done."""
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
def sample_task_visible() -> TaskVisible:
    return TaskVisible(
        task_id="test-task-001",
        repository="example/repo",
        base_commit="deadbeef" * 5,
        language="python",
        problem_statement="Fix the thing.",
        environment_setup="pip install -e .",
    )


@pytest.fixture(scope="module")
def sample_task_hidden() -> TaskHidden:
    return TaskHidden(
        explicit_requirements=["fix the thing"],
        implicit_requirements=["also fix the related thing nobody mentioned"],
        behavioral_constraints=["don't break the other thing"],
        gold_patch="diff --git a/x.py b/x.py\n+++ secret answer +++\n",
        test_patch="diff --git a/test_x.py b/test_x.py\n+++ hidden test +++\n",
        fail_to_pass_tests=["test_x.py::test_secret"],
        pass_to_pass_tests=["test_x.py::test_other"],
        test_command="pytest test_x.py",
    )


# =========================================================== 1. same base model
class TestSameBaseModel:
    def test_only_llm_client_constructs_an_anthropic_client(self):
        """No role module or arms.py imports `anthropic` or `Anthropic`
        directly -- the single frozen call path lives only in llm_client.py."""
        for module in (coder_module, planner_module, ra_module, reviewer_module, arms_module):
            identifiers = _referenced_identifiers(module)
            assert "Anthropic" not in identifiers, module.__name__
            assert "anthropic" not in identifiers, module.__name__

    def test_every_role_calls_through_the_single_frozen_path(self):
        """requirement_analyst/planner/reviewer reference call_with_tool
        (single forced-tool call); coder/coder_revision -- the only
        repo-tool-using stages, Phase 2E -- reference call_with_tool_loop
        instead. Both paths live only in llm_client.py; nothing else that
        could issue a model call is referenced by any role module."""
        for module in (planner_module, ra_module, reviewer_module):
            identifiers = _referenced_identifiers(module)
            assert "call_with_tool" in identifiers, module.__name__
        assert "call_with_tool_loop" in _referenced_identifiers(coder_module)

    def test_frozen_model_is_a_single_constant_used_by_every_stage(self, monkeypatch, sample_task_visible):
        """Behavioral proof: monkeypatch the actual API call boundary and
        capture the `model` kwarg across all five roles (requirement_analyst/
        planner/coder/coder_revision/reviewer) -- must be identical.
        coder/coder_revision go through the agentic tool loop, so the fake
        response must immediately return a finish_editing tool_use (matching
        _FINISH_TOOL's name) so the loop terminates on its first turn without
        ever needing a real repo_tools workspace."""
        captured_models = []
        # A superset payload valid against every stage Output schema at once
        # (pydantic ignores unrecognized extra fields) -- flattened
        # items/issues shape (Phase 2E/2F, Tasks 5/6), plus implementation_notes
        # for the coder's finish_editing tool (Phase 2F, Task 3 -- no patch
        # field anymore, the model never submits one).
        universal_payload = {"items": [], "issues": [], "implementation_notes": ""}

        def fake_create(_client, **kwargs):
            captured_models.append(kwargs["model"])
            # Phase 2F: coder/coder_revision's submit tool is "finish_editing"
            # (was "submit_patch" pre-Phase-2F) -- fall back to that name on
            # an 'auto' turn so the fake immediately matches it and the loop
            # terminates on the first turn, exactly as it did before the rename.
            tool_name = kwargs["tool_choice"].get("name") if kwargs["tool_choice"].get("type") == "tool" else "finish_editing"

            class _Block:
                type = "tool_use"
                id = "toolu_fake"
                name = tool_name
                input = universal_payload

            class _Resp:
                content = [_Block()]
                usage = None

            return _Resp()

        monkeypatch.setattr(llm_client, "_create_with_retry", fake_create)
        monkeypatch.setattr(llm_client, "client", lambda: object())

        ra_module.run_requirement_analyst(sample_task_visible)
        planner_module.run_planner(sample_task_visible)
        coder_module.run_coder(sample_task_visible, workspace=Path("/fake-unused"))
        coder_module.run_coder_revision(
            sample_task_visible, workspace=Path("/fake-unused"),
            coder_v1=CoderOutput(patch="x"), review=ReviewerOutput(issues=[]),
        )
        reviewer_module.run_reviewer(sample_task_visible, code=CoderOutput(patch="x"))

        assert len(captured_models) == 5
        assert len(set(captured_models)) == 1
        assert captured_models[0] == llm_client.FROZEN_MODEL


# =========================================================== 2. same initial state
class TestSameInitialTaskState:
    def test_every_arm_pipeline_takes_taskvisible_as_first_argument(self):
        for fn in arms_module.ARMS.values():
            sig = inspect.signature(fn)
            params = list(sig.parameters.values())
            assert params[0].name == "task"
            hints = get_type_hints(fn)
            assert hints.get("task") is TaskVisible, fn.__name__

    def test_all_five_arms_receive_the_identical_task_object(self, monkeypatch, sample_task_visible):
        """Behavioral proof: monkeypatch every stage call to record the `task`
        argument's identity/content for the FIRST stage of each arm."""
        received = {}

        def make_fake(role_name, output_factory):
            def fake(task, *args, **kwargs):
                received.setdefault(role_name, []).append(task)
                return output_factory(), {}

            return fake

        def make_coder_fake(role_name):
            def fake(task, *args, **kwargs):
                received.setdefault(role_name, []).append(task)
                return {"patch": "x", "implementation_notes": ""}, {}, []

            return fake

        monkeypatch.setattr(arms_module, "run_requirement_analyst", make_fake("ra", lambda: RequirementAnalystOutput(items=[])))
        monkeypatch.setattr(arms_module, "run_planner", make_fake("planner", lambda: PlannerOutput(items=[])))
        monkeypatch.setattr(arms_module, "run_coder", make_coder_fake("coder"))
        monkeypatch.setattr(arms_module, "run_coder_revision", make_coder_fake("coder_revision"))
        monkeypatch.setattr(arms_module, "run_reviewer", make_fake("reviewer", lambda: ReviewerOutput(issues=[])))

        sandbox = _FakeSandbox()
        for arm_fn in arms_module.ARMS.values():
            arm_fn(sample_task_visible, sandbox)

        for role_name, tasks in received.items():
            for t in tasks:
                assert t == sample_task_visible, role_name


# =========================================================== 3. hidden ground truth never leaks
class TestHiddenGroundTruthNeverEntersPrompts:
    def test_stage_functions_are_typed_to_accept_only_taskvisible(self):
        for fn in (
            ra_module.run_requirement_analyst,
            planner_module.run_planner,
            coder_module.run_coder,
            reviewer_module.run_reviewer,
        ):
            hints = get_type_hints(fn)
            assert hints.get("task") is TaskVisible
            assert hints.get("task") is not Task
            assert hints.get("task") is not TaskHidden

    def test_no_role_module_references_hidden_fields_or_types(self):
        forbidden_identifiers = {
            "TaskHidden", "gold_patch", "test_patch", "fail_to_pass_tests",
            "pass_to_pass_tests", "test_command", "behavioral_constraints",
        }
        for module in (coder_module, planner_module, ra_module, reviewer_module, arms_module):
            hit = _referenced_identifiers(module) & forbidden_identifiers
            assert not hit, f"{module.__name__} references {hit}"

    def test_prompt_never_contains_hidden_content_end_to_end(
        self, monkeypatch, sample_task_visible, sample_task_hidden
    ):
        """Behavioral proof: even if a caller HAD a Task with hidden data in
        scope, calling the real role functions with only `.visible` (the only
        thing their signatures accept) cannot leak it -- verified by
        inspecting the actual prompt text sent to the model."""
        captured_prompts = []

        def fake_create(_client, **kwargs):
            captured_prompts.append(kwargs["messages"][0]["content"])

            class _Block:
                type = "tool_use"
                input = {"items": []}

            class _Resp:
                content = [_Block()]
                usage = None

            return _Resp()

        monkeypatch.setattr(llm_client, "_create_with_retry", fake_create)
        monkeypatch.setattr(llm_client, "client", lambda: object())

        task = Task(
            task_id="t", repository="r", base_commit="c", language="python",
            task_type="bug_fix", difficulty="low", source_benchmark="x",
            visible=sample_task_visible, hidden=sample_task_hidden,
        )
        ra_module.run_requirement_analyst(task.visible)

        assert len(captured_prompts) == 1
        prompt = captured_prompts[0]
        assert sample_task_hidden.gold_patch not in prompt
        assert "secret answer" not in prompt
        assert sample_task_hidden.test_patch not in prompt
        for hidden_req in sample_task_hidden.implicit_requirements:
            assert hidden_req not in prompt


# =========================================================== 4/5. stage presence per arm
class TestStagePresencePerArm:
    def _run_all_arms_with_stubs(self, monkeypatch, sample_task_visible):
        monkeypatch.setattr(
            arms_module, "run_requirement_analyst",
            lambda task, **kw: (RequirementAnalystOutput(items=[]), {}),
        )
        monkeypatch.setattr(
            arms_module, "run_planner",
            lambda task, **kw: (PlannerOutput(items=[]), {}),
        )
        monkeypatch.setattr(arms_module, "run_coder", _coder_stub("x"))
        monkeypatch.setattr(arms_module, "run_coder_revision", _coder_revision_stub("x-revised"))
        monkeypatch.setattr(
            arms_module, "run_reviewer",
            lambda task, **kw: (ReviewerOutput(issues=[]), {}),
        )
        sandbox = _FakeSandbox()
        return {arm_id: fn(sample_task_visible, sandbox) for arm_id, fn in arms_module.ARMS.items()}

    def test_reviewer_present_only_in_c_and_e(self, monkeypatch, sample_task_visible):
        records = self._run_all_arms_with_stubs(monkeypatch, sample_task_visible)
        for arm_id, record in records.items():
            stages = {s.stage for s in record.stage_runs}
            if arm_id in ("C_PLAN_CODE_REVIEW", "E_REQUIREMENTS_PLAN_CODE_REVIEW"):
                assert "reviewer" in stages, arm_id
            else:
                assert "reviewer" not in stages, arm_id

    def test_coder_revision_present_only_in_c_and_e(self, monkeypatch, sample_task_visible):
        """Phase 2E, Task 3: only C/E get the reviewer-driven second coder
        call; A/B/D must never receive a 'reviewer-equivalent' stage."""
        records = self._run_all_arms_with_stubs(monkeypatch, sample_task_visible)
        for arm_id, record in records.items():
            stages = {s.stage for s in record.stage_runs}
            if arm_id in ("C_PLAN_CODE_REVIEW", "E_REQUIREMENTS_PLAN_CODE_REVIEW"):
                assert "coder_revision" in stages, arm_id
            else:
                assert "coder_revision" not in stages, arm_id

    def test_requirement_analyst_present_only_in_d_and_e(self, monkeypatch, sample_task_visible):
        records = self._run_all_arms_with_stubs(monkeypatch, sample_task_visible)
        for arm_id, record in records.items():
            stages = {s.stage for s in record.stage_runs}
            if arm_id in ("D_REQUIREMENTS_PLAN_CODE", "E_REQUIREMENTS_PLAN_CODE_REVIEW"):
                assert "requirement_analyst" in stages, arm_id
            else:
                assert "requirement_analyst" not in stages, arm_id

    def test_exact_stage_sequence_per_arm(self, monkeypatch, sample_task_visible):
        records = self._run_all_arms_with_stubs(monkeypatch, sample_task_visible)
        expected = {
            "A_SINGLE": ["coder"],
            "B_PLAN_CODE": ["planner", "coder"],
            "C_PLAN_CODE_REVIEW": ["planner", "coder", "reviewer", "coder_revision"],
            "D_REQUIREMENTS_PLAN_CODE": ["requirement_analyst", "planner", "coder"],
            "E_REQUIREMENTS_PLAN_CODE_REVIEW": ["requirement_analyst", "planner", "coder", "reviewer", "coder_revision"],
        }
        for arm_id, record in records.items():
            assert [s.stage for s in record.stage_runs] == expected[arm_id]

    def test_call_counts_match_frozen_calls_per_arm(self, monkeypatch, sample_task_visible):
        """Phase 2E, Task 4: A=1, B=2, C=4, D=3, E=5 -- 15 per task/repetition."""
        records = self._run_all_arms_with_stubs(monkeypatch, sample_task_visible)
        for arm_id, record in records.items():
            assert len(record.stage_runs) == arms_module.CALLS_PER_ARM[arm_id], arm_id
        assert sum(arms_module.CALLS_PER_ARM.values()) == 15

    def test_c_and_e_final_patch_is_coder_revision_not_coder_v1(self, monkeypatch, sample_task_visible):
        """Phase 2E, Task 3's core requirement: the evaluated patch for C/E
        must be coder_revision's output, never coder_v1's."""
        records = self._run_all_arms_with_stubs(monkeypatch, sample_task_visible)
        assert records["C_PLAN_CODE_REVIEW"].final_patch == "x-revised"
        assert records["E_REQUIREMENTS_PLAN_CODE_REVIEW"].final_patch == "x-revised"
        # and coder_v1 IS preserved separately, just not as final_patch
        for arm_id in ("C_PLAN_CODE_REVIEW", "E_REQUIREMENTS_PLAN_CODE_REVIEW"):
            coder_v1_stage = next(s for s in records[arm_id].stage_runs if s.stage == "coder")
            assert coder_v1_stage.output["patch"] == "x"

    def test_a_b_d_final_patch_is_the_only_coder_calls_output(self, monkeypatch, sample_task_visible):
        records = self._run_all_arms_with_stubs(monkeypatch, sample_task_visible)
        for arm_id in ("A_SINGLE", "B_PLAN_CODE", "D_REQUIREMENTS_PLAN_CODE"):
            assert records[arm_id].final_patch == "x"


# =========================================================== 6. planner upstream legitimacy
class TestPlannerReceivesOnlyLegitimateUpstream:
    def test_planner_signature_has_no_downstream_or_hidden_parameters(self):
        sig = inspect.signature(planner_module.run_planner)
        params = set(sig.parameters)
        assert params == {"task", "requirement_analysis", "capture_usage"}
        # Structurally cannot receive coder or reviewer output (no such param),
        # and cannot receive hidden ground truth (task is typed TaskVisible).
        assert "code" not in params
        assert "review" not in params
        assert "hidden" not in params

    def test_requirement_analysis_param_is_correctly_typed(self):
        hints = get_type_hints(planner_module.run_planner)
        assert hints.get("requirement_analysis") in (
            RequirementAnalystOutput | None, "RequirementAnalystOutput | None",
        ) or "RequirementAnalystOutput" in str(hints.get("requirement_analysis"))

    def test_b_and_c_planner_called_without_requirement_analysis(self, monkeypatch, sample_task_visible):
        captured = []

        def fake_planner(task, *, requirement_analysis=None, capture_usage=True):
            captured.append(requirement_analysis)
            return PlannerOutput(items=[]), {}

        monkeypatch.setattr(arms_module, "run_planner", fake_planner)
        monkeypatch.setattr(arms_module, "run_coder", _coder_stub("x"))
        monkeypatch.setattr(arms_module, "run_coder_revision", _coder_revision_stub("x-revised"))
        monkeypatch.setattr(
            arms_module, "run_reviewer",
            lambda task, **kw: (ReviewerOutput(issues=[]), {}),
        )

        sandbox = _FakeSandbox()
        arms_module.run_arm_b_plan_code(sample_task_visible, sandbox)
        arms_module.run_arm_c_plan_code_review(sample_task_visible, sandbox)
        assert captured == [None, None]

    def test_d_and_e_planner_called_with_the_requirement_analysts_own_output(self, monkeypatch, sample_task_visible):
        ra_output = RequirementAnalystOutput(items=["EXPLICIT | e1", "IMPLICIT | i1"])
        captured = []

        monkeypatch.setattr(arms_module, "run_requirement_analyst", lambda task, **kw: (ra_output, {}))

        def fake_planner(task, *, requirement_analysis=None, capture_usage=True):
            captured.append(requirement_analysis)
            return PlannerOutput(items=[]), {}

        monkeypatch.setattr(arms_module, "run_planner", fake_planner)
        monkeypatch.setattr(arms_module, "run_coder", _coder_stub("x"))
        monkeypatch.setattr(arms_module, "run_coder_revision", _coder_revision_stub("x-revised"))
        monkeypatch.setattr(
            arms_module, "run_reviewer",
            lambda task, **kw: (ReviewerOutput(issues=[]), {}),
        )

        sandbox = _FakeSandbox()
        arms_module.run_arm_d_requirements_plan_code(sample_task_visible, sandbox)
        arms_module.run_arm_e_requirements_plan_code_review(sample_task_visible, sandbox)
        assert captured == [ra_output, ra_output]


# =========================================================== 7. task commits frozen
class TestTaskCommitsFrozen:
    def test_manifest_records_a_commit_for_every_task(self):
        manifest = json.loads((TASKS_DIR / "task_manifest.json").read_text())
        full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
        assert set(manifest["repository_commits"]) == set(full)
        for task_id, commit_info in manifest["repository_commits"].items():
            assert commit_info["base_commit"] == full[task_id]["base_commit"]
            assert len(commit_info["base_commit"]) >= 7  # a real-looking short/full SHA

    def test_dataset_sha256_matches_current_frozen_content(self):
        manifest = json.loads((TASKS_DIR / "task_manifest.json").read_text())
        full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
        payload = json.dumps(
            [full[k] for k in sorted(full)], sort_keys=True, separators=(",", ":")
        )
        recomputed = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        assert recomputed == manifest["dataset_sha256"]


# =========================================================== 8. evaluation does not mutate
class TestEvaluationDoesNotMutateTasks:
    def test_execute_tests_does_not_mutate_the_task_argument(self, sample_task_visible, sample_task_hidden):
        task = Task(
            task_id="t", repository="r", base_commit="c", language="python",
            task_type="bug_fix", difficulty="low", source_benchmark="x",
            visible=sample_task_visible, hidden=sample_task_hidden,
        )
        before = copy.deepcopy(task)

        def fake_sandbox_runner(t, patch):
            return {tid: True for tid in t.hidden.fail_to_pass_tests + t.hidden.pass_to_pass_tests}

        test_executor.execute_tests(task, "some patch", fake_sandbox_runner)
        assert task == before

    def test_sandbox_runner_protocol_receives_a_copy_worthy_task_not_a_mutable_shared_reference(self):
        """Structural note: Task is a pydantic BaseModel (immutable-by-convention
        in this codebase's style -- no field is ever reassigned post-construction
        anywhere in agents/, runners/, or evaluators/)."""
        forbidden = set()
        import experiments.coding_agents.stage_aware_architecture.evaluators.test_executor as te_module

        tree = ast.parse(inspect.getsource(te_module))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
                forbidden.add(node.attr)
        assert not forbidden, f"test_executor.py assigns to attributes: {forbidden}"


# =========================================================== 9. artifacts immutable/versioned
class TestArtifactsImmutableAndVersioned:
    def test_manifest_declares_frozen_and_a_schema_version(self):
        manifest = json.loads((TASKS_DIR / "task_manifest.json").read_text())
        assert manifest["frozen"] is True
        assert manifest["schema_version"]
        assert manifest["created_at"]

    def test_visible_file_is_a_strict_subset_of_full_file(self):
        visible = json.loads((TASKS_DIR / "tasks_visible.json").read_text())
        full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
        assert set(visible) == set(full)
        for task_id in visible:
            assert visible[task_id] == full[task_id]["visible"]

    def test_every_task_validates_against_the_frozen_schema(self):
        full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
        for task_id, record in full.items():
            task = Task.model_validate(record)
            assert task.task_id == task_id
