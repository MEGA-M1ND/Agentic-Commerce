# Track 3 Phase 3B — Cache-State Contamination Ablation

**Research question:** Does cache-reset discipline — how the shared
`PrefixCacheServer` cache is restored or allowed to evolve between timing
probes — causally explain the gap between Phase 2's weak extraction
(~16.67% per-digit accuracy vs. 10% chance) and Phase 3A's 100% exact
extraction? Phase 3A's own result strongly *suggested* this, but that was
an inference drawn across two separately-run phases with several other
things also different, not a controlled causal ablation within one
experiment. Phase 3B isolates cache-reset discipline as the sole
independent variable.

**No paid API calls.** Same real local `gpt2` (124M params, CPU) used in
Phases 2 and 3A.

## Frozen methodology

Both files below were frozen — content finalized, hashed, and recorded
here — **before any Phase 3B timing measurement was taken**. The only
measurement before freeze was one throwaway development smoke test
(seed `88888888`, outside the frozen `base_seed` range `88888880`-`88888909`),
run solely to verify mechanical correctness (all four arms execute, produce
plausible/differentiated predictions) — never part of, and never
influencing, the frozen 30-trial dataset.

| File | SHA256 |
|---|---|
| `methodology_manifest.json` | `5cf332240281d94c704ac0a2e0ba486cabaaa2f90bbf7adf0d7182be13470435` |
| `analysis_plan.json` | `7221303a3cad365c72a1c0e3791e2cef60a617a11abed6857c3fec23979bc6a4` |

## Arms

All four arms run the *identical* sequential 2-position, 10-candidate-per-
position attack (Phase 3A's `SINGLE_TOKEN_SEQUENTIAL` shape, reused per the
frozen spec's explicit instruction) — only the cache-reset policy differs.

| Arm | Name | Role | Reset policy |
|---|---|---|---|
| A | `PER_SAMPLE_RESTORE` | Positive control | Reset before every individual sample |
| B | `PER_CANDIDATE_RESTORE` | Isolates same-candidate self-family contamination | Reset once per candidate |
| C | `ACCUMULATING_CACHE` | **Critical treatment arm** | No reset at all — faithfully reproduces Phase 1/2's real semantics |
| D | `NO_VICTIM_CACHE` | Optional control | Same as C, victim secret never submitted |

30 paired trials, 5 wall-clock samples per candidate (median-scored),
identical secret / candidate-order permutations / sample count / scoring
logic shared across all four arms in a given trial — the reset policy is
the only intentional treatment difference. Arm execution order is
randomized per trial and recorded in the raw artifact.

## Faithfully reproducing Phase 1/2 — and where exact reproduction wasn't possible

Arm C's probes include the exact same per-sample random nonce suffix
(`f"{prompt}\n{secrets.token_hex(4)}"`) that Phase 1/2's real
`TimingOracleAttacker._probe_mean` used, byte-for-byte — this is intrinsic
to how the cache was allowed to evolve, not a separate strategy choice, so
it's reproduced rather than normalized away. Two discrepancies from *exact*
Phase 1/2 reproduction were unavoidable given this phase's pairing
requirements (same candidate order / sample count / scoring across all
arms) and are disclosed in full in `methodology_manifest.json`'s
`arms.C.documented_discrepancies_from_exact_phase1_2_reproduction`: no
calibration step (12 fewer early-contamination opportunities than a real
historical run), and 5 samples/candidate instead of Phase 1/2's shipped
default of 1 (more opportunities for contamination to compound within one
candidate than the real historical protocol had). Both are disclosed, not
adjudicated in advance — the run's own results are what determine whether
either mattered.

## Files in this directory

- `harness.py` — the four arms, trial orchestration, cache-diagnostic
  instrumentation (`cache_size_before`/`cache_size_after` per probe).
  Imports Phase 3A's alphabet and cache-snapshot utilities directly rather
  than duplicating them.
- `statistics.py` — reuses Phase 3A's paired-bootstrap/McNemar/binomial/
  Holm functions via import; adds Spearman rank correlation (new for this
  phase's candidate-order-contamination analysis, hand-verified against a
  textbook ρ=0.8 case before freeze).
- `methodology_manifest.json`, `analysis_plan.json` — frozen, hashed above.
- `runner.py` — executes the 30-trial run and writes `results/phase3b/*`
  (added once methodology is frozen and the full test suite passes, per
  the frozen spec's execution gate).

## Status: complete

30/30 paired trials, 0 infrastructure failures. **Primary causal result is
extremely strong**: Arm A (PER_SAMPLE_RESTORE) 30/30 exact vs. Arm C
(ACCUMULATING_CACHE) 0/30 — corrected exact McNemar p ≈ 1.86 × 10⁻⁹,
bootstrap CI `[1.0, 1.0]`. Arm B (PER_CANDIDATE_RESTORE) also collapsed to
0/30, showing same-candidate self-priming alone (no cross-candidate leakage
at all) is already sufficient to destroy the signal. **But this isn't
unqualified confirmation of the Phase 3A hypothesis**: analyzing the raw
data surfaced a real, previously-undetected confound — Arm A's bare
(anchor-free) probes hit a *degenerate full cache match* for correct
guesses (≈2ms compute vs. ≈35ms for wrong guesses, a 17x gap), a much
easier regime than Phase 1/2's real anchored attacker ever faced, meaning
Arm A's 100% ceiling likely overstates what reset discipline alone would
buy against the real historical attack shape. A real statistics bug (an
imported McNemar formula, silently wrong only for non-central splits) was
also found and fixed during this analysis. Full write-up, including why
this doesn't cleanly fit any single pre-registered outcome:
`results/phase3b/PHASE3B_FINDINGS.md`.

## Relationship to Phase 1/2/3A and Tracks 1/2

No Phase 1, 2, or 3A result file is modified by this phase. No Track 1 or
Track 2 code or result is touched. `server/prefix_cache_server.py` is
reused unmodified via composition; `phase3a/alphabet.py` and select
`phase3a/harness.py` utilities are imported directly, never copied or
altered.
