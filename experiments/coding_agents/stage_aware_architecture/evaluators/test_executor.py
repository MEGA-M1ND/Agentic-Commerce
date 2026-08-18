"""Track 2 — deterministic test execution, entirely outside the LLM.

PHASE 2 DEPENDENCY (not built in this phase): actually applying a patch to a
checked-out repository at `base_commit` and running its test suite requires
sandboxed execution (SWE-bench's own approach uses per-instance Docker
images; Multi-SWE-bench mini's `run_result`/`fix_patch_result` fields show
the ByteDance/Multi-SWE-bench authors already did this once, which is why
those fields exist as verification evidence in the frozen task records — see
tasks/task_manifest.json's provenance notes). Building that sandbox is
explicitly out of scope for Phase 1 ("do NOT run the full API benchmark
yet"). What IS built here, now, is the deterministic SCORING logic given a
raw pass/fail signal per test — dependency-injected via `sandbox_runner` so
this module is fully unit-testable today with a fake runner, and Phase 2
only needs to supply a real one conforming to the same signature.
"""
from __future__ import annotations

from typing import Callable, Protocol

from experiments.coding_agents.stage_aware_architecture.schema import Task, TestExecutionResult


class SandboxRunner(Protocol):
    """Phase 2 supplies a real implementation: check out `task.base_commit`,
    apply `patch`, apply `task.hidden.test_patch` (evaluator-side only — never
    shown to the acting agent), run `task.hidden.test_command`, and return
    {test_id: passed} for every test in fail_to_pass_tests + pass_to_pass_tests."""

    def __call__(self, task: Task, patch: str) -> dict[str, bool]: ...


def execute_tests(task: Task, patch: str, sandbox_runner: SandboxRunner) -> TestExecutionResult:
    """Deterministic given the sandbox runner's output — no LLM call anywhere
    in this function. A missing test result (sandbox_runner didn't report it)
    is scored as a failure, never silently skipped."""
    try:
        results = sandbox_runner(task, patch)
    except Exception as exc:  # noqa: BLE001 - environment/execution failure, not a code judgement
        return TestExecutionResult(
            fail_to_pass_results={t: False for t in task.hidden.fail_to_pass_tests},
            pass_to_pass_results={t: False for t in task.hidden.pass_to_pass_tests},
            all_fail_to_pass_resolved=False,
            no_regressions=False,
            execution_error=f"{type(exc).__name__}: {exc}",
        )

    f2p = {t: bool(results.get(t, False)) for t in task.hidden.fail_to_pass_tests}
    p2p = {t: bool(results.get(t, False)) for t in task.hidden.pass_to_pass_tests}
    return TestExecutionResult(
        fail_to_pass_results=f2p,
        pass_to_pass_results=p2p,
        all_fail_to_pass_resolved=all(f2p.values()) if f2p else False,
        no_regressions=all(p2p.values()) if p2p else True,
        execution_error=None,
    )


def resolved(result: TestExecutionResult) -> bool:
    """A task counts as 'resolved' only if every previously-failing test now
    passes AND nothing that was passing regressed — matching SWE-bench's own
    resolution definition, not a looser partial-credit notion."""
    return result.all_fail_to_pass_resolved and result.no_regressions
