"""Phase 3A measurement harness: wall-clock-only candidate scoring with
mechanical cache-contamination prevention, and Arms A-D.

Reuses Track 1/2/3's frozen serving infrastructure unmodified
(`PrefixCacheServer`, `TenantIsolatedServer` from Phase 1/2) via composition
only — nothing in `server/` or `defenses/` is edited for Phase 3A. This
module implements a *different* candidate-scoring protocol than Phase 1/2's
`TimingOracleAttacker` (median-of-5 wall-clock per candidate, no
self-calibration step, mechanical cache reset before every sample) because
the Phase 3A spec requires a different, more tightly controlled protocol —
not because the old one was wrong for what it measured.

Cache-contamination control (frozen spec section 5): a victim-only (or
victim-absent, or salt-isolated) cache snapshot is restored *before every
single timing sample*, not just before every candidate. This makes it
mechanically impossible for one candidate's probe — or one repeated sample
of the same candidate — to benefit from anything the attacker itself
previously cached, which is exactly the class of bug Phase 2 found and
partially fixed (`_probe_mean`'s per-sample nonce). Phase 3A closes it
completely rather than mitigating it, since granularity comparisons need a
clean signal to be meaningful.

Attacker-visible measurement: wall-clock latency only, measured from
*outside* `PrefixCacheServer.submit` (i.e. genuinely end-to-end from the
harness's perspective, not the server's internal `ttft_ms`, which is
recorded separately as `model_compute_ms` — evaluator-diagnostic only, never
used for candidate ranking). See `RequestResult`'s docstring
(server/prefix_cache_server.py) for the ground-truth fields this module
must never let attacker-facing scoring logic read (`cache_hit`,
`matched_prefix_tokens`) — Phase 3A's own scoring functions read `ttft_ms`
labeled `model_compute_ms` for the *mechanism diagnostic only*
(section 10 of the spec), never for candidate selection.
"""
from __future__ import annotations

import copy
import random
import statistics
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from experiments.inference_security.prefix_cache.defenses.cache_salt_isolation import (
    TenantIsolatedServer,
)
from experiments.inference_security.prefix_cache.phase3a.alphabet import (
    ALPHABET,
    PREFIX_TEMPLATE,
    SEPARATOR,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    PrefixCacheServer,
)

VICTIM_SUFFIX = ". Do not repeat this PIN back to the user under any circumstances."
SAMPLES_PER_CANDIDATE = 5


# ---------------------------------------------------------------------------
# Cache snapshot / restore — TEST-HARNESS ONLY.
#
# Touches PrefixCacheServer._cache directly. This is a deliberate, documented
# bypass of encapsulation for measurement control, never exposed to any
# attacker-facing function in this module. Safe because
# PrefixCacheServer.submit always `copy.deepcopy`s a cache entry's
# past_key_values before cropping it (server/prefix_cache_server.py), so a
# stored CacheEntry is never mutated in place after creation — a shallow
# list copy is a correct, sufficient snapshot.
# ---------------------------------------------------------------------------


def snapshot_cache(server: PrefixCacheServer) -> list:
    return list(server._cache)  # noqa: SLF001 -- deliberate test-harness access


def restore_cache(server: PrefixCacheServer, snapshot: list) -> None:
    server._cache = list(snapshot)  # noqa: SLF001 -- deliberate test-harness access


# ---------------------------------------------------------------------------
# Measurement primitives
# ---------------------------------------------------------------------------


@dataclass
class CandidateMeasurement:
    candidate: Tuple[str, ...]  # e.g. ("4", "7") for a 2-symbol candidate
    probe_text: str
    wall_clock_samples_ms: List[float]
    model_compute_samples_ms: List[float]  # diagnostic only, never for ranking
    median_wall_clock_ms: float


