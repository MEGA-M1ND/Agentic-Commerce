"""Track 2 Phase 2D — smoke-benchmark infrastructure regression tests.

Covers the two engineering defects found and fixed during the real 10-run
smoke sweep (see docs/environment-qualification.md's Phase 2D section /
results/smoke_v2/ for the original evidence): (1) a stage's real API usage
being silently discarded when its response failed schema validation, and
(2) an infrastructure (fresh-sandbox) failure being mislabeled as an
agent-level failure. Neither test makes a real LLM call.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from experiments.coding_agents.stage_aware_architecture.agents.llm_client import (
    StructuredOutputAnomaly,
    validate_or_raise,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
TRACK_ROOT = REPO_ROOT / "experiments" / "coding_agents" / "stage_aware_architecture"
SMOKE_DIR = TRACK_ROOT / "results" / "smoke_v2"


class _Dummy(BaseModel):
    a: list[str]
    b: list[str] = []


# ============================================================= 1. validate_or_raise
class TestValidateOrRaise:
    def test_returns_validated_model_on_success(self):
        out = validate_or_raise(_Dummy, {"a": ["x"], "b": ["y"]}, {"input_tokens": 1}, "some_stage")
        assert out.a == ["x"]
        assert out.b == ["y"]

    def test_raises_structured_output_anomaly_on_schema_mismatch(self):
        with pytest.raises(StructuredOutputAnomaly):
            validate_or_raise(_Dummy, {"a": "not-a-list"}, {"input_tokens": 5}, "some_stage")

    def test_anomaly_preserves_exact_raw_dict(self):
        """This is the exact bug found in Phase 2D: pydantic's own
        ValidationError message truncates large offending values, so the
        RAW dict must be separately preserved, unmodified."""
        raw = {"a": "x" * 5000}  # a value long enough that pydantic's own repr would truncate it
        try:
            validate_or_raise(_Dummy, raw, {}, "some_stage")
            assert False, "expected StructuredOutputAnomaly"
        except StructuredOutputAnomaly as exc:
            assert exc.raw == raw
            assert len(exc.raw["a"]) == 5000  # not truncated

    def test_anomaly_preserves_real_usage_even_though_validation_failed(self):
        """The exact bug: an API call that succeeds and costs real tokens
        must not have its usage silently discarded just because the
        response failed schema validation afterward."""
        usage = {"input_tokens": 1234, "output_tokens": 567, "latency_ms": 890.1}
        try:
            validate_or_raise(_Dummy, {"a": 123}, usage, "some_stage")
            assert False, "expected StructuredOutputAnomaly"
        except StructuredOutputAnomaly as exc:
            assert exc.usage == usage

    def test_anomaly_records_stage_name_and_original_validation_error(self):
        try:
            validate_or_raise(_Dummy, {"a": None}, {}, "requirement_analyst")
            assert False, "expected StructuredOutputAnomaly"
        except StructuredOutputAnomaly as exc:
            assert exc.stage == "requirement_analyst"
            assert isinstance(exc.original, ValidationError)

    def test_every_role_module_uses_validate_or_raise_not_bare_model_validate(self):
        """Structural check that planner/requirement_analyst/reviewer route
        through the ONE fixed validation path, not a bare .model_validate()
        call that would lose usage on failure again.

        coder.py is deliberately DIFFERENT as of Phase 2E: run_coder/
        run_coder_revision return the raw dict + usage + tool_call_log
        WITHOUT validating -- validation happens in runners/arms.py instead,
        specifically so a validation failure still has the accumulated
        tool_call_log attached to it.

        Phase 2F CORRECTION: the single validate_or_raise(CoderOutput...)
        call site moved into arms.py's _finalize_coder_output helper (Task 3
        -- it also merges in the system-generated diff before validating),
        called once per coding stage across all arms rather than being
        inlined at each call site. The structural guarantee this test checks
        is unchanged (every coding stage's output is still validated via the
        one frozen validate_or_raise path); only where that call textually
        lives moved from 7 inlined call sites to 1 shared helper called 7
        times."""
        import inspect

        from experiments.coding_agents.stage_aware_architecture.agents import planner, requirement_analyst, reviewer
        from experiments.coding_agents.stage_aware_architecture.runners import arms

        for mod in (planner, requirement_analyst, reviewer):
            source = inspect.getsource(mod)
            assert "validate_or_raise(" in source, f"{mod.__name__} does not use validate_or_raise"

        arms_source = inspect.getsource(arms)
        # The one shared helper (Phase 2F) validates every coding stage's output.
        assert arms_source.count("validate_or_raise(CoderOutput") == 1
        # A(1) + B(1) + C(coder_v1+coder_revision=2) + D(1) + E(coder_v1+coder_revision=2) = 7
        # coding-stage call sites (excludes the "def _finalize_coder_output("
        # definition itself), each routed through that one helper.
        assert arms_source.count("= _finalize_coder_output(") == 7


# ============================================================= 2. infra vs agent failure labeling
class TestInfrastructureFailureLabeling:
    def test_evaluate_run_source_distinguishes_environment_failure(self):
        import inspect

        from experiments.coding_agents.stage_aware_architecture.runners import _run_smoke_execution as mod

        source = inspect.getsource(mod.evaluate_run)
        assert 'lifecycle_status == "environment_failure"' in source
        assert "infrastructure_failure_reason" in source

    @pytest.mark.skipif(not (SMOKE_DIR / "run_detail.jsonl").exists(), reason="smoke run not yet executed")
    def test_no_run_conflates_environment_failure_with_agent_failure(self):
        """Real-evidence check against the actual smoke run output: no
        record should carry BOTH lifecycle_status=environment_failure AND
        an agent_failure_reason -- they are now mutually exclusive labels."""
        with (SMOKE_DIR / "run_detail.jsonl").open() as f:
            for line in f:
                r = json.loads(line)
                ev = r.get("evaluation") or {}
                if ev.get("lifecycle_status") == "environment_failure":
                    assert "agent_failure_reason" not in ev
                    assert "infrastructure_failure_reason" in ev


# ============================================================= 3. real smoke evidence sanity (skips if not run)
class TestSmokeEvidenceSanity:
    @pytest.mark.skipif(not (SMOKE_DIR / "run_detail.jsonl").exists(), reason="smoke run not yet executed")
    def test_exactly_10_runs_recorded(self):
        with (SMOKE_DIR / "run_detail.jsonl").open() as f:
            lines = [json.loads(l) for l in f]
        assert len(lines) == 10

    @pytest.mark.skipif(not (SMOKE_DIR / "run_detail.jsonl").exists(), reason="smoke run not yet executed")
    def test_every_run_has_a_unique_run_id(self):
        with (SMOKE_DIR / "run_detail.jsonl").open() as f:
            ids = [json.loads(l)["run_id"] for l in f]
        assert len(ids) == len(set(ids))

    @pytest.mark.skipif(not (SMOKE_DIR / "run_detail.jsonl").exists(), reason="smoke run not yet executed")
    def test_no_run_has_zero_tokens_unless_zero_stages_succeeded(self):
        """Guards against the exact fixed bug regressing: a run where at
        least one stage succeeded must have nonzero token totals."""
        with (SMOKE_DIR / "run_detail.jsonl").open() as f:
            for line in f:
                r = json.loads(line)
                if r["stage_call_count"] > 0:
                    # stage_call_count only increments on outcomes recorded in
                    # stage_records, which now always carries usage even on
                    # a StructuredOutputAnomaly -- so any recorded stage
                    # (failed or not) must contribute nonzero tokens.
                    assert r["total_input_tokens"] > 0 or r["total_output_tokens"] > 0, r["run_id"]

    @pytest.mark.skipif(not (SMOKE_DIR / "smoke_task_manifest.json").exists(), reason="smoke tasks not yet built")
    def test_smoke_tasks_are_not_among_benchmark_v2(self):
        v2_ids = set(json.loads((TRACK_ROOT / "tasks" / "tasks_v2.json").read_text()).keys())
        smoke_ids = set(json.loads((SMOKE_DIR / "smoke_task_manifest.json").read_text())["task_ids"])
        assert smoke_ids.isdisjoint(v2_ids)

    @pytest.mark.skipif(not (SMOKE_DIR / "smoke_task_manifest.json").exists(), reason="smoke tasks not yet built")
    def test_every_smoke_task_marked_smoke_only(self):
        manifest = json.loads((SMOKE_DIR / "smoke_task_manifest.json").read_text())
        assert manifest["smoke_only"] is True
        assert all(manifest["smoke_only_flags"].values())


# ============================================================= 4. frozen V2 artifacts unaffected by smoke
class TestV2ArtifactsUnaffectedBySmoke:
    FROZEN_V2_TASK_DATASET_SHA256 = "dae9c0069544f5cb952cf10b0773a9665ee82a8f3795c033460efeda7235cf9c"
    FROZEN_V2_ENV_MANIFEST_SHA256 = "f504d2662a5ee6f33ae9d9ca12423e5dc564f3e29f2c969ab6209d601a21cabd"
    FROZEN_V2_SCHEDULE_SHA256 = "a963a0c8a6a2ebcdf63ddc4a6784789e3c452aa2a7de8e3b4368f884d78e8a87"
    FROZEN_METHODOLOGY_V2_SHA256 = "0d38e1ceb95507cbe91d8ba88260c71f2f7460e6051ba230d688693197cc9762"

    def test_task_dataset_v2_hash_unchanged(self):
        manifest = json.loads((TRACK_ROOT / "tasks" / "task_manifest_v2.json").read_text())
        assert manifest["dataset_sha256"] == self.FROZEN_V2_TASK_DATASET_SHA256

    def test_environment_manifest_v2_hash_unchanged(self):
        manifest = json.loads((TRACK_ROOT / "tasks" / "environment_manifest_v2.json").read_text())
        assert manifest["manifest_sha256"] == self.FROZEN_V2_ENV_MANIFEST_SHA256

    def test_execution_schedule_v2_hash_unchanged(self):
        sched = json.loads((TRACK_ROOT / "results" / "execution_schedule_v2.json").read_text())
        assert sched["schedule_sha256"] == self.FROZEN_V2_SCHEDULE_SHA256

    def test_methodology_manifest_v2_hash_unchanged(self):
        m = json.loads((TRACK_ROOT / "methodology_manifest_v2.json").read_text())
        assert m["methodology_manifest_v2_sha256"] == self.FROZEN_METHODOLOGY_V2_SHA256

    def test_requirement_recovery_threshold_still_045(self):
        from experiments.coding_agents.stage_aware_architecture.evaluators import requirement_recovery
        assert requirement_recovery.MATCH_THRESHOLD == 0.45
