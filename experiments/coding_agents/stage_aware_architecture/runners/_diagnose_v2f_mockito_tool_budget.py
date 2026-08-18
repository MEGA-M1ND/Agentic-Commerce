"""Track 2 Phase 2G, Task 2 -- Mockito zero-edit tool-budget diagnostic.

Analyzes the ALREADY-COLLECTED Phase 2F evidence
(results/smoke_v2f/stage_detail.jsonl) -- makes zero new LLM calls. Per
Task 2's explicit instruction: "Do not infer saturation solely because no
edit occurred." Every classification below is grounded in a SPECIFIC,
checkable structural signal (tool-call count relative to the mechanical
iteration ceiling, stage ok/anomaly status, or an explicit voluntary-stop
rationale meaningfully below that ceiling) -- never the mere absence of an
edit call by itself.

Known telemetry gap this diagnostic works around: Phase 2F did NOT persist
`usage['turns']` (the real per-call API-turn count from
llm_client.call_with_tool_loop) to stage_detail.jsonl -- only
input_tokens/output_tokens/latency_ms. Since the Anthropic API permits
multiple tool_use blocks in a single turn (parallel tool calls),
len(tool_calls) is a LOWER BOUND on turns actually used, not an exact
turn count, when it exceeds the browsing ceiling. Phase 2G, Task 1/5 fixes
this gap going forward by persisting `turns_used` on StageRunRecord; this
diagnostic reconstructs what it can from the historical v2f data alone,
flagging the one call where reconstruction is inexact rather than guessing.
"""
from __future__ import annotations

import json
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
V2F_STAGE_DETAIL = TRACK_ROOT / "results" / "smoke_v2f" / "stage_detail.jsonl"
OUT_PATH = TRACK_ROOT / "results" / "smoke_v2f" / "mockito_tool_budget_diagnostic.json"

# Phase 2F's frozen coder.py default -- both run_coder and run_coder_revision,
# no arm ever overrides it (see tests/test_track2_phase2e.py::
# TestIdenticalRepoToolCapabilities::test_no_arm_passes_a_different_tool_set_or_iteration_budget).
PHASE_2F_MAX_TOOL_ITERATIONS = 8
# A non-final turn contributes >=1 tool_use block; the final turn is always
# forced to finish_editing and contributes 0 browsing/edit tool_calls. Under
# the (verifiable, see below) assumption of exactly 1 tool call per non-final
# turn, MAX_ITER-1 browsing/edit calls is the mechanical ceiling.
BROWSING_CEILING_IF_NO_PARALLELISM = PHASE_2F_MAX_TOOL_ITERATIONS - 1

VOLUNTARY_MARGIN = 2  # meaningfully below the ceiling -- not just off-by-one


def _classify(tool_calls_total: int, edit_count: int, ok: bool, notes: str) -> tuple[str, str]:
    if not ok:
        return "C", "stage did not complete successfully (structured-output anomaly or agentic-loop exhaustion) -- see anomalies.json"

    if edit_count > 0:
        return "D", "OTHER: at least one edit call was made -- this is not a zero-edit call at all"

    if tool_calls_total >= BROWSING_CEILING_IF_NO_PARALLELISM:
        exact = tool_calls_total == BROWSING_CEILING_IF_NO_PARALLELISM
        evidence = (
            f"tool_calls_total ({tool_calls_total}) "
            + (f"== the mechanical ceiling of {BROWSING_CEILING_IF_NO_PARALLELISM} browsing calls "
               f"(MAX_ITER-1={BROWSING_CEILING_IF_NO_PARALLELISM}) under 1-call-per-turn discipline -- "
               f"the loop used its FULL 8-turn budget purely browsing and was mechanically forced to "
               f"finish_editing on the final turn."
               if exact else
               f"EXCEEDS the {BROWSING_CEILING_IF_NO_PARALLELISM}-call ceiling a non-parallel 8-turn budget "
               f"would allow -- this is only possible if some turns issued multiple parallel tool_use "
               f"blocks; turns actually used cannot be reconstructed exactly from stored telemetry, but "
               f"the call still terminated with zero edits after browsing volume at or beyond the full "
               f"budget's ceiling, consistent with saturation rather than an early voluntary stop.")
        )
        return "A", evidence

    if tool_calls_total <= BROWSING_CEILING_IF_NO_PARALLELISM - VOLUNTARY_MARGIN and notes.strip():
        return "B", f"tool_calls_total ({tool_calls_total}) is meaningfully below the {BROWSING_CEILING_IF_NO_PARALLELISM}-call ceiling AND the model gave an explicit stated rationale for not editing: {notes[:200]!r}"

    return "D", f"tool_calls_total ({tool_calls_total}) is below the ceiling but not clearly enough to call a confident voluntary stop, or no explicit rationale was given -- ambiguous, not forced into A or B by weak inference"


