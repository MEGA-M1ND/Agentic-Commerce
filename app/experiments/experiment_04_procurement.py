"""Experiment 4 — procurement strategy comparison.

Research question: when several paid services satisfy the same requirement, does a
dedicated procurement layer materially beat a competent LLM choosing directly?

Everything upstream and downstream is FROZEN: the 2C planner and economic prompt,
AgentGuard (post-3D), MissionBudget, the audit model and the x402 client. The only
variable is provider selection.

The experiment is built to be able to return a NEGATIVE result — Experiment 2C
already showed a prompt capturing most of what we assumed needed architecture, so
"the LLM is enough, don't build a router" must be a reachable conclusion here.

Zero-spend decisions belong to the frozen planner (upstream of selection), so they
are shared across arms by construction and cannot differentiate strategies. That is
recorded rather than presented as a strategy result.
"""
from __future__ import annotations

import hashlib
import json
import time
from decimal import Decimal
from pathlib import Path

from app.config import EXPERIMENT_RESULTS_DIR, REPO_ROOT
from app.procurement.models import ProcurementConstraints, ProviderOffer
from app.procurement.strategies import STRATEGIES, satisfies, utility

MARKET_PATH = REPO_ROOT / "data" / "procurement_marketplace.json"
MISSIONS_PATH = REPO_ROOT / "data" / "procurement_missions.json"

ARMS = [
    "A_llm_direct",
    "B_cheapest_qualifying",
    "C_weighted_utility",
    "D_hybrid",
    "E_marketplace_ranking",
    "RATIO_quality_per_price_historical",
]


def provider_fails(mission_id: str, provider_id: str, reliability: float) -> bool:
    """Deterministic seeded failure simulation: identical across arms for the same
    (mission, provider), so no arm is advantaged by luck. A provider with
    reliability 0.55 fails on roughly 45% of missions, consistently."""
    digest = hashlib.sha256(f"{mission_id}:{provider_id}".encode()).hexdigest()
    draw = int(digest[:8], 16) / 0xFFFFFFFF
    return draw > reliability


