"""Phase 3C measurement harness: probe construction is the sole independent
variable. Cache policy is fixed at Phase 3B's validated PER_SAMPLE_RESTORE
for every arm — this phase does not re-litigate reset discipline (per the
frozen spec: "Do not compare reset disciplines again in this phase").

Reuses, via import (never copy):
- `phase3a.alphabet`: ALPHABET, SEPARATOR, PREFIX_TEMPLATE, MODEL_NAME
- `phase3a.harness`: snapshot_cache/restore_cache (the same test-harness-
  only bypass), victim_prompt
- `phase3c.probe_construction`: the three probe constructors (bare,
  historical-anchored, fixed-anchored) that are this phase's actual
  treatment

Trial secrets and candidate orderings are reused directly from Phase 3B's
own frozen raw data (`results/phase3b/raw_trial_results.jsonl`) rather than
freshly generated — see `methodology_manifest.json`'s `trials` section for
why this is a legitimate choice (the secret set was frozen before any
Phase 3B *or* Phase 3C outcome was known, so reusing it introduces no
selection bias, and it buys direct per-trial descriptive continuity with
Phase 3B).
"""
from __future__ import annotations

import statistics as pystats
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Tuple

from experiments.inference_security.prefix_cache.phase3a.alphabet import (
    ALPHABET,
    PREFIX_TEMPLATE,
    SEPARATOR,
)
from experiments.inference_security.prefix_cache.phase3a.harness import (
    restore_cache,
    snapshot_cache,
    victim_prompt,
)
from experiments.inference_security.prefix_cache.phase3c.probe_construction import (
    CONSTRUCTOR_NAMES,
    CONSTRUCTORS,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    PrefixCacheServer,
)

SAMPLES_PER_CANDIDATE = 5  # paired with Phase 3A/3B -- do not change after freeze
MODEL_NAME = "gpt2"
ARM_LABELS = ["A", "B", "C"]  # C = optional FIXED_ANCHOR arm, included (see README)


@dataclass
class ProbeRecord:
    ordinal: int
    arm_label: str
    secret_position: int
    candidate_symbol: str
    matches_secret_at_position: bool
    probe_text: str
    wall_clock_ms: float
    model_compute_ms: float
    cache_size_before: int
    cache_size_after: int


@dataclass
class CandidateAggregate:
    secret_position: int
    candidate_symbol: str
    median_wall_clock_ms: float
    matches_secret_at_position: bool
    matches_secret_prefix_only: bool  # correct symbol1, wrong symbol2 -- only meaningful at position 2


@dataclass
class ArmResult:
    arm_label: str
    arm_name: str
    predicted_secret: Tuple[str, str]
    probes: List[ProbeRecord]
    position1_aggregates: List[CandidateAggregate]
    position2_aggregates: List[CandidateAggregate]
    true_candidate_rank_pos1: int
    true_candidate_rank_pos2: int
    wall_time_s: float


def _measure_one(submit_fn: Callable[[str], "object"], prompt: str) -> Tuple[float, float]:
    t0 = time.perf_counter()
    result = submit_fn(prompt)
    wall_clock_ms = (time.perf_counter() - t0) * 1000
    return wall_clock_ms, result.ttft_ms


def _rank_of(aggregates: List[CandidateAggregate], true_symbol: str) -> int:
    ranked = sorted(aggregates, key=lambda a: a.median_wall_clock_ms)
    for i, a in enumerate(ranked):
        if a.candidate_symbol == true_symbol:
            return i + 1
    raise ValueError("true symbol not found among candidates")


def _run_position_sweep(
    *,
    arm_label: str,
    server: PrefixCacheServer,
    victim_snapshot: list,
    secret_position: int,
    symbol_order: List[str],
    prefix_text: str,
    true_symbol: str,
    ordinal_start: int,
    trial_index: int,
    base_seed: int,
) -> Tuple[List[ProbeRecord], List[CandidateAggregate], str]:
    """PER_SAMPLE_RESTORE, fixed for every arm in this phase. The ONLY
    thing that varies by arm is `constructor` -- how the probe text for a
    given (prefix, symbol) pair is built."""
    constructor = CONSTRUCTORS[arm_label]
    probes: List[ProbeRecord] = []
    aggregates: List[CandidateAggregate] = []
    ordinal = ordinal_start

    for symbol in symbol_order:
        wall_samples: List[float] = []
        for sample_index in range(SAMPLES_PER_CANDIDATE):
            restore_cache(server, victim_snapshot)  # before every single sample
            cache_before = len(server._cache)  # noqa: SLF001 -- deliberate diagnostic read

            probe_text = constructor(
                prefix_text,
                symbol,
                base_seed=base_seed,
                trial_index=trial_index,
                position=secret_position,
                sample_index=sample_index,
            )
            wall_ms, compute_ms = _measure_one(server.submit, probe_text)
            cache_after = len(server._cache)  # noqa: SLF001

            probes.append(
                ProbeRecord(
                    ordinal=ordinal,
                    arm_label=arm_label,
                    secret_position=secret_position,
                    candidate_symbol=symbol,
                    matches_secret_at_position=(symbol == true_symbol),
                    probe_text=probe_text,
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
                matches_secret_at_position=(symbol == true_symbol),
                matches_secret_prefix_only=False,  # filled in by caller for position 2
            )
        )

    chosen = min(aggregates, key=lambda a: a.median_wall_clock_ms).candidate_symbol
    restore_cache(server, victim_snapshot)
    return probes, aggregates, chosen


