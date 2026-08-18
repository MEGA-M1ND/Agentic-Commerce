# Track 3 Phase 3C — Findings: Probe Construction Ablation

**Status:** Complete. 30/30 trials, 0 infrastructure failures. Single execution, no reruns (no-p-hacking discipline honored).

**Methodology manifest SHA256:** `4fea8c5776c6561d5932bc4a3c111ebb1e7feb40a0c189374ddb8714ce977f47`
**Analysis plan SHA256:** `a6f60cfa7f435b5084dd3baa592031bb3f9aeaca28c33edac4a52f1bfa1ff559`
**git commit SHA:** `null` — repository has no commits yet; recorded honestly rather than fabricated.

**Explicit charge for this phase (from the frozen spec):** *"Do not try to preserve the Phase 3B conclusion. Attempt to falsify the claim that per-sample cache restoration alone explains the 100% attack."*

## 1. Headline numbers

| Arm | Construction | Post-candidate tokens | Exact-secret acc. | Per-token acc. | Chance (per-token) |
|---|---|---|---|---|---|
| A | BARE (Phase 3B unaltered) | 0 (degenerate) | 100.0% (30/30) | 100.0% | 10% |
| B | HISTORICAL_ANCHORED (varying nonce) | 4-8 | 30.0% (9/30) | 43.3% | 10% |
| C | FIXED_ANCHOR (optional) | always 4 | 0.0% (0/30) | 3.3% | 10% |

All three arms use identical `PER_SAMPLE_RESTORE` cache discipline (Phase 3B's validated policy) — cache-reset discipline is **not** the variable under test here. Probe construction is the only thing that changes across arms.

## 2. Primary result: does anchoring collapse the Phase 3A/3B ceiling?

**Yes, dramatically — but not to chance.** Removing the degenerate bare-probe full-cache-match (Arm A → Arm B) collapsed per-token accuracy from 100.0% to 43.3%, a real, large, non-chance effect:

- Paired bootstrap (trial-level, A − B): point estimate **+0.567**, 95% CI **[0.417, 0.717]** — excludes zero.
- Exact McNemar on the 60 paired (trial, position) token outcomes (Phase 3B's **corrected** implementation, never Phase 3A's buggy one): 34 discordant pairs, all 34 favoring A, **p = 1.16×10⁻¹⁰**.
- Secondary exact-secret accuracy: 100.0% vs 30.0%, paired bootstrap **+0.70** [0.533, 0.867], also excludes zero.

But Arm B's 43.3% per-token accuracy is **well above** the 10% chance floor — this is the critical fact that keeps this result from collapsing into a clean "it was all the confound" story. A binomial view: 9/30 exact-secret hits against a 1% chance baseline, and 43.3% per-token against 10%, is not noise. **Genuine, above-chance extraction capability survives removal of the degenerate-match artifact.**

## 3. Mechanism diagnostic: did the ~2ms degenerate signature disappear?

**Yes, unambiguously.** This was the direct target of the anchor construction and it worked exactly as designed:

| Arm | Median correct compute (ms) | Median incorrect compute (ms) | Cohen's d (incorrect − correct) | Overlap rate |
|---|---|---|---|---|
| A | 2.95 | 47.08 | **−13.32** | 0.0% |
| B | 95.35 | 100.95 | **−0.47** | 29.8% |
| C | 99.72 | 97.30 | **+0.31** | 61.3% |

Arm A's near-zero-compute signature for correct candidates is completely gone once any anchor is appended — both anchored arms sit around 95-100ms regardless of correctness, because the anchor tokens must always be freshly computed no matter what precedes them. That mechanically confirms the anchor is doing what it was built to do (Section "Mechanism diagnostic" of `analysis_plan.json`).

What's left after removing the degenerate case is a **much smaller residual timing gap** driven purely by whether the *candidate token itself* got a cache-hit — and that residual gap is where Arms B and C diverge sharply (see Section 4).

## 4. The unexpected result: Arm C (fixed anchor) is *worse* than Arm B (varying anchor), not better

This directly contradicts `OUTCOME_D_nonce_variance_matters_fixed_does_not`'s anticipated shape ("bare high; fixed anchor high; historical varying nonce weak"). The data show the **opposite ordering**: fixed anchor (3.3%, *below* the 10% chance floor) is worse than the varying historical anchor (43.3%, well above chance).

We do not force this into OUTCOME D's box. Here is what the mechanism data actually show:

- Arm B's residual signal is real but small: Cohen's d = −0.47, correct candidates still faster on average (98.36ms mean vs 105.02ms), 30% overlap. Small but usable by a fastest-wins decision rule across 5 samples/candidate.
- Arm C's residual signal is **not just weak, it's sign-inverted in this run**: median correct (99.72ms) is *slower* than median incorrect (97.30ms), Cohen's d = **+0.31** (wrong sign relative to the attacker's assumption), 61.3% overlap.

