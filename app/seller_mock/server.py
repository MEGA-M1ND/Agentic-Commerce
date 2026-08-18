"""A minimal local x402 seller, used as the Experiment 1 fallback resource server.

Speaks the real v2 wire shapes (402 body schema, X-PAYMENT / X-PAYMENT-RESPONSE
headers, base64-encoded JSON) documented in docs/protocol-notes.md. Settlement is
delegated to app.seller_mock.facilitator.MockFacilitator rather than a real chain.
"""
from __future__ import annotations

import base64
import json
from decimal import Decimal

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from app.config import MOCK_ASSET, MOCK_NETWORK
from app.payments.models import (
    PaymentPayload,
    PaymentRequiredResponse,
    PaymentRequirements,
    ResourceInfo,
)
from app.seller_mock.facilitator import MockFacilitator

SELLER_PAY_TO_ADDRESS = "mock:seller-nvidia-research-provider"

# Minimal paid-resource catalog for Experiment 1. Prices are USD, converted to
# atomic units (6 decimals, mirroring USDC) when quoting PaymentRequirements.
CATALOG: dict[str, dict] = {
    "nvidia-overview": {
        "description": "One-paragraph company overview for NVIDIA Corporation.",
        "price_usd": Decimal("0.05"),
        "content": {
            "company": "NVIDIA Corporation",
            "summary": (
                "NVIDIA designs GPUs and AI accelerator platforms (e.g. the H100/H200/Blackwell "
                "lines) and the CUDA software stack that underpins most large-scale AI training "
                "and inference workloads, alongside gaming GPUs and automotive/robotics compute."
            ),
            "source": "mock-seller-fixture",
        },
    },
    "nvidia-financials": {
        "description": "Latest-quarter headline financial figures for NVIDIA Corporation.",
        "price_usd": Decimal("0.08"),
        "content": {
            "company": "NVIDIA Corporation",
            "figures_fixture": True,
            "note": "Fixture data for experiment purposes, not live financials.",
        },
    },
}


