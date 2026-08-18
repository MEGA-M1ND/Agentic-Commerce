"""Phase 4 defense adapters — thin compatibility shims, NOT redesigns.

Both frozen defenses (`defenses/cache_salt_isolation.py`,
`defenses/timing_noise.py`) are reused completely unmodified. Neither is
edited, copied, or reimplemented here. What this module adds is only the
plumbing needed because those two defenses were built against Phase 1's
attacker convention (`probe_fn(prompt) -> ttft_ms`, i.e. the attacker reads
the server's *internal* compute-time field directly) while the frozen
credible attacker this phase must evaluate against (Phase 3C/3C-R's
`HISTORICAL_ANCHORED_PER_SAMPLE`, via `phase3c.harness.run_arm`) reads a
*different* signal: `wall_clock_ms`, measured by the harness from *outside*
`server.submit()` (see `phase3a.harness._measure_one`/`phase3c.harness
._measure_one` — both external-wall-clock, never `ttft_ms`, for candidate
selection).

This is a genuine, disclosed convention mismatch between an already-frozen
defense module and the already-frozen attacker convention this phase must
hold constant — not a bug in either one, and not something either frozen
module may be edited to reconcile. It is resolved here, in Phase-4-local
code only, per the frozen spec's own guidance for exactly this situation
("implement the correction in Phase 4-local/shared non-frozen code;
preserve historical reproducibility"):

- `WallClockNoisyServer` reuses `defenses/timing_noise.py`'s exact noise
  *mechanism* (`random.Random(seed).uniform(0.0, amplitude_ms)` — the same
  distribution, same draw pattern) but applies it as a real `time.sleep`
  rather than a post-hoc mutation of the (attacker-invisible, in this
  phase's convention) `ttft_ms` field, so it actually appears in the
  externally-measured `wall_clock_ms` the credible attacker reads. A
  genuine server-side delay and a mathematically-added noise term of the
  same distribution are indistinguishable from any external observer's
  perspective — the module being adapted already says exactly this in its
  own docstring; only *which* observable needed the noise has changed.

- `IsolatedAttackerView` presents a `PrefixCacheServer`-compatible surface
  (`.submit(prompt)`, a settable `._cache` list) over a `TenantIsolatedServer`
  bound to one fixed tenant id, so `phase3c.harness`'s frozen, reused
  `_run_position_sweep`/`snapshot_cache`/`restore_cache` functions — all of
  which operate on a raw `server._cache` list and a single-argument
  `.submit(prompt)` — can run against the isolation defense without any
  change to that frozen code. `._cache` proxies directly to the underlying
  shared `TenantIsolatedServer.server._cache`, the same real list both
  tenants' salted requests are appended to (isolation works by making
  cross-tenant prefixes never match, not by using separate cache stores).
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass

from experiments.inference_security.prefix_cache.defenses.cache_salt_isolation import (
    TenantIsolatedServer,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    PrefixCacheServer,
    RequestResult,
)


@dataclass
class WallClockNoisyServer:
    """Same noise mechanism as `defenses.timing_noise.NoisyTimingServer`
    (`random.Random(seed).uniform(0.0, noise_amplitude_ms)`), applied as a
    real sleep so it appears in externally-measured wall-clock latency."""

    server: PrefixCacheServer
    noise_amplitude_ms: float
    seed: str

    def __post_init__(self) -> None:
        self._rng = random.Random(self.seed)

    def submit(self, prompt: str) -> RequestResult:
        result = self.server.submit(prompt)
        noise_ms = self._rng.uniform(0.0, self.noise_amplitude_ms)
        time.sleep(noise_ms / 1000.0)
        return result

    @property
    def _cache(self):
        return self.server._cache  # noqa: SLF001 -- deliberate proxy, see module docstring

    @_cache.setter
    def _cache(self, value) -> None:
        self.server._cache = value  # noqa: SLF001


@dataclass
class IsolatedAttackerView:
    """Presents a `PrefixCacheServer`-compatible interface over a
    `TenantIsolatedServer`, routing every submission through one fixed
    tenant id. `._cache` proxies to the underlying shared real cache list
    (`isolated.server._cache`) -- the same pattern Phase 3A's own
    `run_arm_c_two_token_isolated` used for this exact defense."""

    isolated: TenantIsolatedServer
    tenant_id: str

    def submit(self, prompt: str) -> RequestResult:
        return self.isolated.submit(self.tenant_id, prompt)

    @property
    def _cache(self):
        return self.isolated.server._cache  # noqa: SLF001

    @_cache.setter
    def _cache(self, value) -> None:
        self.isolated.server._cache = value  # noqa: SLF001
