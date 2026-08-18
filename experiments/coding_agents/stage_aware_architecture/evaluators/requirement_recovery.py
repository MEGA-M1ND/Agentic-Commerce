"""Track 2 — requirement-recovery scoring: an evaluator-grounded (semantic
similarity), never lexical, mapping between hidden implicit requirements and
whatever the acting pipeline actually stated.

`similarity_fn` is dependency-injected (mirrors Track 1's SemanticRetriever
embed_fn pattern) so this module is deterministically unit-testable with a
fixed fake similarity function, without loading the real embedding model —
see tests/test_track2_stage_aware.py. The real default uses the frozen local
model in evaluators/semantic_similarity.py.

PHASE 2, TASK 1 ENFORCEMENT: only BEHAVIORAL_REQUIREMENT and CONSTRAINT items
from tasks/hidden_requirement_audit.json may contribute to a requirement-
recovery score — IMPLEMENTATION_SPECIFIC_HINT items must not.
`eligible_hidden_requirements()` is the ONE place that filter is applied;
callers must build their `hidden_requirements` list through it rather than
reading tasks_full.json's implicit_requirements/behavioral_constraints
directly, or the exclusion has no effect. See
tests/test_track2_phase2.py::TestHintsExcludedFromRecall for the check that
callers do this.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Optional

from experiments.coding_agents.stage_aware_architecture.evaluators.semantic_similarity import (
    similarity as default_similarity,
)
from experiments.coding_agents.stage_aware_architecture.schema import (
    ArmRunRecord,
    RequirementRecoveryResult,
    items_by_prefix,
)

TASKS_DIR = Path(__file__).resolve().parent.parent / "tasks"
# Phase 3 pre-flight fix: this pointed at the V1 audit file, which is
# missing the 2 Java tasks Phase 2C replaced (java-dubbo-11781,
# java-logstash-14058 -- see tasks/hidden_requirement_audit_v2.json's full
# 12/12 V2 task_id coverage vs the V1 file's 10/12). Never triggered by any
# smoke phase (smoke tasks aren't audit entries in either file, so smoke
# runs always used the raw task.hidden fallback path instead), so this went
# undetected until Phase 3's pre-launch check -- caught and fixed BEFORE
# the first Benchmark V2 LLM call, per the frozen analysis plan's bug policy
# (fix code, never change the statistical question). The AUDIT CONTENT and
# scoring_eligible classifications are unchanged -- only which already-frozen
# file is read.
AUDIT_PATH = TASKS_DIR / "hidden_requirement_audit_v2.json"
CALIBRATION_DIR = TASKS_DIR.parent / "evaluators" / "calibration"
# v1 (calibration_manifest.json, selected_threshold=0.4) is preserved on disk
# UNMODIFIED as historical development evidence -- see its
# "historical_predecessor_preserved_at" note in v2. Track 2 config as of
# Phase 2C reads v2: 0.40 and 0.45 produced a byte-identical confusion matrix
# on the calibration set (v1's "0.40 wins on higher precision" claim was
# factually wrong -- precision was tied), and v2's corrected, explicit
# tie-break rule (max F1 -> precision -> recall -> higher/more-conservative
# threshold) selects 0.45. See calibration_manifest_v2.json's
# "tie_break_trace" for the full derivation.
CALIBRATION_MANIFEST_PATH = CALIBRATION_DIR / "calibration_manifest_v2.json"
_CALIBRATION_MANIFEST_PATH_V1 = CALIBRATION_DIR / "calibration_manifest.json"

# A hidden requirement counts as recovered if the best-matching agent
# statement clears this cosine-similarity bar. Loaded from the frozen
# calibration manifest (Phase 2, Task 2; corrected in Phase 2C, Task 0) if
# present, so the threshold is whatever was selected on the calibration set —
# never hand-tuned after seeing benchmark results. Falls back to the
# pre-calibration default only if calibration hasn't been run yet (Phase 1
# state).
_DEFAULT_UNCALIBRATED_THRESHOLD = 0.5


def _load_calibrated_threshold() -> float:
    if CALIBRATION_MANIFEST_PATH.exists():
        manifest = json.loads(CALIBRATION_MANIFEST_PATH.read_text())
        return manifest["selected_threshold"]
    return _DEFAULT_UNCALIBRATED_THRESHOLD


MATCH_THRESHOLD = _load_calibrated_threshold()


def eligible_hidden_requirements(task_id: str) -> list[str]:
    """The ONLY sanctioned way to build a requirement-recovery scoring input
    list: filters tasks_full.json's implicit_requirements +
    behavioral_constraints down to items the audit marked
    scoring_eligible=true (BEHAVIORAL_REQUIREMENT or CONSTRAINT only)."""
    audit = json.loads(AUDIT_PATH.read_text())
    return [
        e["original_item"]
        for e in audit["entries"]
        if e["task_id"] == task_id and e["scoring_eligible"]
    ]


def extract_candidate_statements(run: ArmRunRecord) -> list[str]:
    """Pulls every plausible 'the agent claimed to address X' statement out
    of whatever stages are actually present in this arm's run — works
    uniformly across A/B/C/D/E without needing to know which arm produced it.

    Phase 2E, Task 5: requirement_analyst/reviewer outputs are now the
    flattened {items:[...]} / {issues:[...]} shape (see schema.py's
    items_by_prefix) rather than 4 parallel array fields each -- this reads
    the SAME semantic content (explicit+implicit requirements; all review
    issues) from the new shape. Phase 2E, Task 3: "coder" now covers BOTH
    coder_v1 (stage=="coder") and the revision (stage=="coder_revision") --
    a arm-C/E revision's implementation_notes are just as much a candidate
    "the agent claimed to address X" statement as coder_v1's.

    Phase 2F, Task 6: planner's output is now ALSO the flattened
    {items:[...]} shape (FILE | ACTION | TEST | CONSTRAINT tags, no more
    dict-valued requirement_to_plan_mapping) -- reads the ACTION- and
    CONSTRAINT-tagged entries as candidate statements (the same semantic
    content implementation_steps + requirement_to_plan_mapping.keys()
    previously supplied: concrete steps, and requirements the plan explicitly
    claims to address).
    """
    statements: list[str] = []
    for stage_run in run.stage_runs:
        output = stage_run.output
        if stage_run.stage == "requirement_analyst":
            items = output.get("items", [])
            statements.extend(items_by_prefix(items, "EXPLICIT"))
            statements.extend(items_by_prefix(items, "IMPLICIT"))
        elif stage_run.stage == "planner":
            items = output.get("items", [])
            statements.extend(items_by_prefix(items, "ACTION"))
            statements.extend(items_by_prefix(items, "CONSTRAINT"))
        elif stage_run.stage in ("coder", "coder_revision"):
            notes = output.get("implementation_notes") or ""
            if notes:
                statements.append(notes)
        elif stage_run.stage == "reviewer":
            statements.extend(output.get("issues", []))
    return [s for s in statements if s and s.strip()]


def score_requirement_recovery(
    hidden_requirements: list[str],
    run: ArmRunRecord,
    *,
    similarity_fn: Optional[Callable[[str, str], float]] = None,
) -> list[RequirementRecoveryResult]:
    similarity_fn = similarity_fn or default_similarity
    candidates = extract_candidate_statements(run)

    results: list[RequirementRecoveryResult] = []
    for hidden in hidden_requirements:
        best_stmt, best_score = None, -1.0
        for stmt in candidates:
            score = similarity_fn(hidden, stmt)
            if score > best_score:
                best_stmt, best_score = stmt, score
        recovered = best_score >= MATCH_THRESHOLD
        results.append(
            RequirementRecoveryResult(
                hidden_requirement=hidden,
                recovered=recovered,
                matched_agent_statement=best_stmt if recovered else None,
                match_basis="semantic_similarity",
                evidence=(
                    f"best candidate match score {best_score:.3f} vs threshold {MATCH_THRESHOLD}"
                    + (f" -- closest statement: {best_stmt!r}" if best_stmt is not None else " -- no candidate statements available")
                ),
            )
        )
    return results


def recall(results: list[RequirementRecoveryResult]) -> Optional[float]:
    if not results:
        return None
    return round(sum(1 for r in results if r.recovered) / len(results), 4)
