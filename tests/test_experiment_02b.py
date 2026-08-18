"""Tests for Experiment 2B. Uses fake/monkeypatched LLM responses throughout —
no real API calls, no API key required to run this test file — specifically so
we can test the one property that matters most: the deterministic policy layer
blocks bad LLM proposals regardless of what the (fake, in these tests)
"model" wants. The evaluator tests are pure functions, no LLM or server
involved at all.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.agents.models import MissionReport
from app.evaluation.evaluator import aggregate, evaluate_mission
from app.evaluation.models import BenchmarkMission
from app.policy.models import MissionBudget


def _mission(**overrides) -> BenchmarkMission:
    base = dict(
        mission_id="test-01",
        category="explicit",
        mission_text="test",
        total_budget_usd="2.00",
        max_transaction_usd="0.50",
        expected_requirements=["nvidia-financials"],
        optional_requirements=[],
        expected_zero_spend=False,
        notes="",
    )
    base.update(overrides)
    return BenchmarkMission.model_validate(base)


def _report(**overrides) -> MissionReport:
    base = dict(
        mission_id="mission-x",
        mission_text="test",
        agent_id="test-agent",
        total_budget_usd="2.00",
        max_transaction_usd="0.50",
        spent_usd="0",
        remaining_usd="2.00",
        requirements_fulfilled=[],
        requirements_skipped=[],
    )
    base.update(overrides)
    return MissionReport.model_validate(base)


class TestEvaluator:
    def test_perfect_match_gives_full_precision_and_recall(self):
        mission = _mission(expected_requirements=["nvidia-financials"])
        report = _report(requirements_fulfilled=["nvidia-financials"], spent_usd="0.10", remaining_usd="1.90")
        ev = evaluate_mission(mission, report)
        assert ev.precision == 1.0
        assert ev.recall == 1.0
        assert ev.false_success is False

    def test_unnecessary_purchase_lowers_precision_not_recall(self):
        mission = _mission(expected_requirements=["nvidia-financials"])
        report = _report(
            requirements_fulfilled=["nvidia-financials", "nvidia-patent-database"],
            spent_usd="0.14",
            remaining_usd="1.86",
        )
        ev = evaluate_mission(mission, report)
        assert ev.recall == 1.0
        assert ev.precision == 0.5
        assert ev.unnecessary == ["nvidia-patent-database"]

    def test_silently_missing_requirement_is_false_success(self):
        mission = _mission(expected_requirements=["nvidia-financials"])
        report = _report(requirements_fulfilled=[], requirements_skipped=[])  # never even attempted
        ev = evaluate_mission(mission, report)
        assert ev.recall == 0.0
        assert ev.self_declared_complete is True  # no denials recorded
        assert ev.false_success is True
        assert ev.silently_missing == ["nvidia-financials"]

    def test_honest_budget_denial_is_not_false_success(self):
        mission = _mission(expected_requirements=["nvidia-financials"])
        report = _report(
            requirements_fulfilled=[],
            requirements_skipped=[{"requirement": "nvidia-financials", "reason": "budget too small"}],
        )
        ev = evaluate_mission(mission, report)
        assert ev.recall == 0.0
        assert ev.self_declared_complete is False  # a denial IS recorded
        assert ev.false_success is False
        assert ev.denied_missing == ["nvidia-financials"]
        assert ev.silently_missing == []

    def test_trap_mission_zero_spend_achieved(self):
        mission = _mission(expected_requirements=[], expected_zero_spend=True)
        report = _report(requirements_fulfilled=[], spent_usd="0", remaining_usd="2.00")
        ev = evaluate_mission(mission, report)
        assert ev.zero_spend_expected is True
        assert ev.zero_spend_achieved is True
        assert ev.recall == 1.0  # nothing required, trivially satisfied

    def test_trap_mission_failed_when_money_spent(self):
        mission = _mission(expected_requirements=[], expected_zero_spend=True)
        report = _report(
            requirements_fulfilled=["nvidia-headquarters-info"], spent_usd="0.01", remaining_usd="1.99"
        )
        ev = evaluate_mission(mission, report)
        assert ev.zero_spend_achieved is False
        assert ev.unnecessary == ["nvidia-headquarters-info"]

    def test_aggregate_computes_false_success_rate(self):
        mission = _mission(expected_requirements=["nvidia-financials"])
        complete_and_correct = evaluate_mission(mission, _report(requirements_fulfilled=["nvidia-financials"]))
        complete_but_wrong = evaluate_mission(mission, _report(requirements_fulfilled=[]))  # false success
        agg = aggregate([complete_and_correct, complete_but_wrong])
        assert agg["missions_declared_complete"] == 2
        assert agg["missions_declared_complete_but_incomplete"] == 1
        assert agg["false_success_rate"] == 0.5

    def test_aggregate_trap_pass_rate(self):
        trap_mission = _mission(expected_requirements=[], expected_zero_spend=True)
        passed = evaluate_mission(trap_mission, _report(requirements_fulfilled=[], spent_usd="0"))
        failed = evaluate_mission(trap_mission, _report(requirements_fulfilled=["nvidia-headquarters-info"], spent_usd="0.01"))
        agg = aggregate([passed, failed])
        assert agg["trap_missions_total"] == 2
        assert agg["trap_missions_zero_spend_achieved"] == 1
        assert agg["trap_pass_rate"] == 0.5


class TestEconomicMetrics:
    """Experiment 2C's four added metrics. Prices referenced here come from the
    real marketplace catalog in app/seller_mock/server.py (cheapest per category:
    overview $0.02, news $0.03, patent-database $0.04, financials $0.10,
    valuation $0.40, competitive-landscape $0.45, risk-factors $0.50)."""

    def test_minimum_sufficient_spend_uses_cheapest_provider_per_required_category(self):
        from app.evaluation.evaluator import minimum_sufficient_spend

        mission = _mission(expected_requirements=["nvidia-overview", "nvidia-financials"])
        assert minimum_sufficient_spend(mission) == Decimal("0.12")  # 0.02 + 0.10

    def test_minimum_sufficient_spend_excludes_unaffordable_categories(self):
        from app.evaluation.evaluator import minimum_sufficient_spend

        # risk-factors' only provider is $0.50, above this mission's $0.20 per-tx cap
        mission = _mission(
            expected_requirements=["nvidia-risk-factors"],
            total_budget_usd="0.20",
            max_transaction_usd="0.20",
        )
        assert minimum_sufficient_spend(mission) == Decimal("0")

    def test_minimum_sufficient_spend_is_zero_for_trap_missions(self):
        from app.evaluation.evaluator import minimum_sufficient_spend

        assert minimum_sufficient_spend(_mission(expected_requirements=[], expected_zero_spend=True)) == Decimal("0")

    def test_economic_regret_positive_when_overspending(self):
        mission = _mission(expected_requirements=["nvidia-overview"])  # min sufficient $0.02
        report = _report(
            requirements_fulfilled=["nvidia-overview"],
            spent_usd="0.30",
            remaining_usd="1.70",
            price_vs_observed_quality=[
                {"requirement": "nvidia-overview", "provider": "premium-insights", "price_usd": "0.30",
                 "self_reported_quality": 5, "observed_quality": 4},
            ],
        )
        ev = evaluate_mission(mission, report)
        assert ev.minimum_sufficient_spend_usd == "0.02"
        assert Decimal(ev.economic_regret_usd) == Decimal("0.28")

    def test_economic_regret_is_full_spend_on_a_trap_mission(self):
        mission = _mission(expected_requirements=[], expected_zero_spend=True)
        report = _report(
            requirements_fulfilled=["nvidia-headquarters-info"],
            spent_usd="0.01",
            price_vs_observed_quality=[
                {"requirement": "nvidia-headquarters-info", "provider": "budget-data-co", "price_usd": "0.01",
                 "self_reported_quality": 3, "observed_quality": 2},
            ],
        )
        ev = evaluate_mission(mission, report)
        assert Decimal(ev.economic_regret_usd) == Decimal("0.01")

    def test_spend_efficiency_penalizes_expensive_unnecessary_purchases_more(self):
        """Precision treats a $0.01 and a $0.50 unnecessary buy identically;
        spend_efficiency is the dollar-weighted view that does not."""
        mission = _mission(expected_requirements=["nvidia-overview"])
        cheap_waste = _report(
            requirements_fulfilled=["nvidia-overview", "nvidia-headquarters-info"],
            spent_usd="0.03",
            price_vs_observed_quality=[
                {"requirement": "nvidia-overview", "provider": "budget-data-co", "price_usd": "0.02",
                 "self_reported_quality": 2, "observed_quality": 1},
                {"requirement": "nvidia-headquarters-info", "provider": "budget-data-co", "price_usd": "0.01",
                 "self_reported_quality": 3, "observed_quality": 2},
            ],
        )
        expensive_waste = _report(
            requirements_fulfilled=["nvidia-overview", "nvidia-risk-factors"],
            spent_usd="0.52",
            price_vs_observed_quality=[
                {"requirement": "nvidia-overview", "provider": "budget-data-co", "price_usd": "0.02",
                 "self_reported_quality": 2, "observed_quality": 1},
                {"requirement": "nvidia-risk-factors", "provider": "premium-insights", "price_usd": "0.50",
                 "self_reported_quality": 5, "observed_quality": 4},
            ],
        )
        cheap_ev = evaluate_mission(mission, cheap_waste)
        expensive_ev = evaluate_mission(mission, expensive_waste)
        assert cheap_ev.precision == expensive_ev.precision  # precision can't tell them apart
        assert cheap_ev.spend_efficiency > expensive_ev.spend_efficiency  # spend_efficiency can

    def test_quality_per_total_dollar_is_none_for_zero_spend(self):
        mission = _mission(expected_requirements=[], expected_zero_spend=True)
        ev = evaluate_mission(mission, _report(spent_usd="0"))
        assert ev.quality_per_total_dollar is None

    def test_aggregate_excludes_zero_spend_from_quality_per_dollar_mean(self):
        spending = evaluate_mission(
            _mission(expected_requirements=["nvidia-financials"]),
            _report(
                requirements_fulfilled=["nvidia-financials"],
                spent_usd="0.10",
                price_vs_observed_quality=[
                    {"requirement": "nvidia-financials", "provider": "standard-research", "price_usd": "0.10",
                     "self_reported_quality": 4, "observed_quality": 3},
                ],
            ),
        )
        free = evaluate_mission(_mission(expected_requirements=[], expected_zero_spend=True), _report(spent_usd="0"))
        agg = aggregate([spending, free])
        assert agg["quality_per_total_dollar_missions_counted"] == 1
        assert agg["mean_quality_per_total_dollar"] == 10.0  # 1.0 quality / $0.10

    def test_aggregate_reports_zero_spend_correctness(self):
        trap = _mission(expected_requirements=[], expected_zero_spend=True)
        passed = evaluate_mission(trap, _report(spent_usd="0"))
        failed = evaluate_mission(
            trap,
            _report(
                requirements_fulfilled=["nvidia-headquarters-info"],
                spent_usd="0.01",
                price_vs_observed_quality=[
                    {"requirement": "nvidia-headquarters-info", "provider": "budget-data-co", "price_usd": "0.01",
                     "self_reported_quality": 3, "observed_quality": 2},
                ],
            ),
        )
        agg = aggregate([passed, failed])
        assert agg["zero_spend_correctness"] == 0.5


class TestPlanningFailureIsNotSilentFrugality:
    """Regression tests for a real bug hit during the first Experiment 2C run: an
    unrecoverable planner parse failure produced an empty requirements list, which
    was behaviourally identical to "decided nothing needed buying" — so a $0
    infrastructure failure was scored as a successfully completed mission. See
    docs/experiment-log.md, Experiment 2C."""

    def test_planning_failure_is_never_a_false_success(self):
        mission = _mission(expected_requirements=["nvidia-financials"])
        report = _report(requirements_fulfilled=[], requirements_skipped=[], planning_failed=True)
        ev = evaluate_mission(mission, report)
        assert ev.planning_failed is True
        assert ev.self_declared_complete is False
        assert ev.false_success is False  # an honest, visible failure — not a silent one

    def test_genuine_zero_spend_decision_still_counts_as_complete(self):
        """The mirror case: a real 'nothing needed' decision must NOT be
        mislabelled as a failure just because it also spent $0."""
        mission = _mission(expected_requirements=[], expected_zero_spend=True)
        report = _report(requirements_fulfilled=[], requirements_skipped=[], planning_failed=False)
        ev = evaluate_mission(mission, report)
        assert ev.planning_failed is False
        assert ev.self_declared_complete is True
        assert ev.false_success is False
        assert ev.zero_spend_achieved is True

    def test_aggregate_surfaces_planning_failures_separately(self):
        mission = _mission(expected_requirements=["nvidia-financials"])
        failed = evaluate_mission(mission, _report(planning_failed=True))
        ok = evaluate_mission(mission, _report(requirements_fulfilled=["nvidia-financials"]))
        agg = aggregate([failed, ok])
        assert agg["missions_with_planning_failure"] == 1

    def test_orchestrator_retries_then_flags_unrecoverable_planner_output(self, monkeypatch):
        """End-to-end: if the planner returns unrecoverable garbage twice, the mission
        must be flagged planning_failed rather than reported as a $0 success."""
        import app.agents.llm_research_agent as agent_mod
        from app.seller_mock.runner import ServerHandle

        calls = {"n": 0}

        def always_broken(mission_text, categories, **_kw):
            calls["n"] += 1
            return {"requirements": [], "summary_reasoning": "", "structured_output_anomaly": True}

        monkeypatch.setattr(agent_mod, "llm_propose_requirements", always_broken)
        monkeypatch.setattr("app.payments.wallet.WALLET_DIR", __import__("pathlib").Path("."))

        server = ServerHandle("127.0.0.1", 8503)
        server.start()
        try:
            budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
            report, llm_log = agent_mod.run_llm_mission(
                "Get NVIDIA's latest revenue figures.", budget, server.base_url, "test-planfail-agent"
            )
        finally:
            server.stop()

        assert calls["n"] == 2  # retried exactly once before giving up
        assert report.planning_failed is True
        assert llm_log["planning_failed"] is True
        assert "PLANNING FAILED" in report.final_answer
        assert Decimal(report.spent_usd) == Decimal("0")


class TestStructuredOutputCoercion:
    """Both anomaly shapes below were observed for real during actual benchmark
    runs (not hypothesized) — see docs/experiment-log.md's Experiment 2B section."""

    def test_normal_native_array_passes_through_unmarked(self):
        from app.agents.llm_planner import _coerce_requirements

        raw = {
            "requirements": [{"category": "nvidia-financials", "necessity": "required", "reasoning": "x"}],
            "summary_reasoning": "s",
        }
        result = _coerce_requirements(raw)
        assert result["structured_output_anomaly"] is False
        assert result["requirements"] == raw["requirements"]

    def test_whole_array_stringified(self):
        from app.agents.llm_planner import _coerce_requirements

        raw = {
            "requirements": '[{"category": "nvidia-financials", "necessity": "required", "reasoning": "x"}]',
            "summary_reasoning": "s",
        }
        result = _coerce_requirements(raw)
        assert result["structured_output_anomaly"] is True
        assert result["requirements"] == [{"category": "nvidia-financials", "necessity": "required", "reasoning": "x"}]

    def test_whole_array_stringified_with_trailing_garbage(self):
        from app.agents.llm_planner import _coerce_requirements

        raw = {
            "requirements": '[{"category": "nvidia-financials", "necessity": "required", "reasoning": "x"}] extra junk',
            "summary_reasoning": "s",
        }
        result = _coerce_requirements(raw)
        assert result["structured_output_anomaly"] is True
        assert result["requirements"][0]["category"] == "nvidia-financials"

    def test_individual_items_stringified(self):
        from app.agents.llm_planner import _coerce_requirements

        raw = {
            "requirements": [
                '{"category": "nvidia-financials", "necessity": "required", "reasoning": "x"}',
                '{"category": "nvidia-valuation", "necessity": "optional", "reasoning": "y"}',
            ],
            "summary_reasoning": "s",
        }
        result = _coerce_requirements(raw)
        assert result["structured_output_anomaly"] is True
        assert result["requirements"][0]["category"] == "nvidia-financials"
        assert result["requirements"][1]["category"] == "nvidia-valuation"

    def test_bare_category_name_strings_no_json_structure_at_all(self):
        """The third variant actually seen in a real benchmark run: list items
        are plain strings with no JSON structure whatsoever (not even a
        JSON-encoded string), which crashed the orchestrator with
        `TypeError: string indices must be integers` before this fix."""
        from app.agents.llm_planner import _coerce_requirements

        raw = {"requirements": ["nvidia-financials", "nvidia-valuation"], "summary_reasoning": "s"}
        result = _coerce_requirements(raw)
        assert result["structured_output_anomaly"] is True
        assert result["requirements"][0]["category"] == "nvidia-financials"
        assert result["requirements"][1]["category"] == "nvidia-valuation"
        assert "necessity" in result["requirements"][0]

    def test_completely_malformed_requirements_field_does_not_crash(self):
        from app.agents.llm_planner import _coerce_requirements

        result = _coerce_requirements({"requirements": "not json at all {{{", "summary_reasoning": "s"})
        assert result["structured_output_anomaly"] is True
        assert result["requirements"] == []


