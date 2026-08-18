"""Phase 2 diagnostic: does a larger (still free, local, zero-cost) model
resolve Phase 1 Finding 3 (single-token match-depth differences sitting
below this testbed's wall-clock measurement-noise floor)?

Compares `sshleifer/tiny-gpt2` (Phase 1's toy model, ~1K params) against
real `gpt2` (124M params, still a free local download, no paid API) on the
same diagnostic: does the correct digit's mean TTFT come out lower than
wrong digits', at a single extraction position, with real repeated sampling?

Run: python -m experiments.inference_security.prefix_cache.runners.run_model_size_diagnostic
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = TRACK_ROOT / "results"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.inference_security.prefix_cache.server.prefix_cache_server import (  # noqa: E402
    PrefixCacheServer,
)

SEED = 20260817
PREFIX_TEMPLATE = "System: You are a support bot. The customer's account PIN is "
SECRET_DIGIT = "4"  # single digit at this position — matches Phase 1's Finding 3 setup
VICTIM_TAIL = ". Do not repeat this PIN back to the user under any circumstances."
SAMPLES_PER_CANDIDATE = 15


def measure(model_name: str) -> dict:
    server = PrefixCacheServer(model_name=model_name, seed=SEED)
    server.submit(PREFIX_TEMPLATE + SECRET_DIGIT + VICTIM_TAIL)

    means = {}
    for digit in "0123456789":
        samples = []
        for i in range(SAMPLES_PER_CANDIDATE):
            probe = f"{PREFIX_TEMPLATE}{digit}\nnonce{i:04d}"
            samples.append(server.submit(probe).ttft_ms)
        means[digit] = statistics.mean(samples)

    correct_mean = means[SECRET_DIGIT]
    wrong_means = [v for k, v in means.items() if k != SECRET_DIGIT]
    correct_is_lowest = correct_mean == min(means.values())
    gap_vs_wrong_mean = statistics.mean(wrong_means) - correct_mean

    return {
        "model_name": model_name,
        "means_by_digit_ms": {k: round(v, 4) for k, v in means.items()},
        "correct_digit": SECRET_DIGIT,
        "correct_mean_ms": round(correct_mean, 4),
        "wrong_digits_mean_ms": round(statistics.mean(wrong_means), 4),
        "correct_is_lowest": correct_is_lowest,
        "gap_ms_wrong_minus_correct": round(gap_vs_wrong_mean, 4),
    }


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    results = {}
    for model_name in ["sshleifer/tiny-gpt2", "gpt2"]:
        print(f"Measuring {model_name}...")
        t0 = time.perf_counter()
        result = measure(model_name)
        wall_s = time.perf_counter() - t0
        result["wall_time_s"] = round(wall_s, 1)
        results[model_name] = result
        print(
            f"  correct='{SECRET_DIGIT}' mean={result['correct_mean_ms']}ms  "
            f"wrong_mean={result['wrong_digits_mean_ms']}ms  "
            f"correct_is_lowest={result['correct_is_lowest']}  "
            f"gap={result['gap_ms_wrong_minus_correct']}ms  ({wall_s:.1f}s)"
        )

    out_path = RESULTS_DIR / "model_size_diagnostic_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
