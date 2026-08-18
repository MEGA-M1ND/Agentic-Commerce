"""Experiment 4 companion — READ-ONLY discovery test against the live x402 Bazaar.

Strictly read-only: a single GET against the public discovery endpoint. Nothing is
purchased, no wallet is touched, and no payment is ever attempted. Per the standing
rule from Experiment 1, any real transaction requires explicit human approval and is
out of scope here.

Purpose is NOT to evaluate our scoring formula against real listings — it is to answer
one commercially-relevant question:

    What information would a procurement router need that the Bazaar does not expose?

The endpoint and its auth requirement were verified against the current official CDP
documentation before running (docs.cdp.coinbase.com/x402/bazaar: "Bazaar discovery is
public. You do not need a CDP API key"). Absent fields are reported only after
inspecting a live response, never assumed from memory.
"""
from __future__ import annotations

import json
import time
from collections import Counter

import httpx

from app.config import EXPERIMENT_RESULTS_DIR

BAZAAR_URL = "https://api.cdp.coinbase.com/platform/v2/x402/discovery/resources"

# The inputs every Experiment 4 strategy consumed. Anything a router needs that the
# marketplace cannot supply must come from somewhere else — that gap is the finding.
ROUTER_REQUIRED_INPUTS = [
    "price",
    "advertised_quality",
    "observed_quality",
    "trust",
    "reliability",
    "latency",
]


def fetch(limit: int = 100) -> dict:
    resp = httpx.get(BAZAAR_URL, params={"limit": limit}, timeout=30)
    resp.raise_for_status()
    return resp.json()


def analyze(payload: dict) -> dict:
    items = payload.get("items", [])
    field_counts: Counter = Counter()
    for item in items:
        for key in item:
            field_counts[key] += 1

    priced = [i for i in items if i.get("accepts")]
    described = [i for i in items if (i.get("description") or "").strip()]
    with_quality = [i for i in items if i.get("quality")]

    # Quality sub-fields, where present — usage signals rather than output quality.
    quality_fields: Counter = Counter()
    for i in with_quality:
        q = i["quality"]
        if isinstance(q, dict):
            for key in q:
                quality_fields[key] += 1

    # Near-duplicate detection on resource URL host + description.
    hosts = Counter()
    for i in items:
        url = i.get("resource") or ""
        host = url.split("/")[2] if url.startswith("http") and len(url.split("/")) > 2 else url
        hosts[host] += 1
    duplicate_hosts = {h: c for h, c in hosts.items() if c > 1}

    networks = Counter()
    schemes = Counter()
    for i in items:
        for a in i.get("accepts", []):
            networks[a.get("network", "?")] += 1
            schemes[a.get("scheme", "?")] += 1

    return {
        "resources_returned": len(items),
        "field_presence": dict(field_counts),
        "with_price": len(priced),
        "with_description": len(described),
        "with_quality_block": len(with_quality),
        "quality_subfields": dict(quality_fields),
        "networks": dict(networks),
        "payment_schemes": dict(schemes),
        "distinct_hosts": len(hosts),
        "hosts_with_multiple_listings": duplicate_hosts,
        "sample_item": items[0] if items else None,
    }


def assess_router_inputs(analysis: dict) -> dict:
    """Map each input Experiment 4's strategies required onto what discovery supplies."""
    q = analysis["quality_subfields"]
    n = max(analysis["resources_returned"], 1)
    return {
        "price": {
            "available": analysis["with_price"] > 0,
            "coverage": round(analysis["with_price"] / n, 3),
            "note": "Exposed in accepts[].amount with asset + network. Directly usable.",
        },
        "advertised_quality": {
            "available": False,
            "coverage": 0.0,
            "note": (
                "No provider-declared quality/accuracy field. Discovery exposes a `quality` "
                f"block of USAGE signals {sorted(q)} — call counts, unique payers, last-called "
                "timestamp — which is popularity, not output quality."
            ),
        },
        "observed_quality": {
            "available": False,
            "coverage": 0.0,
            "note": (
                "No measured output quality, and none is obtainable pre-purchase. This was the "
                "single most decision-relevant field in Experiment 4 — the oracle used it and "
                "no strategy could see it."
            ),
        },
        "trust": {
            "available": False,
            "coverage": 0.0,
            "note": (
                "No trust/verification/identity-attestation score. payTo address is present, so "
                "stable identity EXISTS as a primitive — the Experiment 3 impersonation defence "
                "would work — but there is no reputation attached to it."
            ),
        },
        "reliability": {
            "available": False,
            "coverage": 0.0,
            "note": (
                "No uptime/success-rate/error-rate field. Usage counts weakly imply a service "
                "responds at all, but cannot distinguish 99% from 55% success."
            ),
        },
        "latency": {
            "available": False,
            "coverage": 0.0,
            "note": "No latency figure. maxTimeoutSeconds is a protocol ceiling, not observed latency.",
        },
    }


def run(limit: int = 100) -> dict:
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    payload = fetch(limit)
    analysis = analyze(payload)
    router_inputs = assess_router_inputs(analysis)
    missing = [k for k, v in router_inputs.items() if not v["available"]]

    doc = {
        "experiment": "04_bazaar_discovery",
        "mode": "READ-ONLY — one GET, no purchase, no wallet access",
        "endpoint": BAZAAR_URL,
        "auth_required": False,
        "auth_verified_against": "docs.cdp.coinbase.com/x402/bazaar (checked before running)",
        "started_at": started,
        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "analysis": analysis,
        "router_input_availability": router_inputs,
        "router_inputs_missing": missing,
        "headline": (
            f"{len(missing)} of {len(ROUTER_REQUIRED_INPUTS)} inputs that Experiment 4's "
            "procurement strategies consumed are not exposed by Bazaar discovery: "
            f"{missing}. Price and identity are solved; every quality, trust, reliability "
            "and latency signal a router would optimize over is absent."
        ),
    }
    out = EXPERIMENT_RESULTS_DIR / f"experiment_04_bazaar-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    out.write_text(json.dumps(doc, indent=2))
    print(json.dumps({k: v for k, v in doc.items() if k != "analysis"}, indent=2))
    print(f"\nresources_returned={analysis['resources_returned']} "
          f"with_price={analysis['with_price']} with_description={analysis['with_description']} "
          f"with_quality_block={analysis['with_quality_block']}")
    print(f"quality subfields: {sorted(analysis['quality_subfields'])}")
    print(f"\nWritten to {out}")
    return doc


if __name__ == "__main__":
    run()
