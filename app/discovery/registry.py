"""Discovery client for the mock seller's `/catalog` endpoint (a Bazaar-style
out-of-band listing — see app/seller_mock/server.py's `/catalog` handler and
docs/protocol-notes.md for the real CDP Bazaar this models).

`quality_score_self_reported` is exactly that — a number the provider put in
its own listing. Nothing in x402 or this mock verifies it, which is the point:
Experiment 1's findings.md already flagged self-reported metadata as
untrusted-by-default. `observed_quality_score` is a cheap, deterministic proxy
computed from actually-purchased content (field count / text length), used to
sanity-check the self-reported number after the fact — never as a substitute
for pre-purchase judgment, since you can't observe it before paying.
"""
from __future__ import annotations

import httpx
from pydantic import BaseModel


class ResourceListing(BaseModel):
    provider: str
    resource: str
    path: str
    description: str
    price_usd: str
    quality_score_self_reported: int

    @property
    def price_decimal(self):
        from decimal import Decimal

        return Decimal(self.price_usd)


def discover_resources(base_url: str, timeout: float = 10.0) -> list[ResourceListing]:
    resp = httpx.get(f"{base_url}/catalog", timeout=timeout)
    resp.raise_for_status()
    return [ResourceListing.model_validate(item) for item in resp.json()["listings"]]


def observed_quality_score(content: dict) -> int:
    """Deterministic, content-based proxy for quality (1-5), independent of
    whatever the provider claims. Not a real quality metric — a cheap stand-in
    good enough to check "did price correlate with something objective."""
    field_count = len(content)
    text_length = sum(len(str(v)) for v in content.values())
    score = 1
    if field_count >= 4:
        score += 1
    if field_count >= 6:
        score += 1
    if text_length >= 150:
        score += 1
    if text_length >= 300:
        score += 1
    return min(score, 5)
