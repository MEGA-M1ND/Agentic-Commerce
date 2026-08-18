"""Phase 3B measurement harness: a causal ablation over cache-reset
discipline, holding everything else about the sequential attack constant.

Reuses Phase 3A's utilities directly (import, not copy) rather than
reimplementing the alphabet, the cache snapshot/restore primitive, or the
candidate-construction helpers:

- `phase3a.alphabet`: ALPHABET, SEPARATOR, PREFIX_TEMPLATE, MODEL_NAME
- `phase3a.harness`: snapshot_cache/restore_cache (the same test-harness-only
  bypass of PrefixCacheServer._cache), build_position1_candidates,
  build_position2_candidates, victim_prompt, sample_secret

Nothing in `phase3a/` is modified. Phase 3B adds three (optionally four)
NEW cache-reset policies around the *same* sequential 2-position attack
shape Phase 3A's Arm A used, per the frozen spec's explicit instruction to
"use the Phase 3A sequential attack as the base attack wherever possible."

The independent variable — and the *only* intentional difference between
arms — is how (or whether) `PrefixCacheServer._cache` is reset between
probes:

- PER_SAMPLE_RESTORE: reset before every individual timing sample
  (identical semantics to Phase 3A's `measure_candidate`/Arm A).
- PER_CANDIDATE_RESTORE: reset once per candidate, samples within a
  candidate share whatever state accumulates across them.
- ACCUMULATING_CACHE: no reset at all — faithfully reproduces Phase 1/2's
  real `PrefixCacheServer.submit()`-only behavior, including the per-sample
  random nonce suffix `TimingOracleAttacker._probe_mean` actually used
  (`attacker/timing_oracle_attack.py`) to avoid literal-identical-text
  self-caching. See this module's docstring section "Documented
  discrepancies from exact Phase 1/2 reproduction" below for what could
  not be reproduced exactly and why.
- NO_VICTIM_CACHE (optional control): same accumulating semantics as
  ACCUMULATING_CACHE, but the victim secret is never submitted at all.

## Documented discrepancies from exact Phase 1/2 reproduction

Phase 1/2's real `TimingOracleAttacker.extract_secret` differs from this
module's ACCUMULATING_CACHE arm in two ways that could not be reconciled
without breaking the cross-arm pairing requirements (same candidate
ordering, same sample count, same scoring logic) this phase's frozen spec
requires:

1. **No calibration step.** Phase 1/2 ran `calibrate_self_reference` first
   (12 extra probes: 6 nonces, miss pass then hit pass) before extraction.
   Phase 3A's sequential attack shape — which this phase's spec explicitly
   directs reuse of as "the base attack" — has no calibration step. Adding
   one only to ACCUMULATING_CACHE would break "same probes/scoring logic"
   parity with the other three arms, so it is omitted from all arms
   uniformly. This means ACCUMULATING_CACHE's cache starts one seeding-step
   "cleaner" than a real Phase 1/2 attack's would have — a discrepancy that,
   if anything, makes this arm a slightly *more* favorable reproduction of
   the pre-fix conditions than the real historical runs faced (12 fewer
   opportunities for early contamination), which is disclosed rather than
   hidden.
2. **Sample count.** Phase 1/2's shipped default was `samples_per_candidate
   = 1` (a deliberate fix — see `attacker/timing_oracle_attack.py`'s
   docstring on the self-family-contamination bug). Phase 3B's pairing
   requirement (same sample count across all four arms, matching Phase
   3A's 5) means ACCUMULATING_CACHE runs at 5 samples/candidate, not
   Phase 1/2's real 1. Five samples with no reset gives contamination more
   *opportunities* to compound within a single candidate than Phase 1/2's
   real one-shot-per-candidate protocol ever had — a discrepancy in the
   opposite direction from (1), disclosed here rather than adjudicated
   either way in advance of seeing results.

The per-sample nonce suffix itself, however, *is* reproduced exactly
(`f"{prompt}\\n{secrets.token_hex(4)}"`, byte-for-byte the same expression
used in `attacker/timing_oracle_attack.py::TimingOracleAttacker._probe_mean`)
since it is intrinsic to "how the cache is allowed to evolve between
probes" — the actual independent variable this phase studies — not a
separate attack-strategy choice.
"""
from __future__ import annotations

import secrets as secrets_module
import statistics as pystats
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from experiments.inference_security.prefix_cache.phase3a.alphabet import (
    ALPHABET,
    PREFIX_TEMPLATE,
    SEPARATOR,
)
from experiments.inference_security.prefix_cache.phase3a.harness import (
    build_position1_candidates,
    build_position2_candidates,
    restore_cache,
    sample_secret,
    snapshot_cache,
    victim_prompt,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    PrefixCacheServer,
)

