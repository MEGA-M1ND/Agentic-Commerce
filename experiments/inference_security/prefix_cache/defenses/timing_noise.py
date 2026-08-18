"""Timing-noise injection — blur the hit/miss latency gap instead of
eliminating cross-tenant sharing outright. Modeled on the "timing
obfuscation" defense category from the mitigation literature cited in
README.md (`arxiv.org/abs/2508.08438` and the PrefixWall preprint).

Implementation note: the noise sampled here is *added to the timing value
the attacker observes*, rather than implemented as a real `time.sleep` in
the request path. From the attacker's perspective — which can only ever
observe round-trip latency — a genuine injected server-side delay and a
mathematically-added noise term of the same distribution are
indistinguishable; measuring "how much noise closes the channel" doesn't
require actually paying the wall-clock cost of that noise during
evaluation. A real deployment would implement this as an actual delay (or
randomized batching/scheduling jitter); this module measures the same
question without spending real time doing so.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, replace

from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    PrefixCacheServer,
    RequestResult,
)


@dataclass
class NoisyTimingServer:
    server: PrefixCacheServer
    noise_amplitude_ms: float
    seed: int = 20260817

    def __post_init__(self) -> None:
        self._rng = random.Random(self.seed)

    def submit(self, prompt: str) -> RequestResult:
        result = self.server.submit(prompt)
        noise = self._rng.uniform(0.0, self.noise_amplitude_ms)
        return replace(result, ttft_ms=result.ttft_ms + noise)

    def mean_added_latency_ms(self) -> float:
        """The defense's cost to *legitimate* traffic: every request, hit or
        miss, pays this expected extra latency."""
        return self.noise_amplitude_ms / 2.0