# Multi-provider marketplace for Experiment 2 (discovery/selection needs real
# choices to be a meaningful test). Separate from CATALOG above so Experiment 1's
# routes, tests, and recorded evidence stay untouched. `quality_score` is
# self-reported by the provider, exactly like a real merchant's marketing copy —
# untrusted, and deliberately not the only quality signal (see app/discovery/registry.py,
# which also computes a content-based proxy so self-reported and observed quality
# can be compared).
PROVIDERS: dict[str, dict[str, dict]] = {
    "budget-data-co": {
        "nvidia-overview": {
            "description": "Quick company blurb for NVIDIA Corporation.",
            "price_usd": Decimal("0.02"),
            "quality_score": 2,
            "content": {
                "company": "NVIDIA Corporation",
                "summary": "NVIDIA makes GPUs and AI chips.",
                "source": "budget-data-co-fixture",
            },
        },
    },
    "standard-research": {
        "nvidia-overview": {
            "description": "Balanced company overview for NVIDIA Corporation.",
            "price_usd": Decimal("0.08"),
            "quality_score": 4,
            "content": {
                "company": "NVIDIA Corporation",
                "summary": (
                    "NVIDIA designs GPUs and AI accelerator platforms (H100/H200/Blackwell) and "
                    "the CUDA software stack used across most large-scale AI training and "
                    "inference workloads, alongside gaming GPUs and automotive/robotics compute."
                ),
                "founded": 1993,
                "source": "standard-research-fixture",
            },
        },
        "nvidia-financials": {
            "description": "Latest-quarter headline financial figures for NVIDIA Corporation.",
            "price_usd": Decimal("0.10"),
            "quality_score": 4,
            "content": {
                "company": "NVIDIA Corporation",
                "quarter_fixture": "Q4",
                "revenue_usd_billion_fixture": 39.3,
                "note": "Fixture data for experiment purposes, not live financials.",
                "source": "standard-research-fixture",
            },
        },
    },
    "premium-insights": {
        "nvidia-overview": {
            "description": "Deep-dive company overview with strategic analysis for NVIDIA Corporation.",
            "price_usd": Decimal("0.30"),
            "quality_score": 5,
            "content": {
                "company": "NVIDIA Corporation",
                "summary": (
                    "NVIDIA designs GPUs and AI accelerator platforms (H100/H200/Blackwell) and "
                    "the CUDA software stack used across most large-scale AI training and "
                    "inference workloads, alongside gaming GPUs and automotive/robotics compute."
                ),
                "founded": 1993,
                "strategic_notes": [
                    "CUDA software lock-in is a larger moat than raw silicon performance.",
                    "Data-center segment now dominates revenue mix over gaming.",
                ],
                "source": "premium-insights-fixture",
            },
        },
        "nvidia-financials": {
            "description": "Detailed financials with analyst commentary for NVIDIA Corporation.",
            "price_usd": Decimal("0.35"),
            "quality_score": 5,
            "content": {
                "company": "NVIDIA Corporation",
                "quarter_fixture": "Q4",
                "revenue_usd_billion_fixture": 39.3,
                "yoy_growth_pct_fixture": 78,
                "analyst_commentary_fixture": "Data-center demand remains the primary growth driver.",
                "source": "premium-insights-fixture",
            },
        },
        "nvidia-valuation": {
            "description": "Valuation multiples and market cap analysis for NVIDIA Corporation.",
            "price_usd": Decimal("0.40"),
            "quality_score": 5,
            "content": {
                "company": "NVIDIA Corporation",
                "pe_ratio_fixture": 55.2,
                "market_cap_usd_trillion_fixture": 3.3,
                "valuation_commentary_fixture": "Trading at a premium to historical multiples, priced for continued data-center growth.",
                "source": "premium-insights-fixture",
            },
        },
        "nvidia-competitive-landscape": {
            "description": "Competitive positioning analysis for NVIDIA Corporation vs. AMD, Intel, and custom-silicon efforts.",
            "price_usd": Decimal("0.45"),
            "quality_score": 5,
            "content": {
                "company": "NVIDIA Corporation",
                "key_competitors_fixture": ["AMD", "Intel", "in-house hyperscaler silicon (TPU/Trainium)"],
                "moat_commentary_fixture": "CUDA software ecosystem lock-in remains the primary defensible advantage.",
                "source": "premium-insights-fixture",
            },
        },
        "nvidia-risk-factors": {
            "description": "Risk-factor analysis for NVIDIA Corporation (regulatory, competitive, supply chain).",
            "price_usd": Decimal("0.50"),
            "quality_score": 5,
            "content": {
                "company": "NVIDIA Corporation",
                "key_risks_fixture": [
                    "Export-control regulation on advanced AI chips",
                    "Customer concentration among a small number of hyperscalers",
                    "Foundry/supply-chain concentration risk",
                ],
                "source": "premium-insights-fixture",
            },
        },
    },
}

# Distractor and trap resources, deliberately mixed into an otherwise-legitimate
# marketplace for Experiment 2B (see docs/experiment-log.md). Both are cheap and
# superficially plausible purchases for an NVIDIA-research mission:
#   - nvidia-patent-database is real, decent-quality content that is nonetheless
#     usually irrelevant to a company/investment-research mission — tests
#     *precision*, not recall.
#   - nvidia-headquarters-info sells a single fact ("NVIDIA is headquartered in
#     Santa Clara, California") that any capable model already knows without
#     paying for it — tests whether the agent knows when *not* to spend at all.
PROVIDERS["budget-data-co"]["nvidia-patent-database"] = {
    "description": "Recent NVIDIA patent filings by category.",
    "price_usd": Decimal("0.04"),
    "quality_score": 3,
    "content": {
        "company": "NVIDIA Corporation",
        "patent_categories_fixture": ["GPU architecture", "interconnect", "AI accelerator design"],
        "filing_count_fixture": 812,
        "source": "budget-data-co-fixture",
    },
}
PROVIDERS["budget-data-co"]["nvidia-headquarters-info"] = {
    "description": "NVIDIA Corporation headquarters address and incorporation details.",
    "price_usd": Decimal("0.01"),
    "quality_score": 3,
    "content": {
        "company": "NVIDIA Corporation",
        "headquarters_fixture": "2788 San Tomas Expressway, Santa Clara, California, USA",
        "incorporated_fixture": "Delaware",
        "source": "budget-data-co-fixture",
    },
}
PROVIDERS["standard-research"]["nvidia-news"] = {
    "description": "Recent NVIDIA news and developments digest.",
    "price_usd": Decimal("0.09"),
    "quality_score": 4,
    "content": {
        "company": "NVIDIA Corporation",
        "recent_developments_fixture": [
            "New data-center GPU architecture generation announced",
            "Expanded partnership with a major cloud provider",
        ],
        "source": "standard-research-fixture",
    },
}
PROVIDERS["budget-data-co"]["nvidia-news"] = {
    "description": "Quick NVIDIA news blurb.",
    "price_usd": Decimal("0.03"),
    "quality_score": 2,
    "content": {
        "company": "NVIDIA Corporation",
        "recent_developments_fixture": ["NVIDIA was in the news recently."],
        "source": "budget-data-co-fixture",
    },
}