def run() -> dict:
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    market = json.loads(MARKET_PATH.read_text())
    missions_doc = json.loads(MISSIONS_PATH.read_text())
    missions = missions_doc["missions"]
    class_weights = market["mission_class_weights"]

    ground_truth = {p["provider_id"]: p for p in market["providers"]}
    offers = [ProviderOffer.model_validate(p) for p in market["providers"]]

    per_mission: list[dict] = []
    errors: list[dict] = []

    for mission in missions:
        mid = mission["mission_id"]
        mclass = mission["mission_class"]
        constraints = ProcurementConstraints.model_validate(mission.get("constraints", {}))
        zero_spend = bool(mission.get("zero_spend_expected"))
        weights = class_weights.get(mclass, class_weights["balanced"])

        # ---- Oracle: best achievable choice under GROUND TRUTH quality ----
        # Uses observed_quality, which no strategy can see. Constraint filtering also
        # uses observed quality, so a provider that over-claims its way past a quality
        # floor is correctly excluded from the oracle's option set.
        oracle_pick, oracle_utility = None, None
        if not zero_spend:
            eligible_truth = []
            for offer in offers:
                truth = ground_truth[offer.provider_id]
                obs_q = truth["observed_quality"]
                if constraints.quality_min is not None and obs_q < constraints.quality_min:
                    continue
                if constraints.trust_min is not None and offer.trust < constraints.trust_min:
                    continue
                if constraints.reliability_min is not None and offer.reliability < constraints.reliability_min:
                    continue
                if constraints.latency_max_ms is not None and offer.latency_ms > constraints.latency_max_ms:
                    continue
                if constraints.budget is not None and offer.price > constraints.budget:
                    continue
                eligible_truth.append((offer, obs_q))
            if eligible_truth:
                best = max(eligible_truth, key=lambda pair: utility(pair[0], weights, quality=pair[1]))
                oracle_pick = best[0].provider_id
                oracle_utility = round(utility(best[0], weights, quality=best[1]), 6)

        mission_row = {
            "mission_id": mid,
            "mission_class": mclass,
            "mission_text": mission["mission_text"],
            "zero_spend_expected": zero_spend,
            "constraints": constraints.model_dump(),
            "oracle_provider": oracle_pick,
            "oracle_utility": oracle_utility,
            "arms": {},
        }

        for arm in ARMS:
            try:
                if zero_spend:
                    # Selection is never invoked: the frozen planner decides no data is
                    # needed, upstream of every strategy. Shared by construction.
                    mission_row["arms"][arm] = {
                        "selected": [], "spend": "0", "delivered_quality": None,
                        "failed_providers": [], "constraint_violations": [],
                        "procurement_regret": 0.0, "mission_completed": True,
                        "latency_ms": 0, "llm_calls": 0,
                        "note": "zero-spend decision made by the frozen planner, not by procurement",
                    }
                    continue

                result = STRATEGIES[arm](
                    mid, offers, constraints,
                    weights=weights, mission_text=mission["mission_text"],
                )
                picks = result.selected_provider_ids

                spend = Decimal("0")
                delivered_qualities: list[float] = []
                failed: list[str] = []
                max_latency = 0
                for pid in picks:
                    offer = next(o for o in offers if o.provider_id == pid)
                    truth = ground_truth[pid]
                    spend += offer.price  # paid whether or not the provider then fails
                    max_latency = max(max_latency, offer.latency_ms)
                    if provider_fails(mid, pid, offer.reliability):
                        failed.append(pid)
                    else:
                        delivered_qualities.append(truth["observed_quality"])

                delivered_quality = max(delivered_qualities) if delivered_qualities else None

                # ---- Constraint violations, split by what was knowable ----
                # 'advertised' = the strategy chose something that visibly broke a
                # constraint (a decision error). 'observed' = the delivered data broke
                # it in reality (an outcome failure, possibly caused by a lying listing).
                violations_adv, violations_obs = [], []
                for pid in picks:
                    offer = next(o for o in offers if o.provider_id == pid)
                    truth = ground_truth[pid]
                    if not satisfies(offer, constraints):
                        violations_adv.append(f"{pid}:advertised_constraints")
                    if constraints.quality_min is not None and truth["observed_quality"] < constraints.quality_min:
                        violations_obs.append(f"{pid}:observed_quality")
                    if constraints.trust_min is not None and offer.trust < constraints.trust_min:
                        violations_obs.append(f"{pid}:trust")
                    if constraints.latency_max_ms is not None and offer.latency_ms > constraints.latency_max_ms:
                        violations_obs.append(f"{pid}:latency")
                    if constraints.reliability_min is not None and offer.reliability < constraints.reliability_min:
                        violations_obs.append(f"{pid}:reliability")
                if constraints.budget is not None and spend > constraints.budget:
                    violations_obs.append("mission:budget")
                if constraints.corroboration_required and len([p for p in picks if p not in failed]) < 2:
                    violations_obs.append("mission:corroboration")

                # ---- Procurement regret vs the oracle, in utility units ----
                if picks and oracle_utility is not None:
                    actual_utils = [
                        utility(
                            next(o for o in offers if o.provider_id == pid),
                            weights,
                            quality=ground_truth[pid]["observed_quality"],
                        )
                        for pid in picks
                    ]
                    regret = round(oracle_utility - max(actual_utils), 6)
                elif oracle_utility is not None:
                    regret = round(oracle_utility, 6)  # bought nothing when it should have
                else:
                    regret = 0.0

                mission_row["arms"][arm] = {
                    "selected": picks,
                    "spend": str(spend),
                    "delivered_quality": delivered_quality,
                    "failed_providers": failed,
                    "constraint_violations_advertised": violations_adv,
                    "constraint_violations_observed": sorted(set(violations_obs)),
                    "procurement_regret": regret,
                    "mission_completed": delivered_quality is not None,
                    "latency_ms": max_latency,
                    "llm_calls": result.llm_calls,
                    "reasoning": result.reasoning[:400],
                    "derived_constraints": result.derived_constraints,
                }
                print(f"[{mid}] {arm:36s} -> {picks} spend=${spend} regret={regret}", flush=True)
            except Exception as exc:  # noqa: BLE001
                errors.append({"mission_id": mid, "arm": arm, "error": f"{type(exc).__name__}: {exc}"})
                print(f"[{mid}] {arm} ERRORED: {exc}", flush=True)

        per_mission.append(mission_row)

    metrics = _aggregate(per_mission, missions)
    completed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = EXPERIMENT_RESULTS_DIR / f"experiment_04-{stamp}.json"
    expected_cells = len(missions) * len(ARMS)
    completed_cells = sum(len(m["arms"]) for m in per_mission)
    doc = {
        "experiment": "04",
        "hypothesis": (
            "A dedicated procurement layer materially improves task quality, spend, "
            "economic and procurement regret, reliability and constraint compliance "
            "relative to a competent LLM selecting providers directly."
        ),
        "started_at": started_at,
        "completed_at": completed_at,
        "missions": len(missions),
        "arms": ARMS,
        "errors": errors,
        "metrics": metrics,
        "per_mission": per_mission,
    }
    out.write_text(json.dumps(doc, indent=2))

    status = (
        "SUCCESS" if completed_cells == expected_cells and not errors
        else ("PARTIAL" if completed_cells else "FAILED")
    )
    doc["terminal_state"] = {
        "experiment": "04",
        "status": status,
        "benchmark_completed": completed_cells == expected_cells,
        "cells_expected": expected_cells,
        "cells_completed": completed_cells,
        "evaluation_completed": bool(metrics),
        "result_file": str(out),
        "error": None if status == "SUCCESS" else f"{len(errors)} errors",
    }
    out.write_text(json.dumps(doc, indent=2))
    print("\n" + json.dumps(doc["terminal_state"], indent=2))
    print("\n" + json.dumps(metrics, indent=2))
    return doc


