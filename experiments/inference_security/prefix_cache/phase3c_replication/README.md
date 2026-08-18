# Track 3 Phase 3C-R — Independent Anchored-Probe Replication

**This is NOT a new attack-development phase.** It is a confirmatory
replication of the single most surprising secondary result from Phase 3C:
the optional Arm C (`FIXED_ANCHOR_PER_SAMPLE`) scoring *below chance and
below* Arm B (`HISTORICAL_ANCHORED_PER_SAMPLE`) — the opposite of the
pre-registered `OUTCOME_D` expectation. Phase 3C's own findings doc treated
this as a genuine open question (single-run result, no p-hacking discipline
prohibits a confirmatory rerun *within* that phase). This phase is that
rerun, on a fresh, independent sample.

**Research question:** Does the Phase 3C performance gap between
`HISTORICAL_ANCHORED_PER_SAMPLE` (Arm B) and `FIXED_ANCHOR_PER_SAMPLE`
(Arm C) reproduce on a fresh independent sample of secrets, candidate
orderings, and nonce values?

**No paid API calls.** Same real local `gpt2` (124M params, CPU) used in
every prior Track 3 phase.

## What this phase does NOT do

- Does not explain the mechanism behind Phase 3C's Arm C inversion.
- Does not tune either arm's probe construction.
- Does not add new probe constructions.
- Does not change Arm B based on the Phase 3C result.
- Does not run Arm A (`BARE_PER_SAMPLE`) — its near-total ceiling is already
  established beyond reasonable doubt by Phase 3B and Phase 3C.

## Frozen methodology

Both files below were frozen — content finalized, hashed, and recorded
here — **before any Phase 3C-R timing measurement was taken**. Only
tokenizer-only validation (no model forward pass, no timing) happened
before freeze.

| File | SHA256 |
|---|---|
| `methodology_manifest.json` | `65e83812b24342105721dbd4fb4e25b5ac13d792caafa893a8726f0903431c1f` |
| `analysis_plan.json` | `df2379e29fcbeb1e56e3e997bc3600cf5569f1cd63cedff89bffce2c0102912c` |

## Reuse, not reimplementation

This phase adds exactly one new function: `harness.py::run_trial`, which
generates a **fresh, independently-seeded** secret and pair of candidate
orderings per trial (seed strings namespaced `"phase3c-replication-..."`,
distinct from Phase 3A/3B/3C's own `"phase3a-"`/`"phase3b-"`/`"phase3c-"`
namespaces). Everything else — the sequential attack shape, PER_SAMPLE_RESTORE
cache discipline, both probe constructions, all scoring/statistics — is
imported unmodified from `phase3c.harness` and `phase3c.probe_construction`.
`statistics.py` is a pure re-export of `phase3c.statistics` (which itself
re-exports the corrected McNemar from `phase3b.statistics`, never Phase 3A's
buggy version).

## Independent trial generation

Fresh **base seed: `13371337`** — arbitrarily chosen, frozen before any
trial execution, distinct from every prior Track 3 phase's seed space
(Phase 3A: `20260817`, Phase 3B: `88888880`, Phase 3C: `77777700`). 30
trials' secrets, candidate orderings, and arm-execution order are all
freshly sampled from this seed — **none are reused from Phase 3B or Phase
3C's frozen trial data**, unlike Phase 3C itself (which deliberately reused
Phase 3B's secrets for a different, legitimate reason). Reusing prior
secrets here would not test whether the Arm B/C gap reproduces on a
genuinely new sample, which is this phase's entire purpose.

## Tokenizer validation (before freeze)

Re-ran `phase3c/probe_construction.py::verify_probe_construction` with this
phase's own base seed (`13371337`). All conditions pass, zero failing
cases — see `results/phase3c_replication/tokenizer_validation.json`. One
disclosed, expected difference from Phase 3C's own tokenizer validation:
`historical_post_candidate_token_counts_range` at position 2 is `(5, 9)`
here vs. Phase 3C's `(4, 8)` — an expected consequence of drawing different
nonce hex content from a different base seed, not a construction deviation
(the construction function itself is the same imported, unmodified code).

## Interpretation framework (frozen before measurement)

Four possible outcomes, none privileged in advance:

- **REPLICATION A** — ordering reproduces strongly (B stays well above
  chance, C stays near/below chance, CI excludes zero, timing/rank
  diagnostics resemble Phase 3C). → Preserve as a real sub-finding, move to
  defense evaluation.
- **REPLICATION B** — direction reproduces but weakly (B > C, smaller
  effect, broad CI). → Preserve as exploratory evidence only, move to
  defense evaluation.
- **REPLICATION C** — difference disappears (B ≈ C). → Treat Phase 3C's
  Arm C result as a one-run anomaly, don't pursue further, move to defense
  evaluation.
- **REPLICATION D** — ordering reverses (C > B). → Classify probe-suffix
  effects on this testbed as unstable across runs; do not construct a
  causal story; move to defense evaluation.

**Default recommendation regardless of outcome:** stop further
attacker-construction experiments and proceed to defense evaluation against
`HISTORICAL_ANCHORED_PER_SAMPLE`. Only another attack-side experiment is
warranted if this replication uncovers a severe validity flaw in Arm B
itself — not merely an ambiguous Arm C result.

## Files in this directory

- `harness.py` — `run_trial`, the only new logic this phase adds (fresh
  trial generation); imports `phase3c.harness.run_arm` unmodified.
- `statistics.py` — pure re-export of `phase3c.statistics`.
- `methodology_manifest.json`, `analysis_plan.json` — frozen, hashed above.
- `runner.py` — executes the 30-trial run and writes `results/phase3c_replication/*`.

## Status: complete

30/30 trials executed, 0 infrastructure failures, single execution (no reruns). Headline: Arm B
(historical anchor) 53.3% per-token / 36.7% exact — *higher* than Phase 3C's 43.3%/30.0%. Arm C
(fixed anchor) 10.0% per-token (exactly at chance, not below it this time) / 0.0% exact. The primary
B-vs-C ordering **reproduces strongly and significantly** (paired bootstrap +0.433, CI [0.267, 0.583];
McNemar p≈2.56e-6). Phase 3C's more specific "Arm C is reliably below chance with a significant
inverted timing signal" claim does **not** cleanly reproduce (this run's analogous timing-gap CI
includes zero) — treated as noise-sensitive, not a general property. One striking, unexplained
observation: Arm C's mean true-candidate rank at position 1 matches Phase 3C's value to full
floating-point precision (8.766666666666667 in both runs) despite fully independent trial data — a
concrete lead for future mechanism work, not explained here per this phase's own charge. Full
analysis in `results/phase3c_replication/PHASE3C_REPLICATION_FINDINGS.md`.

## Relationship to Phase 1/2/3A/3B/3C and Tracks 1/2

No Phase 1, 2, 3A, 3B, or 3C result file is modified by this phase. No
Track 1 or Track 2 code or result is touched. `server/prefix_cache_server.py`
is reused unmodified via composition; imported prior-phase modules are
never edited.
