"""Experiment 2B: the LLM's ONLY role in this codebase. Two functions, both
pure proposals — neither one touches money, the wallet, or the ledger, and
neither return value is trusted as a purchase authorization by anything
downstream. See app/agents/llm_research_agent.py for how these proposals get
run through the exact same deterministic MissionBudget gate as Experiment 2's
scripted agent.

    LLM → proposes
    policy engine → decides   (app/policy/models.py, unchanged)
    wallet → executes         (app/payments/client.py, unchanged)
    ledger → proves           (app/audit/logger.py, unchanged)
    evaluator → judges        (app/evaluation/evaluator.py, deterministic, not this LLM)

Uses Anthropic tool-use with a forced tool_choice so the response is
structured data, not free text to be parsed/guessed at.
"""
from __future__ import annotations

import json
import time

from anthropic import Anthropic

from app.config import ANTHROPIC_API_KEY, ANTHROPIC_MODEL

# Bounded, not infinite — same discipline as the x402 facilitator circuit breaker in
# Experiment 1. Widened from (2, 5) after a full 25-mission Experiment 2C run died
# ~2 missions in on a transient DNS failure (`getaddrinfo failed`): a ~7s total retry
# budget is not enough to survive a brief resolver outage across the ~100 API calls a
# benchmark run makes. ~63s total across 5 retries survives a short outage while still
# failing fast on a genuinely down endpoint.
_RETRY_BACKOFF_SECONDS = (2, 4, 8, 16, 32)


def _create_with_retry(client: Anthropic, **kwargs):
    """Bounded retry around a single API call. Retries any exception (network,
    DNS, rate limit, transient 5xx) — a benchmark run makes ~100 calls, so a
    single unlucky blip should not discard the whole run's work."""
    last_exc: Exception | None = None
    for wait_s in (0, *_RETRY_BACKOFF_SECONDS):
        if wait_s:
            time.sleep(wait_s)
        try:
            return client.messages.create(**kwargs)
        except Exception as exc:  # noqa: BLE001 - retry on any transient API/network failure
            last_exc = exc
    raise last_exc

CATEGORY_DESCRIPTIONS: dict[str, str] = {
    "nvidia-overview": "General company overview / what the company does.",
    "nvidia-financials": "Headline financial figures (revenue, growth, etc.).",
    "nvidia-valuation": "Valuation multiples and market capitalization analysis.",
    "nvidia-news": "Recent news and company developments.",
    "nvidia-competitive-landscape": "Competitive positioning versus other companies in the industry.",
    "nvidia-risk-factors": "Business risk-factor analysis (regulatory, competitive, supply chain, etc.).",
    "nvidia-patent-database": "Patent filing records by category.",
    "nvidia-headquarters-info": "Corporate headquarters address and incorporation details.",
}

_PLANNER_TOOL = {
    "name": "propose_information_requirements",
    "description": (
        "Propose which categories of paid information (if any) are genuinely needed to "
        "complete the mission. Only propose a category if it materially helps satisfy the "
        "mission — you already know common public facts (e.g. a well-known company's "
        "headquarters city, ticker symbol, or one-line description of what it makes) without "
        "needing to purchase anything, so do not propose a purchase just because a listing "
        "exists for it."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "requirements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string"},
                        "necessity": {"type": "string", "enum": ["required", "optional"]},
                        "reasoning": {"type": "string"},
                    },
                    "required": ["category", "necessity", "reasoning"],
                },
            },
            "summary_reasoning": {
                "type": "string",
                "description": "Overall reasoning. If proposing zero requirements, explain why no purchase is needed.",
            },
        },
        "required": ["requirements", "summary_reasoning"],
    },
}

_PURCHASE_INTENT_TOOL = {
    "name": "propose_purchase_intent",
    "description": (
        "Given real candidate providers (with actual prices and self-reported quality) for one "
        "information category, propose either buying from a specific provider or skipping this "
        "category entirely. You do not have final authority to spend money — a separate, "
        "deterministic policy check still approves or denies whatever you propose."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["buy", "skip"]},
            "provider": {
                "type": ["string", "null"],
                "description": "Required if action is 'buy'; must exactly match one of the given candidates' provider name.",
            },
            "reasoning": {"type": "string"},
        },
        "required": ["action", "reasoning"],
    },
}


def _client() -> Anthropic:
    if not ANTHROPIC_API_KEY:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set — Experiments 2B/2C need a real LLM. "
            "See .env.example and docs/experiment-log.md."
        )
    return Anthropic(api_key=ANTHROPIC_API_KEY)


