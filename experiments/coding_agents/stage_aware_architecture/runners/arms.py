"""Track 2 — the five architecture arms.

Each arm is a pipeline composing the SAME role functions
(experiments.coding_agents.stage_aware_architecture.agents.*), differing
only in which stages are present and therefore which upstream artifacts a
later stage receives. No arm constructs its own model client, sets its own
token budget, or reaches for extra repository context beyond what a present
stage explicitly generated or what the SAME shared repo-tools interface
(runners/repo_tools.py) grants every coder/coder_revision call identically
-- see llm_client.py (the single frozen-model call path) and README.md's
Architecture Control section.

Phase 2E CORRECTION (see docs/environment-qualification.md's Phase 2E
section for the full rationale): three structural validity defects found in
Phase 2D's real smoke run are fixed here:
  1. coder/coder_revision now browse the real base_commit repository via
     repo_tools.py before submitting a patch (Task 2), instead of guessing
     file content blind.
  2. C/E's reviewer critique now demonstrably reaches the evaluated patch,
     via a second coder call (coder_revision) that receives the review and
     produces the patch that actually gets evaluated (Task 3) -- previously
     the reviewer's output had NO path to affect final_patch at all.
  3. requirement_analyst/reviewer's tool schemas were flattened (Task 5) --
     see schema.py's RequirementAnalystOutput/ReviewerOutput.

Phase 2F CORRECTION (see methodology_manifest_v4.json): the coder no longer
manually serializes a unified diff. It edits the writable coder workspace
directly via repo_tools.replace_in_file/create_file, then this module calls
`sandbox.capture_system_diff` to compute the AUTHORITATIVE patch
deterministically from the workspace's real `git diff` -- never from
anything the model wrote (Task 3). For C/E, coder_revision reuses the exact
same workspace coder_v1 already edited, never a fresh checkout, so its
diff is captured cumulatively against the ORIGINAL base_commit (Task 4).

    A_SINGLE                          : coder
    B_PLAN_CODE                       : planner -> coder
    C_PLAN_CODE_REVIEW                : planner -> coder_v1 -> reviewer -> coder_revision
    D_REQUIREMENTS_PLAN_CODE          : requirement_analyst -> planner -> coder
    E_REQUIREMENTS_PLAN_CODE_REVIEW   : requirement_analyst -> planner -> coder_v1 -> reviewer -> coder_revision

Stage-call counts changed accordingly: A=1, B=2, C=4, D=3, E=5 (Phase 2E,
Task 4) -- not artificially equalized; C/E now cost more because they do
more. Unaffected by Phase 2F's transport correction (the same LLM roles run;
only how the coder's changes reach the evaluator changed).

Planning effect   = B - A
Review effect     = C - B
Requirement effect= D - B
Review-after-req  = E - D
"""
from __future__ import annotations

from experiments.coding_agents.stage_aware_architecture.agents.coder import run_coder, run_coder_revision
from experiments.coding_agents.stage_aware_architecture.agents.llm_client import FROZEN_MODEL, validate_or_raise
from experiments.coding_agents.stage_aware_architecture.agents.planner import run_planner
from experiments.coding_agents.stage_aware_architecture.agents.requirement_analyst import (
    run_requirement_analyst,
)
from experiments.coding_agents.stage_aware_architecture.agents.reviewer import run_reviewer
from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner
from experiments.coding_agents.stage_aware_architecture.schema import (
    ArmRunRecord,
    CoderOutput,
    StageRunRecord,
    SystemGeneratedDiff,
    TaskVisible,
)

# Phase 2E, Task 4 -- new natural (not artificially equalized) stage-call counts.
CALLS_PER_ARM = {
    "A_SINGLE": 1,
    "B_PLAN_CODE": 2,
    "C_PLAN_CODE_REVIEW": 4,
    "D_REQUIREMENTS_PLAN_CODE": 3,
    "E_REQUIREMENTS_PLAN_CODE_REVIEW": 5,
}


