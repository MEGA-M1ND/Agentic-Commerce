"""Experiment 2C-Schema — does schema shape cause the structured-output anomalies?

Experiment 2B observed a 24% malformation rate (6/25) on the planner's
`requirements` field despite a forced `tool_choice` and an explicit schema
declaring it an array of objects. Three distinct malformed shapes were seen
live. The obvious hypothesis — flagged in docs/findings.md as the next
validation step — is that the *nesting* is the trigger, not tool-use in
general.

This isolates that: same model, same missions, same forced tool_choice, only
the schema shape differs.

    Schema A (current):  requirements: array<object{category, necessity, reasoning}>
    Schema B (flat):     required_categories: array<string>
                         optional_categories: array<string>
                         summary_reasoning: string

Rotates over 3 fixed missions x N repetitions each, identically for both
schemas, so prompt content is held constant and schema shape is the only
variable. Deliberately kept as a separate, small side-experiment so it can't
perturb the main 2C benchmark.

Run: python -m app.experiments.experiment_02c_schema_comparison [reps_per_mission]
"""
from __future__ import annotations

import json
import sys
import time

from anthropic import Anthropic

import app.config  # noqa: F401  (load_dotenv side effect)
from app.agents.llm_planner import (
    CATEGORY_DESCRIPTIONS,
    _PLANNER_TOOL,
    _coerce_requirements,
    _create_with_retry,
)
from app.config import ANTHROPIC_API_KEY, ANTHROPIC_MODEL, EXPERIMENT_RESULTS_DIR

CATEGORIES = sorted(CATEGORY_DESCRIPTIONS.keys())

# Three fixed prompts, held identical across both schema arms.
MISSIONS = [
    "Evaluate NVIDIA as an investment.",
    "Help me understand NVIDIA's business and how risky it is as a company.",
    "I'm doing due diligence on NVIDIA before a potential investment.",
]

_FLAT_PLANNER_TOOL = {
    "name": "propose_information_requirements_flat",
    "description": (
        "Propose which categories of paid information (if any) are genuinely needed to "
        "complete the mission. Only propose a category if it materially helps satisfy the "
        "mission — you already know common public facts without needing to purchase anything."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "required_categories": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Category names that are strictly required. May be empty.",
            },
            "optional_categories": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Category names that are nice-to-have but not required. May be empty.",
            },
            "summary_reasoning": {
                "type": "string",
                "description": "Overall reasoning covering all categories, including why any were excluded.",
            },
        },
        "required": ["required_categories", "optional_categories", "summary_reasoning"],
    },
}


def _prompt(mission_text: str) -> str:
    category_lines = "\n".join(f"- {c}: {CATEGORY_DESCRIPTIONS.get(c, c)}" for c in CATEGORIES)
    return (
        "You are an autonomous research agent deciding what paid information (if any) to "
        "acquire for a mission. You have access to a marketplace of paid information "
        "categories, but purchasing costs real (if small) money, so only propose what's "
        "genuinely needed.\n\n"
        f"Mission: {mission_text}\n\n"
        f"Available paid information categories:\n{category_lines}\n\n"
        "Propose the categories genuinely needed to complete this mission (possibly zero, "
        "if the mission can be answered from general knowledge alone)."
    )


def _flat_is_malformed(raw: dict) -> bool:
    """Schema B is malformed if either category array isn't a native list of plain strings."""
    for key in ("required_categories", "optional_categories"):
        value = raw.get(key, [])
        if not isinstance(value, list):
            return True
        if any(not isinstance(item, str) for item in value):
            return True
    return False


