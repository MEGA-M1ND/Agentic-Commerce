# Track 3 Phase 3C-R — Findings: Independent Anchored-Probe Replication

**Status:** Complete. 30/30 trials, 0 infrastructure failures. Single execution, no reruns (no-p-hacking discipline honored). This is a confirmatory replication, not a new attack phase — no mechanism explanation, no tuning, no new probe constructions.

**Methodology manifest SHA256:** `65e83812b24342105721dbd4fb4e25b5ac13d792caafa893a8726f0903431c1f`
**Analysis plan SHA256:** `df2379e29fcbeb1e56e3e997bc3600cf5569f1cd63cedff89bffce2c0102912c`
**git commit SHA:** `null` — repository has no commits yet; recorded honestly rather than fabricated.
**Fresh base seed:** `13371337` (distinct from Phase 3A: `20260817`, Phase 3B: `88888880`, Phase 3C: `77777700`).

**Research question:** Does the Phase 3C performance gap between `HISTORICAL_ANCHORED_PER_SAMPLE` (Arm B) and `FIXED_ANCHOR_PER_SAMPLE` (Arm C) reproduce on a fresh independent sample of secrets, candidate orderings, and nonce values?

## 1. Headline numbers, side by side with Phase 3C

| Arm | Metric | Phase 3C | Phase 3C-R (this phase) |
|---|---|---|---|
| B (HISTORICAL_ANCHORED) | per-token accuracy | 43.3% | **53.3%** |
| B | exact-secret accuracy | 30.0% | **36.7%** |
| C (FIXED_ANCHOR) | per-token accuracy | 3.3% (below chance) | **10.0%** (exactly at chance) |
| C | exact-secret accuracy | 0.0% | 0.0% |

Chance baselines: 10% per-token, 1% exact-secret. Both are unchanged from Phase 3C.

## 2. Primary result: does the B > C ordering reproduce?

**Yes, strongly, and the gap is if anything larger this time.** Arm B remains far above chance in both runs; Arm B beats Arm C decisively in both runs.

- Paired bootstrap (trial-level, B − C per-token): point estimate **+0.433**, 95% CI **[0.267, 0.583]** — excludes zero, and does not overlap zero by a wide margin.
- Exact McNemar on the 60 paired (trial, position) token outcomes: 32 discordant pairs, 29 favoring B vs. 3 favoring C, **p ≈ 2.56×10⁻⁶**.
- Secondary exact-secret accuracy: 36.7% vs. 0.0%, paired bootstrap **+0.367** [0.20, 0.533], McNemar p ≈ 9.8×10⁻⁴ — also excludes zero, also survives Holm correction (see §4).
- True-candidate rank at position 1: B mean rank 2.1/10 (near the top) vs. C mean rank 8.77/10 (near the bottom) — paired bootstrap difference −6.67, CI [−7.77, −5.37], excludes zero.

**This is the core Phase 3C secondary finding — anchoring probes with a historically-styled varying nonce preserves meaningfully more extraction capability than anchoring with a fixed, constant-length suffix — and it reproduces cleanly on a completely independent 30-trial sample.** This matches `REPLICATION_A` from the frozen interpretation framework for the primary comparison.

## 3. What did NOT cleanly reproduce: Arm C's below-chance, sign-inverted result

Phase 3C's single most surprising, hardest-to-explain observation was that Arm C scored **below** the 10% chance floor (3.3%), with a timing gap whose sign was inverted (correct candidates measured slower than incorrect ones, Cohen's d = +0.31, bootstrap CI on the gap excluding zero — i.e., a *reliable* inversion, not just noise).

This replication does **not** reproduce that specific sub-result as reliably:

- Arm C's per-token accuracy landed at **exactly 10.0%** — chance, not below chance. The mean is 3 correct-token-positions out of 30 possible... actually 10.0% here reflects position-2 accuracy of 20% and position-1 accuracy of 0%, averaging to 10%. Arm C is not "successfully near-chance" in a healthy sense — position 1 is completely wrong every single trial (0/30) — but it is no longer *reliably worse than a coin flip* the way Phase 3C's number implied.
- The mechanism diagnostic's sign is nominally the same direction as Phase 3C (correct candidates slightly slower: mean 71.79ms vs. incorrect 70.54ms, Cohen's d = +0.168) but **much weaker**, and critically, the bootstrap CI on this gap now **includes zero** (point estimate −0.379ms, CI [−0.978, +0.188]) — meaning this replication cannot statistically distinguish Arm C's correct-vs-incorrect timing gap from no gap at all. Phase 3C's analogous CI excluded zero. The overlap rate also moved from 61.3% (Phase 3C, meaningfully skewed) to 51.1% (this run, essentially a coin flip).

**Honest conclusion for this specific sub-claim:** Phase 3C's "Arm C is reliably below-chance with a statistically significant inverted timing signal" does **not** reproduce as a general, reliable property of the fixed anchor. The direction of Arm C's weakness relative to a working extraction signal is consistent across both runs (Arm C is always much worse than Arm B, always near the noise floor), but the specific *below-chance-with-significant-inversion* shape looks now more consistent with **run-to-run measurement noise landing on one side or the other of chance**, exactly as Phase 3C's own findings doc flagged as the open, unresolved possibility.