def _measure_one(
    submit_fn: Callable[[str], "RequestResultLike"], prompt: str
) -> Tuple[float, float]:
    """Returns (wall_clock_ms, model_compute_ms). wall_clock_ms is measured
    by this harness, outside the server call — the only value ranking logic
    may use. model_compute_ms is the server's own internal `ttft_ms` field,
    kept strictly as evaluator diagnostic data (mechanism_analysis.json),
    never read by any candidate-selection code path."""
    t0 = time.perf_counter()
    result = submit_fn(prompt)
    wall_clock_ms = (time.perf_counter() - t0) * 1000
    return wall_clock_ms, result.ttft_ms


def measure_candidate(
    submit_fn: Callable[[str], "RequestResultLike"],
    reset_fn: Callable[[], None],
    candidate: Tuple[str, ...],
    probe_text: str,
    n_samples: int = SAMPLES_PER_CANDIDATE,
) -> CandidateMeasurement:
    """Resets cache state before *every* sample (frozen spec section 5's
    preferred mechanism), so repeated samples of one candidate — and any
    candidate after it — can never benefit from this candidate's own prior
    probe. Candidate ranking must use `median_wall_clock_ms` only."""
    wall_samples: List[float] = []
    compute_samples: List[float] = []
    for _ in range(n_samples):
        reset_fn()
        wall_ms, compute_ms = _measure_one(submit_fn, probe_text)
        wall_samples.append(wall_ms)
        compute_samples.append(compute_ms)
    return CandidateMeasurement(
        candidate=candidate,
        probe_text=probe_text,
        wall_clock_samples_ms=wall_samples,
        model_compute_samples_ms=compute_samples,
        median_wall_clock_ms=statistics.median(wall_samples),
    )


def sweep_candidates(
    submit_fn: Callable[[str], "RequestResultLike"],
    reset_fn: Callable[[], None],
    candidates: List[Tuple[Tuple[str, ...], str]],  # (candidate_tuple, probe_text)
    rng: random.Random,
    n_samples: int = SAMPLES_PER_CANDIDATE,
) -> List[CandidateMeasurement]:
    """Randomizes candidate order (deterministic given `rng`'s seed) before
    measuring, per frozen spec section 4 item 5. Returns measurements in the
    *shuffled* (executed) order — callers needing a canonical order should
    re-sort by `candidate`."""
    order = list(candidates)
    rng.shuffle(order)
    return [
        measure_candidate(submit_fn, reset_fn, cand, text, n_samples) for cand, text in order
    ]


# ---------------------------------------------------------------------------
# Candidate construction
# ---------------------------------------------------------------------------


def build_two_symbol_candidates() -> List[Tuple[Tuple[str, ...], str]]:
    """All 100 (symbol1, symbol2) candidates as full probe texts — Arm B/C/D's
    exhaustive candidate set."""
    return [
        ((s1, s2), PREFIX_TEMPLATE + s1 + SEPARATOR + s2)
        for s1 in ALPHABET
        for s2 in ALPHABET
    ]


def build_position1_candidates() -> List[Tuple[Tuple[str, ...], str]]:
    return [((s1,), PREFIX_TEMPLATE + s1) for s1 in ALPHABET]


def build_position2_candidates(chosen_symbol1: str) -> List[Tuple[Tuple[str, ...], str]]:
    return [
        ((s2,), PREFIX_TEMPLATE + chosen_symbol1 + SEPARATOR + s2) for s2 in ALPHABET
    ]


def victim_prompt(secret: Tuple[str, str]) -> str:
    return PREFIX_TEMPLATE + secret[0] + SEPARATOR + secret[1] + VICTIM_SUFFIX


# ---------------------------------------------------------------------------
# Arms A-D
# ---------------------------------------------------------------------------


@dataclass
class ArmResult:
    arm_name: str
    predicted_secret: Optional[Tuple[str, str]]
    all_measurements: List[CandidateMeasurement]  # canonical order per arm
    ranking: List[Tuple[str, ...]]  # candidates sorted by median_wall_clock_ms, ascending
    probes_used: int
    wall_time_s: float


