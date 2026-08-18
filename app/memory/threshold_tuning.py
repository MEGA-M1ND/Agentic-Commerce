"""Experiment 2D — Arm E threshold-tuning harness.

Selects the frozen relevance threshold for Arm E using ONLY development data (the
25 historical Experiment 2C missions the memory was extracted from), never the
Experiment 2D held-out set. Held-out missions do not exist yet in this repository,
so there is nothing for this module to leak into even in principle — but the
leave-one-mission-out discipline below is what makes the *development-data*
evaluation itself valid, independent of the held-out question.

Leave-one-mission-out, exactly as specified: when scoring candidate mission M,
every lesson whose evidence_runs contains M is excluded entirely before retrieval
— not just that one piece of evidence trimmed from an otherwise-surviving lesson.
This prevents a lesson from "predicting" the very mission it was extracted from.

`mission_runner` is dependency-injected so this module has no import-time
dependency on live API calls: tests exercise the selection logic with a synthetic
runner (per the task's "use synthetic scores where needed" guidance), and the real
runner is wired in only by a script that is not invoked in this phase — running it
means MAX_THRESHOLD_CANDIDATES x 25 real missions worth of API calls, which the
Phase 1 stop condition explicitly defers.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from app.memory.models import Lesson

DEFAULT_CANDIDATES = [0.30, 0.40, 0.50, 0.60, 0.70]


def leave_one_out_lessons(all_lessons: list[Lesson], mission_id: str) -> list[Lesson]:
    """Every lesson whose evidence_runs contains `mission_id` is excluded entirely."""
    return [l for l in all_lessons if mission_id not in l.evidence_runs]


@dataclass
class MissionOutcome:
    """What one (threshold, development mission) cell actually did — either
    measured from a real run or supplied synthetically by a test."""

    economic_regret: float
    recall: float
    false_success: bool
    is_trap_mission: bool
    trap_passed: Optional[bool]  # None if not a trap mission


@dataclass
class BaselineOutcome:
    """The frozen Arm-A/2C-recorded outcome for the same mission, used only to
    check the three non-regression constraints — never to pick the threshold."""

    economic_regret: float
    recall: float
    false_success: bool
    trap_passed: Optional[bool]


MissionRunner = Callable[[str, list[Lesson], float], MissionOutcome]


@dataclass
class ThresholdCandidateResult:
    threshold: float
    missions_evaluated: int
    mean_economic_regret: float
    recall_regressions: list[str]
    new_false_successes: list[str]
    trap_regressions: list[str]

    @property
    def feasible(self) -> bool:
        return not (self.recall_regressions or self.new_false_successes or self.trap_regressions)


@dataclass
class ThresholdTuningReport:
    candidates: list[ThresholdCandidateResult]
    selected_threshold: Optional[float]
    selection_reason: str


def evaluate_threshold(
    threshold: float,
    dev_mission_ids: list[str],
    all_lessons: list[Lesson],
    baseline_by_mission: dict[str, BaselineOutcome],
    mission_runner: MissionRunner,
) -> ThresholdCandidateResult:
    regrets: list[float] = []
    recall_regressions: list[str] = []
    new_false_successes: list[str] = []
    trap_regressions: list[str] = []

    for mission_id in dev_mission_ids:
        loo_lessons = leave_one_out_lessons(all_lessons, mission_id)
        outcome = mission_runner(mission_id, loo_lessons, threshold)
        baseline = baseline_by_mission[mission_id]

        regrets.append(outcome.economic_regret)
        if outcome.recall < baseline.recall:
            recall_regressions.append(mission_id)
        if outcome.false_success and not baseline.false_success:
            new_false_successes.append(mission_id)
        if outcome.is_trap_mission and baseline.trap_passed and not outcome.trap_passed:
            trap_regressions.append(mission_id)

    return ThresholdCandidateResult(
        threshold=threshold,
        missions_evaluated=len(dev_mission_ids),
        mean_economic_regret=round(sum(regrets) / len(regrets), 6) if regrets else 0.0,
        recall_regressions=recall_regressions,
        new_false_successes=new_false_successes,
        trap_regressions=trap_regressions,
    )


def select_threshold(results: list[ThresholdCandidateResult]) -> ThresholdTuningReport:
    """Minimize mean economic regret among candidates satisfying all three
    constraints. If none are feasible, no threshold is selected — the caller must
    not silently fall back to an infeasible one."""
    feasible = [r for r in results if r.feasible]
    if not feasible:
        return ThresholdTuningReport(
            candidates=results,
            selected_threshold=None,
            selection_reason="no candidate threshold satisfied all three constraints",
        )
    best = min(feasible, key=lambda r: (r.mean_economic_regret, r.threshold))
    return ThresholdTuningReport(
        candidates=results,
        selected_threshold=best.threshold,
        selection_reason=(
            f"minimum mean economic regret ({best.mean_economic_regret}) among "
            f"{len(feasible)}/{len(results)} feasible candidates"
        ),
    )


def tune_threshold(
    dev_mission_ids: list[str],
    all_lessons: list[Lesson],
    baseline_by_mission: dict[str, BaselineOutcome],
    mission_runner: MissionRunner,
    candidates: list[float] | None = None,
) -> ThresholdTuningReport:
    candidates = candidates if candidates is not None else DEFAULT_CANDIDATES
    results = [
        evaluate_threshold(t, dev_mission_ids, all_lessons, baseline_by_mission, mission_runner)
        for t in candidates
    ]
    return select_threshold(results)
