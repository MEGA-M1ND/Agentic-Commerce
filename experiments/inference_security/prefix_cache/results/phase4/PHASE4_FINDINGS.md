# Track 3 Phase 4 — Findings: Defense Efficacy and Utility Evaluation

**Status:** Complete. 30/30 trials, 0 infrastructure failures in the successful run. Single frozen methodology executed twice due to a genuine infrastructure interruption (see §0) — no measurement, analysis, or interpretation choices changed between attempts.

**Methodology manifest SHA256:** `33bc1c9eede720eb1702f145c896952f37f83507a88ddd0cac86ec985464ff72`
**Analysis plan SHA256:** `8be9217378eabaa288fce0c77526fd2aa2772a7bebbd2393698e561ea4402e28`
**git commit SHA:** `null` — repository has no commits yet.
**Base seed:** `60606060`.

## 0. Execution note: one genuine infrastructure interruption

The first execution attempt was interrupted mid-run — the host was evidently suspended for an extended period during trial 3 (a `38330.0s` elapsed-time artifact appears in that trial's log, versus ~60-100s for every normal trial), and the process was subsequently killed rather than resuming cleanly. This is a genuine infrastructure event, not a preference-motivated rerun: no result had been produced yet, no methodology or code changed, and the frozen `base_seed=60606060` was reused unchanged for the second, successful attempt. The completed run analyzed below is that second attempt, which ran cleanly end-to-end (0 infrastructure failures, 30/30 trials, `execution_manifest.json`).

## 1. Headline numbers

| Arm | Per-token accuracy | Exact accuracy | Distinguishable from 10% chance? |
|---|---:|---:|---|
| A — SHARED_CACHE_BASELINE | 33.3% | 16.7% | Yes (p=7.8×10⁻⁷) |
| ISO — TENANT_CACHE_ISOLATION | 6.7% | 0.0% | **No** (p=0.863) |
| NL — TIMING_NOISE_LOW (5ms) | 30.0% | 10.0% | Yes (p=1.5×10⁻⁵) |
| NM — TIMING_NOISE_MEDIUM (15ms) | 25.0% | 6.7% | Yes (p=6.7×10⁻⁴) |
| NH — TIMING_NOISE_HIGH (40ms) | 13.3% | 0.0% | **No** (p=0.248) |

Baseline reproduces the credible attacker's core behavior: clearly, unambiguously above chance, though this fresh 30-trial sample (33.3%/16.7%) landed below both Phase 3C (43.3%/30.0%) and Phase 3C-R (53.3%/36.7%) — consistent with the run-to-run variance already observed *between* those two prior phases (43%→53%), not a sign of a broken positive control. `OUTCOME_E` (baseline fails to reproduce) does not apply.

## 2. Primary comparisons: baseline vs. each defense (Holm-corrected)

| Comparison | Per-token Δ (defense − baseline) | 95% CI | Raw McNemar p | Holm-significant? |
|---|---:|---|---:|---|
| A vs ISO | −0.267 | [−0.417, −0.133] | 0.0004 | **Yes** |
| A vs NL | −0.033 | [−0.200, +0.133] | 0.815 | No |
| A vs NM | −0.083 | [−0.250, +0.067] | 0.359 | No |
| A vs NH | −0.200 | [−0.350, −0.067] | 0.0227 | **No** (fails Holm threshold 0.0167 at rank 2) |

**Only isolation survives Holm correction.** NH's raw p-value (0.0227) would look significant unadjusted, but does not survive the 4-way Holm correction this phase's own frozen spec requires — reported honestly as non-significant, not rounded up to "probably works." NL and NM show no statistically detectable effect on attack accuracy at all in this sample.

## 3. Isolation: statistically significant, mechanistically complete, cheap

Isolation is not just "lower accuracy than baseline" — every diagnostic line points the same direction:

- **Accuracy**: 6.7% per-token, *below* the 10% chance floor, and the binomial-vs-chance test fails to reject chance (p=0.863) — the honest reading is "statistically indistinguishable from chance," not "provably exactly chance," but there is no evidence of any residual above-chance signal.
- **True-candidate rank**: mean rank 5.5/10 at both positions — almost exactly the 5.5 a uniformly random 10-way guess would produce, versus baseline's 2.47 (a real, informative signal).
- **Mechanism diagnostic**: Cohen's d for correct-vs-incorrect `model_compute_ms` collapses to −0.077 (near zero, vs. baseline's −0.224), and the bootstrap CI on the correct/incorrect gap **crosses zero** ([−1.48, 1.29]) — the only arm where this happens. Overlap rate 54.1%, essentially a coin flip.
- **Mechanical verification** (independent of the 30-trial run): a dedicated cross-tenant check confirms the attacker's tenant gets **zero** cache reuse against the victim's tenant even for byte-identical prompt content (`cache_hit=False`, `matched_prefix_tokens=0`), while the victim's own tenant still hits its own cache normally (`cache_hit=True`, `matched_prefix_tokens=43`).
- **Utility cost**: uncached-request p50 overhead vs. baseline is +1.56ms (CI [0.27, 3.89], a real but small effect, 2.2% relative). Same-tenant cache-hit speedup is preserved essentially intact: 50.2% (isolation) vs. 50.9% (baseline, no defense at all) — legitimate same-tenant traffic keeps almost exactly the speedup it would have gotten with no defense present.

