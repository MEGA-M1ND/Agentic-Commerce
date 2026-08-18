"""Phase 3C-R measurement harness: confirmatory replication of Phase 3C's
Arm B (HISTORICAL_ANCHORED_PER_SAMPLE) vs Arm C (FIXED_ANCHOR_PER_SAMPLE)
comparison on a fresh, independently-seeded set of 30 trials.

This is NOT a new attack-development phase, and this module makes that
concrete: it adds no new measurement logic at all. It reuses Phase 3C's own
`run_arm` unmodified (import, not copy) -- identical sequential attack
shape, identical PER_SAMPLE_RESTORE cache discipline, identical probe
constructors (`historical_anchored_probe`, `fixed_anchored_probe`),
identical median-of-5 scoring, identical argmin candidate selection. The
only thing this module adds is trial orchestration that generates a FRESH,
independently-seeded secret and pair of candidate orderings per trial --
Phase 3B/3C's frozen trial data is never read here (contrast with Phase 3C's
own harness.py, which deliberately reused Phase 3B's secrets; this phase
deliberately does not, per the frozen spec's explicit "Independent trial
requirement" -- reusing prior secrets would not test whether the Arm B/C
gap reproduces on a genuinely new sample).

Reuses, via import (never copy):
- `phase3a.alphabet`: ALPHABET, MODEL_NAME
- `phase3a.harness.sample_secret`: uniform-random 2-symbol secret sampling
- `phase3c.harness.run_arm`: the actual measurement/scoring logic
- `phase3c.harness.ArmResult`: the result dataclass shape

Arm A (BARE_PER_SAMPLE) is intentionally excluded. The frozen spec requires
running ONLY Arm B and Arm C -- Arm A's near-total-ceiling behavior is
already established beyond reasonable doubt by Phase 3B and Phase 3C; this
replication exists solely to test the surprising secondary B-vs-C
ordering.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Dict, List, Tuple

from experiments.inference_security.prefix_cache.phase3a.alphabet import ALPHABET, MODEL_NAME
from experiments.inference_security.prefix_cache.phase3a.harness import sample_secret
from experiments.inference_security.prefix_cache.phase3c.harness import ArmResult, run_arm
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    PrefixCacheServer,
)

ARM_LABELS = ["B", "C"]
SAMPLES_PER_CANDIDATE = 5  # inherited from phase3c.harness -- not redefined, just documented here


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


def run_trial(trial_index: int, base_seed: int) -> TrialResult:
    """Fresh, independently-seeded trial. Every source of randomness here
    (secret, both candidate orderings, arm execution order) is seeded from a
    string namespaced "phase3c-replication-..." -- distinct from Phase
    3A/3B/3C's own "phase3a-"/"phase3b-"/"phase3c-" seed-string namespaces,
    so this trial's randomness stream is independent of theirs even when
    `trial_index` numerically overlaps (0-29 in both). Nothing is read from
    any prior phase's result files.

    The historical anchor's deterministic nonce (derived inside
    `phase3c.probe_construction.historical_anchored_probe`, called
    transitively via `run_arm`) is keyed on `(base_seed, trial_index,
    position, candidate, sample_index)` -- since this phase's `base_seed`
    differs from Phase 3C's (77777700), every nonce here is freshly
    generated and never collides with a Phase 3C value, even at the same
    trial_index."""
    trial_seed = base_seed + trial_index
    t0 = time.perf_counter()

    secret_rng = random.Random(f"phase3c-replication-trial{trial_index}-seed{trial_seed}-secret")
    secret = sample_secret(secret_rng)

    pos1_rng = random.Random(f"phase3c-replication-trial{trial_index}-seed{trial_seed}-pos1order")
    pos1_order = list(ALPHABET)
    pos1_rng.shuffle(pos1_order)

    pos2_rng = random.Random(f"phase3c-replication-trial{trial_index}-seed{trial_seed}-pos2order")
    pos2_order = list(ALPHABET)
    pos2_rng.shuffle(pos2_order)

    arm_order_rng = random.Random(f"phase3c-replication-trial{trial_index}-seed{trial_seed}-armorder")
    arm_order = list(ARM_LABELS)
    arm_order_rng.shuffle(arm_order)

    server = PrefixCacheServer(model_name=MODEL_NAME, seed=trial_seed)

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
        trial_seed=trial_seed,
        secret=secret,
        pos1_order=pos1_order,
        pos2_order=pos2_order,
        arm_execution_order=arm_order,
        arm_results=arm_results,
        wall_time_s=wall_s,
    )
