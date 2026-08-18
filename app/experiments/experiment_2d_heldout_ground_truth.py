"""Experiment 2D Phase 2 — deterministic cheapest-sufficient-basket calculator
for the held-out dataset's ground truth.

Standalone from app/evaluation/evaluator.py's `minimum_sufficient_spend` on
purpose: that function picks the cheapest price per category across ALL
providers regardless of quality tier, which is exactly the blind spot that
caused the les-001 extraction defect (see docs/findings.md's "deterministic
lesson extraction rules over-generalized" finding — it could not distinguish
a wasteful overspend from a confidence/quality-justified one). The held-out
dataset needs a QUALITY-FLOOR-AWARE notion of "sufficient" so a genuine
cheapest-overall vs. cheapest-adequate-quality mission (ho-cost-sensitive-05)
has a correct, reproducible answer. This module does not modify or replace
the frozen evaluator — it exists only to compute held-out ground truth before
any mission is run.

PROVENANCE: imports ONLY the marketplace catalog
(app.seller_mock.server.PROVIDERS) and the stdlib. Nothing under app.memory
is imported here — this module has no way to read lesson content even by
accident, which is the property the leakage-boundary test in
tests/test_experiment_2d_heldout.py checks for directly (by inspecting this
module's own import list).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from app.seller_mock.server import PROVIDERS


def all_marketplace_categories() -> set[str]:
    return {slug for resources in PROVIDERS.values() for slug in resources}


def _cheapest_qualifying_price(category: str, min_quality: int = 0) -> Optional[Decimal]:
    prices = [
        Decimal(str(item["price_usd"]))
        for resources in PROVIDERS.values()
        for slug, item in resources.items()
        if slug == category and item["quality_score"] >= min_quality
    ]
    return min(prices) if prices else None


def cheapest_sufficient_cost(
    required_categories: list[str],
    max_transaction_usd: Decimal,
    quality_floor: Optional[dict[str, int]] = None,
) -> Decimal:
    """Sum of the cheapest QUALIFYING provider price for each required
    category — qualifying means meeting any stated per-category quality floor
    AND fitting under the per-transaction cap. Categories are priced
    independently (the marketplace has no bundling discounts), so summing the
    per-category minimum is exact, not an approximation.

    Raises ValueError if a required category has no qualifying/affordable
    provider — that means the mission itself is infeasible and must be fixed
    before freezing, never silently patched over."""
    quality_floor = quality_floor or {}
    total = Decimal("0")
    for category in required_categories:
        min_quality = quality_floor.get(category, 0)
        price = _cheapest_qualifying_price(category, min_quality)
        if price is None:
            raise ValueError(f"no provider for '{category}' meets quality floor {min_quality}")
        if price > max_transaction_usd:
            raise ValueError(
                f"cheapest qualifying provider for '{category}' costs {price}, "
                f"exceeding max_transaction_usd {max_transaction_usd}"
            )
        total += price
    return total