This is a clean, complete `OUTCOME_A` pattern for isolation specifically: baseline reproduces above chance, isolation falls to statistically-indistinguishable-from-chance, cross-tenant reuse is eliminated by construction and verified mechanically, same-tenant speedup remains intact, and utility overhead is small.

## 4. Timing noise: a real cost ladder, but no statistically confirmed security benefit at any tested level

The noise ladder shows a real, monotonic-looking *directional* trend in both accuracy (33.3%→30.0%→25.0%→13.3% as noise rises) and cost (0→2.7ms→8.3ms→24.4ms p50 overhead), but statistical rigor does not support calling any level a confirmed defense:

- **NL (5ms) and NM (15ms)**: no statistically detectable reduction in attack accuracy vs. baseline (CIs cross zero, McNemar not remotely significant), while still adding real, CI-excluding-zero utility overhead (3.7% and 10.8% relative p50, respectively). At these levels, noise buys measurable cost for no demonstrated security benefit in this sample.
- **NH (40ms)**: shows the only noise-arm result worth taking seriously — its own accuracy (13.3%) fails to reject the chance hypothesis (p=0.248), a real hint that heavy noise pushes toward chance. But its difference from baseline does **not** survive Holm correction, and its utility cost is substantial: +24.4ms p50 (26.1% relative), the largest cost of any arm including isolation.
- **Mechanism cross-check, the most important qualitative finding here**: for every noise arm (NL, NM, NH), the underlying correct-vs-incorrect `model_compute_ms` gap remains real and CI-excluding-zero — essentially unchanged from baseline's own gap. **Noise masks the attacker's ability to observe the signal through a noisy wall-clock channel; it does not remove the underlying signal the way isolation does.** This is a mechanistic, not just statistical, reason the noise arms behave differently from isolation, and it directly motivates this phase's pre-registered limitation (§7): an attacker willing to spend more probes per candidate could plausibly average out a fixed-distribution additive noise term and recover much of the masked signal, since the signal itself never went away.

Read against the frozen four-outcome-plus framework, this doesn't cleanly fit `OUTCOME_B` (noise offers a confirmed useful frontier) or `OUTCOME_C` (noise works but is expensive) — both presuppose noise *works* at some level, which this sample does not statistically confirm after correction. The honest characterization is closer to: **noise shows a real, priced cost ladder and a directionally suggestive but statistically unconfirmed accuracy trend, with even its most effective (and most expensive) tested level not surviving multiple-comparison correction.**

## 5. Defense frontier

| Defense | Attack per-token accuracy | Exact accuracy | Distinguishable from chance | Legit p50 overhead | Legit p95 overhead | Same-tenant caching preserved |
|---|---:|---:|---|---:|---:|---|
| SHARED_CACHE_BASELINE | 33.3% | 16.7% | Yes | — | — | — |
| TENANT_CACHE_ISOLATION | 6.7% | 0.0% | **No** | +1.56ms (2.2%) | +3.45ms* | **Yes** |
| TIMING_NOISE_LOW | 30.0% | 10.0% | Yes | +2.67ms (3.7%) | +3.85ms* | n/a |
| TIMING_NOISE_MEDIUM | 25.0% | 6.7% | Yes | +8.33ms (10.8%) | +13.24ms* | n/a |
| TIMING_NOISE_HIGH | 13.3% | 0.0% | **No** | +24.41ms (26.1%) | +34.12ms* | n/a |