def _stage_record(*, stage, task_id, arm, repeat, upstream, output, usage, tool_calls=None, system_diff=None) -> StageRunRecord:
    return StageRunRecord(
        stage=stage,
        task_id=task_id,
        arm=arm,
        repeat=repeat,
        model=FROZEN_MODEL,
        upstream_stage_outputs=upstream,
        output=output.model_dump(),
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
        latency_ms=usage.get("latency_ms"),
        tool_calls=tool_calls or [],
        system_diff=system_diff,
        # Phase 2G, Task 1/2 -- present only for coder/coder_revision, whose
        # usage dict (from llm_client.call_with_tool_loop) carries 'turns';
        # simple single-call stages' usage dicts never have this key, so
        # this is None for them, exactly matching the field's Optional type.
        turns_used=usage.get("turns"),
    )


def _finalize_coder_output(
    sandbox: RealSandboxRunner, workspace, task: TaskVisible, raw: dict, usage: dict, stage_name: str,
) -> tuple[CoderOutput, SystemGeneratedDiff]:
    """Phase 2F, Task 3 -- the ONE place a coding stage's real edits become
    the evaluated patch: computes the system-generated diff from the
    workspace, merges it in as `patch`, and validates. `raw` (from
    coder.py's run_coder/run_coder_revision) carries only
    implementation_notes at this point -- never a model-authored patch."""
    system_diff = sandbox.capture_system_diff(workspace, task.base_commit)
    coder_raw = {"patch": system_diff.diff, "implementation_notes": raw.get("implementation_notes", "") or ""}
    code = validate_or_raise(CoderOutput, coder_raw, usage, stage_name)
    return code, system_diff


def run_arm_a_single(task: TaskVisible, sandbox: RealSandboxRunner, *, repeat: int = 0) -> ArmRunRecord:
    workspace, err = sandbox.materialize_coder_workspace(task)
    if err is not None:
        raise RuntimeError(f"A_SINGLE: could not materialize coder workspace: {err}")
    try:
        raw, usage, tool_calls = run_coder(task, workspace=workspace)
        code, system_diff = _finalize_coder_output(sandbox, workspace, task, raw, usage, "coder")
    finally:
        sandbox.destroy_coder_workspace(workspace)
    stage = _stage_record(
        stage="coder", task_id=task.task_id, arm="A_SINGLE", repeat=repeat,
        upstream=[], output=code, usage=usage, tool_calls=tool_calls, system_diff=system_diff,
    )
    return ArmRunRecord(task_id=task.task_id, arm="A_SINGLE", repeat=repeat, stage_runs=[stage], final_patch=code.patch)


def run_arm_b_plan_code(task: TaskVisible, sandbox: RealSandboxRunner, *, repeat: int = 0) -> ArmRunRecord:
    plan, plan_usage = run_planner(task)
    plan_stage = _stage_record(
        stage="planner", task_id=task.task_id, arm="B_PLAN_CODE", repeat=repeat,
        upstream=[], output=plan, usage=plan_usage,
    )
    workspace, err = sandbox.materialize_coder_workspace(task)
    if err is not None:
        raise RuntimeError(f"B_PLAN_CODE: could not materialize coder workspace: {err}")
    try:
        raw, code_usage, tool_calls = run_coder(task, workspace=workspace, plan=plan)
        code, system_diff = _finalize_coder_output(sandbox, workspace, task, raw, code_usage, "coder")
    finally:
        sandbox.destroy_coder_workspace(workspace)
    code_stage = _stage_record(
        stage="coder", task_id=task.task_id, arm="B_PLAN_CODE", repeat=repeat,
        upstream=["planner"], output=code, usage=code_usage, tool_calls=tool_calls, system_diff=system_diff,
    )
    return ArmRunRecord(
        task_id=task.task_id, arm="B_PLAN_CODE", repeat=repeat,
        stage_runs=[plan_stage, code_stage], final_patch=code.patch,
    )


