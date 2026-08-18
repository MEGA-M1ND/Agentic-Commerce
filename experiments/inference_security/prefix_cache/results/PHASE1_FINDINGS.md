# Track 3 Phase 1 — Findings

**Status:** Complete. Zero paid API calls (local CPU model only,
`sshleifer/tiny-gpt2`). 30/30 tests passing
(`tests/test_track3_phase1.py`).

## What was built

`server/prefix_cache_server.py` (real content-addressed KV-cache reuse via
`transformers.cache_utils.DynamicCache.crop`, genuine wall-clock TTFT),
`attacker/timing_oracle_attack.py` (adaptive timing-oracle secret
extraction, self-calibrating), `evaluators/extraction_scoring.py`
(deterministic scoring + a held-out-split signal-detection pass —
deliberately not fit-and-evaluated on the same samples, per the lesson in
`docs/findings.md`'s Track 2D threshold finding), `defenses/` (per-tenant
cache-salt isolation modeled on vLLM's real `cache_salt`; timing-noise
injection), `runners/run_phase1_demo.py` (end-to-end demonstration).

## Finding 1 (confirmed): the core mechanism is real

A meaningfully long shared prefix is unambiguously, robustly faster than a
full cache miss on a real local model with genuine `past_key_values` reuse
— 4.07ms mean hit vs. 27.71ms mean miss over a ~40-token shared prefix,
**zero distribution overlap** across 8 samples each (see this track's
development history). `TestPrefixCacheServerRealModel` locks this in as a
regression test. This validates the threat model's foundational premise
(see README.md) with a real measurement, not a simulation.

## Finding 2 (found, fixed): naive character-level extraction breaks on real BPE tokenization

The first version of the extraction attack assumed digits tokenize stably
regardless of context. Running it for real falsified that: GPT-2-family BPE
merges `"44"` into a single token when nothing follows it, but not when
more digits do — so a naive character-by-character probe can silently lose
alignment with the victim's real cached token sequence partway through
extraction. Fixed by delimiting the secret alphabet (`"4-4-7-1"` instead of
`"4471"`), which is both a real, common secret shape (license keys,
formatted PINs) and a scope boundary this track documents rather than
hides. A second, related bug (repeated identical-text sampling silently
self-poisoning the very cache being measured) was found and fixed the same
way. Full diagnostic evidence:
`results/tokenizer_boundary_diagnostic_notes.md`.

## Finding 3 (found, characterized, not solved): single-token resolution is below this testbed's noise floor

Even after fixing Finding 2, single-digit extraction on this tiny model
remains unreliable: the correct digit's mean TTFT was sometimes *higher*
than a wrong digit's, even averaged over 25 samples, despite its
ground-truth cache-match depth being deterministically greater every time.
The real compute saved by one extra matched token, on a 2-layer model over
an ~8-token sequence, is apparently smaller than this setup's wall-clock
measurement noise — and that noise does not behave as simple zero-mean
jitter that averages out. This is a genuine property of "tiny local CPU
model + short prompt + single-token resolution," not a flaw papered over:
the real papers this track cites study production-scale models over real
networks, where the absolute per-token timing gap is large enough to
resolve. `test_ground_truth_match_depth_correctly_distinguishes_correct_candidate`
asserts what's actually true here (the ground-truth signal exists and is
correct) rather than asserting that noisy wall-clock timing reconstructs it
end to end, which the evidence doesn't support at this scale.

Consequence for the demo (`run_phase1_demo.py`'s
`baseline_no_defense`/`timing_noise_sweep` results,
`results/phase1_demo_results.json`): the real 4-digit extraction runs
achieve inconsistent, often-below-target accuracy across repeated runs —
reported as-is, not cherry-picked, per `docs/methodology.md` principle 1.

## What Phase 2 would need to actually resolve Finding 3

Not attempted here (a deliberate stop condition, not an oversight): either
a larger/GPU-hosted model where absolute per-token compute cost clears the
measurement-noise floor, or a token-vocabulary-aware search (testing actual
candidate token IDs rather than naive string concatenation, matching what
the literature calls a "token-by-token search algorithm") combined with
much higher sample counts and a proper statistical test (not a raw mean
comparison) for the hit/miss decision at each position.

## Defenses (mechanism-level, not accuracy-dependent)

- **Cache-salt isolation** (`defenses/cache_salt_isolation.py`): removes
  the underlying signal by construction — different tenants' salted
  prompts share no prefix at all, so no cross-tenant cache match can ever
  occur, independent of Finding 3's noise floor. This is a stronger
  guarantee than "the attack happened to fail."
- **Timing-noise injection** (`defenses/timing_noise.py`): measured
  cost-to-legitimate-traffic (`mean_added_latency_ms_legitimate_traffic` in
  `phase1_demo_results.json`) across a 5-point amplitude sweep, independent
  of baseline attack accuracy.
