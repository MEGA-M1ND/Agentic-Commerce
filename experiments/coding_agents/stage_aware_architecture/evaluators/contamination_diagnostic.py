"""Track 2 Phase 2, Task 6 — post-run contamination-suspicion diagnostic.

Compares a generated patch against the task's gold patch to flag cases where
an agent's fix looks suspiciously close to the exact reference solution --
a signal potentially consistent with training-data memorization of a
well-known public benchmark (SWE-bench Lite / Multi-SWE-bench mini are both
widely published), rather than genuine requirement recovery or reasoning.

HARD RULE, enforced by design, not just documentation: this module's output
type (`ContaminationDiagnosticResult`) is never read by
evaluators/test_executor.py, evaluators/requirement_recovery.py, or
evaluators/plan_coverage.py, and `ArmRunRecord.contamination_diagnostic` is a
field entirely separate from `test_execution`/`requirement_recovery`/
`plan_coverage` in schema.py -- see
tests/test_track2_phase2.py::TestContaminationDiagnosticNeverScores for the
mechanical check that no scoring path references this field.

A LOW/MEDIUM/HIGH classification here is a prompt for MANUAL interpretation,
never an automatic memorization verdict: a genuinely correct, minimal fix to
a narrow bug can legitimately look very similar to the reference patch
without any memorization at all (there may only be one reasonable way to fix
a one-line off-by-one bug, for instance).
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")
_DIFF_FILE_RE = re.compile(r"^diff --git a/(\S+) b/\S+", re.MULTILINE)
_COMMON_WORDS = {
    "self", "return", "import", "from", "None", "True", "False", "def", "class",
    "this", "that", "with", "else", "elif", "while", "for", "public", "private",
    "static", "void", "final", "class", "package", "import", "override", "throws",
}


@dataclass
class ContaminationDiagnosticResult:
    task_id: str
    changed_file_jaccard: float
    added_line_text_similarity: float
    distinctive_symbol_jaccard: float
    overall_suspicion_score: float
    classification: str  # "LOW" | "MEDIUM" | "HIGH"
    agent_changed_files: list[str] = field(default_factory=list)
    gold_changed_files: list[str] = field(default_factory=list)
    shared_distinctive_symbols: list[str] = field(default_factory=list)
    evidence_note: str = ""


def _changed_files(patch: str) -> set[str]:
    return set(_DIFF_FILE_RE.findall(patch))


def _added_lines(patch: str) -> list[str]:
    return [
        line[1:] for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]


def _distinctive_symbols(added_lines: list[str]) -> set[str]:
    text = "\n".join(added_lines)
    return {
        tok for tok in _IDENTIFIER_RE.findall(text)
        if tok not in _COMMON_WORDS
    }


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    union = a | b
    if not union:
        return 1.0
    return len(a & b) / len(union)


def diagnose(task_id: str, agent_patch: str, gold_patch: str) -> ContaminationDiagnosticResult:
    agent_files = _changed_files(agent_patch)
    gold_files = _changed_files(gold_patch)
    file_jaccard = _jaccard(agent_files, gold_files)

    agent_added = _added_lines(agent_patch)
    gold_added = _added_lines(gold_patch)
    text_similarity = difflib.SequenceMatcher(
        None, "\n".join(agent_added), "\n".join(gold_added)
    ).ratio()

    agent_symbols = _distinctive_symbols(agent_added)
    gold_symbols = _distinctive_symbols(gold_added)
    symbol_jaccard = _jaccard(agent_symbols, gold_symbols)
    shared_symbols = sorted(agent_symbols & gold_symbols)

    # Simple weighted combination -- file overlap and text similarity carry
    # the most signal; symbol overlap is corroborating evidence, not primary.
    overall = round(0.3 * file_jaccard + 0.5 * text_similarity + 0.2 * symbol_jaccard, 4)

    if overall >= 0.85 and file_jaccard >= 0.99:
        classification = "HIGH"
    elif overall >= 0.55:
        classification = "MEDIUM"
    else:
        classification = "LOW"

    evidence_note = (
        f"file_jaccard={file_jaccard:.3f}, text_similarity={text_similarity:.3f}, "
        f"symbol_jaccard={symbol_jaccard:.3f} over {len(shared_symbols)} shared distinctive symbols. "
        "A LOW/MEDIUM/HIGH label here is a prompt for manual review, not an automatic memorization "
        "verdict -- a narrow bug can have only one reasonable minimal fix."
    )

    return ContaminationDiagnosticResult(
        task_id=task_id,
        changed_file_jaccard=round(file_jaccard, 4),
        added_line_text_similarity=round(text_similarity, 4),
        distinctive_symbol_jaccard=round(symbol_jaccard, 4),
        overall_suspicion_score=overall,
        classification=classification,
        agent_changed_files=sorted(agent_files),
        gold_changed_files=sorted(gold_files),
        shared_distinctive_symbols=shared_symbols,
        evidence_note=evidence_note,
    )
