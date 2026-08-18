# Methodology

Principles both research tracks follow, distilled from what actually held up
across Track 1's five experiments and Track 2's Phase 1 build. This is a
reference for how experiments in this repo are built, not a claim that every
principle originated in a vacuum — most are standard practice in ML/systems
evaluation; what's documented here is specifically how they're applied
consistently across two otherwise-independent tracks.

## 1. Freeze before you look

Whatever an agent will be evaluated against — missions (Track 1) or tasks
(Track 2) — is authored and frozen (content hash recorded, manifest written,
`frozen: true` set) **before** any agent sees it and **before** any
performance data exists to shape it. Ground truth authored by looking at
results is not ground truth, it's curve-fitting.

- Track 1: `experiments/economic_agent/2d_selective_memory/data/heldout_manifest.json`
- Track 2: `experiments/coding_agents/stage_aware_architecture/tasks/task_manifest.json`

Once frozen, wording and ground truth do not change based on experimental
results. A genuine error discovered later is documented and versioned
(`_v2`), never silently edited in place — the original stays on disk as the
historical record of what was actually run.

## 2. Visible/hidden separation is structural, not conventional

Wherever an evaluator needs privileged information (a gold patch, a hidden
implicit requirement, an evaluator-only quality floor), that information
lives in a distinct type from what the acting agent's prompt-construction
code can accept. The guarantee is that a prompt-building function is *typed*
to take only the visible object — so leaking hidden data isn't a matter of
discipline, it's a type error.

- Track 1: `RetrievedLesson`/mission text vs. evaluator-only ground truth in
  the held-out mission schema.
- Track 2: `TaskVisible` vs. `TaskHidden` (`schema.py`) — every role function
  in `agents/` is typed to accept only `TaskVisible`.

Provenance is checked mechanically (AST-based identifier inspection, not
raw substring search over source — a docstring explaining what was *avoided*
must not be mistaken for the thing being done; see both tracks' test suites'
`_referenced_identifiers` helper).

## 3. Deterministic evaluation, outside the LLM, wherever possible

Scoring is plain code, not another LLM call, whenever the scoring question
has an objective answer (did the tests pass, does a category match a
provider's price/quality tier). Where the scoring question is inherently
semantic (does a stated requirement mean the same thing as a hidden one),
the method is a frozen local embedding model with a fixed similarity
threshold — deterministic given the same inputs, never a moving-target LLM
judge, and never plain lexical/keyword matching for prose (structured
identifiers like file paths or test IDs are the one place lexical/substring
matching is the *correct* method, because they aren't natural language).

- Track 1: `app/evaluation/evaluator.py`, `app/memory/embeddings.py`.
- Track 2: `evaluators/test_executor.py`, `evaluators/semantic_similarity.py`.

## 4. Dependency injection for testability without live calls

Anything that would otherwise require a real API call, a real sandboxed
repo checkout, or a real embedding model load is designed with the real
implementation behind an injectable seam (a callable/Protocol parameter),
so the surrounding logic is unit-testable with a fixed fake before the real
implementation exists or without paying for it on every test run.

- Track 1: `threshold_tuning.py`'s `MissionRunner`, `SemanticRetriever`'s
  `embed_fn`.
- Track 2: `test_executor.py`'s `SandboxRunner` Protocol,
  `requirement_recovery.py`/`plan_coverage.py`'s `similarity_fn`.

## 5. Architecture control: isolate exactly one variable

When comparing architectures/arms, every non-experimental variable (model,
sampling parameters, token budgets, tool access, retry policy) is held
constant by construction — one shared, frozen call path that every arm goes
through, not a per-arm reimplementation that could silently drift.

- Track 1: 2D's arms differ only in retrieval; `run_llm_mission`'s
  `memory_block=None` default makes Arm A a byte-identical reproduction of
  the frozen 2C baseline (proven by a dedicated regression test, not
  asserted in prose).
- Track 2: all five arms call through `agents/llm_client.py`'s single
  `call_with_tool`; arms differ only in which stages are present and
  therefore which upstream artifacts a later stage receives.

## 6. Matched execution and pre-registered analysis

Where multiple arms are compared per unit (mission/task), they run as a
matched block with randomized order from one frozen seed, and the schedule
is persisted and hashed *before* the first real call — never generated
after the fact from however the run happened to go. Where the analysis
itself involves a choice (which metrics, which subset, which statistical
test), that choice is written down and frozen before results exist, and
family/subgroup breakdowns with small n are explicitly labeled exploratory
rather than treated as confirmatory.

- Track 1: `results/final_heldout/execution_schedule.json`, the
  pre-registered `analysis_plan.json`, the 16-mission robustness subset
  fixed before the 300-run benchmark executed.

## 7. Never silently discard a failed run

An infrastructure failure (a malformed API response, a timeout) is recorded
with an explicit failure status and preserved — never retried past a bounded
policy to force a favorable outcome, never silently dropped from the
denominator, and never conflated with a genuine negative result (a
deliberate $0 spend is not the same as a planner crash that produced $0
spend; a required-category miss due to a real budget constraint is not the
same as one due to a parsing bug). Getting this distinction wrong once
(Track 1's Experiment 2C planning-failure/false-success conflation) is
documented in `docs/findings.md` precisely so it doesn't recur unnoticed.

## 8. Real tasks over synthetic ones, cited not fabricated

Where an established, real-world benchmark exists for the domain, it's used
instead of hand-inventing toy tasks — and its limitations are reported
honestly rather than smoothed over. Track 2's task selection found that one
candidate source's Python subset had its issue text scrubbed to a
placeholder string in the specific mirror used; that was documented and the
affected language switched to a different verified source rather than
silently working around it or using degraded data.

## What this is not

This is a description of practices that held up, not a certification
process. Every experiment log and findings entry in this repo also records
where these principles were *violated* before being caught (see
`docs/findings.md`) — the point of writing them down is to make the next
violation easier to notice, not to claim they're never violated.