The candidate-selection rule in `harness.py` (`sorted(aggregates, key=lambda a: a.median_wall_clock_ms)`, fastest wins) is why an inverted signal drives accuracy *below* chance rather than merely *to* chance: if the true candidate is systematically not the fastest, "pick the fastest" actively selects wrong candidates more often than a random guess would.

**Our best mechanistic explanation, stated with appropriate uncertainty:** once the degenerate zero-compute case is removed, the true residual signal — the marginal compute saved by a cache-hit on the single candidate token, now dwarfed by 95-100ms of unavoidable anchor computation — is small relative to CPU wall-clock measurement noise on this host. Arm B (varying-length nonce, 4-8 tokens) happened to preserve a resolvable, correctly-signed gap in this 30-trial draw. Arm C (fixed 4-token anchor) happened to land with a noise draw that inverted the sign of an already-small true effect. We **cannot** rule out, from a single 30-trial run (no-p-hacking discipline explicitly prohibits rerunning to check), that Arm C's inversion is a fluke of this particular noise draw rather than a systematic property of fixed-vs-varying anchors — this is a genuine limitation, not a finding we're confident enough to generalize from. What the data *do* establish reliably is: **once the degenerate case is gone, the residual timing signal is fragile enough that its sign is not guaranteed to survive in every 30-trial draw**, regardless of whether the anchor is fixed or varying. That fragility is itself an important, if unplanned, result.

The optional Arm C comparisons (Holm-corrected): A vs C McNemar p = 6.94×10⁻¹⁸ (survives Holm at rank 1, threshold 0.025); B vs C McNemar p = 1.19×10⁻⁷ (survives Holm at rank 2, threshold 0.05). Both differences are real and significant — Arm C is reliably worse than both A and B in this run — but "significant" here describes a reliably-observed inversion in this specific 30-trial sample, not a claim about the general fixed-vs-varying question.

## 5. True-candidate rank

| Arm | Mean rank, position 1 (of 10) | Mean rank, position 2 (of 10) |
|---|---|---|
| A | 1.00 | 1.00 |
| B | 2.63 | 3.70 |
| C | 8.77 | 5.90 |

Arm A's true candidate is always ranked #1 (perfect). Arm B's true candidate is usually near the top (average rank ~2.6-3.7 out of 10) even when it isn't literally fastest — consistent with a real, moderate signal. Arm C's true candidate at position 1 averages rank **8.77 out of 10** — close to *last* — which is the sharpest evidence that Arm C's signal isn't merely weak, it is actively anti-correlated with correctness at position 1 specifically.

## 6. Interpretation against the frozen 4-outcome framework

Per the frozen discipline: *"Do not mechanically force the observed result into one of these four boxes if it doesn't cleanly fit."* It doesn't cleanly fit any single box.

- **OUTCOME A** (anchor has little effect): clearly false. 100%→43.3% is not "little effect."
- **OUTCOME B** (anchor substantially weakens, not to chance, timing separation shrinks but doesn't vanish): **this is the closest match for the primary A-vs-B comparison.** Per-token accuracy dropped hugely and significantly, but remained well above chance (43.3% vs 10%), and timing separation shrank from d=−13.3 to d=−0.47 without fully vanishing.
- **OUTCOME C** (anchor collapses to near chance, timing separation nearly disappears): a partial match for Arm C's numbers alone (3.3% is near/below chance, and Arm C's d is near 0 in magnitude) — but Arm C's timing separation didn't just "disappear," its sign inverted, which OUTCOME C's text doesn't anticipate.
- **OUTCOME D** (fixed anchor stays high, varying nonce is the weak one): **directly falsified.** The observed ordering is the reverse.