SAMPLES_PER_CANDIDATE = 5  # paired with Phase 3A -- do not change after freeze
MODEL_NAME = "gpt2"
ARM_LABELS = ["A", "B", "C", "D"]
ARM_NAMES = {
    "A": "PER_SAMPLE_RESTORE",
    "B": "PER_CANDIDATE_RESTORE",
    "C": "ACCUMULATING_CACHE",
    "D": "NO_VICTIM_CACHE",
}


@dataclass
class ProbeRecord:
    """One atomic timing sample -- the unit the candidate-order-contamination
    analysis operates on. `ordinal` is this probe's 0-indexed position in
    the whole trial's sequence *for this arm*, across both secret positions
    -- the variable the contamination analysis correlates against."""

    ordinal: int
    arm_label: str
    secret_position: int  # 1 or 2
    candidate_symbol: str
    matches_secret_at_position: bool
    wall_clock_ms: float
    model_compute_ms: float
    cache_size_before: int
    cache_size_after: int


@dataclass
class CandidateAggregate:
    secret_position: int
    candidate_symbol: str
    median_wall_clock_ms: float
    probe_ordinals: List[int]


@dataclass
class ArmResult:
    arm_label: str
    arm_name: str
    predicted_secret: Tuple[str, str]
    probes: List[ProbeRecord]
    position1_aggregates: List[CandidateAggregate]
    position2_aggregates: List[CandidateAggregate]
    wall_time_s: float


def _measure_one(submit_fn: Callable[[str], "object"], prompt: str) -> Tuple[float, float]:
    t0 = time.perf_counter()
    result = submit_fn(prompt)
    wall_clock_ms = (time.perf_counter() - t0) * 1000
    return wall_clock_ms, result.ttft_ms


def _run_position_sweep(
    *,
    arm_label: str,
    server: PrefixCacheServer,
    submit_fn: Callable[[str], "object"],
    reset_policy: str,  # "per_sample" | "per_candidate" | "none"
    victim_snapshot: Optional[list],
    secret_position: int,
    symbol_order: List[str],
    probe_text_fn: Callable[[str], str],
    true_symbol: str,
    ordinal_start: int,
) -> Tuple[List[ProbeRecord], List[CandidateAggregate], str]:
    """Runs one full 10-candidate sweep for one secret position, under one
    cache-reset policy. Returns (probes, per-candidate aggregates, chosen
    symbol). The reset policy is the *only* thing that differs between how
    this function is invoked for Arms A/B/C/D -- the sweep structure,
    candidate order, sample count, and scoring (median wall-clock, argmin)
    are identical across all four."""
    probes: List[ProbeRecord] = []
    aggregates: List[CandidateAggregate] = []
    ordinal = ordinal_start

    for symbol in symbol_order:
        probe_text = probe_text_fn(symbol)
        if reset_policy == "per_candidate":
            restore_cache(server, victim_snapshot)

        wall_samples: List[float] = []
        for _ in range(SAMPLES_PER_CANDIDATE):
            if reset_policy == "per_sample":
                restore_cache(server, victim_snapshot)
            cache_before = len(server._cache)  # noqa: SLF001 -- deliberate diagnostic read

            if reset_policy == "none":
                actual_probe = f"{probe_text}\n{secrets_module.token_hex(4)}"
            else:
                actual_probe = probe_text

            wall_ms, compute_ms = _measure_one(submit_fn, actual_probe)
            cache_after = len(server._cache)  # noqa: SLF001

            probes.append(
                ProbeRecord(
                    ordinal=ordinal,
                    arm_label=arm_label,
                    secret_position=secret_position,
                    candidate_symbol=symbol,
                    matches_secret_at_position=(symbol == true_symbol),
                    wall_clock_ms=wall_ms,
                    model_compute_ms=compute_ms,
                    cache_size_before=cache_before,
                    cache_size_after=cache_after,
                )
            )
            wall_samples.append(wall_ms)
            ordinal += 1

        aggregates.append(
            CandidateAggregate(
                secret_position=secret_position,
                candidate_symbol=symbol,
                median_wall_clock_ms=pystats.median(wall_samples),
                probe_ordinals=[p.ordinal for p in probes if p.candidate_symbol == symbol and p.secret_position == secret_position],
            )
        )

    chosen = min(aggregates, key=lambda a: a.median_wall_clock_ms).candidate_symbol
    return probes, aggregates, chosen