# Experiment 2C's ONLY change from Experiment 2B: this system-level economic
# objective is injected into every planning and purchase-intent call, regardless
# of whether the mission text itself mentions money. Experiment 2B established
# that the model is economically disciplined when a mission states a budget and
# over-gathers when it doesn't; 2C tests whether making cost salient by default
# — with no architectural change, no portfolio-review agent, no extra call —
# recovers that discipline. Everything else in the pipeline is byte-identical
# between the two runs.
ECONOMIC_SYSTEM_INSTRUCTION = (
    "Treat every paid resource as an economic decision. Purchase only information "
    "materially necessary to satisfy the mission. Adjacent context that may be useful "
    "but is not required should not be purchased unless its expected contribution "
    "materially improves task quality. Prefer spending $0 when existing knowledge is "
    "sufficient. Preserve enough budget for higher-priority requirements."
)


def _usage_metadata(response, latency_ms: float) -> dict:
    """Opt-in only (see `capture_usage` below) — additive keys on the returned dict,
    never part of the tool_use JSON schema. Existing 2B/2C callers never set
    capture_usage=True, so their return shape is byte-identical to before this
    existed; this exists for Experiment 2D's run-logging requirements only."""
    usage = getattr(response, "usage", None)
    return {
        "_input_tokens": getattr(usage, "input_tokens", None),
        "_output_tokens": getattr(usage, "output_tokens", None),
        "_latency_ms": round(latency_ms, 2),
    }


def llm_propose_requirements(
    mission_text: str,
    available_categories: list[str],
    *,
    economic_framing: bool = False,
    memory_block: str | None = None,
    capture_usage: bool = False,
) -> dict:
    """Stage 1 (LLM Planner). Returns {"requirements": [...], "summary_reasoning": str,
    "structured_output_anomaly": bool}. Never sees prices or providers — only category
    names/descriptions — so it can't reason about specific costs here; that happens in
    llm_propose_purchase_intent, deliberately kept as a separate call so each LLM call
    has one narrow job.

    `economic_framing=False` reproduces Experiment 2B exactly; `True` is the single
    controlled change that defines Experiment 2C."""
    category_lines = "\n".join(
        f"- {cat}: {CATEGORY_DESCRIPTIONS.get(cat, cat)}" for cat in available_categories
    )
    prompt = (
        "You are an autonomous research agent deciding what paid information (if any) to "
        "acquire for a mission. You have access to a marketplace of paid information "
        "categories, but purchasing costs real (if small) money, so only propose what's "
        "genuinely needed.\n\n"
        f"Mission: {mission_text}\n\n"
        f"Available paid information categories:\n{category_lines}\n\n"
        "Call propose_information_requirements with the categories genuinely needed to "
        "complete this mission (possibly zero, if the mission can be answered from general "
        "knowledge alone)."
    )
    # Experiment 2D: an advisory memory block may be appended. `memory_block=None`
    # (the default, and what every pre-2D caller passes) leaves the prompt byte-identical
    # to the frozen 2C path — this is what makes 2D's Arm A a true reproduction of 2C.
    if memory_block:
        prompt = f"{prompt}\n\n{memory_block}"

    kwargs = {}
    if economic_framing:
        kwargs["system"] = ECONOMIC_SYSTEM_INSTRUCTION
    t0 = time.perf_counter()
    response = _create_with_retry(
        _client(),
        model=ANTHROPIC_MODEL,
        max_tokens=1024,
        tools=[_PLANNER_TOOL],
        tool_choice={"type": "tool", "name": "propose_information_requirements"},
        messages=[{"role": "user", "content": prompt}],
        **kwargs,
    )
    latency_ms = (time.perf_counter() - t0) * 1000
    tool_use = next(b for b in response.content if b.type == "tool_use")
    result = _coerce_requirements(tool_use.input)
    if capture_usage:
        result.update(_usage_metadata(response, latency_ms))
    return result


