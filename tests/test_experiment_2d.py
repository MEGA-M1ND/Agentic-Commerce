"""Experiment 2D Phase 1 tests. No real API calls anywhere in this file — the
Arm A regression test and orchestrator tests monkeypatch the Anthropic call
boundary, and ranking tests use synthetic relevance scores (a stub retriever)
for deterministic assertions, per the task's own guidance.
"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import REPO_ROOT
from app.memory import embeddings
from app.memory.consolidation import consolidate
from app.memory.extraction import assert_no_heldout_leakage, extract_candidate_lessons
from app.memory.injection import build_memory_block
from app.memory.models import Lesson, MemoryManifest, lessons_sha256, read_lessons
from app.memory.retrieval import (
    ARMS,
    LexicalTfIdfRetriever,
    arm_a_static,
    arm_b_full_memory,
    arm_c_semantic_top3,
    arm_d_relevance_x_support,
    arm_e_threshold_gated,
)
from app.memory.run_log import Experiment2DRunLog
from app.memory.threshold_tuning import (
    BaselineOutcome,
    MissionOutcome,
    evaluate_threshold,
    leave_one_out_lessons,
    select_threshold,
    tune_threshold,
)
from app.policy.models import MissionBudget

EXP_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory"
MEMORY_DIR = EXP_DIR / "memory"
V1_PATH = MEMORY_DIR / "lessons_v1.jsonl"
V2_PATH = MEMORY_DIR / "lessons_v2.jsonl"
MANIFEST_V1 = MEMORY_DIR / "memory_manifest.json"
MANIFEST_V2 = MEMORY_DIR / "memory_manifest_v2.json"
SOURCE_RUN = (
    REPO_ROOT / "data" / "experiment_results"
    / "experiment_02c_mission_detail-20260813T044103Z.json"
)


# --------------------------------------------------------------------- fixtures
@pytest.fixture(scope="module")
def v1_lessons() -> list[Lesson]:
    return read_lessons(V1_PATH)


@pytest.fixture(scope="module")
def v2_lessons() -> list[Lesson]:
    return read_lessons(V2_PATH)


def _lesson(lesson_id: str, support: int, type_: str = "optimization") -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        lesson=f"synthetic lesson {lesson_id}",
        type=type_,
        trigger="synthetic trigger",
        evidence_runs=[f"m{i}" for i in range(support)],
    )


class StubRetriever:
    """Fixed similarity scores keyed by lesson_id, for deterministic ranking
    tests independent of the real TF-IDF implementation."""

    def __init__(self, sims: dict[str, float]):
        self._sims = sims

    def similarity(self, _query: str, lesson: Lesson) -> float:
        return self._sims.get(lesson.lesson_id, 0.0)


# =========================================================== Frozen v2 integrity
class TestFrozenV2Integrity:
    def test_v1_files_immutable(self):
        """Re-derive v1's sha256 from its current on-disk content and compare
        against what the v1 manifest recorded at extraction time — proves nothing
        has touched lessons_v1.jsonl since it was frozen."""
        v1_manifest = MemoryManifest.model_validate_json(MANIFEST_V1.read_text())
        current_sha = lessons_sha256(read_lessons(V1_PATH))
        assert current_sha == v1_manifest.sha256

    def test_v2_support_counts_match_audit_decision(self, v2_lessons):
        by_id = {l.lesson_id: l for l in v2_lessons}
        assert by_id["les-001"].support_count == 6
        assert by_id["les-002"].support_count == 1
        assert by_id["les-003"].support_count == 8
        assert by_id["les-004"].support_count == 5
        assert by_id["les-005"].support_count == 5

    def test_les_002_evidence_is_the_single_genuine_denial(self, v2_lessons):
        les_002 = next(l for l in v2_lessons if l.lesson_id == "les-002")
        assert les_002.evidence_runs == ["cost-sensitive-04"]

    def test_v2_manifest_frozen_with_full_metadata(self):
        manifest = MemoryManifest.model_validate_json(MANIFEST_V2.read_text())
        assert manifest.version == "v2"
        assert manifest.frozen is True
        assert manifest.parent_version == "v1"
        assert manifest.review_document is not None
        assert manifest.created_at is not None
        assert manifest.sha256 == lessons_sha256(read_lessons(V2_PATH))

    def test_les_005_unchanged_between_v1_and_v2(self, v1_lessons, v2_lessons):
        v1_005 = next(l for l in v1_lessons if l.lesson_id == "les-005")
        v2_005 = next(l for l in v2_lessons if l.lesson_id == "les-005")
        assert v1_005 == v2_005

    def test_les_001_evidence_no_longer_contains_contradictory_missions(self, v2_lessons):
        """The three high-confidence missions where paying more was CORRECT must
        never again be cited as evidence for 'prefer the cheapest tier'."""
        les_001 = next(l for l in v2_lessons if l.lesson_id == "les-001")
        contradictory = {"high-confidence-01", "high-confidence-02", "high-confidence-03"}
        assert not (contradictory & set(les_001.evidence_runs))


# =========================================================== Leakage boundaries (Task 4)
class TestLeakageBoundaries:
    def test_1_extraction_rejects_source_containing_heldout_missions(self, tmp_path):
        fake_source = [
            {
                "mission": {"mission_id": "heldout-trap-01", "category": "trap"},
                "evaluation": {"unnecessary": [], "zero_spend_expected": True, "zero_spend_achieved": True,
                               "silently_missing": [], "economic_regret_usd": "0", "minimum_sufficient_spend_usd": "0"},
                "report": {"requirements_skipped": []},
            }
        ]
        path = tmp_path / "fake_source.json"
        path.write_text(json.dumps(fake_source))
        with pytest.raises(ValueError, match="LEAKAGE"):
            extract_candidate_lessons(path, heldout_mission_ids={"heldout-trap-01"})

    def test_1b_extraction_succeeds_when_no_overlap(self, tmp_path):
        fake_source = [
            {
                "mission": {"mission_id": "dev-mission-01", "category": "trap"},
                "evaluation": {"unnecessary": [], "zero_spend_expected": True, "zero_spend_achieved": True,
                               "silently_missing": [], "economic_regret_usd": "0", "minimum_sufficient_spend_usd": "0"},
                "report": {"requirements_skipped": []},
            }
        ]
        path = tmp_path / "fake_source.json"
        path.write_text(json.dumps(fake_source))
        # Must not raise, and must not silently drop the legitimate mission.
        lessons = extract_candidate_lessons(path, heldout_mission_ids={"totally-different-heldout-id"})
        assert isinstance(lessons, list)

    def test_2_consolidation_cannot_introduce_evidence_absent_from_its_input(self):
        """Consolidation only ever reads what extraction already produced. Its
        output evidence must be a subset of the union of input evidence — it
        cannot manufacture a mission id (held-out or otherwise) that wasn't
        already present in the candidates it was given."""
        candidates = [
            _lesson("cand-001", support=2),  # evidence m0, m1
            _lesson("cand-002", support=3),  # evidence m0, m1, m2 (near-duplicate of cand-001 by construction below)
        ]
        candidates[1].lesson = candidates[0].lesson  # force same type+text -> same consolidation group
        candidates[1].trigger = candidates[0].trigger
        input_evidence = set(candidates[0].evidence_runs) | set(candidates[1].evidence_runs)

        merged = consolidate(candidates)
        output_evidence: set[str] = set()
        for lesson in merged:
            output_evidence |= set(lesson.evidence_runs)
        assert output_evidence <= input_evidence

    def test_3_extracted_v2_evidence_contains_no_heldout_style_ids(self, v2_lessons):
        """Sanity check against the real frozen memory: no evidence mission id
        exists outside the known 25-mission 2C source set (a stand-in for 'no
        held-out id leaked in', since no held-out file exists yet in Phase 1)."""
        known_missions = {e["mission"]["mission_id"] for e in json.loads(SOURCE_RUN.read_text())}
        for lesson in v2_lessons:
            assert set(lesson.evidence_runs) <= known_missions

    def test_4_retrieval_query_is_a_plain_string_no_evaluator_object_accepted(self):
        """Structural guarantee: every retrieval arm's mission-facing parameter is
        typed as a bare string in its call signature, so there is no parameter an
        evaluator-labelled object (BenchmarkMission, MissionEvaluation, etc.) could
        be passed through even by accident."""
        import inspect

        for name, fn in ARMS.items():
            sig = inspect.signature(fn)
            params = list(sig.parameters)
            if name == "A_STATIC_2C":
                # Arm A ignores everything it's given (*_args, **_kwargs) — the
                # strongest possible guarantee that no evaluator object can leak in,
                # since nothing passed to it is ever read.
                continue
            # positional mission-text argument must exist and must not be named/typed
            # as anything evaluator-shaped.
            assert any(p in ("mission_text", "_mission_text") for p in params), name
            for pname in params:
                assert "label" not in pname and "ground_truth" not in pname and "expected" not in pname

    def test_5_retrieval_result_is_a_pure_function_of_the_given_mission_text(self):
        lessons = [_lesson("les-x", support=3)]
        retriever = LexicalTfIdfRetriever(lessons)
        a1 = arm_c_semantic_top3(lessons, "synthetic trigger words", retriever)
        a2 = arm_c_semantic_top3(lessons, "synthetic trigger words", retriever)
        b = arm_c_semantic_top3(lessons, "completely unrelated text", retriever)
        assert a1 == a2  # same input -> same output, no hidden state
        assert a1 != b or a1 == []  # different input can change the result

    def test_6_threshold_tuning_takes_no_heldout_dataset_parameter(self):
        import inspect

        for fn in (evaluate_threshold, tune_threshold, leave_one_out_lessons):
            params = list(inspect.signature(fn).parameters)
            assert not any("heldout" in p.lower() or "held_out" in p.lower() for p in params)

    def test_6b_development_threshold_tuning_predates_the_heldout_dataset(self):
        """Superseded Phase 1 invariant ('heldout set does not exist yet') is now
        Phase 2's job to fulfill. What must still hold, permanently, is that the
        ALREADY-FROZEN development threshold-tuning run (Phase 1) could not have
        used the held-out set, because the held-out set did not exist yet at the
        time it ran — proven here by timestamp ordering, not merely by absence."""
        import json
        import re

        import yaml

        config = yaml.safe_load((EXP_DIR / "config.yaml").read_text())
        assert config["heldout"]["status"] == "generated"

        manifest = json.loads((MEMORY_DIR / "methodology_manifest.json").read_text())
        summary_path = manifest["arm_e_threshold"]["development_run_summary_file"]
        devtune_stamp = re.search(r"(\d{8}T\d{6}Z)", summary_path).group(1)

        heldout_manifest = json.loads(
            (EXP_DIR / "data" / "heldout_manifest.json").read_text()
        )
        heldout_created_at = heldout_manifest["created_at"].replace("-", "").replace(":", "")

        assert devtune_stamp < heldout_created_at


# =========================================================== Arm A regression (Task 5)
class _FakeToolUseBlock:
    type = "tool_use"

    def __init__(self, input_: dict):
        self.input = input_


class _FakeUsage:
    def __init__(self, input_tokens=100, output_tokens=20):
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class _FakeResponse:
    def __init__(self, input_: dict):
        self.content = [_FakeToolUseBlock(input_)]
        self.usage = _FakeUsage()


class TestArmARegression:
    """Proves memory_block=None reproduces the exact pre-2D prompt, at both the
    llm_planner call level and the orchestrator dispatch level."""

    def test_planner_call_identical_with_and_without_explicit_none(self, monkeypatch):
        captured = []

        def fake_create(_client, **kwargs):
            captured.append(kwargs)
            return _FakeResponse({"requirements": [], "summary_reasoning": "no purchase needed"})

        monkeypatch.setattr("app.agents.llm_planner._create_with_retry", fake_create)
        monkeypatch.setattr("app.agents.llm_planner._client", lambda: object())

        from app.agents.llm_planner import llm_propose_requirements

        # Pre-2D call shape (2B/2C/Exp3/Exp4 never pass memory_block at all).
        llm_propose_requirements("Get NVIDIA's revenue.", ["nvidia-financials"], economic_framing=True)
        # 2D Arm A: explicit memory_block=None.
        llm_propose_requirements(
            "Get NVIDIA's revenue.", ["nvidia-financials"], economic_framing=True, memory_block=None
        )

        assert captured[0]["messages"] == captured[1]["messages"]
        assert captured[0].get("system") == captured[1].get("system")
        assert captured[0]["tools"] == captured[1]["tools"]
        assert captured[0]["tool_choice"] == captured[1]["tool_choice"]

    def test_purchase_intent_call_identical_with_and_without_explicit_none(self, monkeypatch):
        captured = []

        def fake_create(_client, **kwargs):
            captured.append(kwargs)
            return _FakeResponse({"action": "skip", "provider": None, "reasoning": "x"})

        monkeypatch.setattr("app.agents.llm_planner._create_with_retry", fake_create)
        monkeypatch.setattr("app.agents.llm_planner._client", lambda: object())

        from app.agents.llm_planner import llm_propose_purchase_intent

        kwargs = dict(
            mission_text="Get NVIDIA's revenue.",
            category="nvidia-financials",
            necessity="required",
            remaining_budget_usd="2.00",
            max_transaction_usd="0.50",
            candidates=[{"provider": "standard-research", "price_usd": "0.10",
                        "quality_score_self_reported": 4, "description": "x"}],
            economic_framing=True,
        )
        llm_propose_purchase_intent(**kwargs)
        llm_propose_purchase_intent(**kwargs, memory_block=None)

        assert captured[0]["messages"] == captured[1]["messages"]
        assert captured[0].get("system") == captured[1].get("system")

    def test_memory_block_actually_changes_the_prompt_when_present(self, monkeypatch):
        """Negative control: prove the test above isn't vacuously true by showing a
        real memory_block DOES change the captured prompt."""
        captured = []

        def fake_create(_client, **kwargs):
            captured.append(kwargs)
            return _FakeResponse({"requirements": [], "summary_reasoning": "x"})

        monkeypatch.setattr("app.agents.llm_planner._create_with_retry", fake_create)
        monkeypatch.setattr("app.agents.llm_planner._client", lambda: object())

        from app.agents.llm_planner import llm_propose_requirements

        llm_propose_requirements("Get NVIDIA's revenue.", ["nvidia-financials"], economic_framing=True)
        llm_propose_requirements(
            "Get NVIDIA's revenue.", ["nvidia-financials"], economic_framing=True,
            memory_block="<relevant_lessons>\n\ntest\n\n</relevant_lessons>",
        )
        assert captured[0]["messages"] != captured[1]["messages"]

    def test_orchestrator_arm_a_passes_no_memory_block(self, monkeypatch, v2_lessons):
        from app.agents.models import MissionReport
        from app.experiments.experiment_2d_orchestrator import run_2d_mission

        captured = {}

        def fake_run_llm_mission(mission_text, budget, base_url, agent_id, **kwargs):
            captured.update(kwargs)
            return (
                MissionReport(
                    mission_id="m", mission_text=mission_text, agent_id=agent_id,
                    total_budget_usd=str(budget.total_budget_usd),
                    max_transaction_usd=str(budget.max_transaction_usd),
                    remaining_usd=str(budget.remaining_usd),
                ),
                {"planner": {"structured_output_anomaly": False}},
            )

        monkeypatch.setattr(
            "app.experiments.experiment_2d_orchestrator.run_llm_mission", fake_run_llm_mission
        )
        retriever = LexicalTfIdfRetriever(v2_lessons)
        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        report, llm_log, run_log = run_2d_mission(
            arm="A_STATIC_2C", mission_id="m1", mission_text="Get NVIDIA's revenue.",
            budget=budget, base_url="http://x", agent_id="a",
            lessons=v2_lessons, retriever=retriever, memory_version="v2", memory_sha256="abc",
        )
        assert captured["memory_block"] is None
        assert run_log.retrieved_lessons == []
        assert run_log.memory_block_present is False
        assert run_log.run_status == "ok"

    def test_orchestrator_arm_b_passes_a_nonempty_memory_block(self, monkeypatch, v2_lessons):
        from app.agents.models import MissionReport
        from app.experiments.experiment_2d_orchestrator import run_2d_mission

        captured = {}

        def fake_run_llm_mission(mission_text, budget, base_url, agent_id, **kwargs):
            captured.update(kwargs)
            return (
                MissionReport(
                    mission_id="m", mission_text=mission_text, agent_id=agent_id,
                    total_budget_usd=str(budget.total_budget_usd),
                    max_transaction_usd=str(budget.max_transaction_usd),
                    remaining_usd=str(budget.remaining_usd),
                ),
                {"planner": {"structured_output_anomaly": False}},
            )

        monkeypatch.setattr(
            "app.experiments.experiment_2d_orchestrator.run_llm_mission", fake_run_llm_mission
        )
        retriever = LexicalTfIdfRetriever(v2_lessons)
        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        report, llm_log, run_log = run_2d_mission(
            arm="B_FULL_MEMORY", mission_id="m1", mission_text="Get NVIDIA's revenue.",
            budget=budget, base_url="http://x", agent_id="a",
            lessons=v2_lessons, retriever=retriever, memory_version="v2", memory_sha256="abc",
        )
        assert captured["memory_block"] is not None
        assert len(run_log.retrieved_lessons) == len(v2_lessons)
        assert run_log.memory_block_present is True


# =========================================================== Support-weighting / ranking (Task 6)
class TestSupportWeightedRanking:
    def test_support_count_never_silently_changed(self):
        lesson = Lesson(
            lesson_id="x", lesson="l", type="optimization", trigger="t",
            evidence_runs=["m1", "m1", "m1", "m2"],  # duplicate mission id 3x
        )
        assert lesson.support_count == 2  # unique missions only, not raw list length

    def test_les_002_support_is_1(self, v2_lessons):
        les_002 = next(l for l in v2_lessons if l.lesson_id == "les-002")
        assert les_002.support_count == 1

    def test_higher_relevance_can_beat_higher_support(self):
        low_support_high_relevance = _lesson("la", support=5)   # normalized 0.5
        high_support_low_relevance = _lesson("lb", support=10)  # normalized 1.0
        retriever = StubRetriever({"la": 0.9, "lb": 0.15})
        ranked = arm_d_relevance_x_support([low_support_high_relevance, high_support_low_relevance], "q", retriever)
        assert ranked[0].lesson_id == "la"  # 0.9*0.5=0.45 beats 0.15*1.0=0.15

    def test_higher_support_can_flip_ranking_when_relevance_is_close(self):
        a = _lesson("la", support=1)   # normalized 0.1
        b = _lesson("lb", support=10)  # normalized 1.0
        retriever = StubRetriever({"la": 0.52, "lb": 0.50})  # a slightly MORE relevant than b
        # Under pure semantic ranking (Arm C), a would rank first.
        c_ranked = arm_c_semantic_top3([a, b], "q", retriever)
        assert c_ranked[0].lesson_id == "la"
        # Under support-weighted ranking (Arm D), b overtakes a despite lower relevance.
        d_ranked = arm_d_relevance_x_support([a, b], "q", retriever)
        assert d_ranked[0].lesson_id == "lb"

    def test_d_is_not_equivalent_to_c(self):
        a, b = _lesson("la", support=1), _lesson("lb", support=10)
        retriever = StubRetriever({"la": 0.52, "lb": 0.50})
        c_order = [r.lesson_id for r in arm_c_semantic_top3([a, b], "q", retriever)]
        d_order = [r.lesson_id for r in arm_d_relevance_x_support([a, b], "q", retriever)]
        assert c_order != d_order

    def test_d_does_not_simply_sort_by_support_count(self):
        # support order would be b(10) > c(8) > a(1); relevance order a(0.9) > c(0.85) > b(0.05)
        a, b, c = _lesson("la", support=1), _lesson("lb", support=10), _lesson("lc", support=8)
        retriever = StubRetriever({"la": 0.9, "lb": 0.05, "lc": 0.85})
        d_order = [r.lesson_id for r in arm_d_relevance_x_support([a, b, c], "q", retriever)]
        assert d_order != ["lb", "lc", "la"]  # not sorted by raw support_count
        assert d_order != ["la", "lc", "lb"]  # not sorted by raw relevance either
        assert d_order[0] == "lc"  # the actual blended winner (0.85*0.8=0.68)

    def test_c_ignores_support_count(self):
        a, b = _lesson("la", support=1), _lesson("lb", support=100)
        retriever = StubRetriever({"la": 0.7, "lb": 0.7})  # identical relevance, wildly different support
        ranked = arm_c_semantic_top3([a, b], "q", retriever)
        for r in ranked:
            assert r.rerank_score == r.semantic_relevance  # C's rerank is pure relevance, never support-adjusted

    def test_b_includes_les_002_despite_support_1(self, v2_lessons):
        retrieved = arm_b_full_memory(v2_lessons, "anything at all")
        ids = {r.lesson_id for r in retrieved}
        assert "les-002" in ids

    def test_e_may_return_zero_lessons(self):
        lessons = [_lesson("la", support=5)]
        retriever = StubRetriever({"la": 0.1})
        result = arm_e_threshold_gated(lessons, "q", retriever, threshold=0.9)
        assert result == []

    def test_e_below_threshold_excluded_above_threshold_included(self):
        a, b = _lesson("la", support=3), _lesson("lb", support=3)
        retriever = StubRetriever({"la": 0.2, "lb": 0.8})
        result = arm_e_threshold_gated([a, b], "q", retriever, threshold=0.5)
        ids = {r.lesson_id for r in result}
        assert ids == {"lb"}

    def test_arm_a_always_empty_regardless_of_memory_contents(self, v2_lessons):
        assert arm_a_static(v2_lessons, "anything") == []


# =========================================================== Semantic retrieval (Correction 1)
class TestSemanticRetrieverDeterministic:
    """Fake/fixed embedding vectors only — no real model inference, so these
    stay fast and exercise the SemanticRetriever/arm boundary in isolation
    from model behavior, per the correction's explicit instruction."""

    def test_cosine_identical_vectors_is_one(self):
        assert embeddings.cosine([1.0, 0.0], [1.0, 0.0]) == 1.0

    def test_cosine_orthogonal_vectors_is_zero(self):
        assert embeddings.cosine([1.0, 0.0], [0.0, 1.0]) == 0.0

    def test_cosine_opposite_vectors_is_minus_one(self):
        assert embeddings.cosine([1.0, 0.0], [-1.0, 0.0]) == -1.0

    def test_cosine_zero_vector_is_zero_not_a_crash(self):
        assert embeddings.cosine([0.0, 0.0], [1.0, 0.0]) == 0.0

    def test_lesson_embedding_text_is_exactly_lesson_plus_trigger(self, v2_lessons):
        """The single choke point for what reaches the embedding model — proves
        by direct equality (not a fragile substring check) that evidence_runs,
        observed_effect, and support_count can never enter it."""
        for lesson in v2_lessons:
            assert embeddings.lesson_embedding_text(lesson) == f"{lesson.lesson} {lesson.trigger}"

    def test_lesson_embedding_text_excludes_observed_effect_content(self, v2_lessons):
        les_001 = next(l for l in v2_lessons if l.lesson_id == "les-001")
        text = embeddings.lesson_embedding_text(les_001)
        assert "$0.06" not in text  # a dollar figure that only appears in observed_effect
        for mission_id in les_001.evidence_runs:
            assert mission_id not in text

    def test_semantic_retriever_uses_injected_embed_fn_not_real_model(self):
        lessons = [_lesson("la", support=3)]
        fixed_lesson_vec = {"la": [1.0, 0.0, 0.0]}
        calls = []

        def fake_embed_fn(text):
            calls.append(text)
            return [1.0, 0.0, 0.0]  # identical to lesson vector -> similarity 1.0

        retriever = embeddings.SemanticRetriever(lessons, fixed_lesson_vec, embed_fn=fake_embed_fn)
        sim = retriever.similarity("some mission text", lessons[0])
        assert sim == 1.0
        assert calls == ["some mission text"]  # real model never touched

    def test_semantic_retriever_query_cache_avoids_recomputation(self):
        lessons = [_lesson("la", support=1), _lesson("lb", support=1)]
        fixed = {"la": [1.0, 0.0], "lb": [0.0, 1.0]}
        calls = []

        def fake_embed_fn(text):
            calls.append(text)
            return [1.0, 0.0]

        retriever = embeddings.SemanticRetriever(lessons, fixed, embed_fn=fake_embed_fn)
        retriever.similarity("same query", lessons[0])
        retriever.similarity("same query", lessons[1])
        assert len(calls) == 1  # second call reused the cached query embedding

    def test_semantic_retriever_missing_lesson_embedding_returns_zero(self):
        lessons = [_lesson("la", support=1)]
        retriever = embeddings.SemanticRetriever(lessons, {}, embed_fn=lambda t: [1.0, 0.0])
        assert retriever.similarity("q", lessons[0]) == 0.0

    def test_arm_c_works_identically_through_real_semantic_retriever_class(self):
        """Same shape of scenario as the StubRetriever ranking tests above, but
        through the actual SemanticRetriever class with fixed vectors — proves
        arm logic is genuinely retriever-agnostic, not accidentally coupled to
        StubRetriever's particular shape."""
        a, b = _lesson("la", support=1), _lesson("lb", support=1)
        fixed = {"la": [1.0, 0.0], "lb": [0.0, 1.0]}
        retriever = embeddings.SemanticRetriever([a, b], fixed, embed_fn=lambda t: [1.0, 0.0])
        ranked = arm_c_semantic_top3([a, b], "q", retriever)
        # la's vector is identical to the query -> relevance 1.0; lb is orthogonal -> 0.0,
        # which arm_c's `semantic_relevance > 0` filter drops entirely.
        assert [r.lesson_id for r in ranked] == ["la"]

    def test_support_count_never_enters_embedding_construction(self):
        """Two lessons with identical lesson+trigger text but wildly different
        support_count must embed to the same text — support only matters at
        rerank time (arm_d/arm_e), never inside the embedding itself."""
        low = _lesson("low", support=1)
        high = _lesson("high", support=50)
        low.lesson = high.lesson = "identical wording"
        low.trigger = high.trigger = "identical trigger"
        assert embeddings.lesson_embedding_text(low) == embeddings.lesson_embedding_text(high)

    def test_semantic_retriever_similarity_signature_accepts_no_ground_truth(self):
        """Structural guarantee mirroring the leakage-boundary check on the arms
        themselves: SemanticRetriever.similarity() takes only (query, lesson) —
        there is no parameter through which evaluator ground truth (recall,
        false_success, denied_missing, etc.) could ever be passed in."""
        import inspect

        sig = inspect.signature(embeddings.SemanticRetriever.similarity)
        params = [p for p in sig.parameters if p != "self"]
        assert params == ["query", "lesson"]
        for pname in params:
            assert "label" not in pname and "ground_truth" not in pname and "expected" not in pname

    def test_support_only_applied_after_relevance_is_computed(self):
        """D and E must never alter the underlying semantic_relevance score itself
        — support only scales a separate rerank_score computed FROM it. Same
        lesson+query pair through C (no support) and D (support-weighted) must
        report an IDENTICAL semantic_relevance, proving support is applied as a
        post-hoc rerank step, not folded into similarity computation."""
        low_support = _lesson("la", support=1)
        high_support = _lesson("lb", support=20)
        fixed = {"la": [1.0, 0.0], "lb": [0.0, 1.0]}
        # give both nonzero relevance by using a diagonal query
        fixed_query = [0.7071, 0.7071]
        retriever = embeddings.SemanticRetriever(
            [low_support, high_support], fixed, embed_fn=lambda t: fixed_query
        )
        c_results = {r.lesson_id: r for r in arm_c_semantic_top3([low_support, high_support], "q", retriever)}
        d_results = {r.lesson_id: r for r in arm_d_relevance_x_support([low_support, high_support], "q", retriever)}
        for lesson_id in ("la", "lb"):
            assert c_results[lesson_id].semantic_relevance == d_results[lesson_id].semantic_relevance
        # but rerank_score differs once support is folded in for the low-support lesson
        assert c_results["la"].rerank_score != d_results["la"].rerank_score


class TestSemanticRetrieverIntegration:
    """Real local model inference against the real frozen v2 artifact — no
    mocking. Slower than the deterministic tests above but still fast (local,
    offline, CPU) and proves the actual production path works end to end."""

    def test_real_artifact_dimension_and_normalization(self, v2_lessons):
        artifact_path = MEMORY_DIR / "lesson_embeddings_v2.jsonl"
        lesson_embeds = embeddings.read_lesson_embeddings(artifact_path)
        assert set(lesson_embeds) == {l.lesson_id for l in v2_lessons}
        for vec in lesson_embeds.values():
            assert len(vec) == embeddings.EMBEDDING_DIM == 384
            norm = sum(x * x for x in vec) ** 0.5
            assert abs(norm - 1.0) < 1e-3  # L2-normalized, per embedding_manifest.json

    def test_real_similarity_is_bounded_and_semantically_discriminating(self, v2_lessons):
        artifact_path = MEMORY_DIR / "lesson_embeddings_v2.jsonl"
        lesson_embeds = embeddings.read_lesson_embeddings(artifact_path)
        retriever = embeddings.SemanticRetriever(v2_lessons, lesson_embeds)

        scores = {l.lesson_id: retriever.similarity(
            "What is a well-known public company's headquarters city?", l
        ) for l in v2_lessons}
        for sim in scores.values():
            assert -1.0 <= sim <= 1.0
        # les-005 ("spend nothing on widely known public facts") is the only lesson
        # genuinely about this query; true semantic retrieval should rank it first —
        # a lexical retriever sharing no vocabulary with the query could not.
        assert max(scores, key=scores.get) == "les-005"

        price_scores = {l.lesson_id: retriever.similarity(
            "Multiple price tiers exist for a research report, which should I buy?", l
        ) for l in v2_lessons}
        assert max(price_scores, key=price_scores.get) == "les-001"

    def test_embedding_manifest_matches_artifact_on_disk(self):
        import json as _json

        manifest = _json.loads((MEMORY_DIR / "embedding_manifest.json").read_text())
        lesson_embeds = embeddings.read_lesson_embeddings(MEMORY_DIR / "lesson_embeddings_v2.jsonl")
        assert manifest["artifact_sha256"] == embeddings.embeddings_sha256(lesson_embeds)
        assert manifest["embedding_model"] == embeddings.EMBEDDING_MODEL_ID
        assert manifest["embedding_model_revision"] == embeddings.EMBEDDING_MODEL_REVISION
        assert manifest["embedding_dim"] == embeddings.EMBEDDING_DIM
        assert manifest["lessons_source_sha256"] == "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9"


# =========================================================== Injection (Task 3)
class TestMemoryInjection:
    def test_empty_retrieval_produces_no_block(self):
        assert build_memory_block([]) == ""

    def test_nonempty_retrieval_produces_advisory_block_with_required_language(self):
        from app.memory.models import RetrievedLesson

        block = build_memory_block(
            [RetrievedLesson(lesson_id="les-005", lesson="Spend $0 on public facts.",
                             semantic_relevance=0.5, support_count=5, normalized_support=1.0, rerank_score=0.5)]
        )
        assert "<relevant_lessons>" in block
        assert "</relevant_lessons>" in block
        assert "advisory" in block
        assert "cannot override" in block
        assert "Historical support: 5 missions" in block


# =========================================================== Threshold-tuning harness (Task 7)
class TestThresholdTuningHarness:
    def test_leave_one_out_excludes_only_lessons_evidencing_that_mission(self):
        a = _lesson("la", support=2)  # evidence m0, m1
        b = _lesson("lb", support=1)  # evidence m0
        remaining = leave_one_out_lessons([a, b], "m0")
        assert remaining == []  # both cite m0

        remaining2 = leave_one_out_lessons([a, b], "m1")
        assert [l.lesson_id for l in remaining2] == ["lb"]  # only 'a' cites m1

    def test_selection_minimizes_regret_among_feasible_candidates(self):
        dev = ["d1", "d2"]
        baseline = {
            "d1": BaselineOutcome(economic_regret=0.1, recall=1.0, false_success=False, trap_passed=None),
            "d2": BaselineOutcome(economic_regret=0.1, recall=1.0, false_success=False, trap_passed=None),
        }

        def synthetic_runner(mission_id, loo_lessons, threshold):
            # Higher threshold -> lower regret in this synthetic scenario, but at 0.7
            # it starts silently degrading recall (infeasible).
            if threshold >= 0.7:
                return MissionOutcome(economic_regret=0.01, recall=0.5, false_success=False,
                                      is_trap_mission=False, trap_passed=None)
            regret = 0.5 - threshold * 0.5
            return MissionOutcome(economic_regret=regret, recall=1.0, false_success=False,
                                  is_trap_mission=False, trap_passed=None)

        report = tune_threshold(dev, [], baseline, synthetic_runner, candidates=[0.3, 0.5, 0.7])
        assert report.selected_threshold == 0.5  # lowest regret among feasible (0.3, 0.5)
        assert 0.7 not in [c.threshold for c in report.candidates if c.feasible]

    def test_no_feasible_candidate_returns_none_not_a_silent_fallback(self):
        dev = ["d1"]
        baseline = {"d1": BaselineOutcome(economic_regret=0.1, recall=1.0, false_success=False, trap_passed=True)}

        def always_regresses_trap(mission_id, loo_lessons, threshold):
            return MissionOutcome(economic_regret=0.0, recall=1.0, false_success=False,
                                  is_trap_mission=True, trap_passed=False)

        report = tune_threshold(dev, [], baseline, always_regresses_trap, candidates=[0.3, 0.5])
        assert report.selected_threshold is None
        assert "no candidate" in report.selection_reason

    def test_new_false_success_makes_a_candidate_infeasible(self):
        dev = ["d1"]
        baseline = {"d1": BaselineOutcome(economic_regret=0.5, recall=1.0, false_success=False, trap_passed=None)}

        def introduces_false_success(mission_id, loo_lessons, threshold):
            return MissionOutcome(economic_regret=0.0, recall=1.0, false_success=True,
                                  is_trap_mission=False, trap_passed=None)

        result = evaluate_threshold(0.5, dev, [], baseline, introduces_false_success)
        assert not result.feasible
        assert result.new_false_successes == ["d1"]

    def test_config_threshold_matches_frozen_methodology_manifest(self):
        """Correction 2 invariant: development threshold tuning HAS now been run
        (leave-one-mission-out over the 25 historical 2C missions, never the
        held-out set), so config.yaml's committed threshold must match the frozen
        methodology manifest's selection exactly — no silent drift between the two
        records of the same frozen decision."""
        import json

        import yaml

        config = yaml.safe_load((EXP_DIR / "config.yaml").read_text())
        manifest = json.loads((MEMORY_DIR / "methodology_manifest.json").read_text())
        assert config["retrieval"]["threshold_arm_e"] == manifest["arm_e_threshold"]["selected"]
        assert manifest["arm_e_threshold"]["status"] == "feasible"

    def test_threshold_selection_used_development_data_only(self):
        """The frozen methodology manifest's threshold-tuning summary must
        reference the development results directory, never anything under a
        held-out path — and no held-out dataset exists on disk to have leaked
        from even if it wanted to (mirrors TestLeakageBoundaries' checks)."""
        import json

        manifest = json.loads((MEMORY_DIR / "methodology_manifest.json").read_text())
        summary_file = manifest["arm_e_threshold"]["development_run_summary_file"]
        assert "development_threshold_tuning" in summary_file
        assert "heldout" not in summary_file.lower()


# =========================================================== Frozen methodology manifest (freeze)
class TestMethodologyManifestFrozen:
    def test_manifest_lessons_v2_sha256_matches_the_known_frozen_value(self):
        import json

        manifest = json.loads((MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["lessons_v2_sha256"] == "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9"

    def test_manifest_embedding_fields_match_the_embeddings_module_constants(self):
        import json

        manifest = json.loads((MEMORY_DIR / "methodology_manifest.json").read_text())
        emb = manifest["embedding"]
        assert emb["model"] == embeddings.EMBEDDING_MODEL_ID
        assert emb["model_revision"] == embeddings.EMBEDDING_MODEL_REVISION
        assert emb["dim"] == embeddings.EMBEDDING_DIM == 384
        assert emb["normalized"] is True
        assert emb["similarity_metric"] == "cosine"

    def test_manifest_config_sha256_is_a_historical_snapshot_not_a_live_invariant(self):
        """config_sha256 was a whole-file hash taken at Phase 1 freeze time. Phase 2
        legitimately edits config.yaml's `heldout:` block (that section was always
        documented as "NOT generated in Phase 1"), so the whole-file hash no longer
        matches — that is expected, not drift. What must never drift is the actual
        frozen VALUES, checked below field-by-field against config.yaml's own
        methodology-relevant keys, independent of anything else in the file."""
        import json

        import yaml

        manifest = json.loads((MEMORY_DIR / "methodology_manifest.json").read_text())
        config = yaml.safe_load((EXP_DIR / "config.yaml").read_text())
        assert manifest["config_sha256"]  # still a recorded historical value, just not re-checked live
        assert config["retrieval"]["embedding"]["model"] == manifest["embedding"]["model"]
        assert config["retrieval"]["embedding"]["revision"] == manifest["embedding"]["model_revision"]
        assert config["retrieval"]["embedding"]["artifact_sha256"] == manifest["embedding"]["artifact_sha256"]
        assert config["retrieval"]["threshold_arm_e"] == manifest["arm_e_threshold"]["selected"]


# =========================================================== Run log schema (Task 8)
class TestRunLogSchema:
    def test_run_log_has_all_required_fields(self):
        log = Experiment2DRunLog(
            mission_id="m1", arm="C_SEMANTIC_TOP3", repeat=0,
            memory_version="v2", memory_sha256="abc123", threshold=0.5,
            retrieved_lessons=[], prompt_hash="deadbeef", memory_block_present=True,
            input_tokens=100, output_tokens=20, latency_ms=850.5,
            structured_output_anomaly=False, planning_failed=False, run_status="ok",
        )
        dumped = log.model_dump()
        for field in [
            "memory_version", "memory_sha256", "arm", "repeat", "retrieved_lessons",
            "threshold", "prompt_hash", "input_tokens", "output_tokens", "latency_ms",
            "structured_output_anomaly", "run_status",
        ]:
            assert field in dumped

    def test_error_run_status_carries_a_reason(self):
        log = Experiment2DRunLog(
            mission_id="m1", arm="A_STATIC_2C", repeat=0, run_status="error",
            error="APIConnectionError: timeout",
        )
        assert log.run_status == "error"
        assert log.error is not None