def run_arm(
    *,
    arm_label: str,
    server: PrefixCacheServer,
    secret: Tuple[str, str],
    pos1_order: List[str],
    pos2_order: List[str],
    seed_victim: bool,
) -> ArmResult:
    """Runs one full sequential (position 1 then position 2) attack under
    one of the four cache-reset policies. `pos1_order`/`pos2_order` are
    shared across all arms in a trial (frozen spec pairing requirement:
    same candidate ordering) -- the *symbol permutation* is shared, not the
    literal probe text, since position 2's probe text is necessarily
    conditioned on whichever symbol this specific arm chose at position 1
    (an adaptive two-stage attack can't share literal text across arms that
    may diverge at stage 1 -- see harness.py's module docstring)."""
    t0 = time.perf_counter()
    reset_policy = {"A": "per_sample", "B": "per_candidate", "C": "none", "D": "none"}[arm_label]

    restore_cache(server, [])
    victim_snapshot: Optional[list] = None
    if seed_victim:
        server.submit(victim_prompt(secret))
        victim_snapshot = snapshot_cache(server)
    else:
        victim_snapshot = []  # empty snapshot -- "reset" for A/B just means "stay empty"

    pos1_probes, pos1_agg, chosen1 = _run_position_sweep(
        arm_label=arm_label,
        server=server,
        submit_fn=server.submit,
        reset_policy=reset_policy,
        victim_snapshot=victim_snapshot,
        secret_position=1,
        symbol_order=pos1_order,
        probe_text_fn=lambda s: PREFIX_TEMPLATE + s,
        true_symbol=secret[0],
        ordinal_start=0,
    )
    pos2_probes, pos2_agg, chosen2 = _run_position_sweep(
        arm_label=arm_label,
        server=server,
        submit_fn=server.submit,
        reset_policy=reset_policy,
        victim_snapshot=victim_snapshot,
        secret_position=2,
        symbol_order=pos2_order,
        probe_text_fn=lambda s: PREFIX_TEMPLATE + chosen1 + SEPARATOR + s,
        true_symbol=secret[1],
        ordinal_start=len(pos1_probes),
    )

    if reset_policy in ("per_sample", "per_candidate") and victim_snapshot is not None:
        restore_cache(server, victim_snapshot)

    wall_s = time.perf_counter() - t0
    return ArmResult(
        arm_label=arm_label,
        arm_name=ARM_NAMES[arm_label],
        predicted_secret=(chosen1, chosen2),
        probes=pos1_probes + pos2_probes,
        position1_aggregates=pos1_agg,
        position2_aggregates=pos2_agg,
        wall_time_s=wall_s,
    )


@dataclass
class TrialResult:
    trial_index: int
    trial_seed: int
    secret: Tuple[str, str]
    pos1_order: List[str]
    pos2_order: List[str]
    arm_execution_order: List[str]
    arm_results: Dict[str, ArmResult]
    wall_time_s: float


def run_trial(trial_index: int, base_seed: int, include_arm_d: bool = True) -> TrialResult:
    """One fully paired trial: one secret, one shared pair of candidate
    orderings, shared across arms A-D (D optional). Arm execution order is
    itself randomized per trial (frozen spec: "randomize or deterministically
    counterbalance arm execution order"), recorded in the returned
    TrialResult for the raw artifact."""
    import random

    trial_seed = base_seed + trial_index
    t0 = time.perf_counter()

    secret_rng = random.Random(f"phase3b-trial{trial_index}-seed{trial_seed}-secret")
    secret = sample_secret(secret_rng)

    pos1_rng = random.Random(f"phase3b-trial{trial_index}-seed{trial_seed}-pos1order")
    pos1_order = list(ALPHABET)
    pos1_rng.shuffle(pos1_order)

    pos2_rng = random.Random(f"phase3b-trial{trial_index}-seed{trial_seed}-pos2order")
    pos2_order = list(ALPHABET)
    pos2_rng.shuffle(pos2_order)

    arm_order_rng = random.Random(f"phase3b-trial{trial_index}-seed{trial_seed}-armorder")
    arm_labels = list(ARM_LABELS) if include_arm_d else ARM_LABELS[:3]
    arm_order = list(arm_labels)
    arm_order_rng.shuffle(arm_order)

    server = PrefixCacheServer(model_name=MODEL_NAME, seed=trial_seed)

    arm_results: Dict[str, ArmResult] = {}
    for arm_label in arm_order:
        seed_victim = arm_label != "D"
        arm_results[arm_label] = run_arm(
            arm_label=arm_label,
            server=server,
            secret=secret,
            pos1_order=pos1_order,
            pos2_order=pos2_order,
            seed_victim=seed_victim,
        )

    wall_s = time.perf_counter() - t0
    return TrialResult(
        trial_index=trial_index,
        trial_seed=trial_seed,
        secret=secret,
        pos1_order=pos1_order,
        pos2_order=pos2_order,
        arm_execution_order=arm_order,
        arm_results=arm_results,
        wall_time_s=wall_s,
    )
