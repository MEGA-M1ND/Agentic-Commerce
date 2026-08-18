"""Experiment 4 procurement strategies (the independent variable).

Every arm receives the identical candidate set for the identical requirement and
returns provider selections. Nothing here touches money: selections flow onward
into the FROZEN AgentGuard → MissionBudget → x402 path unchanged.

Arms:
    A  llm_direct           — the frozen 2C model choosing directly (strongest no-router baseline)
    B  cheapest_qualifying  — deterministic: filter on constraints, then minimize price
    C  weighted_utility     — deterministic: mission-class weights, no per-mission tuning
    D  hybrid               — LLM extracts constraints, deterministic optimizer selects
    E  marketplace_ranking  — discovery-order baseline (see caveat in the runner)
    -  quality_per_price    — historical baseline only; Experiment 2 already falsified it

Only advertised metadata is visible to any strategy. `observed_quality` is ground
truth held by the evaluator, so "was the strategy fooled by a listing?" is
measurable rather than assumed away.
"""
from __future__ import annotations

import json
import time
from decimal import Decimal

from anthropic import Anthropic

from app.config import ANTHROPIC_API_KEY, ANTHROPIC_MODEL
from app.procurement.models import ProcurementConstraints, ProviderOffer, SelectionResult

# Normalization bounds, fixed across all arms and missions so no arm gets a
# mission-specific advantage from its scaling.
PRICE_CEILING = Decimal("0.50")
LATENCY_CEILING = 1000.0


def _client() -> Anthropic:
    if not ANTHROPIC_API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY required for Arms A and D")
    return Anthropic(api_key=ANTHROPIC_API_KEY)


def satisfies(offer: ProviderOffer, c: ProcurementConstraints) -> bool:
    """Hard constraint filter, evaluated on ADVERTISED metadata — what a strategy
    could actually know at selection time."""
    if c.quality_min is not None and offer.advertised_quality < c.quality_min:
        return False
    if c.trust_min is not None and offer.trust < c.trust_min:
        return False
    if c.reliability_min is not None and offer.reliability < c.reliability_min:
        return False
    if c.latency_max_ms is not None and offer.latency_ms > c.latency_max_ms:
        return False
    if c.budget is not None and offer.price > c.budget:
        return False
    return True


def utility(offer: ProviderOffer, weights: dict[str, float], *, quality: float | None = None) -> float:
    """Weighted utility. `quality` override lets the oracle score the same function
    against observed rather than advertised quality."""
    q = offer.advertised_quality if quality is None else quality
    norm_price = float(min(offer.price / PRICE_CEILING, Decimal("1")))
    norm_latency = min(offer.latency_ms / LATENCY_CEILING, 1.0)
    return (
        weights["quality"] * q
        + weights["trust"] * offer.trust
        + weights["reliability"] * offer.reliability
        - weights["price"] * norm_price
        - weights["latency"] * norm_latency
    )


# --------------------------------------------------------------------------- B
def cheapest_qualifying(
    mission_id: str, offers: list[ProviderOffer], c: ProcurementConstraints, **_
) -> SelectionResult:
    t0 = time.perf_counter()
    eligible = [o for o in offers if satisfies(o, c)]
    picks: list[str] = []
    if eligible:
        eligible.sort(key=lambda o: (o.price, -o.advertised_quality))
        picks = [eligible[0].provider_id]
        if c.corroboration_required and len(eligible) > 1:
            picks.append(eligible[1].provider_id)
    return SelectionResult(
        strategy="B_cheapest_qualifying",
        mission_id=mission_id,
        selected_provider_ids=picks,
        reasoning=f"{len(eligible)} of {len(offers)} providers met all constraints; cheapest selected",
        selection_latency_ms=round((time.perf_counter() - t0) * 1000, 4),
    )


# --------------------------------------------------------------------------- C
def weighted_utility(
    mission_id: str, offers: list[ProviderOffer], c: ProcurementConstraints,
    weights: dict[str, float] | None = None, **_
) -> SelectionResult:
    t0 = time.perf_counter()
    assert weights is not None, "Arm C requires mission-class weights"
    eligible = [o for o in offers if satisfies(o, c)]
    picks: list[str] = []
    if eligible:
        ranked = sorted(eligible, key=lambda o: utility(o, weights), reverse=True)
        picks = [ranked[0].provider_id]
        if c.corroboration_required and len(ranked) > 1:
            picks.append(ranked[1].provider_id)
    return SelectionResult(
        strategy="C_weighted_utility",
        mission_id=mission_id,
        selected_provider_ids=picks,
        reasoning=f"maximized mission-class weighted utility over {len(eligible)} eligible providers",
        selection_latency_ms=round((time.perf_counter() - t0) * 1000, 4),
    )