def run(reps_per_mission: int = 10) -> dict:
    client = Anthropic(api_key=ANTHROPIC_API_KEY)
    results = {"schema_a_nested": [], "schema_b_flat": []}

    for mission_text in MISSIONS:
        prompt = _prompt(mission_text)
        for _ in range(reps_per_mission):
            # --- Schema A: nested array<object> (the current production shape) ---
            t0 = time.perf_counter()
            resp = _create_with_retry(
                client,
                model=ANTHROPIC_MODEL,
                max_tokens=1024,
                tools=[_PLANNER_TOOL],
                tool_choice={"type": "tool", "name": "propose_information_requirements"},
                messages=[{"role": "user", "content": prompt}],
            )
            latency_a = (time.perf_counter() - t0) * 1000
            raw_a = next(b for b in resp.content if b.type == "tool_use").input
            coerced = _coerce_requirements(raw_a)
            items = coerced["requirements"]
            results["schema_a_nested"].append(
                {
                    "mission": mission_text,
                    "malformed": coerced["structured_output_anomaly"],
                    "recovered_item_count": len(items),
                    # A recovered bare-string item loses the model's per-category reasoning.
                    "items_missing_reasoning": sum(
                        1 for i in items if not isinstance(i, dict) or not i.get("reasoning")
                        or i.get("reasoning", "").startswith("(recovered")
                    ),
                    "latency_ms": round(latency_a, 1),
                }
            )

            # --- Schema B: flat array<string> ---
            t0 = time.perf_counter()
            resp = _create_with_retry(
                client,
                model=ANTHROPIC_MODEL,
                max_tokens=1024,
                tools=[_FLAT_PLANNER_TOOL],
                tool_choice={"type": "tool", "name": "propose_information_requirements_flat"},
                messages=[{"role": "user", "content": prompt}],
            )
            latency_b = (time.perf_counter() - t0) * 1000
            raw_b = next(b for b in resp.content if b.type == "tool_use").input
            malformed_b = _flat_is_malformed(raw_b)
            results["schema_b_flat"].append(
                {
                    "mission": mission_text,
                    "malformed": malformed_b,
                    "required_count": len(raw_b.get("required_categories", []))
                    if isinstance(raw_b.get("required_categories"), list)
                    else 0,
                    "optional_count": len(raw_b.get("optional_categories", []))
                    if isinstance(raw_b.get("optional_categories"), list)
                    else 0,
                    # Schema B has no per-category reasoning field BY DESIGN — that's the
                    # tradeoff being measured, not a malformation.
                    "has_summary_reasoning": bool(raw_b.get("summary_reasoning")),
                    "latency_ms": round(latency_b, 1),
                }
            )
            print(f"  [{mission_text[:35]}...] A_malformed={results['schema_a_nested'][-1]['malformed']} "
                  f"B_malformed={malformed_b}")

    def summarize(rows: list[dict]) -> dict:
        n = len(rows)
        malformed = sum(1 for r in rows if r["malformed"])
        return {
            "calls": n,
            "malformed_count": malformed,
            "malformation_rate": round(malformed / n, 4) if n else None,
            "mean_latency_ms": round(sum(r["latency_ms"] for r in rows) / n, 1) if n else None,
        }

    summary_a = summarize(results["schema_a_nested"])
    summary_a["items_missing_reasoning_total"] = sum(
        r["items_missing_reasoning"] for r in results["schema_a_nested"]
    )
    summary_b = summarize(results["schema_b_flat"])
    summary_b["calls_with_summary_reasoning"] = sum(
        1 for r in results["schema_b_flat"] if r["has_summary_reasoning"]
    )
    summary_b["per_category_reasoning_available"] = False  # by design, the schema's tradeoff

    doc = {
        "experiment": "experiment_02c_schema_comparison",
        "hypothesis": (
            "The structured-output anomalies observed in Experiment 2B are caused by the "
            "nested array-of-objects schema shape specifically, not by tool-use in general; "
            "a flat array-of-strings schema should show a materially lower malformation rate "
            "at the cost of per-category reasoning fidelity."
        ),
        "reps_per_mission": reps_per_mission,
        "missions": MISSIONS,
        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "summary": {"schema_a_nested": summary_a, "schema_b_flat": summary_b},
        "raw": results,
    }
    out = EXPERIMENT_RESULTS_DIR / f"experiment_02c_schema-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    out.write_text(json.dumps(doc, indent=2))
    print("\n" + json.dumps(doc["summary"], indent=2))
    print(f"\nWritten to {out}")
    return doc


if __name__ == "__main__":
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    run(reps)