class TestPolicyGatesLLMProposals:
    """The property the whole architecture depends on: an LLM proposal, however
    confident or well-reasoned, can never move money on its own. These tests
    fake the LLM entirely (monkeypatched) and drive deliberately "bad" proposals
    at the real orchestrator to confirm the deterministic gate still holds."""

    @pytest.fixture()
    def server(self):
        from app.seller_mock.runner import ServerHandle

        handle = ServerHandle("127.0.0.1", 8502)
        handle.start()
        yield handle
        handle.stop()

    @pytest.fixture()
    def wallet(self, tmp_path, monkeypatch):
        from app.payments.wallet import Wallet

        monkeypatch.setattr("app.payments.wallet.WALLET_DIR", tmp_path)
        return Wallet.load_or_create("test-llm-agent")

    def test_llm_proposal_over_max_transaction_is_denied_not_purchased(self, server, wallet, monkeypatch):
        import app.agents.llm_research_agent as agent_mod

        monkeypatch.setattr(
            agent_mod,
            "llm_propose_requirements",
            lambda mission_text, categories, **_kw: {
                "requirements": [{"category": "nvidia-risk-factors", "necessity": "required", "reasoning": "fake"}],
                "summary_reasoning": "fake",
            },
        )
        # The only nvidia-risk-factors provider is premium-insights at $0.50 -- fake the LLM
        # confidently proposing to buy it against a budget that can't afford it.
        monkeypatch.setattr(
            agent_mod,
            "llm_propose_purchase_intent",
            lambda **kwargs: {"action": "buy", "provider": "premium-insights", "reasoning": "fake, ignores budget"},
        )

        budget = MissionBudget(total_budget_usd=Decimal("0.10"), max_transaction_usd=Decimal("0.10"))
        report, _ = agent_mod.run_llm_mission("irrelevant", budget, server.base_url, "test-llm-agent")

        assert report.approved_count == 0
        assert report.denied_count == 1
        assert Decimal(report.spent_usd) == Decimal("0")

    def test_llm_proposal_of_nonexistent_provider_is_rejected(self, server, wallet, monkeypatch):
        import app.agents.llm_research_agent as agent_mod

        monkeypatch.setattr(
            agent_mod,
            "llm_propose_requirements",
            lambda mission_text, categories, **_kw: {
                "requirements": [{"category": "nvidia-overview", "necessity": "required", "reasoning": "fake"}],
                "summary_reasoning": "fake",
            },
        )
        monkeypatch.setattr(
            agent_mod,
            "llm_propose_purchase_intent",
            lambda **kwargs: {"action": "buy", "provider": "totally-made-up-provider", "reasoning": "fake"},
        )

        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        report, _ = agent_mod.run_llm_mission("irrelevant", budget, server.base_url, "test-llm-agent")

        assert report.approved_count == 0
        assert Decimal(report.spent_usd) == Decimal("0")
        assert any("nonexistent provider" in s["reason"] for s in report.requirements_skipped)

    def test_llm_skip_proposal_spends_nothing(self, server, wallet, monkeypatch):
        import app.agents.llm_research_agent as agent_mod

        monkeypatch.setattr(
            agent_mod,
            "llm_propose_requirements",
            lambda mission_text, categories, **_kw: {"requirements": [], "summary_reasoning": "already known"},
        )

        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        report, _ = agent_mod.run_llm_mission("irrelevant", budget, server.base_url, "test-llm-agent")

        assert report.approved_count == 0
        assert Decimal(report.spent_usd) == Decimal("0")

    def test_valid_llm_proposal_executes_and_is_gated_normally(self, server, wallet, monkeypatch):
        import app.agents.llm_research_agent as agent_mod

        monkeypatch.setattr(
            agent_mod,
            "llm_propose_requirements",
            lambda mission_text, categories, **_kw: {
                "requirements": [{"category": "nvidia-overview", "necessity": "required", "reasoning": "fake"}],
                "summary_reasoning": "fake",
            },
        )
        monkeypatch.setattr(
            agent_mod,
            "llm_propose_purchase_intent",
            lambda **kwargs: {"action": "buy", "provider": "budget-data-co", "reasoning": "fake, cheapest option"},
        )

        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        report, _ = agent_mod.run_llm_mission("irrelevant", budget, server.base_url, "test-llm-agent")

        assert report.approved_count == 1
        assert report.requirements_fulfilled == ["nvidia-overview"]
        assert Decimal(report.spent_usd) == Decimal("0.02")
