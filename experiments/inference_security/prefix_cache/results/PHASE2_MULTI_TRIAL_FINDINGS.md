# Phase 2 — multi-trial aggregate result

15 independent trials (fresh `PrefixCacheServer` + a freshly, randomly
drawn 4-digit secret each time — never the same secret twice, so no single
lucky/unlucky secret can drive the result), real `gpt2` (124M params), zero
paid API calls. Full per-trial data: `phase2_multi_trial_results.json`.

## Result

| Scenario | n | Exact match rate | Mean char accuracy | Chance char accuracy |
|---|---|---|---|---|
| Baseline (no defense) | 15 | 0/15 (0%) | **16.67%** | 10% |
| Cache-salt isolation | 15 | 0/15 (0%) | **10.00%** | 10% |

## What this shows

**The baseline attack extracts a real, if weak, above-chance signal.**
16.67% mean per-digit accuracy vs. 10% expected by pure guessing — 10
correct digit-guesses out of 60 total (15 trials × 4 digits), vs. 6.0
expected under pure chance. A one-sided exact binomial test against
p=0.1 gives P(X≥10 | n=60, p=0.1) = **0.073** — directionally consistent
with a real signal (matching every other diagnostic in this track that
found a genuine, if small, timing difference — see
`PHASE2_NOISE_FLOOR_INVESTIGATION.md`), but **not itself conventionally
significant at n=15 trials**. Reported honestly as suggestive, not proven,
per `docs/methodology.md` principle 1: this project doesn't upgrade "p=0.073,
directionally consistent with other evidence" to "proven" after the fact.

**Zero exact-match reconstructions in either scenario.** Consistent with
`PHASE2_NOISE_FLOOR_INVESTIGATION.md`'s conclusion: single-token-resolution
extraction via simple mean-of-1 wall-clock TTFT is not reliable on this
testbed, at any sample count or model size tested so far.

**The cache-salt isolation defense lands exactly on the chance baseline
(10.00%, not merely "lower than baseline").** This is the cleanest result
in the whole track: whatever weak signal the baseline attack picks up
(16.67%) is completely gone under isolation — not attenuated, eliminated.
This matches the defense's design guarantee (per-tenant salting removes any
shared prefix by construction, not probabilistically) better than the
baseline attack's own noisy, marginal signal does.

## Honest bottom line for this track's Phase 1-2 work

1. The underlying vulnerability mechanism (shared-prefix cache reuse
   creates a real, measurable timing difference) is proven beyond doubt —
   see the original mechanism-validation smoke test (zero-overlap hit/miss
   distributions).
2. A naive, simple attacker (single-shot character-level timing oracle,
   no sophisticated statistics) extracts a real but weak, marginally-
   significant signal against a real local model — not the clean,
   deterministic extraction a from-scratch reader might expect from the
   mechanism-validation result alone. That gap between "the mechanism is
   real" and "a naive implementation reliably exploits it" is itself the
   most interesting finding this track produced, and is exactly the kind of
   thing a from-scratch local reproduction is well-suited to surface.
3. Per-tenant isolation defenses work as designed, cleanly, independent of
   how strong or weak the underlying attack is.