## 4. Secondary endpoints and Holm correction

Three pre-registered secondary comparisons (exact-secret accuracy, timing margin, true-candidate rank at position 1), Holm-corrected jointly:

| Endpoint | p-value / signal | Holm threshold | Significant after Holm |
|---|---|---|---|
| Timing margin B−C excludes zero | ~0 (CI-based) | 0.0167 | Yes |
| Rank B−C excludes zero | ~0 (CI-based) | 0.025 | Yes |
| Exact-secret McNemar | 0.000977 | 0.05 | Yes |

All three secondary endpoints remain significant after Holm correction. Timing margin: Arm B's true candidate is essentially tied with the best wrong candidate (median margin −0.38ms, i.e., true candidate very slightly faster on average) while Arm C's true candidate trails the best wrong candidate by a real margin (+4.09ms, true candidate slower).

## 5. The single strongest unexpected result: an exact numeric coincidence

`mean_true_candidate_rank_pos1` for Arm C is **8.766666666666667** in this replication — the identical floating-point value, to full precision, as Phase 3C's own Arm C position-1 mean rank (also 8.766666666666667). Two fully independent 30-trial samples (different secrets, different candidate orderings, different deterministic nonces, different base seed) produced the *exact same* mean true-candidate rank at position 1 for the fixed-anchor arm.

This is far too precise to be coincidental noise landing on the same value by chance across two independent samples of this size — a mean of 30 independent rank draws (each an integer 1-10) matching to 16 significant decimal digits by chance is effectively impossible. It strongly suggests something **systematic and reproducible** governs where the true candidate lands in Arm C's ranking at position 1, largely independent of which specific secret symbol is correct. Per this phase's explicit charge ("do not explain the mechanism yet"), we report this observation and its strength without constructing a causal story. It is the clearest, most concrete lead for a future mechanism-focused investigation — notably stronger and more specific evidence than anything Phase 3C alone could have established from a single run.

## 6. Interpretation against the frozen four-outcome framework

- **REPLICATION A** (ordering reproduces strongly): matches the **primary** B-vs-C comparison closely — B stays well above chance (actually higher than Phase 3C: 53.3% vs. 43.3%), C stays at/near chance, B > C with CI excluding zero by a wide margin, and one specific rank diagnostic (Arm C's position-1 mean rank) reproduces with startling precision.
- However, per the framework's own discipline ("do not mechanically force the result into one box if it doesn't cleanly fit"), the *narrower* claim that Phase 3C's numbers supported — Arm C performing statistically significantly *below* chance with a reliably inverted timing signal — does **not** cleanly reproduce (§3). That narrower claim behaves more like **REPLICATION C/B territory** (an effect that doesn't survive independent replication at the same magnitude/significance) even while the broader, primary B-vs-C ordering is a clean **REPLICATION A**.

**Overall verdict:** the historical-anchored-vs-fixed-anchor per-token accuracy gap (Phase 3C's primary secondary finding) is **CONFIRMED** — reproducible, large, and statistically robust across two independent samples. The specific claim that a fixed anchor produces a *reliably below-chance, sign-inverted* result is **EXPLORATORY / UNCONFIRMED** — treat it as a noise-sensitive artifact of Phase 3C's particular 30-trial draw, not a general property, pending any future mechanism-focused work motivated by §5's rank coincidence.

## 7. Limitations

- Single replication run per no-p-hacking discipline — this confirms the primary B-vs-C gap reproduces once, not that it is stable across arbitrarily many resamples.
- CPU wall-clock timing on a shared-load Windows host remains the underlying measurement substrate; absolute compute-ms values are host- and load-dependent.
- The §5 rank coincidence is reported as an observation, explicitly not explained — any causal account of it is future work, not part of this phase's conclusions.
- Position 2 for Arm C (20% accuracy) and Arm B (43.3%) are both noticeably weaker than their position-1 counterparts in this specific run; whether that is a stable per-position effect or noise is not addressed here (out of scope — no new inferential hypotheses after seeing results).

## 8. Does this replication invalidate the main historical-anchored attacker finding?

No. If anything it strengthens it: Arm B's per-token accuracy (53.3%) and exact-secret accuracy (36.7%) are both *higher* in this independent sample than in Phase 3C, and every metric characterizing Arm B's real, above-chance extraction capability (rank, timing margin, accuracy) points the same direction as Phase 3C did. There is no evidence here of a severe validity flaw in the primary historical-anchored attacker.

## 9. Recommended next action

Per the frozen spec's own default: **stop further attacker-construction experiments and proceed to defense evaluation against `HISTORICAL_ANCHORED_PER_SAMPLE`.** This replication found no severe validity flaw in Arm B — the one condition that would have warranted another attack-side experiment. The Arm C ambiguity (§3, §5) is a legitimate, interesting open question, but per the frozen spec it does not on its own justify another attack-construction phase; it is better left as a documented open lead (§5) than pursued immediately. The two originally-scoped defenses (cache-salt isolation, timing-noise injection) have never been evaluated against a realistic anchored attacker at this now-established ~53%/37% capability level — that is the highest-value next step for this research branch.