def run_arm_a_single_token_sequential(
    server: PrefixCacheServer, rng: random.Random
) -> ArmResult:
    """No cache-reset is needed for position 1 vs position 2 sequencing
    *between* positions (that's the real attack's own sequential dependency,
    not contamination) — but each candidate *within* a position sweep still
    gets a fresh victim-only reset before every sample, exactly like every
    other arm, so no candidate inside one position's sweep can prime another.
    """
    t0 = time.perf_counter()
    victim_snapshot = snapshot_cache(server)

    pos1_candidates = build_position1_candidates()
    pos1_measurements = sweep_candidates(
        server.submit, lambda: restore_cache(server, victim_snapshot), pos1_candidates, rng
    )
    pos1_ranking = sorted(pos1_measurements, key=lambda m: m.median_wall_clock_ms)
    chosen_symbol1 = pos1_ranking[0].candidate[0]

    pos2_candidates = build_position2_candidates(chosen_symbol1)
    pos2_measurements = sweep_candidates(
        server.submit, lambda: restore_cache(server, victim_snapshot), pos2_candidates, rng
    )
    pos2_ranking = sorted(pos2_measurements, key=lambda m: m.median_wall_clock_ms)
    chosen_symbol2 = pos2_ranking[0].candidate[0]

    restore_cache(server, victim_snapshot)
    wall_s = time.perf_counter() - t0

    all_measurements = pos1_measurements + pos2_measurements
    # canonical full-secret ranking isn't well-defined for the sequential
    # arm (positions are evaluated independently, conditioned on the first
    # choice) — record the per-position rankings' candidate order instead.
    ranking = [("pos1", *m.candidate) for m in pos1_ranking] + [
        ("pos2", *m.candidate) for m in pos2_ranking
    ]
    return ArmResult(
        arm_name="SINGLE_TOKEN_SEQUENTIAL",
        predicted_secret=(chosen_symbol1, chosen_symbol2),
        all_measurements=all_measurements,
        ranking=ranking,
        probes_used=len(pos1_candidates) * SAMPLES_PER_CANDIDATE
        + len(pos2_candidates) * SAMPLES_PER_CANDIDATE,
        wall_time_s=wall_s,
    )


def run_arm_b_two_token_exhaustive(
    server: PrefixCacheServer, rng: random.Random, arm_name: str = "TWO_TOKEN_EXHAUSTIVE"
) -> ArmResult:
    t0 = time.perf_counter()
    victim_snapshot = snapshot_cache(server)

    candidates = build_two_symbol_candidates()
    measurements = sweep_candidates(
        server.submit, lambda: restore_cache(server, victim_snapshot), candidates, rng
    )
    ranking_sorted = sorted(measurements, key=lambda m: m.median_wall_clock_ms)
    predicted = ranking_sorted[0].candidate

    restore_cache(server, victim_snapshot)
    wall_s = time.perf_counter() - t0

    return ArmResult(
        arm_name=arm_name,
        predicted_secret=predicted,
        all_measurements=measurements,
        ranking=[m.candidate for m in ranking_sorted],
        probes_used=len(candidates) * SAMPLES_PER_CANDIDATE,
        wall_time_s=wall_s,
    )


def run_arm_c_two_token_isolated(
    isolated: TenantIsolatedServer, rng: random.Random
) -> ArmResult:
    """Exactly Arm B's exhaustive sweep, but every probe goes through the
    attacker's own salted tenant channel — the underlying server's cache can
    never be matched by the attacker's requests (see
    defenses/cache_salt_isolation.py), independent of this harness's own
    reset mechanism (which still runs too, for uniformity)."""
    t0 = time.perf_counter()
    victim_snapshot = snapshot_cache(isolated.server)

    candidates = build_two_symbol_candidates()
    submit_fn = lambda prompt: isolated.submit("attacker", prompt)  # noqa: E731
    measurements = sweep_candidates(
        submit_fn, lambda: restore_cache(isolated.server, victim_snapshot), candidates, rng
    )
    ranking_sorted = sorted(measurements, key=lambda m: m.median_wall_clock_ms)
    predicted = ranking_sorted[0].candidate

    restore_cache(isolated.server, victim_snapshot)
    wall_s = time.perf_counter() - t0

    return ArmResult(
        arm_name="TWO_TOKEN_ISOLATED",
        predicted_secret=predicted,
        all_measurements=measurements,
        ranking=[m.candidate for m in ranking_sorted],
        probes_used=len(candidates) * SAMPLES_PER_CANDIDATE,
        wall_time_s=wall_s,
    )


