"""Track 2 — Stage-Aware Coding-Agent Architecture: common task/run schema.

Everything in this repo track is independent of Track 1 (the economic-agent
work under app/ and experiments/economic_agent/) — no import of anything
under `app.*` appears anywhere in this track, and nothing here is imported
by Track 1. See README.md for the full research design.

The central design commitment enforced by this schema: a `Task` is split
into `TaskVisible` (what the acting-agent pipeline — RequirementAnalyst,
Planner, Coder, Reviewer — may read) and `TaskHidden` (evaluator-only ground
truth, including the gold patch, hidden tests, and implicit-requirement
labels). Every prompt-construction function in this track is typed to accept
a `TaskVisible`, never a `Task` or `TaskHidden` — this is what makes "hidden
ground truth never enters acting-agent prompts" a structural guarantee
checkable by static inspection (see tests/test_track2_stage_aware.py), not
merely a convention.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Language = Literal["python", "java"]
TaskType = Literal["bug_fix", "feature"]
Difficulty = Literal["low", "medium", "high"]
ArmId = Literal[
    "A_SINGLE",
    "B_PLAN_CODE",
    "C_PLAN_CODE_REVIEW",
    "D_REQUIREMENTS_PLAN_CODE",
    "E_REQUIREMENTS_PLAN_CODE_REVIEW",
]
StageName = Literal["requirement_analyst", "planner", "coder", "coder_revision", "reviewer"]
RepoToolName = Literal["list_tree", "read_file", "search_code", "replace_in_file", "create_file"]


# --------------------------------------------------------------------- Task
class TaskVisible(BaseModel):
    """Everything the acting-agent pipeline may read. Nothing else in this
    module is visible to any prompt-construction function."""

    task_id: str
    repository: str  # "org/repo"
    base_commit: str
    language: Language
    problem_statement: str  # the natural-language issue text (title + body)
    environment_setup: str  # how to prepare the environment; not a hidden answer


class TaskHidden(BaseModel):
    """Evaluator-only. Must never be read by any acting-agent prompt-construction
    code path. `explicit_requirements` is included here (not in TaskVisible)
    even though its content is in principle derivable from the visible
    problem_statement — keeping the STRUCTURED, labelled version evaluator-side
    means the RequirementAnalyst must do its own extraction, rather than being
    handed a pre-parsed checklist. `implicit_requirements` and
    `behavioral_constraints` are NOT derivable from the visible text alone;
    recovering them is the specific capability this track measures."""

    explicit_requirements: list[str]
    implicit_requirements: list[str]
    behavioral_constraints: list[str]
    gold_patch: str
    test_patch: str
    fail_to_pass_tests: list[str]
    pass_to_pass_tests: list[str]
    test_command: str


class Task(BaseModel):
    """Full record. Used only by evaluator/freeze code — never passed whole
    into any acting-agent prompt-construction function."""

    task_id: str
    repository: str
    base_commit: str
    language: Language
    task_type: TaskType
    difficulty: Difficulty
    source_benchmark: str  # "SWE-bench_Lite" | "Multi-SWE-bench_mini"
    visible: TaskVisible
    hidden: TaskHidden


# --------------------------------------------------------------------- Stage artifacts
def items_by_prefix(items: list[str], prefix: str) -> list[str]:
    """Phase 2E, Task 5 -- shared parser for the flattened 'TAG | content'
    item shape both RequirementAnalystOutput and ReviewerOutput use. Extracts
    the content of every item tagged with `prefix` (case-insensitive, tolerant
    of surrounding whitespace around the tag). An item with no '|' separator
    or an unrecognized tag is simply not matched by any prefix -- never
    raises, never drops information silently from the model (the raw `items`
    list itself is always preserved verbatim on the output object;
    downstream consumers filter a VIEW of it, they don't mutate it)."""
    out = []
    prefix_upper = prefix.strip().upper()
    for item in items:
        if "|" not in item:
            continue
        tag, _, rest = item.partition("|")
        if tag.strip().upper() == prefix_upper:
            out.append(rest.strip())
    return out


class RequirementAnalystOutput(BaseModel):
    """Phase 2E, Task 5 -- flattened from 4 parallel array fields (explicit_
    requirements/inferred_implicit_requirements/assumptions/uncertainties) to
    ONE tagged list, after Phase 2D's real smoke run showed a 100% structured-
    output ValidationError rate on the 4-parallel-array shape (content landed
    in the wrong field / got serialized as literal text instead of JSON).
    Tag vocabulary: EXPLICIT | IMPLICIT | ASSUMPTION | UNCERTAINTY."""

    items: list[str] = Field(default_factory=list)

    def explicit(self) -> list[str]:
        return items_by_prefix(self.items, "EXPLICIT")

    def implicit(self) -> list[str]:
        return items_by_prefix(self.items, "IMPLICIT")

    def assumptions(self) -> list[str]:
        return items_by_prefix(self.items, "ASSUMPTION")

    def uncertainties(self) -> list[str]:
        return items_by_prefix(self.items, "UNCERTAINTY")


class PlannerOutput(BaseModel):
    """Phase 2F, Task 6 -- flattened from 4 fields (3 parallel arrays plus a
    dict-valued requirement_to_plan_mapping) to ONE tagged list, same
    rationale and mechanism as RequirementAnalystOutput/ReviewerOutput
    (Phase 2E, Task 5). Phase 2E's resmoke showed 3 anomalies, all in the
    planner stage, while the two already-flattened schemas showed 0 -- a
    small, non-causal-but-suggestive sample (see methodology_manifest_v3.json)
    that this was a likely confound disproportionately affecting every arm
    except A. Tag vocabulary: FILE | ACTION | TEST | CONSTRAINT. The explicit
    requirement_to_plan_mapping field is dropped -- plan-coverage scoring
    (evaluators/plan_coverage.py) now matches required files/tests/actions/
    constraints directly against the flat, tagged item list instead of an
    explicit per-requirement mapping."""

    items: list[str] = Field(default_factory=list)

    def files(self) -> list[str]:
        return items_by_prefix(self.items, "FILE")

    def actions(self) -> list[str]:
        return items_by_prefix(self.items, "ACTION")

    def tests(self) -> list[str]:
        return items_by_prefix(self.items, "TEST")

    def constraints(self) -> list[str]:
        return items_by_prefix(self.items, "CONSTRAINT")


class RepoToolCall(BaseModel):
    """Phase 2E, Task 1/2 -- one repository-tool invocation made by a
    coding-capable stage (coder / coder_revision) while browsing/editing the
    real base_commit checkout. Recorded unconditionally, success or failure,
    so tool usage is fully auditable per Task 1's 'record every tool call'
    requirement.

    Phase 2F, Task 2: `args` for the two edit tools (replace_in_file,
    create_file) stores content HASHES/lengths, never the full old_text/
    new_text/content bodies -- mirrors result_summary's existing
    'summary, not the full raw result' discipline. `file_sha256_after` is
    populated only for a successful edit call (list_tree/read_file/search_code
    and any failed edit leave it None)."""

    tool_name: RepoToolName
    args: dict = Field(default_factory=dict)
    result_summary: str = ""  # short, human-readable outcome, NOT the full raw result (that can be large)
    latency_ms: float = 0.0
    error: Optional[str] = None
    file_sha256_after: Optional[str] = None


class SystemGeneratedDiff(BaseModel):
    """Phase 2F, Task 3 -- the SYSTEM (never the model) computes the
    authoritative patch, deterministically, via `git diff` against the coder
    workspace after a coding stage's edit-tool loop completes. The model's
    own textual explanation of what it changed is not authoritative --
    CoderOutput.patch is populated FROM this object's `diff` field by the
    runner (runners/arms.py), not from any model tool-call input."""

    base_commit: str
    changed_files: list[str] = Field(default_factory=list)
    diff: str = ""
    diff_sha256: str = ""


class CoderOutput(BaseModel):
    patch: str
    implementation_notes: str = ""


class ReviewerOutput(BaseModel):
    """Phase 2E, Task 5 -- flattened from 4 parallel array fields to ONE
    tagged list (same rationale as RequirementAnalystOutput). Tag vocabulary:
    REQUIREMENT_MISS | REGRESSION | IMPLEMENTATION_BUG. Critique only -- see
    agents/coder.py's run_coder_revision for how this reaches the final
    evaluated patch (Phase 2E, Task 3); ReviewerOutput itself still has no
    patch field, by design (the reviewer never emits code directly)."""

    issues: list[str] = Field(default_factory=list)

    def requirement_misses(self) -> list[str]:
        return items_by_prefix(self.issues, "REQUIREMENT_MISS")

    def regressions(self) -> list[str]:
        return items_by_prefix(self.issues, "REGRESSION")

    def implementation_bugs(self) -> list[str]:
        return items_by_prefix(self.issues, "IMPLEMENTATION_BUG")


StageOutput = RequirementAnalystOutput | PlannerOutput | CoderOutput | ReviewerOutput


# --------------------------------------------------------------------- Run records
class StageRunRecord(BaseModel):
    """One stage's execution within one arm run. `upstream_stage_outputs` records
    exactly which prior-stage artifacts this stage's prompt was built from —
    the basis for the "planner receives only legitimate upstream information"
    test (see tests/test_track2_stage_aware.py)."""

    stage: StageName
    task_id: str
    arm: ArmId
    repeat: int
    model: str
    upstream_stage_outputs: list[StageName] = Field(default_factory=list)
    output: dict  # the stage's StageOutput, dumped to dict for storage
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    latency_ms: Optional[float] = None
    structured_output_anomaly: bool = False
    # Phase 2E, Task 1/2 -- populated only for coder/coder_revision (the only
    # "coding-capable" stages with repo-tool access); empty for
    # requirement_analyst/planner/reviewer, which never call repo tools.
    tool_calls: list[RepoToolCall] = Field(default_factory=list)
    # Phase 2F, Task 3 -- populated only for coder/coder_revision, the
    # deterministic git-diff capture that produced this stage's CoderOutput.patch.
    system_diff: Optional[SystemGeneratedDiff] = None
    # Phase 2G, Task 1/2 -- populated only for coder/coder_revision, from
    # llm_client.call_with_tool_loop's cumulative usage['turns']. Fixes a
    # Phase 2F telemetry gap discovered while building the Mockito
    # tool-budget diagnostic: without this, "turns used" can only be
    # approximated from tool_calls count, which undercounts whenever the
    # model issues multiple parallel tool_use blocks in a single turn.
    turns_used: Optional[int] = None


class TestExecutionResult(BaseModel):
    """Deterministic, outside-the-LLM test execution outcome. Never produced
    by an LLM call — see evaluators/test_executor.py."""

    fail_to_pass_results: dict[str, bool]  # test_id -> now passes?
    pass_to_pass_results: dict[str, bool]  # test_id -> still passes?
    all_fail_to_pass_resolved: bool
    no_regressions: bool
    execution_error: Optional[str] = None


class RequirementRecoveryResult(BaseModel):
    """Evaluator-grounded (not lexical) mapping from hidden implicit
    requirements to what the acting pipeline actually recovered. See
    evaluators/requirement_recovery.py for the scoring method."""

    hidden_requirement: str
    recovered: bool
    matched_agent_statement: Optional[str] = None
    match_basis: str  # e.g. "semantic_similarity", "file_reference_match", "manual"
    evidence: str  # why this verdict was reached


class PlanCoverageResult(BaseModel):
    """Distinct from final task success — a plan can be good even if the
    patch is implemented incorrectly, and vice versa."""

    covers_required_files: bool
    covers_required_actions: bool
    covers_required_tests: bool
    covers_known_constraints: bool
    coverage_score: float  # 0.0-1.0, see evaluators/plan_coverage.py
    missing_elements: list[str] = Field(default_factory=list)


class ArmRunRecord(BaseModel):
    """The complete record of one (task, arm, repeat) run."""

    task_id: str
    arm: ArmId
    repeat: int
    stage_runs: list[StageRunRecord] = Field(default_factory=list)
    final_patch: Optional[str] = None
    run_status: Literal["ok", "error"] = "ok"
    error: Optional[str] = None

    # Phase 2F, Task 4 -- populated only for C/E. Both are also derivable from
    # stage_runs (coder_v1_diff == the "coder" stage's CoderOutput.patch;
    # final_revision_diff == the "coder_revision" stage's CoderOutput.patch,
    # identical to final_patch for these arms) -- named here separately only
    # for report/log clarity, never a second source of truth.
    coder_v1_diff: Optional[str] = None
    final_revision_diff: Optional[str] = None

    # Populated by the evaluator, never by any LLM stage.
    test_execution: Optional[TestExecutionResult] = None
    requirement_recovery: list[RequirementRecoveryResult] = Field(default_factory=list)
    plan_coverage: Optional[PlanCoverageResult] = None

    # Failure classification (task-level), one of:
    # requirement_recovery | planning | implementation | testing | review | environment
    failure_category: Optional[str] = None

    # Diagnostic/robustness analysis ONLY (Phase 2, Task 6) -- a dict snapshot of
    # ContaminationDiagnosticResult (evaluators/contamination_diagnostic.py).
    # Deliberately isolated from every scoring field above: no analysis code may
    # read this key when computing resolved_rate/test_pass_rate/recall/coverage.
    # See tests/test_track2_phase2.py::TestContaminationDiagnosticNeverScores.
    contamination_diagnostic: Optional[dict] = None


class RunMetrics(BaseModel):
    """Aggregate metrics for one arm, computed by analysis/ once Phase 2+ runs
    exist. Defined now for schema completeness; not populated in Phase 1."""

    arm: ArmId
    resolved_rate: Optional[float] = None
    test_pass_rate: Optional[float] = None
    implicit_requirement_recall: Optional[float] = None
    mean_plan_coverage: Optional[float] = None
    regression_failure_rate: Optional[float] = None
    mean_input_tokens: Optional[float] = None
    mean_output_tokens: Optional[float] = None
    mean_api_cost_usd: Optional[float] = None
    mean_latency_ms: Optional[float] = None
    mean_files_changed: Optional[float] = None
    mean_tests_added: Optional[float] = None
    reviewer_correction_rate: Optional[float] = None  # C/E only
    repeated_run_consistency: Optional[float] = None