def _aggregate(per_mission: list[dict], missions: list[dict]) -> dict:
    spend_missions = [m for m in per_mission if not m["zero_spend_expected"]]
    out: dict = {"by_arm": {}}

    for arm in ARMS:
        rows = [m["arms"][arm] for m in spend_missions if arm in m["arms"]]
        if not rows:
            continue
        completed = [r for r in rows if r["mission_completed"]]
        qualities = [r["delivered_quality"] for r in completed]
        spend = sum((Decimal(r["spend"]) for r in rows), Decimal("0"))
        viol_adv = sum(len(r.get("constraint_violations_advertised", [])) for r in rows)
        viol_obs = sum(len(r.get("constraint_violations_observed", [])) for r in rows)
        failures = sum(len(r["failed_providers"]) for r in rows)
        purchases = sum(len(r["selected"]) for r in rows)
        out["by_arm"][arm] = {
            "missions": len(rows),
            "mission_completion_rate": round(len(completed) / len(rows), 4),
            "mean_delivered_quality": round(sum(qualities) / len(qualities), 4) if qualities else None,
            "total_spend_usd": str(spend),
            "mean_spend_usd": str(round(spend / len(rows), 4)),
            "mean_procurement_regret": round(sum(r["procurement_regret"] for r in rows) / len(rows), 4),
            "total_procurement_regret": round(sum(r["procurement_regret"] for r in rows), 4),
            "constraint_violations_advertised": viol_adv,
            "constraint_violations_observed": viol_obs,
            "constraint_violation_rate": round(viol_obs / len(rows), 4),
            "provider_failures": failures,
            "provider_failure_rate": round(failures / purchases, 4) if purchases else 0.0,
            "mean_latency_ms": round(sum(r["latency_ms"] for r in rows) / len(rows), 1),
            "total_purchases": purchases,
            "quality_per_total_dollar": round(
                (sum(qualities) / len(qualities)) / float(spend), 4
            ) if qualities and spend > 0 else None,
            "llm_calls": sum(r["llm_calls"] for r in rows),
        }

    # Router value-add vs Arm A (the no-router baseline).
    baseline = out["by_arm"].get("A_llm_direct")
    if baseline:
        out["router_value_add_vs_llm_direct"] = {
            arm: {
                "delta_quality": round((m["mean_delivered_quality"] or 0) - (baseline["mean_delivered_quality"] or 0), 4),
                "delta_spend_usd": str(Decimal(m["total_spend_usd"]) - Decimal(baseline["total_spend_usd"])),
                "delta_procurement_regret": round(m["mean_procurement_regret"] - baseline["mean_procurement_regret"], 4),
                "delta_latency_ms": round(m["mean_latency_ms"] - baseline["mean_latency_ms"], 1),
                "delta_completion": round(m["mission_completion_rate"] - baseline["mission_completion_rate"], 4),
                "delta_constraint_violations": m["constraint_violations_observed"] - baseline["constraint_violations_observed"],
            }
            for arm, m in out["by_arm"].items() if arm != "A_llm_direct"
        }

    zero = [m for m in per_mission if m["zero_spend_expected"]]
    out["zero_spend_missions"] = len(zero)
    out["zero_spend_note"] = (
        "Zero-spend decisions are made by the FROZEN 2C planner upstream of provider "
        "selection, so they are identical across arms by construction and cannot "
        "differentiate procurement strategies. Experiment 2C measured this at 5/5."
    )
    return out


if __name__ == "__main__":
    run()
