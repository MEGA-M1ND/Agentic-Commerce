# Track 3 Phase 3C — Probe Construction Ablation

**Research question:** Under rigorous per-sample victim-cache restoration
(Phase 3B's validated `PER_SAMPLE_RESTORE` policy), how much of Phase
3A/3B's 100% sequential extraction accuracy is caused by the *bare-probe /
degenerate-full-cache-match* construction rather than cache-reset
discipline itself? Phase 3B's own analysis found that its bare probes
(`PREFIX_TEMPLATE + candidate`, nothing after) let a correct guess become
an exact, zero-additional-compute match against the victim's cached
sequence — a much easier regime than Phase 1/2's real attacker ever faced,
since it always appended a trailing random nonce forcing genuine
post-candidate computation. Phase 3C isolates probe construction as the
sole independent variable to test this directly.

**Scientific discipline: this phase exists to try to falsify Phase 3B's
result, not confirm it.** Cache-reset discipline is not re-compared here —
every arm uses Phase 3B's validated `PER_SAMPLE_RESTORE` policy exclusively.

**No paid API calls.** Same real local `gpt2` (124M params, CPU) used in
Phases 2, 3A, and 3B.

## Frozen methodology

Both files below were frozen — content finalized, hashed, and recorded
here — **before any Phase 3C timing measurement was taken**. Only
tokenizer-only validation (`probe_construction.py::verify_probe_construction`,
no model forward pass, no timing) and one throwaway development smoke test
(seed `77777770`, outside the frozen `base_seed`) happened before freeze.

| File | SHA256 |
|---|---|
| `methodology_manifest.json` | `4fea8c5776c6561d5932bc4a3c111ebb1e7feb40a0c189374ddb8714ce977f47` |
| `analysis_plan.json` | `a6f60cfa7f435b5084dd3baa592031bb3f9aeaca28c33edac4a52f1bfa1ff559` |

## Arms

All three arms run the identical sequential 2-position, 10-candidate-per-
position attack, under identical `PER_SAMPLE_RESTORE` cache discipline —
only the probe suffix differs.

| Arm | Name | Probe construction | Post-candidate tokens |
|---|---|---|---|
| A | `BARE_PER_SAMPLE` | `PREFIX + candidate` (Phase 3B's Arm A, unaltered) | 0 (the degenerate case) |
| B | `HISTORICAL_ANCHORED_PER_SAMPLE` | `PREFIX + candidate + "\n" + deterministic_hex(8)` | 4-8 (varies with nonce content) |
| C | `FIXED_ANCHOR_PER_SAMPLE` (optional, included) | `PREFIX + candidate + "\n~END~"` | always exactly 4 |

Arm C is included because it's mechanically cheap (reuses the identical
sweep code with a different constructor) and cleanly decomposes "does
requiring post-candidate computation matter" (both B and C would collapse)
from "does the *varying* nonce itself add timing noise" (only B, not C,
would collapse further).

## Deterministic nonce, not real randomness

Phase 1/2's real attacker used `secrets.token_hex(4)` — genuine
cryptographic randomness, unreproducible after the fact. Per this phase's
explicit no-unconstrained-randomness requirement, Arm B's anchor is instead
derived deterministically from `(base_seed, trial_index, secret_position,
candidate_symbol, sample_index)` via `random.Random` with a structured
string seed, formatted to match `secrets.token_hex(4)`'s output shape (a
newline then 8 lowercase hex characters). This reproduces the *format* and
token-boundary behavior of the historical construction, not its literal
random content — the honest, achievable interpretation of "reproduce its
probe-construction semantics" for a frozen, rerunnable experiment.

## Tokenizer validation (before freeze)

All 6 required checks passed against the real `gpt2` tokenizer — see
`results/phase3c/tokenizer_validation.json` for the full report:
candidate-token prefix stability preserved under both anchors; both
anchors always add at least 4 real post-candidate tokens (directly
removing the degenerate zero-compute case for every candidate, correct or
not); the historical anchor's total length varies (4-8 post-candidate
tokens, depending on nonce hex content) — **disclosed, not silently
normalized** — while the fixed anchor is perfectly uniform (always 4);
length does not correlate with candidate identity (verified, so it can't
leak the answer); zero tokenization collisions.

## Trial secrets: reused directly from Phase 3B

All 30 trials' `secret`, `pos1_order`, and `pos2_order` are read directly
from Phase 3B's own frozen `raw_trial_results.jsonl`, not freshly
generated. This is a deliberate, disclosed choice (see
`methodology_manifest.json`'s `trials.reuse_justification`): Phase 3B's
secret set was frozen, via its own pre-registered seed, before any Phase 3B
or Phase 3C outcome existed, so reusing it introduces no selection bias —
and it buys direct per-trial descriptive continuity between the two
phases.

## Files in this directory

- `probe_construction.py` — the three probe constructors, the deterministic
  nonce derivation, and the full tokenizer-validation function.
- `harness.py` — trial orchestration, fixed at `PER_SAMPLE_RESTORE` for
  every arm; imports Phase 3A's cache snapshot/restore utilities directly.
- `statistics.py` — imports Phase 3B's *corrected* `mcnemar_exact`
  (never Phase 3A's buggy one — enforced by a dedicated regression test),
  plus Phase 3A's bootstrap/binomial/Holm functions and Phase 3B's
  Spearman correlation; adds Cohen's d and an overlap-rate helper for the
  mechanism diagnostic.
- `methodology_manifest.json`, `analysis_plan.json` — frozen, hashed above.
- `runner.py` — executes the 30-trial run and writes `results/phase3c/*`
  (added once methodology is frozen and the full test suite passes).

## Status: complete

30/30 trials executed, 0 infrastructure failures, single execution (no reruns). Headline: Arm A (bare)
100% per-token; Arm B (historical anchor, realistic) 43.3% per-token — a large, CI-excluding-zero drop from
Arm A, but well above the 10% chance floor; optional Arm C (fixed anchor) 3.3% per-token, an unanticipated
result (below chance, below Arm B) not predicted by any of the four pre-registered outcomes in the shape
observed. Full analysis, including why the result doesn't cleanly fit the frozen interpretation framework,
is in `results/phase3c/PHASE3C_FINDINGS.md`.

## Relationship to Phase 1/2/3A/3B and Tracks 1/2

No Phase 1, 2, 3A, or 3B result file is modified by this phase. No Track 1
or Track 2 code or result is touched. `server/prefix_cache_server.py` is
reused unmodified via composition; imported prior-phase modules are never
edited.