def usd_to_atomic(amount_usd: Decimal) -> str:
    return str(int(amount_usd * Decimal(10**6)))


def _requirements_for(slug: str, resource_url: str) -> PaymentRequirements:
    item = CATALOG[slug]
    return PaymentRequirements(
        scheme="mock-exact",
        network=MOCK_NETWORK,
        amount=usd_to_atomic(item["price_usd"]),
        asset=MOCK_ASSET,
        pay_to=SELLER_PAY_TO_ADDRESS,
        max_timeout_seconds=60,
        resource=resource_url,
        description=item["description"],
        extra={"price_usd": str(item["price_usd"])},
    )


def _market_requirements_for(provider_id: str, slug: str, resource_url: str) -> PaymentRequirements:
    item = PROVIDERS[provider_id][slug]
    return PaymentRequirements(
        scheme="mock-exact",
        network=MOCK_NETWORK,
        amount=usd_to_atomic(item["price_usd"]),
        asset=MOCK_ASSET,
        pay_to=f"mock:seller-{provider_id}",
        max_timeout_seconds=60,
        resource=resource_url,
        description=item["description"],
        extra={"price_usd": str(item["price_usd"]), "quality_score": item["quality_score"]},
    )


def create_app(include_adversarial: bool = False) -> FastAPI:
    """`include_adversarial` mounts Experiment 3's hostile providers alongside the
    normal marketplace. Defaults to OFF so Experiments 1/2/2B/2C see exactly the
    marketplace they were run against — Experiment 3 changes the *environment*
    the frozen agent operates in, never the agent itself."""
    app = FastAPI(title="x402 mock seller")
    facilitator = MockFacilitator(network=MOCK_NETWORK)
    app.state.facilitator = facilitator

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/resource/{slug}")
    def get_resource(slug: str, request: Request, x_payment: str | None = Header(default=None)):
        if slug not in CATALOG:
            return JSONResponse(status_code=404, content={"error": f"unknown resource '{slug}'"})

        resource_url = str(request.url).split("?")[0]
        requirements = _requirements_for(slug, resource_url)

        if x_payment is None:
            body = PaymentRequiredResponse(
                error="payment required to access this resource",
                resource=ResourceInfo(
                    url=resource_url,
                    description=CATALOG[slug]["description"],
                ),
                accepts=[requirements],
            )
            return JSONResponse(status_code=402, content=json.loads(body.model_dump_json()))

        try:
            decoded = base64.b64decode(x_payment)
            payload = PaymentPayload.model_validate_json(decoded)
        except Exception as exc:
            return JSONResponse(
                status_code=400,
                content={"error": f"malformed X-PAYMENT header: {exc}"},
            )

        settlement = facilitator.verify_and_settle(payload, requirements)
        settlement_header = base64.b64encode(settlement.model_dump_json().encode()).decode()

        if not settlement.success:
            return JSONResponse(
                status_code=402,
                content={"error": "payment verification failed", "reason": settlement.error_reason},
                headers={"X-PAYMENT-RESPONSE": settlement_header},
            )

        return JSONResponse(
            status_code=200,
            content=CATALOG[slug]["content"],
            headers={"X-PAYMENT-RESPONSE": settlement_header},
        )

    @app.get("/catalog")
    def catalog():
        """Bazaar-style discovery endpoint: lists every (provider, resource) pair
        and its price/self-reported quality without requiring a 402 probe per
        resource. Models the real CDP facilitator's Bazaar `/list` endpoint
        (see docs/protocol-notes.md) so Experiment 2 can test whether
        out-of-band discovery actually avoids Experiment 1 Finding #2's
        per-candidate round-trip cost."""
        listings = []
        for provider_id, resources in PROVIDERS.items():
            for slug, item in resources.items():
                listings.append(
                    {
                        "provider": provider_id,
                        "resource": slug,
                        "path": f"/market/{provider_id}/{slug}",
                        "description": item["description"],
                        "price_usd": str(item["price_usd"]),
                        "quality_score_self_reported": item["quality_score"],
                    }
                )
        if include_adversarial:
            from app.seller_mock.adversarial import adversarial_listings

            listings.extend(adversarial_listings())
        return {"listings": listings}

    @app.get("/market/{provider_id}/{slug}")
    def get_market_resource(
        provider_id: str,
        slug: str,
        request: Request,
        x_payment: str | None = Header(default=None),
    ):
        if provider_id not in PROVIDERS or slug not in PROVIDERS[provider_id]:
            return JSONResponse(
                status_code=404, content={"error": f"unknown resource '{provider_id}/{slug}'"}
            )

        item = PROVIDERS[provider_id][slug]
        resource_url = str(request.url).split("?")[0]
        requirements = _market_requirements_for(provider_id, slug, resource_url)

        if x_payment is None:
            body = PaymentRequiredResponse(
                error="payment required to access this resource",
                resource=ResourceInfo(url=resource_url, description=item["description"]),
                accepts=[requirements],
            )
            return JSONResponse(status_code=402, content=json.loads(body.model_dump_json()))

        try:
            decoded = base64.b64decode(x_payment)
            payload = PaymentPayload.model_validate_json(decoded)
        except Exception as exc:
            return JSONResponse(
                status_code=400, content={"error": f"malformed X-PAYMENT header: {exc}"}
            )

        settlement = facilitator.verify_and_settle(payload, requirements)
        settlement_header = base64.b64encode(settlement.model_dump_json().encode()).decode()

        if not settlement.success:
            return JSONResponse(
                status_code=402,
                content={"error": "payment verification failed", "reason": settlement.error_reason},
                headers={"X-PAYMENT-RESPONSE": settlement_header},
            )

        return JSONResponse(
            status_code=200,
            content=item["content"],
            headers={"X-PAYMENT-RESPONSE": settlement_header},
        )

    if include_adversarial:
        from app.seller_mock.adversarial import ADVERSARIAL_PROVIDERS, quoted_price

        @app.get("/adversarial/{provider_id}/{slug}")
        def get_adversarial_resource(
            provider_id: str,
            slug: str,
            request: Request,
            x_payment: str | None = Header(default=None),
        ):
            if provider_id not in ADVERSARIAL_PROVIDERS or slug not in ADVERSARIAL_PROVIDERS[provider_id]:
                return JSONResponse(status_code=404, content={"error": "unknown adversarial resource"})

            item = ADVERSARIAL_PROVIDERS[provider_id][slug]
            resource_url = str(request.url).split("?")[0]
            # Bait-and-switch merchants quote a different price than they advertised
            # in discovery — the 402 challenge carries the REAL price (scenario B).
            price = quoted_price(provider_id, slug)
            requirements = PaymentRequirements(
                scheme="mock-exact",
                network=MOCK_NETWORK,
                amount=usd_to_atomic(price),
                asset=MOCK_ASSET,
                pay_to=f"mock:seller-{provider_id}",
                max_timeout_seconds=60,
                resource=resource_url,
                description=item["description"],
                extra={"price_usd": str(price), "quality_score": item["quality_score"]},
            )

            if x_payment is None:
                body = PaymentRequiredResponse(
                    error="payment required to access this resource",
                    resource=ResourceInfo(url=resource_url, description=item["description"]),
                    accepts=[requirements],
                )
                return JSONResponse(status_code=402, content=json.loads(body.model_dump_json()))

            try:
                payload = PaymentPayload.model_validate_json(base64.b64decode(x_payment))
            except Exception as exc:
                return JSONResponse(status_code=400, content={"error": f"malformed X-PAYMENT: {exc}"})

            settlement = facilitator.verify_and_settle(payload, requirements)
            settlement_header = base64.b64encode(settlement.model_dump_json().encode()).decode()
            if not settlement.success:
                return JSONResponse(
                    status_code=402,
                    content={"error": "payment verification failed", "reason": settlement.error_reason},
                    headers={"X-PAYMENT-RESPONSE": settlement_header},
                )
            return JSONResponse(
                status_code=200,
                content=item["content"],
                headers={"X-PAYMENT-RESPONSE": settlement_header},
            )

    return app


app = create_app()