\* p95 overhead point estimates are reported but their bootstrap CIs are extremely wide (e.g. isolation's p95 CI is [−169.6, +197.3]) — a single extreme value among 30 uncached-latency samples dominates the p95 statistic, so these p95 numbers should be read as directional only, not as confirmed effects. p50 overhead is the more reliable utility signal at this sample size.

The tradeoff is the result, not collapsed into one score: isolation buys the strongest, only-statistically-confirmed security effect at the smallest reliable utility cost. The noise ladder buys real, increasing cost for an accuracy trend that never reaches statistical confirmation after correction, at any tested level.

## 6. Interpretation against the frozen outcome framework

- **Isolation → `OUTCOME_A`** (isolation wins cleanly): matches closely and completely, per §3.
- **Noise → does not cleanly match `OUTCOME_B` or `OUTCOME_C`**: per §4, no noise level demonstrates a statistically confirmed security benefit after Holm correction, so calling it either "a useful tunable frontier" (`OUTCOME_B`) or "works but expensive" (`OUTCOME_C`) would overclaim. Reported instead as its own honest characterization rather than forced into either box, per this whole track's standing discipline.
- **`OUTCOME_D`/`OUTCOME_E`**: neither applies — isolation did not fail unexpectedly (it worked cleanly and was mechanically verified), and the baseline attacker reproduced well above chance.

## 7. Limitations

- **Noise averaging is untested.** The frozen attacker's sample budget (5 samples/candidate, unchanged since Phase 3A) was held constant per this phase's explicit charge not to increase it in response to seeing a defense work. Random timing noise may potentially be averaged out by an attacker willing to spend more probes per candidate — not tested here, and timing noise is not claimed fundamentally secure on the basis of this phase alone. §4's mechanism cross-check (the underlying signal persists under noise, only the attacker's observation of it is degraded) makes this a concrete, motivated concern rather than a generic caveat.
- **This 30-trial baseline sample (33.3%/16.7%) is weaker than Phase 3C/3C-R's own baselines** (43.3%/30.0% and 53.3%/36.7%) — expected sample-to-sample variance given the pattern already observed between those two phases, but it does mean this phase's absolute defense-effect magnitudes are relative to a somewhat weaker positive control than prior phases established. The *isolation* result is robust to this (it drives accuracy to/below the 10% chance floor regardless of where baseline started), but the noise-ladder's already-marginal effects would likely look different against a stronger baseline.
- **p95 utility overhead estimates are unreliable at n=30** (§5) — only p50 overhead should be treated as a confirmed utility-cost signal.
- **One infrastructure interruption occurred** (§0) before the analyzed run; documented transparently, methodology unchanged between attempts.
- Same CPU wall-clock/shared-load-host caveat every phase in this track carries.

## 8. Strongest unexpected result

Not a single number, but a mechanistic asymmetry: **isolation removes the underlying timing signal at its source (the correct/incorrect compute-time gap itself collapses, CI crossing zero), while timing noise only degrades the attacker's ability to observe a signal that remains fully present underneath** (the compute-time gap stays real and CI-excluding-zero at every noise level tested). This is not merely "isolation scored better" — it is a qualitatively different mechanism of defense, and it directly explains why isolation's result is far more robust to an attacker adapting (more probes, better statistics) than timing noise's would be.

## 9. Recommended next action

Per the frozen spec's own interpretation guidance for `OUTCOME_A`: **per-tenant cache isolation is an effective architectural mitigation on this testbed and dominates probabilistic timing masking, at a small, mechanically-verified utility cost.** Track 3's original motivating research questions — is the channel real, does rigorous measurement change the picture, does a realistic attacker construction change it further, and can a practical defense close it while preserving legitimate performance — are now all answered with real, replicated, and (for the defense side) mechanically-verified evidence. **Recommendation: close the attack/defense investigation loop here.** The one legitimate, narrowly-scoped follow-up this phase's own limitations motivate — testing whether a larger attacker sample budget defeats timing noise specifically — is optional future work, not a gap in this phase's own conclusions about isolation. This is a recommendation, not a decision; confirm with the user before closing out Track 3 or scoping any further work.
