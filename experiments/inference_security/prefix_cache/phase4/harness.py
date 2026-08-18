"""Phase 4 attack-side measurement harness: the frozen credible attacker
(`HISTORICAL_ANCHORED_PER_SAMPLE`, exactly Phase 3C/3C-R's Arm B) run
against five defense configurations. No attacker development happens here.

Reuses, via import (never copy):
- `phase3a.alphabet`: ALPHABET, MODEL_NAME
- `phase3a.harness`: sample_secret, snapshot_cache, restore_cache,
  victim_prompt, PREFIX_TEMPLATE, SEPARATOR (via phase3c re-exports)
- `phase3c.harness`: `run_arm` (Arm A/C/D/E — every arm whose victim and
  attacker share one channel, which is every arm except isolation), the
  private `_run_position_sweep`/`_rank_of` helpers (reused for the
  isolation arm's bespoke victim/attacker tenant routing, exactly the
  problem Phase 3A's own `run_arm_c_two_token_isolated` solved the same
  way for its own isolation arm), `ArmResult`/`ProbeRecord`/
  `CandidateAggregate`, `SAMPLES_PER_CANDIDATE`
- `phase3c.probe_construction`: `historical_anchored_probe` (via
  `CONSTRUCTORS["B"]`, used transitively -- never called directly here)
- `defenses.cache_salt_isolation.TenantIsolatedServer`: unmodified

Arm B (isolation) needs its own orchestration function, not because the
attacker changes, but because `phase3c.harness.run_arm` assumes victim and
attacker share one `.submit(prompt)` channel -- true for baseline and noise
arms, false for isolation, where the victim must submit through a
different tenant salt than the attacker probes through. `run_arm_isolation`
below is structured identically to `phase3c.harness.run_arm`'s own body,
reusing every actual measurement/scoring primitive (`_run_position_sweep`,
`_rank_of`, the constructor for arm "B") unmodified -- only the
victim-vs-attacker channel routing differs.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, List, Tuple

from experiments.inference_security.prefix_cache.defenses.cache_salt_isolation import (
    TenantIsolatedServer,
)
from experiments.inference_security.prefix_cache.phase3a.alphabet import (
    ALPHABET,
    MODEL_NAME,
    PREFIX_TEMPLATE,
    SEPARATOR,
)
from experiments.inference_security.prefix_cache.phase3a.harness import (
    restore_cache,
    sample_secret,
    snapshot_cache,
    victim_prompt,
)
from experiments.inference_security.prefix_cache.phase3c.harness import (
    ArmResult,
    SAMPLES_PER_CANDIDATE,
    _rank_of,
    _run_position_sweep,
    run_arm,
)
from experiments.inference_security.prefix_cache.phase4.defenses_adapter import (
    IsolatedAttackerView,
    WallClockNoisyServer,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    PrefixCacheServer,
)

ATTACKER_ARM_LABEL = "B"  # HISTORICAL_ANCHORED_PER_SAMPLE, unchanged from Phase 3C/3C-R
DEFENSE_ARM_LABELS = ["A", "ISO", "NL", "NM", "NH"]
DEFENSE_ARM_NAMES = {
    "A": "SHARED_CACHE_BASELINE",
    "ISO": "TENANT_CACHE_ISOLATION",
    "NL": "TIMING_NOISE_LOW",
    "NM": "TIMING_NOISE_MEDIUM",
    "NH": "TIMING_NOISE_HIGH",
}


def run_arm_isolation(
    *,
    server: PrefixCacheServer,
    secret: Tuple[str, str],
    pos1_order: List[str],
    pos2_order: List[str],
    trial_index: int,
    base_seed: int,
) -> ArmResult:
    """Mirrors `phase3c.harness.run_arm`'s body exactly, except the victim
    submits through the "victim" tenant salt and the attacker probes
    through a separate "attacker" tenant salt -- the two can never share a
    cache prefix by construction (see `defenses/cache_salt_isolation.py`).
    Every measurement/scoring primitive below is imported, not
    reimplemented."""
    t0 = time.perf_counter()
    isolated = TenantIsolatedServer(server=server)
    isolated.register_tenant("victim")
    isolated.register_tenant("attacker")

    restore_cache(server, [])
    isolated.submit("victim", victim_prompt(secret))
    victim_snapshot = snapshot_cache(server)

    attacker_view = IsolatedAttackerView(isolated=isolated, tenant_id="attacker")

    pos1_probes, pos1_agg, chosen1 = _run_position_sweep(
        arm_label=ATTACKER_ARM_LABEL,
        server=attacker_view,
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
        arm_label=ATTACKER_ARM_LABEL,
        server=attacker_view,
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
        arm_label="ISO",
        arm_name=DEFENSE_ARM_NAMES["ISO"],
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
    trial_seed: int
    secret: Tuple[str, str]
    pos1_order: List[str]
    pos2_order: List[str]
    arm_execution_order: List[str]
    arm_results: Dict[str, ArmResult]
    wall_time_s: float


def run_trial(
    trial_index: int,
    base_seed: int,
    noise_amplitudes_ms: Dict[str, float],
) -> TrialResult:
    """Fresh, independently-seeded trial (seed namespace "phase4-...",
    distinct from every prior phase's own namespace). Every arm in this
    trial shares the identical secret, candidate orderings, and (via shared
    base_seed/trial_index) identical deterministic nonce derivation -- only
    the defense differs."""
    import random

    trial_seed = base_seed + trial_index

    secret_rng = random.Random(f"phase4-trial{trial_index}-seed{trial_seed}-secret")
    secret = sample_secret(secret_rng)

    pos1_rng = random.Random(f"phase4-trial{trial_index}-seed{trial_seed}-pos1order")
    pos1_order = list(ALPHABET)
    pos1_rng.shuffle(pos1_order)

    pos2_rng = random.Random(f"phase4-trial{trial_index}-seed{trial_seed}-pos2order")
    pos2_order = list(ALPHABET)
    pos2_rng.shuffle(pos2_order)

    arm_order_rng = random.Random(f"phase4-trial{trial_index}-seed{trial_seed}-armorder")
    arm_order = list(DEFENSE_ARM_LABELS)
    arm_order_rng.shuffle(arm_order)

    t0 = time.perf_counter()
    arm_results: Dict[str, ArmResult] = {}
    for arm_label in arm_order:
        server = PrefixCacheServer(model_name=MODEL_NAME, seed=trial_seed)
        if arm_label == "A":
            result = run_arm(
                arm_label=ATTACKER_ARM_LABEL,
                server=server,
                secret=secret,
                pos1_order=pos1_order,
                pos2_order=pos2_order,
                trial_index=trial_index,
                base_seed=base_seed,
            )
        elif arm_label == "ISO":
            result = run_arm_isolation(
                server=server,
                secret=secret,
                pos1_order=pos1_order,
                pos2_order=pos2_order,
                trial_index=trial_index,
                base_seed=base_seed,
            )
        else:
            noisy = WallClockNoisyServer(
                server=server,
                noise_amplitude_ms=noise_amplitudes_ms[arm_label],
                seed=f"phase4-noise-{arm_label}-trial{trial_index}-seed{trial_seed}",
            )
            result = run_arm(
                arm_label=ATTACKER_ARM_LABEL,
                server=noisy,
                secret=secret,
                pos1_order=pos1_order,
                pos2_order=pos2_order,
                trial_index=trial_index,
                base_seed=base_seed,
            )
        # Re-label to this phase's defense-arm identity (the underlying
        # attacker construction is always "B"/HISTORICAL_ANCHORED_PER_SAMPLE
        # -- arm_label here identifies the DEFENSE, not the attacker).
        result.arm_label = arm_label
        result.arm_name = DEFENSE_ARM_NAMES[arm_label]
        arm_results[arm_label] = result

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