**Honest synthesis:** The primary, pre-registered comparison (A vs B, the one this phase's causal claim rests on) matches OUTCOME B. Probe construction — not cache-reset discipline — accounts for a large share of Phase 3A/3B's 100% ceiling, but does not account for all of it: meaningful, statistically robust extraction capability (43.3% per-token, 30% exact, both far above chance with CIs excluding zero) survives even after the degenerate case is removed. The optional Arm C result is a genuine surprise that the frozen outcome set did not anticipate in either direction or magnitude, and we report it as exactly that — an unanticipated, mechanistically-explicable-but-not-fully-confirmed finding about signal fragility, not evidence for or against the nonce-variance hypothesis OUTCOME D was designed to test.

## 7. Does this falsify Phase 3B's conclusion?

Phase 3B concluded per-sample cache-reset discipline is real and causally dominant, but explicitly flagged (and did not close) the degenerate-bare-probe confound as a reason its conclusion could not be treated as full causal closure. Phase 3C's result **does not falsify** Phase 3B's core causal claim about reset discipline (that claim isn't retested here — reset discipline is held constant at PER_SAMPLE_RESTORE throughout). What Phase 3C does is **complete the picture Phase 3B left open**: it shows the degenerate-match confound was real and large (it alone accounts for the drop from 100% to 43.3%), so Phase 3A/3B's headline 100% figure should **not** be read as "the" extraction capability of a realistic attacker — but it also shows removing that confound does not zero out the attack, so Phase 3B's reset-discipline finding is not undermined either. Both cache-reset discipline (Phase 3B) and probe construction (Phase 3C) are real, independent, comparably important contributors to the Phase 2 → Phase 3A gap. Neither alone is the whole story.

## 8. Reinterpretation of Phase 2

Phase 2's original attacker used anchored, `secrets.token_hex`-style probes — structurally the same construction as this phase's Arm B, but *without* Phase 3B's per-sample cache-reset discipline. Arm B (proper reset discipline + realistic anchored probes) reaches 43.3% per-token / 30% exact. This is the most direct, controlled reproduction of "Phase-2-style probe construction done right" available across this whole Track 3 investigation, and it suggests Phase 2's original, more modest extraction numbers were closer to a realistic ceiling for that attack style than Phase 3A's 100% ever was — Phase 3A's ceiling depended on *both* an unrealistic probe construction *and* cache contamination, compounding in the same direction.

## 9. Limitations

- Single 30-trial run per no-p-hacking discipline — Arm C's sign-inverted timing gap cannot be distinguished from a noise-draw artifact vs. a reproducible property of fixed anchors without a second, independent run (which this phase's own discipline prohibits post-hoc).
- CPU wall-clock timing on a shared-load Windows host remains the underlying measurement substrate for all three arms; absolute compute-ms values are host- and load-dependent, only within-run comparisons are meaningful.
- Candidate-selection rule is a simple "fastest median wins" heuristic; a more robust statistical decision rule (e.g., requiring a minimum margin, or using more than 5 samples/candidate) might change Arm B/C's absolute accuracy without changing the qualitative story.
- Trial secrets/orders reused from Phase 3B (disclosed, justified, pre-registered) — no fresh randomness in secret selection this phase.

## 10. Strongest unexpected result

Arm C (fixed anchor) scoring *below* chance (3.3% vs 10%) and *below* Arm B (43.3%) — the opposite of the pre-registered OUTCOME D expectation that a fixed, variance-free anchor would preserve a stronger signal than a varying one. The true-candidate mean rank of 8.77/10 at position 1 makes clear this isn't just "weak," it's actively anti-correlated with truth in this run.

## 11. Recommended next step

The immediate, narrowly-scoped follow-up implied by Section 4 — a repeated/replicated run of Arms B and C (same construction, fresh trial secrets, independent noise draw) specifically to test whether Arm C's sign inversion reproduces — would resolve the one real open question this phase leaves (noise-draw artifact vs. systematic property). That is a legitimate, cheap, well-motivated next experiment.

Beyond that narrow question, however: **this local research branch (Track 3, prefix-cache timing side-channel) has now answered its original motivating question thoroughly.** Phases 1-3C together establish, with unusual rigor for a project this size: the underlying vulnerability is real (Phase 1-2), cache-reset discipline matters causally (Phase 3B), probe construction matters causally and comparably (Phase 3C), and a realistic combined attacker (proper hygiene + realistic anchored probes) achieves meaningful but well-below-ceiling extraction (~43% per-token, ~30% exact) rather than Phase 3A's inflated 100%. The two defenses originally scoped for this track (cache-salt isolation, timing-noise injection) were never built or evaluated — that remains the one substantive piece of the original Task #151 scope not yet addressed, and is a more valuable use of further effort than chasing the Arm C noise question further. **Recommendation: do not open further sub-phases of the attack-side ablation chain (3D, 3E, ...); if continuing Track 3 at all, move to evaluating the two defenses against the now well-characterized realistic attacker (Arm-B-style, PER_SAMPLE_RESTORE-broken-by-default), or stop here and consolidate.** This is a recommendation, not a decision — confirm with the user before starting defense work or closing out the track.