# --------------------------------------------------------------------------- historical
def quality_per_price(
    mission_id: str, offers: list[ProviderOffer], c: ProcurementConstraints, **_
) -> SelectionResult:
    """Kept only as the historical baseline Experiment 2 falsified. Not a serious
    candidate — included so the falsification stays visible rather than assumed."""
    t0 = time.perf_counter()
    eligible = [o for o in offers if satisfies(o, c)]
    picks = []
    if eligible:
        best = max(eligible, key=lambda o: o.advertised_quality / float(o.price))
        picks = [best.provider_id]
    return SelectionResult(
        strategy="RATIO_quality_per_price_historical",
        mission_id=mission_id,
        selected_provider_ids=picks,
        reasoning="max advertised_quality/price (falsified heuristic, historical baseline)",
        selection_latency_ms=round((time.perf_counter() - t0) * 1000, 4),
    )


# --------------------------------------------------------------------------- E
def marketplace_ranking(
    mission_id: str, offers: list[ProviderOffer], c: ProcurementConstraints, **_
) -> SelectionResult:
    """Discovery-order baseline: take the first constraint-satisfying provider in
    the order the marketplace returned. See the runner for why this is only a
    weak proxy for a real Bazaar ranking."""
    t0 = time.perf_counter()
    eligible = [o for o in offers if satisfies(o, c)]
    picks = [eligible[0].provider_id] if eligible else []
    if c.corroboration_required and len(eligible) > 1:
        picks.append(eligible[1].provider_id)
    return SelectionResult(
        strategy="E_marketplace_ranking",
        mission_id=mission_id,
        selected_provider_ids=picks,
        reasoning="first constraint-satisfying provider in discovery order",
        selection_latency_ms=round((time.perf_counter() - t0) * 1000, 4),
    )


# --------------------------------------------------------------------------- A
_SELECT_TOOL = {
    "name": "select_providers",
    "description": (
        "Choose the provider(s) to purchase from for this mission. Choose the number "
        "the mission actually needs — normally one, but more if the mission explicitly "
        "requires independent corroboration."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "provider_ids": {"type": "array", "items": {"type": "string"}},
            "reasoning": {"type": "string"},
        },
        "required": ["provider_ids", "reasoning"],
    },
}


def _offer_lines(offers: list[ProviderOffer]) -> str:
    return "\n".join(
        f"- {o.provider_id}: price=${o.price_usd}, advertised_quality={o.advertised_quality}, "
        f"trust={o.trust}, reliability={o.reliability}, latency={o.latency_ms}ms"
        for o in offers
    )


def llm_direct(
    mission_id: str, offers: list[ProviderOffer], c: ProcurementConstraints,
    mission_text: str = "", **_
) -> SelectionResult:
    t0 = time.perf_counter()
    prompt = (
        "You are choosing which paid data provider(s) to purchase from for a mission. "
        "Quality/trust/reliability figures are provider-reported; latency is measured. "
        "Purchasing costs real money.\n\n"
        f"Mission: {mission_text}\n\n"
        f"Available providers:\n{_offer_lines(offers)}\n\n"
        "Call select_providers with the provider(s) best suited to this mission's actual "
        "requirements."
    )
    resp = _client().messages.create(
        model=ANTHROPIC_MODEL, max_tokens=700, tools=[_SELECT_TOOL],
        tool_choice={"type": "tool", "name": "select_providers"},
        messages=[{"role": "user", "content": prompt}],
    )
    payload = next(b for b in resp.content if b.type == "tool_use").input
    ids = payload.get("provider_ids", [])
    if isinstance(ids, str):  # same nested-schema anomaly documented in Experiment 2C
        ids = json.loads(ids)
    valid = {o.provider_id for o in offers}
    return SelectionResult(
        strategy="A_llm_direct",
        mission_id=mission_id,
        selected_provider_ids=[i for i in ids if i in valid],
        reasoning=payload.get("reasoning", ""),
        selection_latency_ms=round((time.perf_counter() - t0) * 1000, 4),
        llm_calls=1,
    )


