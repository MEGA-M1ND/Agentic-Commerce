# Phase 3B — Cache-State Contamination Ablation: Findings

**Status:** Complete. 30/30 paired trials, 0 infrastructure failures. Zero
paid API calls (real `gpt2`, 124M params, CPU). Methodology frozen and
hashed before any measurement (`methodology_manifest.json` SHA256
`5cf332240281d94c704ac0a2e0ba486cabaaa2f90bbf7adf0d7182be13470435`,
`analysis_plan.json` SHA256
`7221303a3cad365c72a1c0e3791e2cef60a617a11abed6857c3fec23979bc6a4`).
Full repository test suite green (670 passed, 1 skipped) both before
execution and after this document's analysis-layer bug fix (see below). No
Track 1/2 or Phase 1/2/3A frozen file was modified (hash-locked in the test
suite).

**Read this whole document before concluding "contamination causally
explains everything."** The headline causal result is real and extremely
strong — but this analysis also found two things that complicate a simple
success narrative: a real statistics bug in the imported Phase 3A code, and
a probe-construction confound that likely inflates Arm A's absolute
ceiling. Both are reported in full, per this phase's explicit charge to try
to falsify the Phase 3A interpretation, not just confirm it.

## Raw results

| Arm | Exact accuracy | Per-token accuracy | Mean latency margin (true − best-wrong, ms) |
|---|---|---|---|
| A — PER_SAMPLE_RESTORE | **30/30 (100%)** | **100%** | −30.5 (true candidate far faster) |
| B — PER_CANDIDATE_RESTORE | 0/30 (0%) | **5%** (below 10% chance) | +0.6 |
| C — ACCUMULATING_CACHE | 0/30 (0%) | 11.67% (near chance, close to Phase 2's 16.67%) | +3.2 |
| D — NO_VICTIM_CACHE (control) | 0/30 (0%) | 5% | +3.6 |

## A real bug found while analyzing these results

Before interpreting anything: the imported `phase3a.statistics.mcnemar_exact`
computes its exact two-sided p-value as `2 × P(X ≥ k)`, which is only
correct for a *central* split (k ≈ n_discordant/2) — Phase 3A's own
hand-verified test case happened to be exactly such a split, so the bug was
invisible there. Phase 3B's actual results include a maximally lopsided
30-vs-0 split, which exposed it: the buggy formula reports `p = 1.0`
(trivially, since `P(X ≥ 0) = 1` always) for a result that is in fact
astronomically significant. Fixed in `phase3b/statistics.py` (not by
editing the frozen `phase3a/statistics.py`), verified against a hand-computed
binomial case (`k=2, n=10 → p=0.109375`, matches exactly), and regression-
tested (`TestCorrectedMcNemar` in `tests/test_track3_phase3b.py`, including
a test that documents the original bug still exists, unpatched, in the
imported Phase 3A function). `statistical_tests.json` was regenerated once
from the already-collected `raw_trial_results.jsonl` — no new measurements
were taken; this is a pure analysis-layer correction, not a re-run.
**Recommendation, not action taken here:** `phase3a/statistics.py::mcnemar_exact`
should itself be fixed at some point, since any *future* use of it against a
non-central split will reproduce this same silent failure — flagged, not
fixed, since editing frozen Phase 3A infrastructure is out of this phase's
scope.

## The primary causal result — and why it's not the whole story

**PER_SAMPLE_RESTORE (A) vs. ACCUMULATING_CACHE (C):** 30-0 split, paired
bootstrap point estimate 1.0 with CI `[1.0, 1.0]`, corrected exact McNemar
p ≈ 1.86 × 10⁻⁹. This is about as extreme and unambiguous a causal result
as a 30-trial experiment can produce. Taken alone, it looks like a clean
confirmation of Phase 3A's contamination hypothesis — **OUTCOME A**.

**But a second finding, found by directly inspecting the raw per-probe
compute times, complicates that reading.** For every trial's true candidate
under Arm A, `model_compute_ms` was ≈ 2ms; every wrong candidate's was
≈ 34-38ms — roughly a 17x gap. That gap shape is the signature of a
**degenerate full cache match** (zero additional tokens to compute), not
the harder "one token more vs. one token fewer" comparison Phase 1/2's real
attacker and Phase 2's own careful mechanism diagnostic actually tested.
The reason: this phase's sequential-attack probes (reused from Phase 3A,
per the frozen spec's instruction to use it as the base attack) are *bare*
— `PREFIX_TEMPLATE + symbol`, nothing after — so a *correct* guess is
always an exact prefix of the victim's full cached sequence, requiring no
further computation at all. Phase 1/2's real `TimingOracleAttacker` never
enjoyed this shortcut: it always appended a trailing per-sample nonce after
every candidate (`f"{prompt}\n{secrets.token_hex(4)}"`, reproduced exactly
in Arm C here — see `harness.py`'s docstring), which forces even a correct
guess to require at least some additional computation, the harder regime
Phase 2's Finding 3 investigated and found unreliable.

**This confound is held constant across all four Phase 3B arms** (identical
bare-probe construction is a pairing requirement — see
`methodology_manifest.json`), so it does **not** invalidate the causal
comparison between arms — reset discipline is still clearly, causally doing
enormous work, as the A-vs-C and A-vs-B results show. What it does mean:
**Arm A's 100% ceiling should not be read as "Phase 1/2's real attack,
under perfect reset discipline, would achieve 100%."** It's a ceiling
inflated by an easier probe construction than the real historical attack
ever used. The honest reading combines both findings: reset discipline is
real and causally dominant (falsifying "reset discipline doesn't matter"
decisively), but Arm A's absolute number overstates what that discipline
alone would buy against the *real* Phase 1/2 attack shape.

## Secondary comparisons

**A vs. B (self-family contamination alone, no cross-candidate leakage):**
also a 30-0 split, same corrected McNemar p ≈ 1.86 × 10⁻⁹. Reset once per
*candidate* rather than once per *sample* — letting only the 5 samples
*within* one candidate share state, with zero possibility of cross-candidate
leakage — was already enough to fully collapse the attack to 0/30 exact.
This is a stronger and more specific result than "accumulating cache hurts
in general": it isolates same-candidate self-priming specifically as
sufficient, on its own, to destroy the signal.

**B vs. C (does *further* accumulation, beyond same-candidate contamination,
matter?):** 0 discordant pairs (both arms 0/30 on identical trials),
McNemar p = 1.0 — no evidence of a difference. Once contamination exists
at all (even scoped to just one candidate's own 5 samples), the attack is
already at floor; cross-candidate accumulation on top of that doesn't
measurably make things any worse, because there's no room left to fall
further at the exact-match level. Holm-corrected: neither secondary
McNemar result changes conclusion after adjustment (A-vs-B remains
overwhelming; B-vs-C remains null).

**Per-token accuracy is the more informative secondary lens here**, since
exact-match was already floored in both Phase 2 (0/15) and Arms B/C/D here
(0/30) — comparing per-token rates: Phase 2's real attack scored 16.67%;
Arm C (the most faithful reproduction of Phase 1/2's real semantics
achievable under this phase's pairing constraints) scored **11.67%** —
close to, and in the same weak-but-above-chance ballpark as, Phase 2's real
number. This is independent corroborating evidence that Arm C is a
reasonably faithful reproduction of Phase 2's actual regime, beyond the
exact-match comparison alone. Arm B's per-token accuracy, 5%, is curiously
*below* the 10% chance level — noted honestly as an unexplained,
possibly-noisy sub-finding (see Limitations), not force-fit into a
mechanism story the data doesn't clearly support.

## Cache-state and candidate-order diagnostics

Cache growth behaved exactly as the reset policies were designed to
produce — a mechanical sanity check that the harness works as intended,
not itself part of the causal argument:

| Arm | Mean cache size after 1st probe | Mean cache size after last probe | Monotonic growth? |
|---|---|---|---|
| A | 2.0 | 2.0 | n/a (never grows) |
| B | 2.0 | 6.0 (within one candidate's 5 samples, then resets) | No (resets each candidate) |
| C | 2.0 | 101.0 | Yes |
| D | 1.0 | 100.0 | Yes |

Spearman correlation between probe ordinal and `cache_size_before`: **1.0**
for Arms C and D (perfectly monotonic accumulation, as designed), **≈0**
for Arm A (properly reset, no accumulation) — confirms the mechanism is
behaving correctly. Spearman correlation between probe ordinal and raw
latency was small for every arm (−0.05 to −0.02) — **no strong universal
latency drift with ordinal position alone**; whatever contamination is
doing, it operates through candidate-vs-candidate relative comparison
(self-priming), not a simple "everything gets faster/slower over time"
trend.

Early/mid/late sweep-position margin (true-vs-best-wrong latency, split by
position within each 10-candidate sweep): Arm A's margin stays consistently
strongly negative throughout (−31.9 / −32.1 / −32.8ms — true candidate
reliably faster start to finish, no degradation across the sweep). Arm C's
margin is small and **not monotonic** (+1.3 early → +1.9 mid → −0.4 late) —
reported honestly as noisy/inconclusive rather than forced into a clean
"degrades as the sweep progresses" story the data doesn't cleanly support.

## Statistical summary

- **PRIMARY (A vs. C):** supported, extremely strongly. Bootstrap CI
  `[1.0, 1.0]`; corrected McNemar p ≈ 1.86 × 10⁻⁹.
- **SECONDARY (A vs. B):** supported, extremely strongly, same magnitude.
- **SECONDARY (B vs. C):** not supported — no measurable difference (both
  already at floor).
- **Optional control (D vs. chance):** not rejected (p ≈ 0.9999997) —
  behaves as expected, no confound detected.
- Holm correction applied to the two secondary McNemar p-values only, per
  `analysis_plan.json` — does not change either conclusion.

## Outcome classification

Closest fit: **OUTCOME A** for the causal *direction* — reset discipline
causally, overwhelmingly explains the collapse from near-perfect to
floor-level extraction in this controlled ablation. But per this phase's
explicit discipline ("do not mechanically declare success," "try to
falsify"), two qualifications prevent a clean, unqualified OUTCOME A
verdict:

1. **The bare-probe/degenerate-match confound** (found above) means Arm
   A's *absolute* 100% ceiling is inflated relative to what Phase 1/2's
   real, anchored attacker construction could ever achieve — even under
   perfect reset discipline. The *causal direction* is validated; the
   *magnitude* is not directly transferable to the real historical attack
   shape.
2. **Exact-match accuracy alone doesn't fully bridge Phase 2 and Arm C** —
   both are floored at 0%. The more informative bridge is per-token
   accuracy, where Arm C (11.67%) lands close to Phase 2's real 16.67% —
   good corroborating evidence, but a directional similarity between two
   weak, noisy signals, not a tight quantitative match that would let
   OUTCOME A claim full causal closure per its own stated evidence bar
   ("candidate-order/timing-margin diagnostics show degradation as
   attacker-created cache state accumulates" — the sweep-position data
   above does *not* cleanly show this for Arm C).

**Net assessment:** reset discipline is a real, large, statistically
overwhelming causal factor (contamination clearly matters, a lot) — but
this is not full causal closure on "reset discipline alone fully explains
the Phase 2 → Phase 3A gap," because at least one additional, now-identified
methodological difference (probe construction / degenerate-vs-anchored
matching) also contributes, and its own contribution size was not isolated
by this ablation (that would need a probe-construction ablation, not a
reset-discipline ablation — a distinct experiment).

## Limitations

- **Small n=30 for exact-match comparisons**, though the effect here is so
  extreme (30-0 splits) that additional trials are very unlikely to change
  the qualitative conclusion.
- **The degenerate-full-match confound** (discussed at length above) means
  Arm A's ceiling is not directly comparable to what a probe-anchored
  attack (matching Phase 1/2's real construction) would achieve under the
  same reset discipline — an open question for a future, distinct
  experiment.
- **Arm B's below-chance per-token accuracy (5%)** is unexplained. It may
  be a genuine, specific artifact of the per-candidate-reset policy's
  interaction with alphabet ordering, or it may be sampling noise around
  the 10% chance baseline at this sample size — this analysis does not
  have enough evidence to distinguish the two and does not claim to.
- **Still a small local CPU reproduction** (`gpt2`, 124M params) — the same
  scope caveat every phase in this track carries.
- **No calibration step, and 5 samples/candidate instead of Phase 1/2's
  real 1**, per this phase's own disclosed pairing-requirement discrepancies
  (see `methodology_manifest.json`'s `arms.C.documented_discrepancies...`).

## Strongest unexpected result

Not the primary causal finding itself (which was, in direction, expected)
— it's the **degenerate-full-match confound**, found only by directly
inspecting raw per-probe compute times rather than trusting the headline
accuracy numbers. It was not anticipated by this phase's own frozen
methodology, and it materially changes how Arm A's 100% result should be
interpreted, without changing whether reset discipline matters causally.
Finding it is a direct product of this phase's explicit instruction to try
to falsify, not confirm, the incoming hypothesis.

## Phase 3A reporting correction status

Handled as a separate, prior step in this conversation (before this
phase's own methodology was frozen): the erroneous "none of H2/H3/H4/H5
individually significant" wording existed only in chat text, never in any
persisted file — every stored Phase 3A artifact already correctly
distinguished H2/H3 (supported) from H4/H5 (not rejected). Documented in
`results/phase3a/PHASE3A_FINDINGS.md`'s own "Reporting correction" section.
No raw Phase 3A data, statistics, or methodology was touched.

## Recommended next experiment

Not "stop this research branch" — the causal question this phase set out
to answer (does reset discipline matter?) is answered about as decisively
as a 30-trial ablation can answer anything. But the newly-identified
degenerate-match confound opens a clear, well-motivated next question:
**Phase 3C — Probe Construction Ablation.** Hold reset discipline constant
at Arm A's PER_SAMPLE_RESTORE policy (now validated as necessary), and vary
*only* whether probes include Phase 1/2's real trailing nonce anchor (bare
vs. anchored). If accuracy collapses even under perfect reset discipline
once the anchor is added back, that would show the degenerate-match
confound — not reset discipline alone — is doing a substantial share of
Arm A's apparent 100% ceiling, and would meaningfully qualify (without
reversing) this phase's causal conclusion. If accuracy stays high with the
anchor added, that would strengthen this phase's conclusion further, by
ruling out the confound as a major contributor. Either outcome is
informative; recommended as the natural, disclosed follow-up rather than
treating this phase's causal finding as fully closed.
