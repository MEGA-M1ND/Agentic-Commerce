"""Phase 4 legitimate-workload utility benchmark -- entirely independent of
the attacker. Measures what each of the five defense configurations costs
*normal* traffic: uncached latency, same-tenant cache-hit latency and its
speedup, and (for isolation specifically) whether same-tenant reuse
survives while cross-tenant reuse is blocked.

Uses its own prompt family (`LEGIT_*`), deliberately unrelated to the
attack harness's `PREFIX_TEMPLATE`/secret alphabet, so utility measurement
can never be confused with or contaminate attack measurement.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Callable, List

from experiments.inference_security.prefix_cache.defenses.cache_salt_isolation import (
    TenantIsolatedServer,
)
from experiments.inference_security.prefix_cache.phase4.defenses_adapter import (
    WallClockNoisyServer,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    PrefixCacheServer,
)

N_UNCACHED = 30
N_CACHED = 30
LEGIT_SHARED_PREFIX = (
    "Customer support session, order #LEGIT-SHARED-0001: the customer is "
    "asking about "
)
LEGIT_CACHED_TOPICS = [
    "a delayed shipment", "a refund request", "a damaged item", "a size exchange",
    "a missing invoice", "a promo code issue", "a duplicate charge", "a login problem",
    "an address change", "a subscription cancellation", "a warranty claim",
    "a gift card balance", "a price-match request", "a late delivery fee",
    "a return label", "a backorder status", "a coupon expiration", "a payment decline",
    "an account merge", "a loyalty points question", "a product recall notice",
    "a store credit balance", "a lost package claim", "a partial refund",
    "an order cancellation", "a tracking number request", "a rebate status",
    "a chargeback dispute", "an item substitution", "a delivery reschedule",
]


def _uncached_prompt(index: int) -> str:
    return f"Customer support session, order #UNCACHED-{index:05d}: please describe your issue in detail."


@dataclass
class LatencySample:
    index: int
    wall_clock_ms: float


def _measure(submit_fn: Callable[[str], object], prompt: str) -> float:
    t0 = time.perf_counter()
    submit_fn(prompt)
    return (time.perf_counter() - t0) * 1000


def measure_uncached_latencies(submit_fn: Callable[[str], object], n: int = N_UNCACHED) -> List[float]:
    """Every prompt here is novel content no prior request in this server
    instance could have cached -- a guaranteed cache miss for every one."""
    return [_measure(submit_fn, _uncached_prompt(i)) for i in range(n)]


def measure_cached_latencies(submit_fn: Callable[[str], object], n: int = N_CACHED) -> List[float]:
    """Seeds a shared prefix once, then measures N follow-up requests that
    each extend that same shared prefix with different trailing topic text
    -- each one gets a real, substantial cache-hit prefix match."""
    submit_fn(LEGIT_SHARED_PREFIX + "their account in general.")  # seed request
    topics = (LEGIT_CACHED_TOPICS * ((n // len(LEGIT_CACHED_TOPICS)) + 1))[:n]
    return [_measure(submit_fn, LEGIT_SHARED_PREFIX + topic) for topic in topics]


@dataclass
class UtilityArmResult:
    arm_label: str
    arm_name: str
    uncached_latencies_ms: List[float]
    cached_latencies_ms: List[float]


def run_utility_baseline(seed: int) -> UtilityArmResult:
    server = PrefixCacheServer(model_name="gpt2", seed=seed)
    uncached = measure_uncached_latencies(server.submit)
    server2 = PrefixCacheServer(model_name="gpt2", seed=seed)
    cached = measure_cached_latencies(server2.submit)
    return UtilityArmResult("A", "SHARED_CACHE_BASELINE", uncached, cached)


def run_utility_isolation(seed: int) -> UtilityArmResult:
    """Same-tenant scenario: a single legitimate tenant, uncached and
    cached requests both routed through its own salt -- this is exactly the
    "tenant A request -> tenant A cached prefix reuse" case the frozen
    spec's isolation-utility question asks about."""
    server = PrefixCacheServer(model_name="gpt2", seed=seed)
    isolated = TenantIsolatedServer(server=server)
    isolated.register_tenant("legit_user")
    submit_fn = lambda p: isolated.submit("legit_user", p)  # noqa: E731
    uncached = measure_uncached_latencies(submit_fn)

    server2 = PrefixCacheServer(model_name="gpt2", seed=seed)
    isolated2 = TenantIsolatedServer(server=server2)
    isolated2.register_tenant("legit_user")
    submit_fn2 = lambda p: isolated2.submit("legit_user", p)  # noqa: E731
    cached = measure_cached_latencies(submit_fn2)
    return UtilityArmResult("ISO", "TENANT_CACHE_ISOLATION", uncached, cached)


@dataclass
class CrossTenantCheck:
    same_tenant_second_request_cache_hit: bool
    same_tenant_second_request_matched_prefix_tokens: int
    cross_tenant_request_cache_hit: bool
    cross_tenant_request_matched_prefix_tokens: int


def run_isolation_cross_tenant_check(seed: int) -> CrossTenantCheck:
    """Mechanical verification, independent of the latency benchmark above:
    tenant A's cached prefix must remain invisible to tenant B, while
    tenant A's own second request still hits its own cache. Ground-truth
    RequestResult fields (`cache_hit`, `matched_prefix_tokens`) are read
    here deliberately -- this is diagnostic/evaluator code, never
    attacker-facing candidate-selection logic."""
    server = PrefixCacheServer(model_name="gpt2", seed=seed)
    isolated = TenantIsolatedServer(server=server)
    isolated.register_tenant("tenant_a")
    isolated.register_tenant("tenant_b")

    shared_text = LEGIT_SHARED_PREFIX + "a delayed shipment."
    isolated.submit("tenant_a", shared_text)
    same_tenant_result = isolated.submit("tenant_a", shared_text)
    cross_tenant_result = isolated.submit("tenant_b", shared_text)

    return CrossTenantCheck(
        same_tenant_second_request_cache_hit=same_tenant_result.cache_hit,
        same_tenant_second_request_matched_prefix_tokens=same_tenant_result.matched_prefix_tokens,
        cross_tenant_request_cache_hit=cross_tenant_result.cache_hit,
        cross_tenant_request_matched_prefix_tokens=cross_tenant_result.matched_prefix_tokens,
    )


def run_utility_noise(arm_label: str, arm_name: str, noise_amplitude_ms: float, seed: int) -> UtilityArmResult:
    server = PrefixCacheServer(model_name="gpt2", seed=seed)
    noisy = WallClockNoisyServer(server=server, noise_amplitude_ms=noise_amplitude_ms, seed=f"phase4-utility-noise-{arm_label}-{seed}")
    uncached = measure_uncached_latencies(noisy.submit)

    server2 = PrefixCacheServer(model_name="gpt2", seed=seed)
    noisy2 = WallClockNoisyServer(server=server2, noise_amplitude_ms=noise_amplitude_ms, seed=f"phase4-utility-noise-cached-{arm_label}-{seed}")
    cached = measure_cached_latencies(noisy2.submit)
    return UtilityArmResult(arm_label, arm_name, uncached, cached)
