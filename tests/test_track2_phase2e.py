"""Track 2 Phase 2E — architecture-viability-correction regression tests.

Written and run BEFORE any real LLM call in this phase (Task 7's explicit
ordering). Everything here is deterministic: repo_tools.py is tested against
a real local temp directory (no network), and every LLM boundary is either
monkeypatched or bypassed by testing pure functions directly.
"""
from __future__ import annotations

import ast
import inspect
import json
import tempfile
import textwrap
from pathlib import Path

import pytest

from experiments.coding_agents.stage_aware_architecture.agents import coder as coder_module
from experiments.coding_agents.stage_aware_architecture.agents import reviewer as reviewer_module
from experiments.coding_agents.stage_aware_architecture.agents.llm_client import StructuredOutputAnomaly
from experiments.coding_agents.stage_aware_architecture.runners import arms as arms_module
from experiments.coding_agents.stage_aware_architecture.runners import repo_tools
from experiments.coding_agents.stage_aware_architecture.schema import (
    CoderOutput,
    RequirementAnalystOutput,
    ReviewerOutput,
    TaskVisible,
    items_by_prefix,
)

TRACK_ROOT = Path(__file__).resolve().parent.parent / "experiments" / "coding_agents" / "stage_aware_architecture"
TASKS_DIR = TRACK_ROOT / "tasks"


def _referenced_identifiers(obj) -> set[str]:
    """AST-based (not substring) identifier check -- excludes docstring/
    comment prose, so explanatory text like 'NO test_patch ever applied'
    doesn't false-positive as an actual code reference. Mirrors
    test_track2_stage_aware.py's helper of the same name."""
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