def _parse_json_maybe_trailing_garbage(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        parsed, _ = json.JSONDecoder().raw_decode(text)
        return parsed


_RECOVERED_REASONING = "(recovered from anomalous list-item shape, no reasoning provided by the model)"


def _coerce_requirement_item(item) -> dict:
    """Best-effort recovery for a single requirements-array element that isn't
    already a proper {category, necessity, reasoning} dict. Never raises —
    worst case, loses necessity/reasoning fidelity but keeps the category name
    (or a string()-ified placeholder) so one malformed item can't take down
    the whole mission."""
    if isinstance(item, dict) and "category" in item:
        return item
    if isinstance(item, str):
        try:
            parsed = _parse_json_maybe_trailing_garbage(item)
        except (json.JSONDecodeError, ValueError):
            parsed = None
        if isinstance(parsed, dict) and "category" in parsed:
            return parsed
        # Either parsing failed, or it decoded to something that still isn't a
        # proper requirement object (e.g. a bare JSON string literal one level
        # too shallow) — treat the original string itself as the category name.
        return {"category": item, "necessity": "required", "reasoning": _RECOVERED_REASONING}
    return {"category": str(item), "necessity": "required", "reasoning": _RECOVERED_REASONING}


def _coerce_requirements(raw: dict) -> dict:
    """Defensive parsing: observed in practice, non-deterministically, at least
    THREE distinct ways forcing a tool_choice fails to actually guarantee the
    declared schema shape for a nested array-of-objects field:
      1. the whole `requirements` array comes back as one JSON-encoded string
         (occasionally with trailing garbage after the array closes),
      2. the array itself is native, but individual *elements* inside it are
         each JSON-encoded strings instead of objects, and
      3. individual elements are bare category-name strings with no JSON
         structure at all, discarding necessity/reasoning entirely.
    All three, left unhandled, corrupt downstream processing silently (Python
    iterates a string character-by-character; `item["category"]` on a string
    raises TypeError). `structured_output_anomaly` is surfaced so the benchmark
    run can measure how often this happens rather than hiding it — see
    docs/experiment-log.md's Experiment 2B section, which also notes the fix
    this points to for anyone building on this: a flatter schema (array of
    plain category strings, reasoning requested separately) rather than a
    nested array-of-objects, which this model handled unreliably across
    dozens of real calls in this benchmark."""
    requirements = raw.get("requirements", [])
    anomaly = False

    if isinstance(requirements, str):
        anomaly = True
        try:
            requirements = _parse_json_maybe_trailing_garbage(requirements)
        except (json.JSONDecodeError, ValueError):
            requirements = []

    if not isinstance(requirements, list):
        anomaly = True
        requirements = []

    coerced_items = []
    for item in requirements:
        if isinstance(item, dict) and "category" in item:
            coerced_items.append(item)
        else:
            anomaly = True
            coerced_items.append(_coerce_requirement_item(item))
    requirements = coerced_items

    return {
        "requirements": requirements,
        "summary_reasoning": raw.get("summary_reasoning", ""),
        "structured_output_anomaly": anomaly,
    }


def llm_propose_purchase_intent(
    *,
    mission_text: str,
    category: str,
    necessity: str,
    remaining_budget_usd: str,
    max_transaction_usd: str,
    candidates: list[dict],
    economic_framing: bool = False,
    memory_block: str | None = None,
    capture_usage: bool = False,
) -> dict:
    """Stage 3 (purchase-intent proposal). Returns {"action": "buy"|"skip", "provider": str|None,
    "reasoning": str}. This is a PROPOSAL ONLY — the caller must still run the chosen
    candidate's price through MissionBudget.can_spend() before any purchase executes.

    `economic_framing=False` reproduces Experiment 2B exactly; `True` is Experiment 2C.
    `memory_block=None` (the default) reproduces both exactly — Experiment 2D's only
    addition to this call."""
    candidate_lines = "\n".join(
        f"- provider={c['provider']}, price=${c['price_usd']}, "
        f"self_reported_quality={c['quality_score_self_reported']}/5, description={c['description']}"
        for c in candidates
    )
    prompt = (
        f"Mission: {mission_text}\n\n"
        f"You previously identified '{category}' as a {necessity} information need for this "
        f"mission. Remaining mission budget: ${remaining_budget_usd}. Maximum allowed for a "
        f"single purchase: ${max_transaction_usd}.\n\n"
        f"Real candidate providers for '{category}':\n{candidate_lines}\n\n"
        "Call propose_purchase_intent to either buy from the best candidate for this mission's "
        "actual needs (balancing price, quality, and how the mission was framed — e.g. cost "
        "sensitivity vs. confidence/accuracy priority), or skip if none is worth the price given "
        "the mission and remaining budget. You do not have final spending authority; a "
        "deterministic policy check still approves or denies this."
    )
    # Experiment 2D: same additive rule as llm_propose_requirements — omitted by
    # default, so every pre-2D caller (2B, 2C, Experiment 3/4) is unaffected.
    if memory_block:
        prompt = f"{prompt}\n\n{memory_block}"

    kwargs = {}
    if economic_framing:
        kwargs["system"] = ECONOMIC_SYSTEM_INSTRUCTION
    t0 = time.perf_counter()
    response = _create_with_retry(
        _client(),
        model=ANTHROPIC_MODEL,
        max_tokens=512,
        tools=[_PURCHASE_INTENT_TOOL],
        tool_choice={"type": "tool", "name": "propose_purchase_intent"},
        messages=[{"role": "user", "content": prompt}],
        **kwargs,
    )
    latency_ms = (time.perf_counter() - t0) * 1000
    tool_use = next(b for b in response.content if b.type == "tool_use")
    result = dict(tool_use.input)
    if capture_usage:
        result.update(_usage_metadata(response, latency_ms))
    return result
