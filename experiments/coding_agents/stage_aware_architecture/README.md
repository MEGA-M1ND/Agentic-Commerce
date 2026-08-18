# Track 2 — Cost-Capped Partial Stage-Aware Coding-Agent Benchmark

**Research question:** Does explicit requirement recovery improve difficult
repository coding tasks more than adding planning or generic review stages?

This track is independent of Track 1 (the economic-agent work under `app/`
and `experiments/economic_agent/`). Experiments 2B, 2C, and 2D are frozen,
historical research artifacts — nothing here modifies them, and nothing here
imports from `app.*`. Track 2's own code lives entirely under this directory
tree (`experiments/coding_agents/stage_aware_architecture/`), not under `app/`.

## Directory structure

```
stage_aware_architecture/
    README.md              this file
    config.yaml             frozen model config, arm definitions, metric list
    schema.py                common Task/Run pydantic models
    tasks/                   the frozen 12-task dataset (see Task Dataset below)
    agents/                  RequirementAnalyst / Planner / Coder / Reviewer + shared LLM client
    runners/                 the five architecture arms (A-E), composed from agents/
    evaluators/              deterministic test execution, requirement-recovery
                             and plan-coverage scoring, semantic-similarity utility
    analysis/                Phase 2+ statistics (not populated in Phase 1)
    results/                 Phase 2+ run output (empty in Phase 1)
```

## The five arms

```
A_SINGLE                          : coder
B_PLAN_CODE                       : planner -> coder
C_PLAN_CODE_REVIEW                : planner -> coder -> reviewer
D_REQUIREMENTS_PLAN_CODE          : requirement_analyst -> planner -> coder
E_REQUIREMENTS_PLAN_CODE_REVIEW   : requirement_analyst -> planner -> coder -> reviewer
```

Estimated effects (Phase 2 analysis targets):

| Effect | Comparison |
|---|---|
| Planning effect | B − A |
| Review effect | C − B |
| Requirement-recovery effect | D − B |
| Review-after-requirements effect | E − D |

Every arm calls through the same frozen model configuration
(`agents/llm_client.py`) — same model, same max_tokens, same (absent)
temperature override, same retry policy. No role and no arm has its own
client construction or its own parameter overrides. See **Architecture
Control** below for what is and isn't allowed to differ between arms.

## Task/Run schema

`schema.py` defines the schema every stage, arm, and evaluator shares.
The central design commitment: a `Task` splits into `TaskVisible` (everything
the acting-agent pipeline may read) and `TaskHidden` (evaluator-only ground
truth — the gold patch, hidden tests, and implicit-requirement labels).
Every prompt-construction function in `agents/` is typed to accept a
`TaskVisible`, never a `Task` or `TaskHidden` — this makes "hidden ground
truth never enters acting-agent prompts" a structural, type-level guarantee,
checkable by static inspection (see `tests/test_track2_stage_aware.py`), not
merely a documented convention.

Each stage produces a specific machine-readable artifact:

| Stage | Artifact fields |
|---|---|
| RequirementAnalyst | explicit_requirements, inferred_implicit_requirements, assumptions, uncertainties |
| Planner | implementation_steps, files_likely_affected, tests_required, requirement_to_plan_mapping |
| Coder | patch, implementation_notes |
| Reviewer | identified_issues, requirement_misses, regression_risks, requested_corrections |

## Task dataset

12 real repository-level tasks, stratified 4 low / 4 medium / 4 high
implicit-requirement complexity, 6 Python / 6 Java, 9 bug fixes / 3 feature
additions. Not synthetic — drawn from two established, real-repository
benchmarks:

- **Python (6 tasks):** [SWE-bench Lite](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Lite)
  — real GitHub issue text (`problem_statement`), gold reference patches, and
  benchmark-verified FAIL_TO_PASS/PASS_TO_PASS test identifiers.
