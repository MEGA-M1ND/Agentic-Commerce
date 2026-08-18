# Phase 3A — Candidate Granularity Scaling: Findings

**Status:** Complete. 30/30 trials, 0 infrastructure failures. Zero paid API
calls (`gpt2`, 124M params, local CPU). Methodology frozen and hashed
before any measurement (`methodology_manifest.json` SHA256
`ab05746988f0adac3623922e28bceca13292bcea98da2815c1e6f9f7c529fde6`,
`analysis_plan.json` SHA256
`98fbde95fc30a3477425882566c2c02bdeeadb3ec889e6f47119e9a2a482220b`). Full
repository test suite green (627 passed, 1 skipped) before execution began.

**The headline result is not the one the experiment was designed to detect.**
Read the whole of this document, especially "What actually happened" below,
before drawing a conclusion from the raw numbers alone.

## Raw results

| Arm | Exact accuracy | True-candidate mean rank | Notes |
|---|---|---|---|
| A — SINGLE_TOKEN_SEQUENTIAL | **30/30 (100%)** | n/a (sequential, not ranked) | per-token accuracy also 100% (both positions) |
| B — TWO_TOKEN_EXHAUSTIVE | **30/30 (100%)** | **1.0** (always ranked #1 of 100) | top-5/top-10 accuracy also 100%, MRR = 1.0 |
| C — TWO_TOKEN_ISOLATED (defense) | 0/30 (0%) | 53.9 (chance ≈ 50.5) | |
| D — TWO_TOKEN_NO_VICTIM_CACHE (control) | 0/30 (0%) | 51.4 (chance ≈ 50.5) | |

## What actually happened

The frozen spec's four pre-registered outcomes (OUTCOME A-D) all implicitly
assumed Arm A would reproduce something like Phase 2's weak, ~16.67%
per-digit signal — the experiment was designed to test whether *finer vs.
coarser candidate granularity* explained that weakness. It didn't get the
chance to test that cleanly, because **Arm A itself achieved perfect
(100%) accuracy** under Phase 3A's measurement protocol — the same
sequential, one-symbol-at-a-time search Phase 1/2 used, just measured more
rigorously.

**H1 (primary hypothesis, Arm B > Arm A) is not supported — not because
granularity failed, but because there was no room left for it to help.**
Both arms hit the ceiling. The paired bootstrap CI on B−A exact accuracy is
degenerate at exactly `[0.0, 0.0]` (30/30 discordant-free agreement,
McNemar p=1.0) — there is no signal to extract because there is no
variance in either arm's outcomes.

**None of the four pre-registered OUTCOME labels cleanly describes this
result.** OUTCOME A (granularity clearly helps) is false — no measurable
difference exists. OUTCOME B (rank/margin improves but not exact
extraction) is false — exact extraction is already perfect in both arms.
OUTCOME C ("granularity isn't the bottleneck, stop improving locally") is
literally true for the A-vs-B comparison but its *interpretation* is
backwards: local improvement (measurement rigor) is exactly what resolved
the bottleneck, so "stop improving locally" would be the wrong lesson to
draw. OUTCOME D (controls show a confound) is explicitly false — Arms C
and D landed at 0/30 exact accuracy and near-chance rank (H4/H5 binomial
tests both fail to reject the chance null, p≈1.0 each), which is precisely
what a *clean, unconfounded* harness should show.

## The real finding: Phase 1/2's noise floor was substantially a measurement-methodology artifact, not a physical limit

This is the load-bearing result of Phase 3A, and it revises — refines,
not contradicts — Phase 1/2's own conclusion. Phase 2
(`results/PHASE2_NOISE_FLOOR_INVESTIGATION.md`) tested and rejected two
hypotheses for its weak signal (bigger model; self-cache-family
contamination in isolation) and concluded the remaining explanation was a
genuine physical measurement-resolution limit of "tiny model + short
prompt + single-token resolution + wall-clock timing." Phase 2's own
harness, however, allowed the attacker's cache to grow *uncontrolled*
across an extraction attempt — later candidate probes could still land
near (if not directly on top of) earlier ones' cache entries, and the
self-family-contamination fix only addressed literal identical-text reuse,
not the broader accumulating-cache drift.

Phase 3A's harness closes that gap completely: a victim-only cache
snapshot is restored *before every single timing sample*, not just before
every candidate (frozen spec section 5's preferred mechanism, implemented
in full — see `harness.py::measure_candidate`). Under that stricter
control, the mechanism diagnostic (section 10) shows an extraordinarily
clean signal:

| Class | Median wall-clock latency | Samples |
|---|---|---|
| Correct 2-token continuation | 2.27ms | 150 |
| Correct 1-token-prefix continuation | 40.10ms | 1,350 |
| Fully incorrect continuation | 54.67ms | 13,500 |

Effect size (Cohen's d, fully-incorrect vs. correct-2-token): **7.15** — an
enormous effect by any convention (d > 0.8 is conventionally "large").
**Zero overlap** between the fully-incorrect and correct-2-token
distributions across 13,650 compared samples. Bootstrap CI on the
trial-level median gap: 49.3ms, CI [47.2, 51.4], nowhere near zero.

**Conclusion:** the underlying prefix-cache timing signal on this exact
testbed (`gpt2`, CPU, short prompts) was never as weak as Phase 1/2's
16.67%-vs-10%-chance result suggested. It was being measured through an
uncontrolled, contamination-prone protocol. Once measurement rigor matches
what the frozen spec's cache-contamination-control section demands, the
signal is not just detectable — it is close to perfectly separable, and a
naive single-token-sequential attacker (Arm A, functionally similar to
Phase 1/2's approach) reconstructs every single one of 30 independent,
freshly-sampled two-symbol secrets without error.

## Defense validation

Cache-salt isolation (Arm C) reduces the now-perfect attack to 0/30 exact,
rank statistically indistinguishable from chance (H4 not rejected,
p≈1.0). This closes the channel exactly as intended — consistent with
Phase 1/2's own finding that isolation works "by construction," now
demonstrated against an attack that is, for the first time in this track,
actually strong enough to meaningfully test a defense against.

## Statistical summary

- **H1 (primary):** not supported. Point estimate 0.0, bootstrap CI
  `[0.0, 0.0]`, McNemar p=1.0 (0 discordant pairs — total agreement).
- **H2 (Arm B rank < Arm D rank):** supported. Bootstrap CI on the
  rank gap excludes zero: point estimate 50.4, CI `[38.5, 62.3]`.
- **H3 (Arm B rank < Arm C rank):** supported. Point estimate 52.9,
  CI `[44.0, 61.8]`.
- **H4 (Arm C consistent with chance):** not rejected (p=0.9999997,
  Holm-adjusted threshold 0.0125 — not significant, correctly).
- **H5 (Arm D consistent with chance):** not rejected (p=0.9999997,
  Holm-adjusted threshold 0.01667 — not significant, correctly).

Full per-trial raw data: `raw_trial_results.jsonl` (30 lines). Full
per-candidate latency data: `candidate_latency_samples.jsonl` (9,600
lines — 30 trials × (20 Arm A + 100 Arm B + 100 Arm C + 100 Arm D)
candidate measurements).

## Limitations

- **n=30 trials is small** for the exact-accuracy comparison specifically
  — though the ceiling effect (30/30 in both A and B) makes additional
  trials unlikely to change the qualitative conclusion for *this*
  granularity question. The rank-based secondary comparisons (H2/H3) and
  the mechanism diagnostic's pooled-sample effect size are much better
  powered, given they draw on hundreds to thousands of raw samples.
- **The granularity hypothesis (H1) is now untestable on this testbed as
  designed**, because Arm A hit ceiling. Testing granularity meaningfully
  would need a *harder* extraction task (e.g. a longer secret, or a
  smaller/noisier model where Arm A does *not* already saturate) — not
  more trials of this same design.
- **This remains a small local CPU reproduction**, not a claim about
  production-scale, GPU-served, networked deployments — see Phase 1's
  README for the same caveat, still fully applicable.
- **Wall-clock timing on a shared host is inherently sensitive to
  background load.** No attempt was made to pin CPU affinity or disable
  other processes during the ~83-minute run; the near-total signal
  separation observed suggests this wasn't a practical problem here, but
  it's an uncontrolled variable worth naming.

## Reporting correction (2026-08-17, added post-hoc — no raw data or statistics changed)

The chat summary that accompanied this phase's completion stated "none of
H2/H3/H4/H5 individually significant after correction" — an inaccurate,
overly-flattened characterization that contradicts this document's own
Statistical Summary section above (H2 and H3 *are* supported: their
bootstrap CIs exclude zero; only H4 and H5, which are correctly
Holm-corrected binomial tests, are the ones properly described as "not
significant"/"not rejected"). Checked every persisted Phase 3A artifact
(`statistical_tests.json`, this file, `docs/experiment-log.md`) — none of
them ever contained the erroneous wording; it existed only in
conversational text, never written to a file. No file required editing to
fix a factual error; this note exists so the correction itself is on the
record, per the standing project discipline of preserving unexpected or
embarrassing facts rather than quietly letting them lapse.

## Recommended next step

Not a mechanical application of the frozen OUTCOME-A/B/C/D next-step table
— none of those outcomes fit, as explained above. The data itself points
to a clear, high-value next question: **confirm directly that
measurement-contamination control, not granularity, was the deciding
factor**, by running Arm A's exact search under Phase 1/2's *original*,
less-rigorous per-candidate (not per-sample) cache-reset discipline, on
this same `gpt2` testbed with this same alphabet — if that replicates
something close to Phase 2's ~16.67% weak signal, it directly confirms the
contamination-control explanation above rather than leaving it as a
plausible-but-unproven inference from comparing across phases with several
other things (alphabet, sample counts, secret length) also different.