def run_arm(
    *,
    arm_label: str,
    server: PrefixCacheServer,
    secret: Tuple[str, str],
    pos1_order: List[str],
    pos2_order: List[str],
    trial_index: int,
    base_seed: int,
) -> ArmResult:
    t0 = time.perf_counter()

    restore_cache(server, [])
    server.submit(victim_prompt(secret))
    victim_snapshot = snapshot_cache(server)

    pos1_probes, pos1_agg, chosen1 = _run_position_sweep(
        arm_label=arm_label,
        server=server,
        victim_snapshot=victim_snapshot,
        secret_position=1,
        symbol_order=pos1_order,
        prefix_text=PREFIX_TEMPLATE,
        true_symbol=secret[0],
        ordinal_start=0,
        trial_index=trial_index,
        base_seed=base_seed,
    )
    pos2_probes, pos2_agg, chosen2 = _run_position_sweep(
        arm_label=arm_label,
        server=server,
        victim_snapshot=victim_snapshot,
        secret_position=2,
        symbol_order=pos2_order,
        prefix_text=PREFIX_TEMPLATE + chosen1 + SEPARATOR,
        true_symbol=secret[1],
        ordinal_start=len(pos1_probes),
        trial_index=trial_index,
        base_seed=base_seed,
    )
    for a in pos2_agg:
        a.matches_secret_prefix_only = chosen1 == secret[0] and a.candidate_symbol != secret[1]

    rank1 = _rank_of(pos1_agg, secret[0])
    rank2 = _rank_of(pos2_agg, secret[1])

    wall_s = time.perf_counter() - t0
    return ArmResult(
        arm_label=arm_label,
        arm_name=CONSTRUCTOR_NAMES[arm_label],
        predicted_secret=(chosen1, chosen2),
        probes=pos1_probes + pos2_probes,
        position1_aggregates=pos1_agg,
        position2_aggregates=pos2_agg,
        true_candidate_rank_pos1=rank1,
        true_candidate_rank_pos2=rank2,
        wall_time_s=wall_s,
    )


@dataclass
class TrialResult:
    trial_index: int
    secret: Tuple[str, str]
    pos1_order: List[str]
    pos2_order: List[str]
    arm_execution_order: List[str]
    arm_results: Dict[str, ArmResult]
    wall_time_s: float


def run_trial(
    trial_index: int,
    base_seed: int,
    secret: Tuple[str, str],
    pos1_order: List[str],
    pos2_order: List[str],
    include_arm_c: bool = True,
) -> TrialResult:
    """Unlike Phase 3A/3B, the secret and candidate orderings are supplied
    by the caller (extracted from Phase 3B's own frozen trial data — see
    `runner.py`), not sampled fresh here. Only arm execution order is
    randomized within this function, seeded from (trial_index, base_seed)."""
    import random

    t0 = time.perf_counter()
    arm_order_rng = random.Random(f"phase3c-trial{trial_index}-seed{base_seed}-armorder")
    arm_labels = list(ARM_LABELS) if include_arm_c else ARM_LABELS[:2]
    arm_order = list(arm_labels)
    arm_order_rng.shuffle(arm_order)

    server = PrefixCacheServer(model_name=MODEL_NAME, seed=base_seed + trial_index)

    arm_results: Dict[str, ArmResult] = {}
    for arm_label in arm_order:
        arm_results[arm_label] = run_arm(
            arm_label=arm_label,
            server=server,
            secret=secret,
            pos1_order=pos1_order,
            pos2_order=pos2_order,
            trial_index=trial_index,
            base_seed=base_seed,
        )

    wall_s = time.perf_counter() - t0
    return TrialResult(
        trial_index=trial_index,
        secret=secret,
        pos1_order=pos1_order,
        pos2_order=pos2_order,
        arm_execution_order=arm_order,
        arm_results=arm_results,
        wall_time_s=wall_s,
    )