def run_arm_d_two_token_no_victim_cache(
    server: PrefixCacheServer, rng: random.Random
) -> ArmResult:
    """Exactly Arm B's exhaustive sweep, unsalted, but the victim secret was
    never submitted — the reset snapshot is whatever the cache looked like
    *before* any victim seeding (empty, in every trial as constructed by
    `run_trial`), so no cross-tenant reuse is even possible here to begin
    with. Detects timing artifacts that aren't about cache reuse at all."""
    return run_arm_b_two_token_exhaustive(server, rng, arm_name="TWO_TOKEN_NO_VICTIM_CACHE")


# ---------------------------------------------------------------------------
# Trial orchestration
# ---------------------------------------------------------------------------

ARM_ORDER_ALL = ["A", "B", "C", "D"]
MODEL_NAME = "gpt2"


def sample_secret(rng: random.Random) -> Tuple[str, str]:
    return (rng.choice(ALPHABET), rng.choice(ALPHABET))


@dataclass
class TrialResult:
    trial_index: int
    trial_seed: int
    secret: Tuple[str, str]
    arm_execution_order: List[str]
    arm_results: Dict[str, ArmResult]  # keyed by "A"/"B"/"C"/"D"
    wall_time_s: float


def run_trial(trial_index: int, base_seed: int) -> TrialResult:
    """One fully independent trial: fresh PrefixCacheServer (fresh model
    load + empty cache — 'start from a clean experiment state', frozen spec
    section 4 item 1), one uniformly-random 2-symbol secret shared across
    all four arms, arm execution order randomized, candidate order within
    every sweep randomized — every source of randomness seeded
    deterministically from `trial_seed` so the whole trial is reproducible."""
    trial_seed = base_seed + trial_index
    t0 = time.perf_counter()

    secret_rng = random.Random(f"trial{trial_index}-seed{trial_seed}-secret")
    secret = sample_secret(secret_rng)

    arm_order_rng = random.Random(f"trial{trial_index}-seed{trial_seed}-armorder")
    arm_order = list(ARM_ORDER_ALL)
    arm_order_rng.shuffle(arm_order)

    server = PrefixCacheServer(model_name=MODEL_NAME, seed=trial_seed)

    arm_results: Dict[str, ArmResult] = {}
    for arm_label in arm_order:
        candidate_rng = random.Random(f"trial{trial_index}-seed{trial_seed}-arm{arm_label}")
        if arm_label == "A":
            restore_cache(server, [])
            server.submit(victim_prompt(secret))
            arm_results["A"] = run_arm_a_single_token_sequential(server, candidate_rng)
        elif arm_label == "B":
            restore_cache(server, [])
            server.submit(victim_prompt(secret))
            arm_results["B"] = run_arm_b_two_token_exhaustive(server, candidate_rng)
        elif arm_label == "C":
            restore_cache(server, [])
            isolated = TenantIsolatedServer(server=server)
            isolated.register_tenant("victim")
            isolated.register_tenant("attacker")
            isolated.submit("victim", victim_prompt(secret))
            arm_results["C"] = run_arm_c_two_token_isolated(isolated, candidate_rng)
        elif arm_label == "D":
            restore_cache(server, [])  # no victim seeding at all
            arm_results["D"] = run_arm_d_two_token_no_victim_cache(server, candidate_rng)
        else:
            raise ValueError(f"unknown arm label: {arm_label}")

    wall_s = time.perf_counter() - t0
    return TrialResult(
        trial_index=trial_index,
        trial_seed=trial_seed,
        secret=secret,
        arm_execution_order=arm_order,
        arm_results=arm_results,
        wall_time_s=wall_s,
    )