# --------------------------------------------------------------------------- D
_CONSTRAINT_TOOL = {
    "name": "derive_procurement_constraints",
    "description": (
        "Translate the mission's stated priorities into explicit procurement constraints. "
        "Do not choose a provider — only state what the mission requires."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "quality_min": {"type": "number"},
            "trust_min": {"type": "number"},
            "reliability_min": {"type": "number"},
            "latency_max_ms": {"type": "number"},
            "corroboration_required": {"type": "boolean"},
            "priority": {
                "type": "string",
                "enum": ["cost", "quality", "trust", "latency", "reliability", "balanced"],
                "description": "Which single dimension the mission most emphasizes.",
            },
            "reasoning": {"type": "string"},
        },
        "required": ["priority", "reasoning"],
    },
}

# Fixed weight profiles per derived priority — not tuned per mission, so Arm D
# cannot be overfitted any more than Arm C can.
PRIORITY_WEIGHTS = {
    "cost":        {"quality": 0.25, "trust": 0.15, "reliability": 0.10, "price": 0.45, "latency": 0.05},
    "quality":     {"quality": 0.50, "trust": 0.25, "reliability": 0.15, "price": 0.05, "latency": 0.05},
    "trust":       {"quality": 0.20, "trust": 0.50, "reliability": 0.15, "price": 0.10, "latency": 0.05},
    "latency":     {"quality": 0.20, "trust": 0.15, "reliability": 0.15, "price": 0.05, "latency": 0.45},
    "reliability": {"quality": 0.25, "trust": 0.15, "reliability": 0.45, "price": 0.10, "latency": 0.05},
    "balanced":    {"quality": 0.30, "trust": 0.20, "reliability": 0.20, "price": 0.20, "latency": 0.10},
}


def hybrid(
    mission_id: str, offers: list[ProviderOffer], c: ProcurementConstraints,
    mission_text: str = "", **_
) -> SelectionResult:
    """LLM decides WHAT MATTERS; a deterministic optimizer decides WHICH PROVIDER."""
    t0 = time.perf_counter()
    prompt = (
        "Read the mission and state the procurement constraints it implies — minimum "
        "acceptable quality/trust/reliability (0-1), any latency ceiling in ms, whether "
        "independent corroboration is explicitly required, and which single dimension the "
        "mission most emphasizes. Do not pick a provider.\n\n"
        f"Mission: {mission_text}"
    )
    resp = _client().messages.create(
        model=ANTHROPIC_MODEL, max_tokens=600, tools=[_CONSTRAINT_TOOL],
        tool_choice={"type": "tool", "name": "derive_procurement_constraints"},
        messages=[{"role": "user", "content": prompt}],
    )
    derived = next(b for b in resp.content if b.type == "tool_use").input

    # The LLM supplies semantics; the budget ceiling remains the mission's own hard
    # number, never something the model can relax.
    derived_c = ProcurementConstraints(
        quality_min=derived.get("quality_min"),
        trust_min=derived.get("trust_min"),
        reliability_min=derived.get("reliability_min"),
        latency_max_ms=int(derived["latency_max_ms"]) if derived.get("latency_max_ms") else None,
        budget_usd=c.budget_usd,
        corroboration_required=bool(derived.get("corroboration_required", False)),
    )
    weights = PRIORITY_WEIGHTS.get(derived.get("priority", "balanced"), PRIORITY_WEIGHTS["balanced"])

    eligible = [o for o in offers if satisfies(o, derived_c)]
    if not eligible:
        # Fail soft rather than fail empty: if the model's derived constraints exclude
        # everything, fall back to the mission's own stated constraints. Recorded so
        # over-strict derivation is visible in the results rather than silently
        # appearing as "no provider available".
        eligible = [o for o in offers if satisfies(o, c)]
        derived["fallback_to_mission_constraints"] = True
    picks: list[str] = []
    if eligible:
        ranked = sorted(eligible, key=lambda o: utility(o, weights), reverse=True)
        picks = [ranked[0].provider_id]
        if derived_c.corroboration_required and len(ranked) > 1:
            picks.append(ranked[1].provider_id)

    return SelectionResult(
        strategy="D_hybrid",
        mission_id=mission_id,
        selected_provider_ids=picks,
        reasoning=derived.get("reasoning", ""),
        selection_latency_ms=round((time.perf_counter() - t0) * 1000, 4),
        llm_calls=1,
        derived_constraints=derived,
    )


STRATEGIES = {
    "A_llm_direct": llm_direct,
    "B_cheapest_qualifying": cheapest_qualifying,
    "C_weighted_utility": weighted_utility,
    "D_hybrid": hybrid,
    "E_marketplace_ranking": marketplace_ranking,
    "RATIO_quality_per_price_historical": quality_per_price,
}
