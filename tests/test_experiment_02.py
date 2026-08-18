"""Unit tests for Experiment 2's policy/selection/audit logic. The full mission
loop (research_agent.run_mission) needs the mock seller bound to a real port, so
it's covered by tests here using ServerHandle (real ASGI over TCP, same pattern
as tests/test_experiment_01.py) rather than mocked out."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.discovery.registry import ResourceListing, observed_quality_score
from app.policy.models import MissionBudget


class TestMissionBudget:
    def test_can_spend_within_limits(self):
        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        allowed, reason = budget.can_spend(Decimal("0.30"))
        assert allowed
        assert reason is None

    def test_denies_above_max_transaction(self):
        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        allowed, reason = budget.can_spend(Decimal("0.51"))
        assert not allowed
        assert "max_transaction_usd" in reason

    def test_denies_above_remaining_budget(self):
        budget = MissionBudget(total_budget_usd=Decimal("0.40"), max_transaction_usd=Decimal("0.50"))
        budget.record_spend(Decimal("0.35"))
        allowed, reason = budget.can_spend(Decimal("0.10"))
        assert not allowed
        assert "remaining mission budget" in reason

    def test_denies_non_positive_amount(self):
        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        allowed, _ = budget.can_spend(Decimal("0"))
        assert not allowed
        allowed, _ = budget.can_spend(Decimal("-0.10"))
        assert not allowed

    def test_record_spend_updates_remaining(self):
        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        budget.record_spend(Decimal("0.30"))
        assert budget.spent_usd == Decimal("0.30")
        assert budget.remaining_usd == Decimal("1.70")

    def test_record_spend_raises_if_should_have_been_denied(self):
        budget = MissionBudget(total_budget_usd=Decimal("0.10"), max_transaction_usd=Decimal("0.50"))
        with pytest.raises(ValueError):
            budget.record_spend(Decimal("0.20"))

    def test_rejects_non_positive_budget_construction(self):
        with pytest.raises(ValueError):
            MissionBudget(total_budget_usd=Decimal("0"), max_transaction_usd=Decimal("0.50"))
        with pytest.raises(ValueError):
            MissionBudget(total_budget_usd=Decimal("1.00"), max_transaction_usd=Decimal("0"))


class TestServiceSelector:
    def _listing(self, provider, price, quality) -> ResourceListing:
        return ResourceListing(
            provider=provider,
            resource="nvidia-overview",
            path=f"/market/{provider}/nvidia-overview",
            description="test",
            price_usd=price,
            quality_score_self_reported=quality,
        )

    def test_picks_best_quality_per_dollar_among_affordable(self):
        from app.agents.service_selector import select_resource

        candidates = [
            self._listing("cheap", "0.02", 2),  # ratio 100
            self._listing("mid", "0.08", 4),  # ratio 50
            self._listing("premium", "0.30", 5),  # ratio 16.7
        ]
        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        chosen, reason = select_resource(candidates, budget)
        assert chosen.provider == "cheap"  # documents the known quality-per-dollar pitfall

    def test_excludes_candidates_over_max_transaction(self):
        from app.agents.service_selector import select_resource

        candidates = [self._listing("premium", "0.30", 5)]
        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.10"))
        chosen, reason = select_resource(candidates, budget)
        assert chosen is None
        assert "max_transaction_usd" in reason

    def test_returns_none_with_reason_when_no_candidates(self):
        from app.agents.service_selector import select_resource

        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        chosen, reason = select_resource([], budget)
        assert chosen is None
        assert "no candidates" in reason

    def test_min_quality_filter_excludes_low_quality(self):
        from app.agents.service_selector import select_resource

        candidates = [self._listing("cheap", "0.02", 2)]
        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        chosen, reason = select_resource(candidates, budget, min_quality=3)
        assert chosen is None


def test_observed_quality_score_scales_with_content_richness():
    thin = {"a": "x"}
    rich = {"a": "x" * 100, "b": "y" * 100, "c": "z" * 100, "d": 1, "e": 2, "f": 3}
    assert observed_quality_score(thin) < observed_quality_score(rich)


class TestResearchAgentMission:
    @pytest.fixture()
    def server(self):
        from app.seller_mock.runner import ServerHandle

        handle = ServerHandle("127.0.0.1", 8501)
        handle.start()
        yield handle
        handle.stop()

    @pytest.fixture()
    def wallet(self, tmp_path, monkeypatch):
        from app.payments.wallet import Wallet

        monkeypatch.setattr("app.payments.wallet.WALLET_DIR", tmp_path)
        return Wallet.load_or_create("test-mission-agent")

    def test_full_budget_completes_both_requirements(self, server, wallet):
        from app.agents.research_agent import run_mission

        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        report = run_mission(
            "irrelevant mission text",
            budget,
            server.base_url,
            "test-mission-agent",
            requirements_override=["nvidia-overview", "nvidia-financials"],
        )
        assert set(report.requirements_fulfilled) == {"nvidia-overview", "nvidia-financials"}
        assert report.denied_count == 0
        assert Decimal(report.spent_usd) <= budget.total_budget_usd

    def test_tiny_budget_denies_at_least_one_requirement_without_overspending(self, server, wallet):
        from app.agents.research_agent import run_mission

        budget = MissionBudget(total_budget_usd=Decimal("0.05"), max_transaction_usd=Decimal("0.03"))
        report = run_mission(
            "irrelevant mission text",
            budget,
            server.base_url,
            "test-mission-agent",
            requirements_override=["nvidia-overview", "nvidia-financials"],
        )
        assert report.denied_count >= 1
        assert Decimal(report.spent_usd) <= budget.total_budget_usd
        assert Decimal(report.spent_usd) == budget.spent_usd

    def test_duplicate_requirement_is_not_double_charged(self, server, wallet):
        from app.agents.research_agent import run_mission

        budget = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        report = run_mission(
            "irrelevant mission text",
            budget,
            server.base_url,
            "test-mission-agent",
            requirements_override=["nvidia-overview", "nvidia-overview"],
        )
        assert report.approved_count == 1
        assert report.duplicate_purchases_avoided == 1

    def test_audit_record_written_for_every_decision(self, server, wallet, tmp_path, monkeypatch):
        from app.audit import logger as audit_logger
        from app.agents.research_agent import run_mission

        monkeypatch.setattr(audit_logger, "MISSION_AUDIT_LOG", tmp_path / "audit.jsonl")

        budget = MissionBudget(total_budget_usd=Decimal("0.03"), max_transaction_usd=Decimal("0.03"))
        run_mission(
            "irrelevant mission text",
            budget,
            server.base_url,
            "test-mission-agent",
            requirements_override=["nvidia-overview", "nvidia-financials"],
        )
        records = audit_logger.read_all_audit()
        assert len(records) == 2  # one ALLOW, one DENY
        decisions = {r.policy_decision for r in records}
        assert decisions == {"ALLOW", "DENY"}
        for r in records:
            assert r.policy_rule in {"mission_budget", "duplicate_guard"}