- **Java (6 tasks):** [Multi-SWE-bench mini](https://huggingface.co/datasets/ByteDance-Seed/Multi-SWE-bench_mini)
  — real GitHub issue text, gold patches, and dataset-verified test outcomes
  (`run_result`/`fix_patch_result` fields recording that the dataset authors
  actually applied each patch and ran the tests).

**A data-quality finding from task selection, documented for transparency:**
Multi-SWE-bench mini's own Python subset has its issue text scrubbed to a
literal `"placeholder"` string in this particular mirror — discovered while
sampling candidates, and NOT used for that reason. Python tasks were sourced
from SWE-bench Lite instead, which was independently verified to carry real
`problem_statement` text via spot-checks during selection.

Explicit/implicit/behavioral-constraint ground truth for every task was
hand-authored by reading its real issue text, gold patch, and hidden test
patch — the same methodology Track 1 used for held-out mission ground truth
(`experiments/economic_agent/2d_selective_memory/data/heldout_review.md`).
This is legitimate: the person authoring evaluator-only ground truth is not
the acting agent being evaluated, and the `TaskVisible`/`TaskHidden` split
structurally prevents this ground truth from ever reaching a prompt.

See `tasks/task_manifest.json` for the frozen dataset's SHA256, per-task
repository/commit pins, and full provenance notes, and
`tasks/tasks_full.json` for the complete per-task requirement breakdowns
(evaluator-only).

## Evaluator design

**Test execution** (`evaluators/test_executor.py`): deterministic scoring
given a raw per-test pass/fail signal, with the actual sandboxed
checkout/patch-apply/test-run step dependency-injected (`SandboxRunner`
protocol) — unit-testable today with a fake runner; Phase 2 supplies a real
one. No LLM call anywhere in this module.

**Requirement recovery** (`evaluators/requirement_recovery.py`): an
evaluator-grounded (semantic similarity via a frozen local embedding model),
never lexical, mapping between each hidden implicit requirement and whatever
the acting pipeline actually stated across its present stages. Every verdict
preserves evidence (the best-matching statement and its similarity score).

**Plan coverage** (`evaluators/plan_coverage.py`): distinct from final task
success — a bad plan can still accidentally yield a correct patch, and a good
plan can still be implemented incorrectly. Uses identifier matching for
files/tests (structured identifiers — lexical comparison is the *correct*
method there) and semantic similarity for actions/constraints (prose, where
lexical matching would be exactly the weak method this track rejects for
requirement recovery).

## Architecture control

The five arms may differ **only** in which reasoning stages are present.
No arm receives more repository context, different tools, a different model,
a larger token budget, hidden evaluator information, or privileged tests than
another — *unless* a stage present in that arm explicitly generated that
information itself (e.g. D's coder legitimately sees the requirement
analyst's output, because the requirement analyst stage exists in D and
produced it; A's coder does not, because no such stage exists in A).

This is enforced structurally (typed function signatures — see `agents/`)
and checked by `tests/test_track2_stage_aware.py`.

## Phase 1 / Phase 2 boundary

**Phase 1 (complete):** infrastructure, schema, the four role interfaces, the
five arm pipelines, evaluator design, the frozen task dataset, and
architecture-control tests. No task was run through any arm at this point,
and no API benchmark call had yet been made against a real task.

**Phase 2 (complete):** real sandboxed execution (checking out each
repository at its pinned commit, letting the Coder role propose a patch,
applying it, running `test_command`, and scoring against
`fail_to_pass_tests`/`pass_to_pass_tests`) — `evaluators/test_executor.py`'s
`SandboxRunner` protocol, planned as the seam for this in Phase 1, was filled
in for real. Phase 2E-2H then hardened the pipeline through several more
rounds (agentic tool grounding, deterministic patch transport, tool-budget
tuning, evaluator-ordering correction) before Phase 3 — see **"Final result"**
below for how the actual 180-run benchmark this was all built for went.

## Final result: concluded partial benchmark (31/180 runs)

Phase 2 was completed (real sandboxed execution, all five arms, all 12 tasks
built and gold-round-trip-qualified) and Phase 3 (the pre-registered 180-run
final benchmark) was launched for real against `Benchmark V2` — then stopped
by explicit decision at 31/180 runs on cost grounds. The partial result is
final and will not be resumed by default; see **"Pending Tasks"** in
`docs/experiment-log.md` if that changes. Full writeup, with every caveat
about what a 2-of-12-task sample can and cannot support statistically:
[`results/final_stage_aware_v2/CONCLUSION.md`](results/final_stage_aware_v2/CONCLUSION.md).
The frozen, pre-registered analysis plan this partial result is measured
against is preserved directly alongside it:
[`results/final_stage_aware_v2/FROZEN_ANALYSIS_PLAN.md`](results/final_stage_aware_v2/FROZEN_ANALYSIS_PLAN.md).

<img src="results/final_stage_aware_v2/cost_vs_collision_safe_resolution.svg"
     alt="Scatter plot: mean API cost per run (x-axis) against collision-safe resolved rate (y-axis) for arms A through E. A_SINGLE is cheapest at $0.22/run and 50% resolved; B_PLAN_CODE is highest resolved at 57.1% for $0.43/run; C, D, and E cluster near 50% resolved at $0.55-$0.95/run. n=2 fully-sampled tasks, directional only."
     width="720">

Read this chart with its own caveat, printed on the chart itself: it rests on
**2 fully-sampled tasks** (`java-dubbo-11781`, `java-gson-1093`), not the 12
the design was built to compare — it shows what was observed, not a
statistically powered claim that any arm is generally cheaper-or-better than
another. See [Finding: extra reasoning stages scaled cost and latency
steeply](../../../docs/findings.md) in `docs/findings.md` for the full
writeup this chart illustrates.

## Known risks

**Training-data contamination.** SWE-bench Lite and Multi-SWE-bench are
well-known, widely-published public benchmarks. The model used for every
role in this track may have seen these specific issues, gold patches, or
even benchmark analysis/leaderboard writeups during training — meaning a
correct patch could reflect memorization of the well-known fix rather than
genuine requirement recovery or planning. This risk is not mitigated in
Phase 1 (no execution happens yet to be affected by it) and should be
weighed when interpreting any Phase 2 result: a very high `A_SINGLE`
resolved rate on famous instances (e.g. a widely-discussed pytest or Django
issue) is the specific pattern that would indicate contamination rather than
capability. Possible future mitigations (not implemented): comparing
performance on these instances against a held-out set of recent,
low-visibility issues, or measuring whether the model's patch matches the
gold patch suspiciously exactly (near-identical diffs, not just
test-passing) as a contamination signal.

## Relationship to Track 1

No shared code, no shared imports, no shared frozen artifacts. Track 1's
methodology (frozen baselines, deterministic evaluation outside the LLM,
manifest+SHA256 freezing, visible/hidden ground-truth separation,
dependency-injected testability) is reused as a *pattern*, not as shared
code — every Track 2 module is self-contained. See `docs/methodology.md` for
the cross-track methodological principles and `docs/experiment-index.md` for
where each track's results live.
