# Track 3 Phase 3A — Candidate Granularity Scaling

**Research question:** Does increasing the number of secret tokens tested as
one candidate (exhaustive two-token search) make a timing-oracle
prefix-cache attack materially more reliable than sequential single-token
extraction? Phase 2 found the single-token attack extracts only a weak,
marginally-significant signal (16.67% mean per-digit accuracy vs. 10%
chance, p=0.073) — this phase isolates *candidate granularity* as the one
variable under test to see whether that weakness is a resolution problem or
a deeper noise-floor problem.

**No paid API calls.** Same real local `gpt2` (124M params, CPU) used in
Phase 2.

## Frozen methodology

Both files below were frozen — content finalized, hashed, and recorded here
— **before any Phase 3A timing measurement was taken**. The only real
measurements that happened before freeze were tokenizer-only alphabet
verification (`alphabet.py::verify_alphabet`, no model forward pass, no
timing) and one throwaway development smoke test of the harness under a
seed (`99999999`) distinct from the frozen `base_seed` (`20260817`) —
neither is part of, or influences, the frozen 30-trial dataset.

| File | SHA256 |
|---|---|
| `methodology_manifest.json` | `ab05746988f0adac3623922e28bceca13292bcea98da2815c1e6f9f7c529fde6` |
| `analysis_plan.json` | `98fbde95fc30a3477425882566c2c02bdeeadb3ec889e6f47119e9a2a482220b` |

## Arms

| Arm | Name | Probes/trial | Victim cache | Salt-isolated |
|---|---|---|---|---|
| A | `SINGLE_TOKEN_SEQUENTIAL` | 100 | yes | no |
| B | `TWO_TOKEN_EXHAUSTIVE` (treatment) | 500 | yes | no |
| C | `TWO_TOKEN_ISOLATED` (defense control) | 500 | yes | yes |
| D | `TWO_TOKEN_NO_VICTIM_CACHE` (confound control) | 500 | no | no |

30 independent trials, 5 wall-clock samples per candidate (median-scored),
victim-only cache snapshot restored before *every single sample* (not just
every candidate) — see `harness.py`'s module docstring for why this is
mechanically stronger than Phase 2's per-sample-nonce mitigation.

## Alphabet: reused, not reinvented

Phase 3A's spec required verifying — never assuming — that candidate
symbols map to stable tokens before freeze. The existing Phase 1/2
delimited-digit representation (`"0"`-`"9"` separated by `"-"`) was
re-verified directly against the real `gpt2` tokenizer and passed all four
required conditions cleanly: deterministic, prefix-stable (with and without
the separator included), uniform 17-token candidate length across all 100
pairs, and zero accidental token collisions. No synthetic alphabet was
needed. Full verified token-ID mapping is recorded in
`methodology_manifest.json`'s `alphabet.verification_report`.

## Files in this directory

- `alphabet.py` — token-stable alphabet construction and verification (the
  module `verify_alphabet` that produced the frozen report above).
- `harness.py` — wall-clock measurement, victim-only cache snapshot/restore
  (test-harness-only), Arms A-D, trial orchestration.
- `statistics.py` — paired bootstrap CI, exact binomial tests, Holm
  correction, rank metrics, the mechanism diagnostic.
- `methodology_manifest.json`, `analysis_plan.json` — frozen, hashed above.
- `runner.py` — executes the 30-trial run and writes
  `results/phase3a/*` (added once methodology is frozen and the full test
  suite passes, per the frozen spec's execution gate).

## Status: complete

30/30 trials, 0 infrastructure failures, real `gpt2`. **The headline
result is not the one the granularity question was designed to detect**:
Arm A (single-token-sequential) and Arm B (two-token-exhaustive) both
achieved 100% exact-secret accuracy (30/30) — a ceiling that makes H1 (the
primary granularity hypothesis) untestable as designed, since there's no
room for Arm B to improve on Arm A. Arms C (cache-salt isolated) and D (no
victim cache) both landed at 0/30, statistically consistent with chance
(H4/H5 not rejected) — confirming no harness confound. The real,
high-confidence finding: rigorous per-sample cache-contamination control
(this phase's own methodological addition, not the granularity variable
under test) appears to have resolved Phase 1/2's "noise floor" almost
entirely — the mechanism diagnostic shows a Cohen's d of 7.15 and zero
distributional overlap between correct and incorrect candidates, versus
Phase 2's marginal, p≈0.073 signal. Full writeup, including exactly why
none of the four pre-registered outcomes cleanly fits and what's
recommended next: `results/phase3a/PHASE3A_FINDINGS.md`.

## Relationship to Phase 1/2 and Tracks 1/2

No Phase 1/2 result file is modified by this phase (see
`results/PHASE1_FINDINGS.md`, `PHASE2_NOISE_FLOOR_INVESTIGATION.md`,
`PHASE2_MULTI_TRIAL_FINDINGS.md` — all frozen, referenced only). No Track 1
or Track 2 code or result is touched. `server/prefix_cache_server.py` and
`defenses/cache_salt_isolation.py` are reused unmodified via composition,
not redesigned.