def build_diagnostic() -> dict:
    rows = []
    for line in V2F_STAGE_DETAIL.open(encoding="utf-8"):
        s = json.loads(line)
        if "mockito" not in s["run_id"] or s["stage"] not in ("coder", "coder_revision"):
            continue
        tool_calls = s.get("tool_calls") or []
        names = [tc["tool_name"] for tc in tool_calls]
        counts = {"list_tree": 0, "read_file": 0, "search_code": 0, "replace_in_file": 0, "create_file": 0}
        for n in names:
            counts[n] = counts.get(n, 0) + 1
        edit_count = counts["replace_in_file"] + counts["create_file"]
        output = s.get("output") or {}
        notes = output.get("implementation_notes") or ""
        patch = output.get("patch") or ""
        ok = bool(s.get("ok"))

        exact_at_ceiling = len(tool_calls) == BROWSING_CEILING_IF_NO_PARALLELISM
        exceeds_ceiling = len(tool_calls) > BROWSING_CEILING_IF_NO_PARALLELISM
        classification, evidence = _classify(len(tool_calls), edit_count, ok, notes)

        # finish_editing is never itself in tool_calls (it's the loop's own
        # termination signal, dispatched outside repo_tools.execute_tool) --
        # its presence is implicit in every completed (ok=True) stage.
        model_selected_finish_editing = ok  # every ok=True coder/coder_revision stage ended via a finish_editing call, forced or not
        forced_by_max_turn = classification == "A"

        rows.append({
            "run_id": s["run_id"], "arm": s["arm"], "stage": s["stage"], "ok": ok,
            "tool_turns_reconstruction": (
                "exactly 8 (full budget)" if exact_at_ceiling
                else ">=8, exact turn count NOT reconstructable (parallel tool_use blocks evidenced)" if exceeds_ceiling
                else f"<=~{len(tool_calls) + 1} (below full budget; not exactly reconstructable either, but well under the ceiling)"
            ),
            "max_tool_turns": PHASE_2F_MAX_TOOL_ITERATIONS,
            "read_file_count": counts["read_file"], "search_code_count": counts["search_code"],
            "list_tree_count": counts["list_tree"], "edit_count": edit_count,
            "final_three_tool_calls": names[-3:],
            "termination_reason": (
                "structured_output_anomaly_or_loop_exhausted" if not ok
                else "forced_finish_editing_on_final_turn (mechanical budget exhaustion)" if forced_by_max_turn
                else "model_called_finish_editing_before_the_forced_final_turn"
            ),
            "finish_editing_model_selected": model_selected_finish_editing,
            "finish_editing_forced_by_max_turn_termination": forced_by_max_turn,
            "unused_tool_turns_remained": ok and not forced_by_max_turn,
            "implementation_notes": notes,
            "patch_empty": patch.strip() == "",
            "classification": classification,
            "classification_evidence": evidence,
        })

    counts_by_class = {"A": 0, "B": 0, "C": 0, "D": 0}
    for r in rows:
        counts_by_class[r["classification"]] = counts_by_class.get(r["classification"], 0) + 1
    total = len(rows)
    majority_class = max(counts_by_class, key=lambda k: counts_by_class[k]) if total else None
    majority_is_saturated = (
        total > 0 and counts_by_class.get("A", 0) > total / 2
    )

    return {
        "schema_version": "track2-phase2g-mockito-tool-budget-diagnostic-v1",
        "source": "results/smoke_v2f/stage_detail.jsonl (Phase 2F, already-collected, zero new LLM calls made producing this diagnostic)",
        "known_telemetry_gap": (
            "Phase 2F did not persist usage['turns'] per stage; tool_turns_reconstruction is inferred "
            "from tool_calls_total against the mechanical 8-turn ceiling, and is EXACT only where "
            "tool_calls_total == 7 (the 1-call-per-turn signature); where it exceeds 7, parallel "
            "tool-use blocks are evidenced and the exact turn count cannot be recovered from stored data."
        ),
        "classification_legend": {
            "A": "TOOL_BUDGET_SATURATED", "B": "MODEL_VOLUNTARILY_NO_EDIT",
            "C": "STRUCTURED_OUTPUT_FAILURE", "D": "OTHER",
        },
        "rows": rows,
        "counts_by_classification": counts_by_class,
        "total_calls_analyzed": total,
        "majority_classification": majority_class,
        "majority_is_tool_budget_saturated": majority_is_saturated,
    }


def main():
    diagnostic = build_diagnostic()
    OUT_PATH.write_text(json.dumps(diagnostic, indent=2))
    print(f"Wrote {OUT_PATH}")
    print(f"Counts by classification: {diagnostic['counts_by_classification']}")
    print(f"Majority classification: {diagnostic['majority_classification']} "
          f"(TOOL_BUDGET_SATURATED majority: {diagnostic['majority_is_tool_budget_saturated']})")


if __name__ == "__main__":
    main()
