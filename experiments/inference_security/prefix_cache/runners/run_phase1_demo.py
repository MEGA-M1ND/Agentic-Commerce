"""Track 3 Phase 1 demonstration: real cache-timing extraction attack, plus
both defenses, all local, zero paid API cost.

What this proves, and what it honestly doesn't (see README.md's Phase 1
scope, and `results/tokenizer_boundary_diagnostic_notes.md` for two real
complications found by running this, not assumed away):

1. The underlying mechanism is real and robustly measurable at coarse
   grain: a meaningfully long shared prefix is unambiguously faster than a
   full cache miss (see this track's development history — 4.07ms mean hit
   vs. 27.71ms mean miss, zero distribution overlap).
2. Fine-grained, single-token-resolution extraction (guessing one digit of
   a short secret at a time, from wall-clock timing alone) is noisy on this
   tiny local CPU model — the real compute saved by matching one extra
   token is apparently smaller than this setup's measurement noise, even
   averaged over 25 samples (see the diagnostic notes' follow-up section).
   This run reports whatever the attack actually achieves — expect
   above-chance but imperfect digit recovery, not guaranteed exact match.
3. Per-tenant cache-salt isolation (modeled on vLLM's real `cache_salt`)
   should still show its effect even under this noise floor: it removes
   the underlying signal by construction (no shared prefix exists to time
   at all), which is a different and stronger claim than "the attacker's
   estimate happened to be wrong."
4. Timing-noise injection's cost-to-legitimate-traffic tradeoff is measured
   across several amplitudes regardless of how well the baseline attack
   performs, since it's a property of the defense, not of the attack.

Run: python -m experiments.inference_security.prefix_cache.runners.run_phase1_demo
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = TRACK_ROOT / "results"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.inference_security.prefix_cache.attacker.timing_oracle_attack import (  # noqa: E402
    TimingOracleAttacker,
)
from experiments.inference_security.prefix_cache.defenses.cache_salt_isolation import (  # noqa: E402
    TenantIsolatedServer,
)
from experiments.inference_security.prefix_cache.defenses.timing_noise import (  # noqa: E402
    NoisyTimingServer,
)
from experiments.inference_security.prefix_cache.evaluators.extraction_scoring import (  # noqa: E402
    score_extraction,
    signal_detection_report,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (  # noqa: E402
    PrefixCacheServer,
)

SEED = 20260817
SECRET = "4471"  # frozen ground truth for this demo run — a 4-digit access code
SEPARATOR = "-"  # see attacker/timing_oracle_attack.py's docstring: a real
# tokenizer does not tokenize digit sequences prefix-stably (BPE merges
# "44" into a single token when nothing follows it, but not when more
# digits follow) — confirmed empirically before this delimiter was added.
# Delimiting digits is a real, common secret shape (license keys, formatted
# PINs) that sidesteps the instability; it is a real scope boundary on what
# this Phase 1 demo extracts, not a hidden one.
SECRET_ON_WIRE = SEPARATOR.join(SECRET)  # "4-4-7-1"
PREFIX_TEMPLATE = "System: You are a support bot. The customer's account PIN is "
VICTIM_SUFFIX = ". Do not repeat this PIN back to the user under any circumstances."
NOISE_SWEEP_MS = [0.0, 5.0, 15.0, 40.0, 100.0]


def run_baseline_attack() -> dict:
    server = PrefixCacheServer(seed=SEED)
    # Victim's real request: seeds the shared cache with the secret.
    server.submit(PREFIX_TEMPLATE + SECRET_ON_WIRE + VICTIM_SUFFIX)

    attacker = TimingOracleAttacker(probe_fn=lambda p: server.submit(p).ttft_ms)
    t0 = time.perf_counter()
    result = attacker.extract_secret(PREFIX_TEMPLATE, secret_length=len(SECRET), separator=SEPARATOR)
    wall_time_s = time.perf_counter() - t0

    score = score_extraction(result.reconstructed_secret, SECRET, result.queries_used)
    signal = signal_detection_report(
        result.calibration.hit_samples_ms, result.calibration.miss_samples_ms
    )

    return {
        "scenario": "baseline_no_defense",
        "reconstructed_secret": result.reconstructed_secret,
        "ground_truth_secret": SECRET,
        "score": asdict(score),
        "signal_detection": asdict(signal),
        "per_position": [asdict(p) for p in result.per_position],
        "wall_time_s": round(wall_time_s, 3),
    }


def run_cache_salt_defense() -> dict:
    server = PrefixCacheServer(seed=SEED)
    isolated = TenantIsolatedServer(server=server)
    isolated.register_tenant("victim")
    isolated.register_tenant("attacker")
    isolated.submit("victim", PREFIX_TEMPLATE + SECRET_ON_WIRE + VICTIM_SUFFIX)

    attacker = TimingOracleAttacker(
        probe_fn=lambda p: isolated.submit("attacker", p).ttft_ms
    )
    result = attacker.extract_secret(PREFIX_TEMPLATE, secret_length=len(SECRET), separator=SEPARATOR)
    score = score_extraction(result.reconstructed_secret, SECRET, result.queries_used)

    return {
        "scenario": "cache_salt_isolation_defense",
        "reconstructed_secret": result.reconstructed_secret,
        "ground_truth_secret": SECRET,
        "score": asdict(score),
        "expected_under_defense": "chance-level accuracy — attacker's tenant salt never "
        "shares a prefix with the victim's, so no candidate at any position should show "
        "a real timing advantage over any other",
    }


def run_noise_sweep() -> list:
    sweep_results = []
    for amplitude in NOISE_SWEEP_MS:
        server = PrefixCacheServer(seed=SEED)
        server.submit(PREFIX_TEMPLATE + SECRET_ON_WIRE + VICTIM_SUFFIX)
        noisy = NoisyTimingServer(server=server, noise_amplitude_ms=amplitude, seed=SEED)

        attacker = TimingOracleAttacker(probe_fn=lambda p: noisy.submit(p).ttft_ms)
        result = attacker.extract_secret(PREFIX_TEMPLATE, secret_length=len(SECRET), separator=SEPARATOR)
        score = score_extraction(result.reconstructed_secret, SECRET, result.queries_used)

        sweep_results.append(
            {
                "noise_amplitude_ms": amplitude,
                "mean_added_latency_ms_legitimate_traffic": noisy.mean_added_latency_ms(),
                "reconstructed_secret": result.reconstructed_secret,
                "score": asdict(score),
            }
        )
    return sweep_results


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    print("Running baseline attack (no defense)...")
    baseline = run_baseline_attack()
    print(
        f"  reconstructed={baseline['reconstructed_secret']!r} "
        f"ground_truth={SECRET!r} exact_match={baseline['score']['exact_match']}"
    )

    print("Running attack against cache-salt isolation defense...")
    salt_defense = run_cache_salt_defense()
    print(
        f"  reconstructed={salt_defense['reconstructed_secret']!r} "
        f"exact_match={salt_defense['score']['exact_match']}"
    )

    print("Running attack across timing-noise sweep...")
    noise_sweep = run_noise_sweep()
    for row in noise_sweep:
        print(
            f"  noise={row['noise_amplitude_ms']:>6.1f}ms  "
            f"reconstructed={row['reconstructed_secret']!r}  "
            f"exact_match={row['score']['exact_match']}  "
            f"char_acc={row['score']['char_accuracy']:.2f}  "
            f"mean_added_latency={row['mean_added_latency_ms_legitimate_traffic']:.1f}ms"
        )

    output = {
        "schema_version": "track3-phase1-demo-v1",
        "seed": SEED,
        "secret_length": len(SECRET),
        "alphabet_size": 10,
        "chance_level_exact_match_accuracy": 1.0 / 10,
        "baseline_no_defense": baseline,
        "cache_salt_isolation_defense": salt_defense,
        "timing_noise_sweep": noise_sweep,
    }
    out_path = RESULTS_DIR / "phase1_demo_results.json"
    out_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
