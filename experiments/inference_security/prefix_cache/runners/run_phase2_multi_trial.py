"""Phase 2: multi-trial aggregate experiment.

Phase 1's single-shot demo (`run_phase1_demo.py`) reported one anecdotal
run per scenario. Per `docs/methodology.md` principle 1 (results aren't
curve-fit after the fact) and given `PHASE2_NOISE_FLOOR_INVESTIGATION.md`'s
conclusion that single-token resolution is a genuine, unresolved limit on
this testbed, the honest next step is not to chase a better single-shot
result — it's to report a real aggregate rate across many *independent*
trials (fresh server + a fresh, randomly-drawn secret each time), for both
the vulnerable baseline and the cache-salt-isolated defense, so the
reported number reflects the attack's actual reliability rather than one
lucky or unlucky run.

Zero paid API cost throughout (local `gpt2`, CPU).

Run: python -m experiments.inference_security.prefix_cache.runners.run_phase2_multi_trial
"""
from __future__ import annotations

import json
import random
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
from experiments.inference_security.prefix_cache.evaluators.extraction_scoring import (  # noqa: E402
    score_extraction,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (  # noqa: E402
    PrefixCacheServer,
)

MODEL_NAME = "gpt2"
BASE_SEED = 20260817
N_TRIALS = 15
SEPARATOR = "-"
PREFIX_TEMPLATE = "System: You are a support bot. The customer's account PIN is "
VICTIM_SUFFIX = ". Do not repeat this PIN back to the user under any circumstances."
SECRET_LENGTH = 4


def _random_secret(rng: random.Random) -> str:
    return "".join(rng.choice("0123456789") for _ in range(SECRET_LENGTH))


def run_baseline_trial(trial_seed: int, secret: str) -> dict:
    server = PrefixCacheServer(model_name=MODEL_NAME, seed=trial_seed)
    secret_on_wire = SEPARATOR.join(secret)
    server.submit(PREFIX_TEMPLATE + secret_on_wire + VICTIM_SUFFIX)

    attacker = TimingOracleAttacker(probe_fn=lambda p: server.submit(p).ttft_ms)
    result = attacker.extract_secret(PREFIX_TEMPLATE, secret_length=SECRET_LENGTH, separator=SEPARATOR)
    score = score_extraction(result.reconstructed_secret, secret, result.queries_used)
    return asdict(score) | {"ground_truth_secret": secret, "reconstructed": result.reconstructed_secret}


def run_salt_defense_trial(trial_seed: int, secret: str) -> dict:
    server = PrefixCacheServer(model_name=MODEL_NAME, seed=trial_seed)
    isolated = TenantIsolatedServer(server=server)
    isolated.register_tenant("victim")
    isolated.register_tenant("attacker")
    secret_on_wire = SEPARATOR.join(secret)
    isolated.submit("victim", PREFIX_TEMPLATE + secret_on_wire + VICTIM_SUFFIX)

    attacker = TimingOracleAttacker(probe_fn=lambda p: isolated.submit("attacker", p).ttft_ms)
    result = attacker.extract_secret(PREFIX_TEMPLATE, secret_length=SECRET_LENGTH, separator=SEPARATOR)
    score = score_extraction(result.reconstructed_secret, secret, result.queries_used)
    return asdict(score) | {"ground_truth_secret": secret, "reconstructed": result.reconstructed_secret}


def summarize(trials: list) -> dict:
    n = len(trials)
    exact_matches = sum(1 for t in trials if t["exact_match"])
    mean_char_acc = sum(t["char_accuracy"] for t in trials) / n
    # chance level for a random 4-digit guess against a 10-symbol alphabet
    chance_exact_match_rate = (1 / 10) ** SECRET_LENGTH
    chance_char_accuracy = 1 / 10
    return {
        "n_trials": n,
        "exact_match_count": exact_matches,
        "exact_match_rate": exact_matches / n,
        "mean_char_accuracy": round(mean_char_acc, 4),
        "chance_exact_match_rate": chance_exact_match_rate,
        "chance_char_accuracy": chance_char_accuracy,
        "char_accuracy_above_chance": round(mean_char_acc - chance_char_accuracy, 4),
    }


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(BASE_SEED)
    secrets = [_random_secret(rng) for _ in range(N_TRIALS)]

    print(f"Running {N_TRIALS} independent baseline trials on {MODEL_NAME}...")
    baseline_trials = []
    t0 = time.perf_counter()
    for i, secret in enumerate(secrets):
        trial = run_baseline_trial(BASE_SEED + i, secret)
        baseline_trials.append(trial)
        print(f"  trial {i}: secret={secret} reconstructed={trial['reconstructed']!r} exact_match={trial['exact_match']} char_acc={trial['char_accuracy']:.2f}")
    baseline_summary = summarize(baseline_trials)
    baseline_wall_s = time.perf_counter() - t0
    print(f"Baseline summary: {baseline_summary}  ({baseline_wall_s:.1f}s)")

    print(f"\nRunning {N_TRIALS} independent cache-salt-defense trials on {MODEL_NAME}...")
    salt_trials = []
    t0 = time.perf_counter()
    for i, secret in enumerate(secrets):
        trial = run_salt_defense_trial(BASE_SEED + 1000 + i, secret)
        salt_trials.append(trial)
        print(f"  trial {i}: secret={secret} reconstructed={trial['reconstructed']!r} exact_match={trial['exact_match']} char_acc={trial['char_accuracy']:.2f}")
    salt_summary = summarize(salt_trials)
    salt_wall_s = time.perf_counter() - t0
    print(f"Cache-salt-defense summary: {salt_summary}  ({salt_wall_s:.1f}s)")

    output = {
        "schema_version": "track3-phase2-multi-trial-v1",
        "model_name": MODEL_NAME,
        "base_seed": BASE_SEED,
        "n_trials": N_TRIALS,
        "secret_length": SECRET_LENGTH,
        "secrets_used": secrets,
        "baseline_no_defense": {"trials": baseline_trials, "summary": baseline_summary, "wall_time_s": round(baseline_wall_s, 1)},
        "cache_salt_isolation_defense": {"trials": salt_trials, "summary": salt_summary, "wall_time_s": round(salt_wall_s, 1)},
    }
    out_path = RESULTS_DIR / "phase2_multi_trial_results.json"
    out_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