def run_arm_c_plan_code_review(task: TaskVisible, sandbox: RealSandboxRunner, *, repeat: int = 0) -> ArmRunRecord:
    plan, plan_usage = run_planner(task)
    plan_stage = _stage_record(
        stage="planner", task_id=task.task_id, arm="C_PLAN_CODE_REVIEW", repeat=repeat,
        upstream=[], output=plan, usage=plan_usage,
    )
    workspace, err = sandbox.materialize_coder_workspace(task)
    if err is not None:
        raise RuntimeError(f"C_PLAN_CODE_REVIEW: could not materialize coder workspace: {err}")
    try:
        raw_v1, v1_usage, v1_tool_calls = run_coder(task, workspace=workspace, plan=plan)
        coder_v1, v1_system_diff = _finalize_coder_output(sandbox, workspace, task, raw_v1, v1_usage, "coder")
        v1_stage = _stage_record(
            stage="coder", task_id=task.task_id, arm="C_PLAN_CODE_REVIEW", repeat=repeat,
            upstream=["planner"], output=coder_v1, usage=v1_usage, tool_calls=v1_tool_calls, system_diff=v1_system_diff,
        )

        review, review_usage = run_reviewer(task, code=coder_v1, plan=plan)
        review_stage = _stage_record(
            stage="reviewer", task_id=task.task_id, arm="C_PLAN_CODE_REVIEW", repeat=repeat,
            upstream=["planner", "coder"], output=review, usage=review_usage,
        )

        # Phase 2F, Task 4 -- SAME workspace as coder_v1, never a fresh
        # checkout: coder_revision's edits compose with coder_v1's real,
        # already-applied file changes. capture_system_diff after this loop
        # returns is therefore CUMULATIVE against the original base_commit.
        raw_rev, rev_usage, rev_tool_calls = run_coder_revision(
            task, workspace=workspace, coder_v1=coder_v1, review=review, plan=plan,
        )
        coder_revision, rev_system_diff = _finalize_coder_output(sandbox, workspace, task, raw_rev, rev_usage, "coder_revision")
        revision_stage = _stage_record(
            stage="coder_revision", task_id=task.task_id, arm="C_PLAN_CODE_REVIEW", repeat=repeat,
            upstream=["planner", "coder", "reviewer"], output=coder_revision, usage=rev_usage,
            tool_calls=rev_tool_calls, system_diff=rev_system_diff,
        )
    finally:
        sandbox.destroy_coder_workspace(workspace)

    return ArmRunRecord(
        task_id=task.task_id, arm="C_PLAN_CODE_REVIEW", repeat=repeat,
        stage_runs=[plan_stage, v1_stage, review_stage, revision_stage],
        final_patch=coder_revision.patch,
        coder_v1_diff=coder_v1.patch,
        final_revision_diff=coder_revision.patch,
    )


def run_arm_d_requirements_plan_code(task: TaskVisible, sandbox: RealSandboxRunner, *, repeat: int = 0) -> ArmRunRecord:
    req, req_usage = run_requirement_analyst(task)
    req_stage = _stage_record(
        stage="requirement_analyst", task_id=task.task_id, arm="D_REQUIREMENTS_PLAN_CODE", repeat=repeat,
        upstream=[], output=req, usage=req_usage,
    )
    plan, plan_usage = run_planner(task, requirement_analysis=req)
    plan_stage = _stage_record(
        stage="planner", task_id=task.task_id, arm="D_REQUIREMENTS_PLAN_CODE", repeat=repeat,
        upstream=["requirement_analyst"], output=plan, usage=plan_usage,
    )
    workspace, err = sandbox.materialize_coder_workspace(task)
    if err is not None:
        raise RuntimeError(f"D_REQUIREMENTS_PLAN_CODE: could not materialize coder workspace: {err}")
    try:
        raw, code_usage, tool_calls = run_coder(task, workspace=workspace, plan=plan, requirement_analysis=req)
        code, system_diff = _finalize_coder_output(sandbox, workspace, task, raw, code_usage, "coder")
    finally:
        sandbox.destroy_coder_workspace(workspace)
    code_stage = _stage_record(
        stage="coder", task_id=task.task_id, arm="D_REQUIREMENTS_PLAN_CODE", repeat=repeat,
        upstream=["requirement_analyst", "planner"], output=code, usage=code_usage, tool_calls=tool_calls,
        system_diff=system_diff,
    )
    return ArmRunRecord(
        task_id=task.task_id, arm="D_REQUIREMENTS_PLAN_CODE", repeat=repeat,
        stage_runs=[req_stage, plan_stage, code_stage], final_patch=code.patch,
    )