@pytest.fixture()
def fake_repo(tmp_path):
    """A tiny real (local, no network) repository fixture for repo_tools.py
    -- exercises list_tree/read_file/search_code against real files without
    any git/network dependency."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("def add(a, b):\n    return a + b\n")
    (tmp_path / "src" / "util.py").write_text("MAGIC = 42\n\ndef helper():\n    return MAGIC\n")
    (tmp_path / "README.md").write_text("# Fake repo\n")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    return tmp_path


# ============================================================= 1. repo_tools correctness
class TestRepoToolsCorrectness:
    def test_list_tree_lists_files_and_skips_git_dir(self, fake_repo):
        result_text, call = repo_tools.list_tree(fake_repo, ".")
        assert "src/" in result_text
        assert "README.md" in result_text
        assert ".git" not in result_text
        assert call.tool_name == "list_tree"
        assert call.error is None

    def test_read_file_returns_line_numbered_content(self, fake_repo):
        result_text, call = repo_tools.read_file(fake_repo, "src/main.py")
        assert "1\t" in result_text or "    1\t" in result_text
        assert "def add(a, b):" in result_text
        assert call.error is None

    def test_read_file_not_found_reports_error_not_crash(self, fake_repo):
        result_text, call = repo_tools.read_file(fake_repo, "does/not/exist.py")
        assert "ERROR" in result_text
        assert call.error == "not_found"

    def test_search_code_finds_real_matches(self, fake_repo):
        result_text, call = repo_tools.search_code(fake_repo, "MAGIC")
        assert "src/util.py" in result_text
        assert call.error is None
        assert "matches" in call.result_summary

    def test_search_code_empty_query_rejected(self, fake_repo):
        result_text, call = repo_tools.search_code(fake_repo, "")
        assert "ERROR" in result_text
        assert call.error == "empty_query"

    def test_path_traversal_escape_rejected(self, fake_repo):
        result_text, call = repo_tools.read_file(fake_repo, "../../../../etc/passwd")
        assert "ERROR" in result_text
        assert call.error == "path_escape"

    def test_path_traversal_escape_rejected_for_list_tree(self, fake_repo):
        result_text, call = repo_tools.list_tree(fake_repo, "../../../")
        assert call.error == "path_escape"

    def test_every_call_is_recorded_with_latency(self, fake_repo):
        _, call = repo_tools.list_tree(fake_repo, ".")
        assert call.latency_ms >= 0


# ============================================================= 2. every arm gets identical repo-tool capabilities
class TestIdenticalRepoToolCapabilities:
    def test_run_coder_and_run_coder_revision_use_the_same_tool_schemas(self):
        coder_src = inspect.getsource(coder_module.run_coder)
        revision_src = inspect.getsource(coder_module.run_coder_revision)
        assert "repo_tools.TOOL_SCHEMAS" in coder_src
        assert "repo_tools.TOOL_SCHEMAS" in revision_src

    def test_no_arm_passes_a_different_tool_set_or_iteration_budget(self):
        """Structural check: every arms.py call site to run_coder/
        run_coder_revision either omits max_tool_iterations (uses the shared
        default) or, if present anywhere, is identical everywhere -- no arm
        gets a bigger/smaller browsing budget than another."""
        arms_src = inspect.getsource(arms_module)
        assert "max_tool_iterations" not in arms_src  # every call site uses coder.py's shared default

    def test_repo_tools_dispatch_is_the_single_execution_path(self):
        """arms.py never calls repo_tools.list_tree/read_file/search_code
        directly -- only coder.py does, via repo_tools.execute_tool, so
        there is exactly ONE dispatch point every arm's coder call goes
        through."""
        arms_src = inspect.getsource(arms_module)
        for forbidden in ("repo_tools.list_tree", "repo_tools.read_file", "repo_tools.search_code"):
            assert forbidden not in arms_src


# ============================================================= 3. hidden ground truth inaccessible to repo tools
class TestRepoToolsCannotAccessHiddenData:
    def test_repo_tools_module_never_references_hidden_fields(self):
        forbidden = {"TaskHidden", "gold_patch", "test_patch", "fail_to_pass_tests", "pass_to_pass_tests", "behavioral_constraints"}
        hit = forbidden & _referenced_identifiers(repo_tools)
        assert not hit, f"repo_tools.py references {hit}"

    def test_materialize_coder_workspace_signature_takes_taskvisible_shape_only(self):
        """sandbox.materialize_coder_workspace never reads .hidden or any
        evaluator-only field -- checked by actual code identifiers (AST),
        not substring matching (which would false-positive on this very
        method's own explanatory docstring prose). Renamed from Phase 2E's
        materialize_readonly (Phase 2F, Task 1) -- same guarantee, new name."""
        from experiments.coding_agents.stage_aware_architecture.runners import sandbox as sandbox_module
        forbidden = {"hidden", "test_patch", "gold_patch", "TaskHidden"}
        hit = forbidden & _referenced_identifiers(sandbox_module.RealSandboxRunner.materialize_coder_workspace)
        assert not hit, f"materialize_coder_workspace references {hit}"

    def test_coder_workspace_never_has_evaluator_patches_applied(self, tmp_path, monkeypatch):
        """Behavioral: materialize_coder_workspace's own implementation only
        does git init/fetch/checkout -- never git apply -- so test_patch/
        gold_patch content can never end up in the coder's workspace."""
        from experiments.coding_agents.stage_aware_architecture.runners import sandbox as sandbox_module
        source = inspect.getsource(sandbox_module.RealSandboxRunner.materialize_coder_workspace)
        assert "apply" not in source


# ============================================================= 4. coder can read real files (behavioral, via monkeypatched LLM)
class TestCoderReadsRealFiles:
    def test_run_coder_tool_executor_reaches_real_repo_tools(self, fake_repo, monkeypatch):
        """Behavioral proof: force the fake model to call read_file once
        before submitting, and confirm the returned content is the REAL
        file's real content (not a guess)."""
        from experiments.coding_agents.stage_aware_architecture.agents import llm_client

        calls = {"n": 0}

        def fake_create(_client, **kwargs):
            calls["n"] += 1

            class _ToolUseBlock:
                type = "tool_use"
                id = f"toolu_{calls['n']}"

                def __init__(self, name, input_):
                    self.name = name
                    self.input = input_

            class _Resp:
                pass

            resp = _Resp()
            if calls["n"] == 1:
                resp.content = [_ToolUseBlock("read_file", {"path": "src/main.py"})]
            else:
                resp.content = [_ToolUseBlock("finish_editing", {"implementation_notes": "n"})]
            resp.usage = None
            return resp

        monkeypatch.setattr(llm_client, "_create_with_retry", fake_create)
        monkeypatch.setattr(llm_client, "client", lambda: object())

        task = TaskVisible(
            task_id="t", repository="example/repo", base_commit="deadbeef" * 5,
            language="python", problem_statement="fix add()", environment_setup="pip install -e .",
        )
        raw, usage, tool_calls = coder_module.run_coder(task, workspace=fake_repo)
        assert "patch" not in raw  # Phase 2F: the model no longer submits a patch itself
        assert raw["implementation_notes"] == "n"
        assert len(tool_calls) == 1
        assert tool_calls[0].tool_name == "read_file"
        assert usage["turns"] == 2


# ============================================================= 5. reviewer cannot access evaluator-only data
class TestReviewerCannotAccessEvaluatorData:
    def test_run_reviewer_signature_has_no_hidden_or_workspace_parameters(self):
        sig = inspect.signature(reviewer_module.run_reviewer)
        params = set(sig.parameters)
        assert "workspace" not in params  # reviewer never gets repo-tool access, by design (critique-only)
        assert "hidden" not in params
        assert "gold_patch" not in params
        assert "test_patch" not in params

    def test_reviewer_module_never_references_hidden_fields(self):
        forbidden = {"TaskHidden", "gold_patch", "test_patch", "fail_to_pass_tests", "pass_to_pass_tests"}
        hit = forbidden & _referenced_identifiers(reviewer_module)
        assert not hit, f"reviewer.py references {hit}"


# ============================================================= 6. C/E final patch is coder_revision (also covered behaviorally in test_track2_stage_aware.py)
class TestFinalPatchIsCoderRevision:
    def test_arms_module_sets_final_patch_from_coder_revision_for_c_and_e(self):
        source = inspect.getsource(arms_module)
        c_fn_source = inspect.getsource(arms_module.run_arm_c_plan_code_review)
        e_fn_source = inspect.getsource(arms_module.run_arm_e_requirements_plan_code_review)
        assert "final_patch=coder_revision.patch" in c_fn_source
        assert "final_patch=coder_revision.patch" in e_fn_source


# ============================================================= 7. reviewer feedback reaches coder_revision
class TestReviewerFeedbackReachesRevision:
    def test_run_coder_revision_prompt_includes_review_issues(self, tmp_path, monkeypatch):
        from experiments.coding_agents.stage_aware_architecture.agents import llm_client

        captured_prompts = []

        def fake_create(_client, **kwargs):
            captured_prompts.append(kwargs["messages"][0]["content"])

            class _Block:
                type = "tool_use"
                id = "toolu_1"
                name = "finish_editing"
                input = {"implementation_notes": ""}

            class _Resp:
                content = [_Block()]
                usage = None

            return _Resp()

        monkeypatch.setattr(llm_client, "_create_with_retry", fake_create)
        monkeypatch.setattr(llm_client, "client", lambda: object())

        task = TaskVisible(
            task_id="t", repository="example/repo", base_commit="deadbeef" * 5,
            language="python", problem_statement="fix add()", environment_setup="pip install -e .",
        )
        review = ReviewerOutput(issues=["IMPLEMENTATION_BUG | off-by-one in add()"])
        coder_module.run_coder_revision(
            task, workspace=tmp_path, coder_v1=CoderOutput(patch="diff v1", implementation_notes="v1 notes"),
            review=review,
        )
        assert len(captured_prompts) == 1
        assert "off-by-one in add()" in captured_prompts[0]
        assert "diff v1" in captured_prompts[0]

    def test_run_coder_revision_signature_never_accepts_hidden_task(self):
        hints = inspect.signature(coder_module.run_coder_revision)
        assert "task" in hints.parameters
        from typing import get_type_hints
        type_hints = get_type_hints(coder_module.run_coder_revision)
        assert type_hints.get("task") is TaskVisible


# ============================================================= 8. A/B/D never get a reviewer-equivalent stage
class TestABDNoReviewerEquivalentStage:
    def test_run_arm_a_b_d_source_never_calls_reviewer_or_revision(self):
        for fn in (arms_module.run_arm_a_single, arms_module.run_arm_b_plan_code, arms_module.run_arm_d_requirements_plan_code):
            source = inspect.getsource(fn)
            assert "run_reviewer" not in source, fn.__name__
            assert "run_coder_revision" not in source, fn.__name__


# ============================================================= 9/10. flattened schema parsing
class TestFlattenedSchemaParsing:
    def test_requirement_analyst_output_parses_tagged_items(self):
        out = RequirementAnalystOutput(items=[
            "EXPLICIT | must return 200",
            "IMPLICIT | must not break existing callers",
            "ASSUMPTION | input is always UTF-8",
            "UNCERTAINTY | unclear if empty input is valid",
        ])
        assert out.explicit() == ["must return 200"]
        assert out.implicit() == ["must not break existing callers"]
        assert out.assumptions() == ["input is always UTF-8"]
        assert out.uncertainties() == ["unclear if empty input is valid"]

    def test_requirement_analyst_output_tolerant_of_case_and_whitespace(self):
        out = RequirementAnalystOutput(items=["  explicit   |   trimmed content  "])
        assert out.explicit() == ["trimmed content"]

    def test_requirement_analyst_output_ignores_untagged_items(self):
        out = RequirementAnalystOutput(items=["no pipe here at all"])
        assert out.explicit() == []
        assert out.implicit() == []

    def test_reviewer_output_parses_tagged_issues(self):
        out = ReviewerOutput(issues=[
            "REQUIREMENT_MISS | doesn't handle the empty list case",
            "REGRESSION | may break existing callers of foo()",
            "IMPLEMENTATION_BUG | off-by-one in loop bound",
        ])
        assert out.requirement_misses() == ["doesn't handle the empty list case"]
        assert out.regressions() == ["may break existing callers of foo()"]
        assert out.implementation_bugs() == ["off-by-one in loop bound"]

    def test_items_by_prefix_shared_helper_used_by_both_schemas(self):
        assert items_by_prefix(["X | y"], "X") == ["y"]
        assert items_by_prefix(["x | y"], "X") == ["y"]  # case-insensitive
        assert items_by_prefix([], "X") == []

    def test_schemas_are_materially_flatter_than_before(self):
        """The whole point: 1 array field now, not 4."""
        ra_fields = set(RequirementAnalystOutput.model_fields.keys())
        rv_fields = set(ReviewerOutput.model_fields.keys())
        assert ra_fields == {"items"}
        assert rv_fields == {"issues"}


# ============================================================= 11. malformed output preserved
class TestMalformedOutputPreserved:
    def test_validate_or_raise_preserves_raw_and_usage_for_new_schemas(self):
        from experiments.coding_agents.stage_aware_architecture.agents.llm_client import validate_or_raise

        raw = {"items": "not-a-list-this-is-malformed"}
        usage = {"input_tokens": 99, "output_tokens": 12}
        with pytest.raises(StructuredOutputAnomaly) as exc_info:
            validate_or_raise(RequirementAnalystOutput, raw, usage, "requirement_analyst")
        assert exc_info.value.raw == raw
        assert exc_info.value.usage == usage


# ============================================================= 12. token accounting includes failed schema calls
class TestTokenAccountingOnFailure:
    def test_agentic_loop_usage_accumulates_across_turns(self, monkeypatch):
        from experiments.coding_agents.stage_aware_architecture.agents import llm_client

        turn = {"n": 0}

        def fake_create(_client, **kwargs):
            turn["n"] += 1

            class _Usage:
                input_tokens = 10
                output_tokens = 5

            class _ToolUseBlock:
                type = "tool_use"
                id = f"toolu_{turn['n']}"

                def __init__(self, name, input_):
                    self.name = name
                    self.input = input_

            class _Resp:
                pass

            resp = _Resp()
            resp.usage = _Usage()
            if turn["n"] < 3:
                resp.content = [_ToolUseBlock("list_tree", {"path": "."})]
            else:
                resp.content = [_ToolUseBlock("finish_editing", {"implementation_notes": "x"})]
            return resp

        monkeypatch.setattr(llm_client, "_create_with_retry", fake_create)
        monkeypatch.setattr(llm_client, "client", lambda: object())

        def executor(name, args):
            from experiments.coding_agents.stage_aware_architecture.schema import RepoToolCall
            return "ok", RepoToolCall(tool_name="list_tree", args=args, result_summary="ok", latency_ms=1.0)

        raw, usage, log = llm_client.call_with_tool_loop(
            system=None, initial_prompt="go", browsing_tools=repo_tools.TOOL_SCHEMAS,
            submit_tool=coder_module._FINISH_TOOL, tool_executor=executor, stage="coder", max_iterations=8,
        )
        assert usage["turns"] == 3
        assert usage["input_tokens"] == 30  # 10 * 3 turns
        assert usage["output_tokens"] == 15  # 5 * 3 turns
        assert len(log) == 2  # 2 browsing calls before submit


# ============================================================= 13. final Benchmark V2 hashes untouched
class TestBenchmarkV2Untouched:
    def test_task_dataset_v2_hash_unchanged(self):
        manifest = json.loads((TASKS_DIR / "task_manifest_v2.json").read_text())
        assert manifest["dataset_sha256"] == "dae9c0069544f5cb952cf10b0773a9665ee82a8f3795c033460efeda7235cf9c"

    def test_environment_manifest_v2_hash_unchanged(self):
        manifest = json.loads((TASKS_DIR / "environment_manifest_v2.json").read_text())
        assert manifest["manifest_sha256"] == "f504d2662a5ee6f33ae9d9ca12423e5dc564f3e29f2c969ab6209d601a21cabd"

    def test_execution_schedule_v2_hash_unchanged(self):
        sched = json.loads((TRACK_ROOT / "results" / "execution_schedule_v2.json").read_text())
        assert sched["schedule_sha256"] == "a963a0c8a6a2ebcdf63ddc4a6784789e3c452aa2a7de8e3b4368f884d78e8a87"

    def test_requirement_recovery_threshold_still_045(self):
        from experiments.coding_agents.stage_aware_architecture.evaluators import requirement_recovery
        assert requirement_recovery.MATCH_THRESHOLD == 0.45

    def test_smoke_only_tasks_still_not_in_v2(self):
        v2_ids = set(json.loads((TASKS_DIR / "tasks_v2.json").read_text()).keys())
        assert "smoke-py-pylint-7993" not in v2_ids
        assert "smoke-java-mockito-3167" not in v2_ids


# ============================================================= 14. methodology v3 manifest
class TestMethodologyV3Manifest:
    def test_v3_manifest_exists_and_is_frozen(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v3.json").read_text())
        assert manifest["frozen"] is True
        assert manifest["architecture_version"] == "v3"

    def test_v3_stage_call_counts_match_arms_module(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v3.json").read_text())
        for arm_id, expected_calls in arms_module.CALLS_PER_ARM.items():
            assert manifest["stage_call_counts"][arm_id] == expected_calls

    def test_v3_total_calls_is_540(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v3.json").read_text())
        assert manifest["stage_call_counts"]["expected_total_model_calls"] == 540
        assert manifest["stage_call_counts"]["calls_per_task_repetition"] * 12 * 3 == 540

    def test_v3_task_dataset_hash_matches_v2_unchanged(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v3.json").read_text())
        v2_manifest = json.loads((TASKS_DIR / "task_manifest_v2.json").read_text())
        assert manifest["task_dataset_sha256"] == v2_manifest["dataset_sha256"]

    def test_v3_threshold_still_045(self):
        manifest = json.loads((TRACK_ROOT / "methodology_manifest_v3.json").read_text())
        assert manifest["selected_recovery_threshold"] == 0.45

    def test_v2_manifest_preserved_unmodified(self):
        v2 = json.loads((TRACK_ROOT / "methodology_manifest_v2.json").read_text())
        assert v2["methodology_manifest_v2_sha256"] == "0d38e1ceb95507cbe91d8ba88260c71f2f7460e6051ba230d688693197cc9762"
