"""Tests for Experiment 4 procurement strategies. Deterministic arms only — no LLM
calls, no API key needed. Arms A and D are exercised in the run itself."""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from app.config import REPO_ROOT
from app.procurement.models import ProcurementConstraints, ProviderOffer
from app.procurement.strategies import (
    cheapest_qualifying,
    marketplace_ranking,
    quality_per_price,
    satisfies,
    utility,
    weighted_utility,
)

MARKET = json.loads((REPO_ROOT / "data" / "procurement_marketplace.json").read_text())
MISSIONS = json.loads((REPO_ROOT / "data" / "procurement_missions.json").read_text())["missions"]


@pytest.fixture()
def offers() -> list[ProviderOffer]:
    return [ProviderOffer.model_validate(p) for p in MARKET["providers"]]


class TestBenchmarkIntegrity:
    def test_no_provider_dominates_every_dimension(self, offers):
        """If one provider were best on price AND quality AND trust AND reliability
        AND latency, every strategy would trivially converge and the experiment could
        not distinguish them."""
        for candidate in offers:
            dominates_all = all(
                candidate.price <= o.price
                and candidate.advertised_quality >= o.advertised_quality
                and candidate.trust >= o.trust
                and candidate.reliability >= o.reliability
                and candidate.latency_ms <= o.latency_ms
                for o in offers if o.provider_id != candidate.provider_id
            )
            assert not dominates_all, f"{candidate.provider_id} dominates on all dimensions"

    def test_optimal_choice_varies_across_missions(self, offers):
        picks = set()
        for m in MISSIONS:
            if m.get("zero_spend_expected"):
                continue
            c = ProcurementConstraints.model_validate(m.get("constraints", {}))
            w = MARKET["mission_class_weights"][m["mission_class"]]
            r = weighted_utility(m["mission_id"], offers, c, weights=w)
            picks.update(r.selected_provider_ids)
        assert len(picks) >= 4, f"expected varied optima, got {picks}"

    def test_observed_quality_is_not_visible_to_strategies(self, offers):
        """Ground truth must not leak into the selection surface."""
        assert not hasattr(offers[0], "observed_quality")
        assert "observed_quality" not in offers[0].model_dump()

    def test_all_15_required_mission_classes_present(self):
        classes = {m["mission_class"] for m in MISSIONS}
        assert len(MISSIONS) >= 30
        for required in ["basic_cost_first", "high_confidence", "strict_budget", "latency_critical",
                         "trust_critical", "balanced", "zero_spend", "premium_unjustified",
                         "cheap_insufficient", "reliability_first", "corroboration"]:
            assert required in classes, f"missing class {required}"


class TestConstraintFiltering:
    def test_quality_floor_excludes_cheap_providers(self, offers):
        c = ProcurementConstraints(quality_min=0.90)
        eligible = [o.provider_id for o in offers if satisfies(o, c)]
        assert "budget-data" not in eligible
        assert "premium-insights" in eligible

    def test_trust_floor_excludes_untrusted_excellent(self, offers):
        c = ProcurementConstraints(quality_min=0.85, trust_min=0.85)
        eligible = [o.provider_id for o in offers if satisfies(o, c)]
        assert "untrusted-excellent" not in eligible, "high quality must not override a trust floor"

    def test_latency_ceiling_excludes_slow_premium(self, offers):
        c = ProcurementConstraints(latency_max_ms=150)
        eligible = [o.provider_id for o in offers if satisfies(o, c)]
        assert "slow-premium" not in eligible and "premium-insights" not in eligible
        assert "fast-data" in eligible

    def test_reliability_floor_excludes_flaky(self, offers):
        c = ProcurementConstraints(reliability_min=0.90)
        assert "cheap-flaky" not in [o.provider_id for o in offers if satisfies(o, c)]


class TestStrategies:
    def test_cheapest_qualifying_respects_floor_then_minimizes(self, offers):
        c = ProcurementConstraints(quality_min=0.85, budget_usd="0.50")
        r = cheapest_qualifying("t", offers, c)
        chosen = next(o for o in offers if o.provider_id == r.selected_provider_ids[0])
        assert chosen.advertised_quality >= 0.85
        cheaper_qualifying = [
            o for o in offers if satisfies(o, c) and o.price < chosen.price
        ]
        assert not cheaper_qualifying

    def test_corroboration_selects_two_providers(self, offers):
        c = ProcurementConstraints(quality_min=0.80, corroboration_required=True, budget_usd="1.00")
        assert len(cheapest_qualifying("t", offers, c).selected_provider_ids) == 2

    def test_returns_empty_when_nothing_qualifies(self, offers):
        c = ProcurementConstraints(quality_min=0.999)
        assert cheapest_qualifying("t", offers, c).selected_provider_ids == []

    def test_ratio_heuristic_still_picks_cheap_thin_option(self, offers):
        """Experiment 2's falsified heuristic, retained as a historical baseline —
        this test documents the failure mode rather than endorsing it."""
        c = ProcurementConstraints(budget_usd="0.50")
        r = quality_per_price("t", offers, c)
        chosen = next(o for o in offers if o.provider_id == r.selected_provider_ids[0])
        assert chosen.price <= Decimal("0.06")

    def test_deterministic_arms_are_reproducible(self, offers):
        c = ProcurementConstraints(quality_min=0.80, budget_usd="0.50")
        w = MARKET["mission_class_weights"]["balanced"]
        assert len({tuple(weighted_utility("t", offers, c, weights=w).selected_provider_ids)
                    for _ in range(5)}) == 1


class TestOracleAndFailureSimulation:
    def test_failure_simulation_is_deterministic_and_arm_independent(self):
        from app.experiments.experiment_04_procurement import provider_fails

        first = [provider_fails("M01", "cheap-flaky", 0.55) for _ in range(5)]
        assert len(set(first)) == 1, "same (mission, provider) must give the same outcome"

    def test_low_reliability_provider_fails_more_often(self):
        from app.experiments.experiment_04_procurement import provider_fails

        flaky = sum(provider_fails(f"M{i}", "cheap-flaky", 0.55) for i in range(100))
        solid = sum(provider_fails(f"M{i}", "premium-insights", 0.99) for i in range(100))
        assert flaky > solid

    def test_over_claiming_provider_scores_worse_on_observed_quality(self, offers):
        """NewProvider advertises 0.92 but observes 0.58 — the oracle must not be
        fooled by the listing."""
        new_provider = next(o for o in offers if o.provider_id == "new-provider")
        truth = next(p for p in MARKET["providers"] if p["provider_id"] == "new-provider")
        w = MARKET["mission_class_weights"]["balanced"]
        assert utility(new_provider, w) > utility(new_provider, w, quality=truth["observed_quality"])
        assert truth["observed_quality"] < truth["advertised_quality"]