def run_arm_e_requirements_plan_code_review(task: TaskVisible, sandbox: RealSandboxRunner, *, repeat: int = 0) -> ArmRunRecord:
    req, req_usage = run_requirement_analyst(task)
    req_stage = _stage_record(
        stage="requirement_analyst", task_id=task.task_id, arm="E_REQUIREMENTS_PLAN_CODE_REVIEW", repeat=repeat,
        upstream=[], output=req, usage=req_usage,
    )
    plan, plan_usage = run_planner(task, requirement_analysis=req)
    plan_stage = _stage_record(
        stage="planner", task_id=task.task_id, arm="E_REQUIREMENTS_PLAN_CODE_REVIEW", repeat=repeat,
        upstream=["requirement_analyst"], output=plan, usage=plan_usage,
    )
    workspace, err = sandbox.materialize_coder_workspace(task)
    if err is not None:
        raise RuntimeError(f"E_REQUIREMENTS_PLAN_CODE_REVIEW: could not materialize coder workspace: {err}")
    try:
        raw_v1, v1_usage, v1_tool_calls = run_coder(task, workspace=workspace, plan=plan, requirement_analysis=req)
        coder_v1, v1_system_diff = _finalize_coder_output(sandbox, workspace, task, raw_v1, v1_usage, "coder")
        v1_stage = _stage_record(
            stage="coder", task_id=task.task_id, arm="E_REQUIREMENTS_PLAN_CODE_REVIEW", repeat=repeat,
            upstream=["requirement_analyst", "planner"], output=coder_v1, usage=v1_usage,
            tool_calls=v1_tool_calls, system_diff=v1_system_diff,
        )

        review, review_usage = run_reviewer(task, code=coder_v1, plan=plan, requirement_analysis=req)
        review_stage = _stage_record(
            stage="reviewer", task_id=task.task_id, arm="E_REQUIREMENTS_PLAN_CODE_REVIEW", repeat=repeat,
            upstream=["requirement_analyst", "planner", "coder"], output=review, usage=review_usage,
        )

        # Phase 2F, Task 4 -- SAME workspace as coder_v1 (see C arm's matching comment).
        raw_rev, rev_usage, rev_tool_calls = run_coder_revision(
            task, workspace=workspace, coder_v1=coder_v1, review=review, plan=plan, requirement_analysis=req,
        )
        coder_revision, rev_system_diff = _finalize_coder_output(sandbox, workspace, task, raw_rev, rev_usage, "coder_revision")
        revision_stage = _stage_record(
            stage="coder_revision", task_id=task.task_id, arm="E_REQUIREMENTS_PLAN_CODE_REVIEW", repeat=repeat,
            upstream=["requirement_analyst", "planner", "coder", "reviewer"], output=coder_revision,
            usage=rev_usage, tool_calls=rev_tool_calls, system_diff=rev_system_diff,
        )
    finally:
        sandbox.destroy_coder_workspace(workspace)

    return ArmRunRecord(
        task_id=task.task_id, arm="E_REQUIREMENTS_PLAN_CODE_REVIEW", repeat=repeat,
        stage_runs=[req_stage, plan_stage, v1_stage, review_stage, revision_stage],
        final_patch=coder_revision.patch,
        coder_v1_diff=coder_v1.patch,
        final_revision_diff=coder_revision.patch,
    )


ARMS = {
    "A_SINGLE": run_arm_a_single,
    "B_PLAN_CODE": run_arm_b_plan_code,
    "C_PLAN_CODE_REVIEW": run_arm_c_plan_code_review,
    "D_REQUIREMENTS_PLAN_CODE": run_arm_d_requirements_plan_code,
    "E_REQUIREMENTS_PLAN_CODE_REVIEW": run_arm_e_requirements_plan_code_review,
}
