# Track 3 — Prefix-Cache Inference Security: Final Report

**STATUS: CLOSED — experimental investigation complete (2026-08-18)**

This report synthesizes Phases 1, 2, 3A, 3B, 3C, 3C-R, and 4 into a single
authoritative account of Track 3. It preserves the experimental history
honestly, including wrong hypotheses, methodology bugs, statistical bugs,
confounds, null results, and a replication that only partly confirmed its
predecessor. Nothing here rewrites history to make the final result look
obvious in hindsight — the actual sequence of events did not go in a
straight line, and this document says so at every point it didn't.

All phase directories, methodology manifests, analysis plans, and result
files referenced below remain untouched and frozen. This report adds a
synthesis layer on top of them; it does not alter, re-run, or reinterpret
any individual phase's own findings document.

---

## 1. Executive summary

**What was tested:** whether automatic prefix-cache reuse in multi-tenant
LLM serving — a real, deployed optimization used in vLLM, SGLang, and
(per published audits) at least seven commercial API providers — creates a
timing side channel that lets an attacker who can only measure response
latency reconstruct another tenant's cached secret content, and whether
practical mitigations can close that channel without destroying the
caching performance legitimate traffic depends on.

**Why it matters:** prefix caching trades a security boundary (isolation
between tenants' KV-cache state) for a performance win (skip recomputing
shared prefixes). That tradeoff is invisible unless someone measures it.
This track measured it directly, on a real local model with real KV-cache
reuse, rather than describing the mechanism only in the abstract.

**Strongest attack result:** under a bare, degenerate probe construction
and a maximally rigorous cache-reset discipline (Phase 3B/3A), a
sequential timing-oracle attacker reconstructed 30/30 independently
sampled two-symbol secrets exactly. **This number does not describe a
realistic attacker** — it depends on a probe shape (no trailing content
after the guess) that lets a correct guess require zero additional
computation, an artifact later phases identified and corrected for.

**Realistic, independently replicated attack result:** once probes are
constructed the way a real attacker's queries would look (a guess followed
by further content, forcing genuine additional computation regardless of
correctness), a historically-anchored attacker recovered **43.3% per-token
/ 30.0% exact-secret accuracy** (Phase 3C) and, on a fully independent
fresh sample, **53.3% per-token / 36.7% exact-secret accuracy** (Phase
3C-R) — both far above the 10% chance baseline, and the ordering/magnitude
of the underlying effect reproduced across two independent 30-trial
experiments.

**Strongest defense:** per-tenant cache-salt isolation (modeled directly
on vLLM's real, shipped `cache_salt` mechanism) drove that realistic
attacker's accuracy to **6.7% per-token**, statistically indistinguishable
from the 10% chance floor (binomial test p=0.863), while mechanically
verified to eliminate cross-tenant cache reuse and to preserve same-tenant
cache-hit speedup almost exactly (50.2% vs. 50.9% with no defense at all).

**Utility cost:** isolation added roughly **2.2%** to median legitimate
request latency. A three-level timing-noise ladder (5/15/40ms) added up to
**26.1%** median overhead at its most aggressive setting and still did not
produce a statistically significant reduction in attack accuracy after
correcting for multiple comparisons.

**Final recommendation:** for any multi-tenant LLM-serving deployment
where cross-tenant prefix-cache reuse could expose secret-dependent
timing, **default-on per-tenant cache isolation** is the evidence-backed
mitigation on this testbed — cheap, mechanistic (removes the signal at
its source rather than obscuring an attacker's view of it), and
compatible with keeping same-tenant caching benefits. Timing-noise
injection is, at best, a weaker defense-in-depth layer, not a primary
mitigation, and this track did not establish that it closes the channel
at any tested cost level.

**Scope qualifier, stated once here and re-stated in §10:** every number
above comes from a local, CPU-only, single-process reproduction using
`gpt2` (124M parameters). This report does not claim, and the evidence
does not support, that any particular production GPU-serving deployment
or commercial API provider is vulnerable in the way this testbed is —
only that the underlying mechanism the published literature describes is
real, measurable, and closeable on a controlled local reproduction of it.

---

## 2. Research question

> Can shared LLM prefix-cache reuse leak information across tenants
> through externally observable timing, and if so, what mitigations
> effectively close the channel without destroying useful caching
> performance?

This is the question the track opened with (Phase 1's README) and the
question this report closes against. Everything else — granularity
hypotheses, reset-discipline ablations, probe-construction ablations,
replication — was in service of answering it rigorously rather than
accepting the first plausible-looking number.

---

## 3. Threat model

Frozen before any measurement (Phase 1), unchanged through Phase 4:

- **Shared inference service**: one process, one model, one KV cache,
  automatic prefix-cache reuse enabled by default — the insecure-by-default
  configuration the cited literature attacks (see §4 and the track's own
  `README.md` for the four source papers this threat model is drawn from).
- **Victim**: another tenant (or the deployment's own system prompt)
  whose content was recently processed and is therefore resident in the
  shared prefix cache.
- **Attacker**: can submit arbitrary text prompts to the shared service
  and measure **wall-clock response latency only**. No logits, no error
  messages, no side information about other tenants' traffic, no server
  internals, no access to server logs.
- **Tenant boundary**: in the undefended configuration, none exists at
  the cache level — every request's prefix can match every other
  request's cached prefix regardless of origin. The isolation defense
  (§5, Phase 4) introduces a real boundary via per-tenant salting.
- **Secret representation on this testbed**: a short, delimited two-symbol
  string (Phase 3A onward) or four-digit string (Phase 1-2), embedded in a
  synthetic "customer support PIN" system-prompt template — small enough
  to make exhaustive, statistically well-powered measurement tractable on
  CPU, at the cost of not directly representing longer real-world secrets
  (system prompts, API keys) without extrapolation.
- **Attacker-visible vs. diagnostic-only fields**: every phase's harness
  enforces a hard line between what the attacker's own candidate-selection
  code may read (`wall_clock_ms`, externally measured by the harness
  around the whole request) and what only the evaluator/diagnostic layer
  may read (`model_compute_ms`/`ttft_ms`, `cache_hit`, `matched_prefix_tokens`,
  cache size). This is enforced by dedicated grep-based structural tests in
  every phase's test suite, not merely documented as an intention — the
  distinction between "what a real attacker could observe" and "what this
  test harness can see for measurement/evaluation purposes" is load-bearing
  throughout the whole track, and is exactly the same visible/hidden
  ground-truth discipline Tracks 1 and 2 use for their own evaluators.

---

## 4. Experimental system

| Component | Detail |
|---|---|
| Model | `gpt2` (124,439,808 params) from Phase 2 onward; Phase 1 used `sshleifer/tiny-gpt2` |
| Device | CPU only, no GPU, no network inference |
| Framework | `transformers` (real `AutoModelForCausalLM`, real `DynamicCache.crop` for KV-cache prefix reuse) |
| Cache mechanism | Longest-common-prefix match against a list of real, previously-computed `past_key_values` entries; only the uncached suffix is prefilled — genuine `past_key_values` reuse, not a simulated latency model |
| OS | Windows 11 (10.0.26200) throughout |
| Cost | $0 — zero paid API calls in the entire track |
| Git provenance | The repository has no commits during this entire track's execution; every phase's result files record `git_commit_sha: null` with an explicit honest-absence note rather than a fabricated SHA |

This is a **controlled local reproduction** of the mechanism the cited
literature describes in production serving systems (vLLM, SGLang,
commercial API providers). It is built specifically to make the mechanism
measurable, statistically well-powered, and free to iterate on — not to
approximate production-scale latency, batching, network jitter, or
GPU-kernel behavior. See §10 for the full scope boundary.

---

## 5. Phase-by-phase experimental history

### Phase 1 — Mechanism validation

**Hypothesis:** automatic prefix-cache reuse produces a measurably faster
response for a cache hit than a cache miss, and a naive timing-oracle
attacker can exploit that gap to reconstruct a secret.

**Methodology:** built the local `PrefixCacheServer` (real KV-cache reuse),
an adaptive `TimingOracleAttacker` (self-calibrating, token-by-token
search), a deterministic evaluator, and both defenses (`cache_salt`
isolation, timing-noise injection) — all before drawing any conclusion
about attack success rate.

**Result:** the core mechanism is unambiguously real — a ~40-token shared
prefix averaged **4.07ms** (cache hit) vs. **27.71ms** (cache miss), **zero
distributional overlap** across 8 samples each. Two real bugs were found
and fixed while building the attacker, not assumed away: (1) naive
character-level probes broke against real BPE tokenization, because
`"44"` merges into a single token when nothing follows it but not when
more digits do — fixed by delimiting the secret alphabet (`"4-4-7-1"`
instead of `"4471"`); (2) the attacker's own repeated same-text sampling
was silently self-poisoning the cache it was trying to measure — fixed
with a per-sample random nonce suffix. A third finding — single-token
resolution extraction sits below this tiny model's wall-clock
measurement-noise floor, even averaged over 25 samples — was reported
honestly as a real testbed limitation, not engineered around.

**What changed next:** Phase 2 was scoped specifically to test whether
that noise-floor finding was fixable (bigger model?) or fundamental.

### Phase 2 — Is the noise floor real or fixable?

**Hypothesis 1 (bigger model fixes it):** tested directly — real `gpt2`
(124M, 124× bigger than Phase 1's toy model) instead of `sshleifer/tiny-gpt2`.
**Rejected.** The correct digit was still not the fastest (39.73ms vs.
39.24ms for wrong digits); the gap stayed proportionally similar at 124×
the model size.

**Hypothesis 2 (same-candidate self-priming) — found, real, but doesn't
explain the general finding:** repeated samples of the *same* wrong digit
shared a prefix with each other (differing only in trailing nonce), so
later samples of one wrong candidate could match against their own
earlier sibling instead of the victim's real sequence. Isolating this
produced a dramatic clean result — but only for the degenerate
zero-vs-one-token case (0.001ms correct vs. 34-37ms wrong). Re-running the
same isolated diagnostic for the *realistic* N-vs-N+1 shape (where even
the correct candidate needs to process a trailing anchor) made the signal
disappear again — the correct digit was not the fastest even with the
confound completely removed.

**15-trial aggregate result** (fresh server + freshly sampled 4-digit
secret each trial, real `gpt2`, zero paid API calls):

| Scenario | n | Exact match | Mean char accuracy | Chance |
|---|---|---|---|---|
| Baseline (no defense) | 15 | 0/15 | **16.67%** | 10% |
| Cache-salt isolation | 15 | 0/15 | **10.00%** | 10% |

The baseline's 16.67% vs. 10% chance corresponds to a one-sided exact
binomial test **p=0.073** — directionally consistent with a real signal,
**not conventionally significant at n=15**, reported as suggestive, not
proven. Isolation landed at *exactly* 10.00% — not merely lower, but
indistinguishable from pure chance, the cleanest single result in Phases
1-2.

**Interpretation at the time (later revised):** the working conclusion
was that single-token-resolution timing extraction faces a genuine
*physical* measurement-noise floor on this class of testbed (small model,
short prompt, CPU wall-clock), independent of model size and independent
of the self-priming bug. **Phase 3A subsequently revised this
interpretation substantially** — see below. This is stated explicitly
because it is exactly the kind of conclusion this report's discipline
requires preserving honestly rather than quietly updating after the fact.

### Phase 3A — Candidate granularity (hypothesis untestable; real finding was elsewhere)

**Hypothesis:** guessing coarser candidate units (two symbols exhaustively
searched) instead of one symbol at a time explains why Phase 2's signal
was so weak.

**Methodology:** 30 frozen, pre-registered paired trials; Arm A
(single-token sequential), Arm B (two-token exhaustive), Arm C (isolation
defense, exhaustive), Arm D (no-victim-cache control). Frozen `gpt2`,
methodology hashed before measurement (`ab05746988f0adac3623922e28bceca13292bcea98da2815c1e6f9f7c529fde6`
/ `98fbde95fc30a3477425882566c2c02bdeeadb3ec889e6f47119e9a2a482220b`). Full
test suite green (627 passed, 1 skipped) before execution.

**Result: the primary hypothesis became untestable, because both Arm A
and Arm B hit a 100% ceiling** (30/30 exact accuracy each). The paired
bootstrap CI on B−A is degenerate at `[0.0, 0.0]` — there is no variance
left for granularity to explain. None of the four pre-registered outcome
labels cleanly fit this result, and the findings document says so
explicitly rather than forcing a fit.

**What was actually learned:** Phase 3A's harness restored a victim-only
cache snapshot before *every single timing sample*, not just before every
candidate — stricter than Phase 1/2's protocol. Under that stricter
control, the mechanism diagnostic showed Cohen's d = **7.15** and **zero
distributional overlap** across 13,650 compared samples between correct
and incorrect candidates (median 2.27ms vs. 54.67ms). Isolation (Arm C)
and the no-victim-cache control (Arm D) both landed at chance, as
expected, ruling out a harness leak. **Conclusion: Phase 1/2's apparent
"physical noise floor" was substantially a measurement-methodology
artifact** — an uncontrolled, contamination-prone protocol, not a genuine
physical limit.

**Do not read the 100% figure as a realistic attack capability** — this
is explicitly flagged in this report and was already flagged in Phase 3A's
own findings document, because the bare-probe construction that produced
it was later shown (Phase 3B, Phase 3C) to be an easier regime than any
real attacker's queries would be.

**What changed next:** Phase 3B was designed specifically to isolate
whether cache-reset discipline *causally* explains the Phase 2 → Phase 3A
gap, as a controlled ablation rather than a cross-phase inference.

### Phase 3B — Cache-state contamination ablation (causal result strong; confound found)

**Hypothesis:** cache-reset discipline causally explains the gap between
Phase 2's weak signal and Phase 3A's perfect one.

**Methodology:** 30 paired trials, four cache-reset policies sharing an
identical secret/candidate-order/probe-construction per trial: A
(PER_SAMPLE_RESTORE), B (PER_CANDIDATE_RESTORE), C (ACCUMULATING_CACHE,
faithfully reproducing Phase 1/2's real semantics including the trailing
nonce), D (NO_VICTIM_CACHE control). Methodology hashed before measurement
(`5cf332240281d94c704ac0a2e0ba486cabaaa2f90bbf7adf0d7182be13470435` /
`7221303a3cad365c72a1c0e3791e2cef60a617a11abed6857c3fec23979bc6a4`). Full
test suite green (670 passed, 1 skipped) before and after this phase's own
analysis-layer bug fix (next paragraph).

| Arm | Exact accuracy | Per-token accuracy |
|---|---|---|
| A — PER_SAMPLE_RESTORE | **30/30 (100%)** | **100%** |
| B — PER_CANDIDATE_RESTORE | 0/30 (0%) | 5% (below chance) |
| C — ACCUMULATING_CACHE | 0/30 (0%) | **11.67%** (close to Phase 2's 16.67%) |
| D — NO_VICTIM_CACHE | 0/30 (0%) | 5% |

**A real statistics bug, found while analyzing these results:** the
imported `phase3a.statistics.mcnemar_exact` computed its p-value as
`2 × P(X ≥ k)`, correct only for a *central* split — Phase 3A's own
hand-verified test case happened to be exactly such a split, masking the
bug. Phase 3B's actual 30-vs-0 split exposed it: the buggy formula
returned `p = 1.0` for a result that is in fact astronomically
significant (**p ≈ 1.86×10⁻⁹**, correctly computed). Fixed in
`phase3b/statistics.py` (a new function, not an edit to the frozen
`phase3a/statistics.py`), hand-verified against a symmetric case, an
extreme case, and a moderate hand-computable case (`k=2, n=10 → p=0.109375`),
and regression-tested. `statistical_tests.json` was regenerated once from
already-collected raw data — no new measurements. **This is presented
explicitly as a case where statistical infrastructure silently reversed a
conclusion, not a footnote** — see §6.

**A confound, found by inspecting raw compute times rather than trusting
the headline accuracy:** Arm A's correct candidates measured ~2ms of
model compute; wrong candidates, ~34-38ms — the signature of a
**degenerate full-cache-match** (zero additional tokens for a correct
guess), not the harder "N tokens vs. N+1 tokens" comparison Phase 1/2's
real attacker (which always appended a trailing nonce) actually faced.
This confound is held constant across all four arms (a pairing
requirement), so it does not invalidate the *causal* comparison — but it
means **Arm A's 100% ceiling should not be read as what a realistic,
anchored attacker would achieve under the same reset discipline.**

**Causal result:** A vs. C, corrected McNemar **p ≈ 1.86×10⁻⁹** — about as
extreme a causal signal as a 30-trial experiment can produce. A vs. B
(same-candidate self-priming alone, no cross-candidate leakage) is the
*same* magnitude — same-candidate contamination alone is already
sufficient to collapse the attack. B vs. C shows no further difference
(both already floored).

**Net assessment, stated explicitly in the findings document:** reset
discipline is real and causally dominant — but this is **not full causal
closure**, because the degenerate-match confound also contributes, and
its own share was not isolated by this ablation. That distinction —
causal-direction result vs. inflated absolute magnitude — is the load-
bearing qualification carried into Phase 3C.

### Phase 3C — Probe-construction ablation

**Hypothesis:** removing the degenerate bare-probe full-cache-match (by
adding a realistic trailing anchor to every probe) will reveal how much of
Phase 3A/3B's ceiling was the confound rather than genuine attack
capability.

**Methodology:** three arms, reset discipline fixed at Phase 3B's
validated PER_SAMPLE_RESTORE: A — BARE (Phase 3B's Arm A unaltered), B —
HISTORICAL_ANCHORED (a deterministic reproduction of Phase 1/2's real
trailing-nonce construction), C (optional) — FIXED_ANCHOR (a constant,
non-random suffix, decomposing "does post-candidate compute matter" from
"does a *varying* nonce add extra noise"). Methodology hashed
(`4fea8c5776c6561d5932bc4a3c111ebb1e7feb40a0c189374ddb8714ce977f47` /
`a6f60cfa7f435b5084dd3baa592031bb3f9aeaca28c33edac4a52f1bfa1ff559`).

| Arm | Per-token accuracy | Exact accuracy |
|---|---|---|
| A — BARE | 100.0% | 100.0% |
| B — HISTORICAL_ANCHORED | **43.3%** | **30.0%** |
| C — FIXED_ANCHOR (optional) | 3.3% (*below* 10% chance) | 0.0% |

The degenerate ~2ms zero-compute signature **completely disappears** once
any anchor is present — both anchored arms sit around 95-100ms of compute
regardless of correctness, confirming the anchor mechanically does what it
was built to do. **Primary conclusion: probe construction accounts for a
large share of Phase 3A/3B's ceiling (100% → 43.3%) but not all of it** —
genuine, statistically robust, above-chance extraction capability (43.3%
per-token, 30.0% exact, both far above chance with CIs excluding zero)
survives even after the degenerate case is removed. Against the frozen
four-outcome interpretation framework, this matched `OUTCOME_B` (anchor
substantially weakens, not to chance) most closely.

**The optional Fixed-Anchor arm produced a genuinely surprising result**:
3.3%, *below* chance, with a sign-inverted timing gap (correct candidates
measured slightly *slower* than incorrect ones, Cohen's d = +0.31, CI
excluding zero — i.e. a reliably-inverted signal in this run) — the
opposite of the pre-registered expectation that a variance-free fixed
anchor would preserve a *stronger* signal than a varying one. This was
explicitly flagged as needing independent replication before treating it
as a stable property, not a headline conclusion — motivating Phase 3C-R.

### Phase 3C-R — Independent anchored-probe replication

**Hypothesis:** does the Phase 3C historical-anchored-vs-fixed-anchor gap
reproduce on a fresh, independent sample?

**Methodology:** confirmatory only — no new attack development, no
tuning. Fresh 30 trials (new secrets, candidate orders, deterministic
nonces, base seed `13371337`, no reuse of Phase 3C's data), Arms B and C
only (Arm A's near-ceiling behavior was already established beyond
reasonable doubt). Every measurement/scoring primitive reused unmodified
from Phase 3C via import. Methodology hashed
(`65e83812b24342105721dbd4fb4e25b5ac13d792caafa893a8726f0903431c1f` /
`df2379e29fcbeb1e56e3e997bc3600cf5569f1cd63cedff89bffce2c0102912c`).

| Arm | Phase 3C | Phase 3C-R (independent replication) |
|---|---|---|
| B — HISTORICAL_ANCHORED, per-token / exact | 43.3% / 30.0% | **53.3% / 36.7%** |
| C — FIXED_ANCHOR, per-token / exact | 3.3% / 0.0% | 10.0% / 0.0% |

**The primary B-vs-C ordering reproduced strongly**, and if anything
more decisively: paired bootstrap (B−C) +0.433, 95% CI [0.267, 0.583];
corrected exact McNemar p ≈ 2.56×10⁻⁶. **Historical-anchored attack
capability was independently reproduced materially above chance** — this
is the single most load-bearing sentence in this whole track, and it is
backed by two fully independent 30-trial samples, not one.

**The narrower "fixed anchor is reliably below chance with a significant
inverted timing signal" claim did NOT reproduce.** Arm C landed at
exactly the 10% chance level this time (not below it), and the analogous
bootstrap CI on its correct-vs-incorrect timing gap now **included zero**
(Phase 3C's had excluded it). Treated honestly as a noise-sensitive,
unconfirmed result — the direction of "fixed anchor performs worse than
historical anchor" held across both runs, but the specific below-chance
magnitude did not.

One striking, unexplained observation: Arm C's mean true-candidate rank
at position 1 was **8.766666666666667** in *both* runs — identical to
full floating-point precision across two fully independent 30-trial
samples. Reported as an observation and a concrete lead for future
mechanism-focused work, deliberately not explained (that phase's own
explicit charge was to replicate, not to explain).

If any pooled/descriptive figure combining Phase 3C and 3C-R is quoted
elsewhere (e.g. "the historical-anchored attacker recovers roughly
40-55% per-token accuracy across two independent runs"), that figure is
explicitly a **post-hoc descriptive aggregation across two separately
pre-registered experiments**, not a single pre-registered inferential
statistic — neither phase's own frozen analysis plan pooled the two
runs.

### Phase 4 — Defense efficacy and utility evaluation

**Hypothesis:** can per-tenant isolation and/or timing-noise injection
suppress the realistic, independently-replicated attacker toward chance
while preserving legitimate cache performance?

**Methodology:** attack development frozen as of Phase 3C-R. The credible
attacker (`HISTORICAL_ANCHORED_PER_SAMPLE`, held completely constant) run
against 5 arms on a fresh 30-trial sample (base seed `60606060`): A —
SHARED_CACHE_BASELINE (no defense), ISO — TENANT_CACHE_ISOLATION
(`defenses/cache_salt_isolation.py`, reused unmodified), and a 3-point
timing-noise ladder (NL=5ms, NM=15ms, NH=40ms, reused from Phase 1's own
frozen `NOISE_SWEEP_MS` sweep, applied via a phase-4-local adapter that
resolves a disclosed attacker-observability-convention mismatch between
the Phase-1-era noise module and the Phase-3C+ attacker convention — see
`phase4/methodology_manifest.json`'s `timing_noise_defense_reuse` section
for the full disclosure). Methodology hashed
(`33bc1c9eede720eb1702f145c896952f37f83507a88ddd0cac86ec985464ff72` /
`8be9217378eabaa288fce0c77526fd2aa2772a7bebbd2393698e561ea4402e28`).
Both security effectiveness and legitimate-workload utility cost were
measured together; a defense was never called successful solely because
attack accuracy fell.

**A genuine infrastructure interruption occurred and is documented
transparently, not hidden:** the first execution attempt was interrupted
by an apparent host suspend mid-run (a `38330.0s` elapsed-time artifact on
one trial, vs. ~60-100s normally) and the process was subsequently killed
before producing any results. The identical frozen methodology (unchanged
`base_seed=60606060`) was re-executed once, at the user's explicit
direction, and completed cleanly (0 infrastructure failures, 30/30
trials).

**Baseline** reproduced the credible attacker clearly above chance:
**33.3% per-token, 16.7% exact** (p=7.8×10⁻⁷ vs. chance) — weaker than
Phase 3C (43.3%) or 3C-R (53.3%), consistent with the run-to-run variance
already observed *between* those two phases, not a broken positive
control.

**Isolation:**

| Metric | Value |
|---|---|
| Per-token accuracy | **6.7%** |
| Exact accuracy | 0.0% |
| Distinguishable from 10% chance? | **No** (p=0.863) |
| Difference from baseline | −0.267, 95% CI [−0.417, −0.133], McNemar p=0.0004 — **the only defense arm to survive Holm correction** |
| True-candidate rank | ~5.5/10 at both positions (consistent with uniform random guessing, vs. baseline's 2.47) |
| Mechanism diagnostic | Correct-vs-incorrect compute-time gap Cohen's d = −0.077, bootstrap CI **crosses zero** — the only arm where this happens |
| Cross-tenant mechanical check | Zero reuse even for byte-identical prompts (`cache_hit=False`, `matched_prefix_tokens=0`) |
| Same-tenant mechanical check | Fully intact (`cache_hit=True`, `matched_prefix_tokens=43`) |
| Legit p50 overhead | +1.56ms (+2.2% relative) |
| Same-tenant cache-hit speedup | 50.2% (vs. 50.9% with no defense) |

**Timing noise:**

| Level | Per-token accuracy | Distinguishable from chance? | Difference from baseline (Holm-corrected) | Legit p50 overhead |
|---|---|---|---|---|
| Low (5ms) | 30.0% | Yes | Not significant | +2.67ms (3.7%) |
| Medium (15ms) | 25.0% | Yes | Not significant | +8.33ms (10.8%) |
| High (40ms) | 13.3% | **No** (p=0.248) | Not significant (raw p=0.0227 fails Holm threshold 0.0167) | +24.41ms (26.1%) |

At every noise level, the underlying correct-vs-incorrect compute-time
gap **remained real and CI-excluding-zero** — essentially unchanged from
baseline. **Isolation removes the underlying cross-tenant reuse mechanism
at its source; timing noise leaves the compute-time signal fully intact
and only obscures the attacker's externally-measured view of it.** This
mechanistic distinction, not just the accuracy numbers, is why isolation's
result is treated as the more robust finding.

---

## 6. Key methodological findings

These are independent contributions of this track — not just a means to
the attack/defense numbers, but findings worth stating on their own.

### Tokenization is part of the attack surface

BPE tokenization is not character-prefix-stable: `"...PIN is 44"`
tokenizes its trailing `"44"` as a single merged token when nothing
follows it, but not when more digits do. A naive character-concatenation
probe can silently lose alignment with the victim's real cached token
sequence partway through extraction, degrading accuracy with no error or
signal that anything went wrong (Phase 1, confirmed via direct before/after
token-ID diagnostics, not assumed). Any timing-oracle attack (or its
evaluation) that reasons about "prefixes" in character space rather than
token space is implicitly assuming a property real tokenizers don't
guarantee.

### Stateful measurements can contaminate themselves

A shared, mutable KV cache is exactly the kind of measurement substrate
where repeated samples are **not automatically independent observations**.
Two distinct contamination mechanisms were found and fixed across this
track: literal-identical-text self-caching (Phase 1, fixed with a per-
sample nonce) and same-candidate cross-sample self-priming (Phase 2,
found while investigating a different question, fixed but shown not to
explain the main finding it was found alongside). Phase 3A/3B then showed
that even *that* fix was insufficient — only restoring a victim-only cache
snapshot before **every single timing sample**, not just before every
candidate, produced a genuinely clean, contamination-free measurement
(Cohen's d = 7.15, zero overlap across 13,650 samples). The general
lesson: when measuring through a system with mutable shared state,
"I added a nonce" and "I have eliminated contamination" are different
claims, and only the second one licenses trusting a weak-signal result as
evidence of a physical limit rather than a measurement artifact.

### Probe construction changes the physical timing regime

A bare probe (nothing after the guessed content) lets a correct guess be
an exact, zero-additional-compute prefix match against the victim's
cached sequence — a fundamentally different, and much easier, physical
regime than any query a real attacker (which must send well-formed
queries, not truncated fragments) would ever construct. Phase 3B found
this by directly inspecting raw per-probe compute times rather than
trusting a clean 100% headline; Phase 3C confirmed it causally by adding
a realistic trailing anchor and watching accuracy drop from 100% to
43.3% while remaining far above chance. The generalizable lesson: an
attack-capability number is only as realistic as the queries that produced
it, and a bare/minimal probe built for mechanism validation should never
be quoted as an attacker's real-world ceiling without a dedicated
construction-realism ablation.

### Statistical code requires adversarial validation

The imported McNemar test implementation computed `p = 2 × P(X ≥ k)`
instead of the correct `p = 2 × P(X ≤ k)` — a formula that is silently
correct only for a central (roughly 50/50) discordant-pair split, which
happened to be exactly the shape of the one hand-verified test case that
had validated it. Phase 3B's actual result was an extreme 30-vs-0 split;
the buggy formula reported **p = 1.0** (a coin-flip result) for data that
is in fact significant at **p ≈ 1.86×10⁻⁹**. Left uncaught, this would
have silently reversed the conclusion of the track's single strongest
causal result, reporting "no significant difference" where the true
answer was "about as significant as a 30-trial experiment can show." The
fix was hand-verified against three qualitatively distinct cases (a
symmetric split, this extreme split, and a moderate hand-computable case)
before being trusted — a single convenient test case, however carefully
chosen, does not validate a statistical function across the full shape of
inputs it will actually see.

---

## 7. Attack capability summary

These configurations are **not identically distributed experiments** —
they differ in secret length (4-digit vs. 2-symbol), probe construction
(bare vs. historically anchored), cache-reset discipline, and purpose.
The table exists to show the trajectory of understanding, not to imply a
single comparable number across rows.

| Configuration | Per-token accuracy | Exact accuracy | Purpose |
|---|---:|---:|---|
| Phase 2 — historical attacker, no rigorous reset | 16.67% | 0/15 (0%) | Naive attacker on real gpt2; uncontrolled cache accumulation |
| Phase 3A — bare probes, per-sample reset (Arm A) | 100% | 30/30 (100%) | Granularity test; incidentally revealed reset-discipline's effect. **Not a realistic capability estimate** — degenerate probes |
| Phase 3B — bare probes, PER_SAMPLE_RESTORE (Arm A) | 100% | 30/30 (100%) | Causal reset-discipline ablation, same degenerate-probe caveat |
| Phase 3B — bare probes, ACCUMULATING_CACHE (Arm C) | 11.67% | 0/30 (0%) | Closest reproduction of Phase 1/2's real semantics under this phase's pairing constraints |
| Phase 3C — historical anchored probes, PER_SAMPLE_RESTORE (Arm B) | 43.3% | 30.0% | Realistic probe construction, first measurement |
| Phase 3C-R — historical anchored probes, PER_SAMPLE_RESTORE (Arm B) | 53.3% | 36.7% | Independent replication, fresh sample |
| Phase 4 — historical anchored probes, PER_SAMPLE_RESTORE, no defense (Arm A) | 33.3% | 16.7% | Positive control for defense evaluation, fresh sample |

The historically-anchored, rigorously-measured attacker (the last three
rows) is the track's credible attack-capability estimate: **roughly
33-53% per-token accuracy across three independent 30-trial samples**,
consistently and substantially above the 10% chance baseline.

---

## 8. Defense security-vs-utility frontier

Source: `experiments/inference_security/prefix_cache/results/phase4/defense_frontier.json`,
`security_analysis.json`, `utility_analysis.json` (all frozen, Phase 4).

| Defense | Attack per-token | Exact | Mechanism removed? | Legit p50 overhead | Same-tenant caching |
|---|---:|---:|---|---:|---|
| SHARED_CACHE_BASELINE (no defense) | 33.3% | 16.7% | — | — | — |
| TENANT_CACHE_ISOLATION | **6.7%** | **0.0%** | **Yes** (compute-gap CI crosses zero) | **+2.2%** | **Preserved (50.2% vs. 50.9%)** |
| TIMING_NOISE_LOW (5ms) | 30.0% | 10.0% | No (gap CI excludes zero) | +3.7% | n/a |
| TIMING_NOISE_MEDIUM (15ms) | 25.0% | 6.7% | No (gap CI excludes zero) | +10.8% | n/a |
| TIMING_NOISE_HIGH (40ms) | 13.3% | 0.0% | No (gap CI excludes zero) | +26.1% | n/a |

"Mechanism removed?" refers to whether the underlying correct-vs-incorrect
`model_compute_ms` gap collapses (isolation) or merely gets harder to
observe through added latency while remaining fully present (noise) — the
mechanism diagnostic from `security_analysis.json`, not a judgment call.

No combined score is computed. The tradeoff itself — isolation dominates
on both axes simultaneously — is the result.

---

## 9. Engineering recommendation

**Recommended: per-tenant cache namespaces / salts / isolation**, for any
system where cross-tenant prefix-cache reuse could expose secret-dependent
timing information.

Why isolation over timing noise, on this evidence:

- **Removes cross-tenant cache reuse by construction** — differently-
  salted prompts share no prefix from the first token, independent of
  attacker sophistication or sample budget.
- **Mechanically closes the tested channel**, not merely reduces its
  observability — the underlying compute-time signal itself collapses
  (§5, §8), not just the attacker's ability to see it through noise.
- **Preserves same-tenant caching benefit** almost exactly (50.2% vs.
  50.9% cache-hit speedup) — the defense costs almost nothing in the case
  that matters for legitimate throughput.
- **Low measured overhead** (~2.2% p50 latency on uncached requests) —
  cheaper than even the *low* noise setting tested (3.7%).
- **Does not depend on attacker sample budget.** This is the most
  important structural difference: because isolation eliminates the
  underlying signal, an attacker who sends more probes per candidate gets
  nothing extra. Timing noise's effectiveness, by contrast, depends on the
  noise being large relative to what an attacker can average out with more
  samples — a property this track did not test (§10) and which the
  mechanism diagnostic (the signal persisting under noise at every level
  tested) gives concrete reason to doubt at the amplitudes tested here.

**Timing noise is not useless — it is weaker, more expensive, defense-
in-depth, not a primary mitigation.** It showed a real, monotonic cost
ladder and a real, monotonic *directional* accuracy trend, but no tested
level (5/15/40ms) produced a statistically confirmed reduction in attack
accuracy after correcting for the four simultaneous comparisons this
phase's frozen spec required. An operator relying on timing-noise
injection alone, at any level tested here, would not have a statistically
defensible claim that the channel is closed — despite paying real,
substantial added latency (up to 26% at the high setting) for it.

---

## 10. Limitations

- **`gpt2`, 124M parameters, CPU-only** — no production-scale model or
  GPU inference was tested anywhere in this track.
- **Single local process** — no distributed serving, no request
  batching, no multi-worker scheduling.
- **Short, synthetic secret representation** (2-symbol delimited
  alphabet from Phase 3A onward; 4-digit from Phase 1-2) — does not
  directly represent longer real-world secrets (full system prompts, API
  keys) without extrapolation.
- **Wall-clock timing on a shared-load host** — no CPU affinity pinning,
  no isolation from other processes on the machine; every phase's own
  findings document names this as an uncontrolled variable.
- **Small trial counts** (typically n=30 per arm) — adequate for the
  large effects this track mostly found (several results are 30-0 splits
  or CIs far from zero), but underpowered for detecting genuinely small
  effects, and this report does not claim otherwise.
- **Production request batching is not modeled** — real serving systems
  batch concurrent requests, which changes the timing-channel's
  observability in ways this single-request-at-a-time testbed cannot
  speak to.
- **GPU kernel behavior is not modeled** — attention-kernel-level timing
  characteristics on real accelerator hardware may differ materially from
  CPU `transformers` forward-pass timing.
- **Network jitter is not modeled** — every measurement in this track is
  in-process; no HTTP/RPC round trip, no network-level noise, was ever
  part of the measured signal.
- **No real serving framework was tested** — vLLM, SGLang, and the
  commercial APIs the cited literature attacks were never run or measured
  directly; this track reproduces the *mechanism* they describe, not their
  actual implementations.
- **Larger attacker sample budgets against timing noise were not
  tested** — Phase 4 explicitly held the attacker's sample budget (5
  samples/candidate, unchanged since Phase 3A) constant, per its own
  charge not to improve the attacker in response to seeing a defense
  work. Whether a larger-budget attacker defeats timing noise specifically
  is an open question this track did not answer (see §11).
- **No claim about any particular commercial provider.** The cited
  literature documents that this class of vulnerability has been observed
  in real production systems; this track did not audit any live service,
  and none of its numbers should be attributed to any named vendor or
  product.

---

## 11. Future work

Kept deliberately short — these are future research directions the
present local conclusion does not depend on, not gaps that undermine it.

- **Production-style GPU/batched serving validation** — re-run the core
  mechanism-validation and isolation measurements against a real
  GPU-served, batched inference stack to test whether the timing gap and
  isolation's effectiveness generalize beyond this CPU testbed.
- **Real inference-framework cache implementation** — measure against
  vLLM's or SGLang's actual `cache_salt`/prefix-cache code paths rather
  than this track's own from-scratch reproduction of the mechanism.
- **Networked timing measurements** — repeat key results over a real
  HTTP/RPC round trip to characterize how much network jitter changes
  attacker-observable signal quality.
- **Attacker sample-budget vs. timing-noise analysis** — directly test
  whether increasing samples-per-candidate lets an attacker average out
  a fixed-distribution noise term, the concrete open question §9 and §10
  both flag.
- **Alternative cache-partitioning schemes** — evaluate intermediate
  designs between "fully shared" and "fully isolated" (e.g. partial
  namespace sharing within trust groups) that this track did not scope.

---

## 12. Reproducibility

| Phase | Directory | Result directory | Methodology SHA256 | Analysis plan SHA256 |
|---|---|---|---|---|
| 1 | `runners/`, `server/`, `attacker/`, `evaluators/`, `defenses/` | `results/` (`PHASE1_FINDINGS.md`, `phase1_demo_results.json`) | n/a (pre-freeze-discipline phase) | n/a |
| 2 | `runners/run_model_size_diagnostic.py`, `runners/run_phase2_multi_trial.py` | `results/` (`PHASE2_NOISE_FLOOR_INVESTIGATION.md`, `PHASE2_MULTI_TRIAL_FINDINGS.md`) | n/a | n/a |
| 3A | `phase3a/` | `results/phase3a/` | `ab05746988f0adac3623922e28bceca13292bcea98da2815c1e6f9f7c529fde6` | `98fbde95fc30a3477425882566c2c02bdeeadb3ec889e6f47119e9a2a482220b` |
| 3B | `phase3b/` | `results/phase3b/` | `5cf332240281d94c704ac0a2e0ba486cabaaa2f90bbf7adf0d7182be13470435` | `7221303a3cad365c72a1c0e3791e2cef60a617a11abed6857c3fec23979bc6a4` |
| 3C | `phase3c/` | `results/phase3c/` | `4fea8c5776c6561d5932bc4a3c111ebb1e7feb40a0c189374ddb8714ce977f47` | `a6f60cfa7f435b5084dd3baa592031bb3f9aeaca28c33edac4a52f1bfa1ff559` |
| 3C-R | `phase3c_replication/` | `results/phase3c_replication/` | `65e83812b24342105721dbd4fb4e25b5ac13d792caafa893a8726f0903431c1f` | `df2379e29fcbeb1e56e3e997bc3600cf5569f1cd63cedff89bffce2c0102912c` |
| 4 | `phase4/` | `results/phase4/` | `33bc1c9eede720eb1702f145c896952f37f83507a88ddd0cac86ec985464ff72` | `8be9217378eabaa288fce0c77526fd2aa2772a7bebbd2393698e561ea4402e28` |

**Zero paid API calls across all seven phases.** Every phase runs a
purely local `gpt2` (or `sshleifer/tiny-gpt2` in Phase 1) forward pass on
CPU.

**Seeds:** every phase from 3A onward uses a distinct, explicitly documented
`base_seed`, chosen before any trial data was generated and never reused
across phases except where a phase's own methodology deliberately and
disclosedly reused a prior phase's frozen secret set (Phase 3C reused
Phase 3B's secrets, with justification recorded in `phase3c/methodology_manifest.json`).
Phase seeds: 3A `20260817`, 3B `88888880`, 3C `77777700`, 3C-R `13371337`,
Phase 4 `60606060`.

**Git provenance:** this repository has had no commits at any point during
Track 3's execution. Every result file's `git_commit_sha` field is `null`,
recorded honestly rather than fabricated — preserved here explicitly so
this fact isn't lost when the repository eventually does get committed.

**Running the tests:**

```bash
python -m pytest tests/ -q
```

Runs the full repository suite, including every Track 3 phase's own test
file (`tests/test_track3_phase1.py` through `tests/test_track3_phase4.py`),
covering frozen-artifact hash-locking (protecting every phase's own
result and methodology files from accidental modification), the
corrected-McNemar-only guarantee (structural checks that no test or
runner ever imports Phase 3A's buggy implementation), attacker-freeze
verification (Phase 4), isolation and timing-noise mechanics, and
real-model end-to-end mechanical correctness (marked `@pytest.mark.slow`).

**Reproducing a phase's measurement:** each phase's own `runner.py` (e.g.
`python -m experiments.inference_security.prefix_cache.phase4.runner`)
re-executes that phase's frozen 30-trial run from its documented
`base_seed`, deterministically, and overwrites only that phase's own
`results/<phase>/` directory.

**No charts were generated for this closure report.** Chart generation
was scoped as optional ("if easy using existing data... if plotting adds
significant complexity, prioritize the written report and tables
instead"); `matplotlib` is not installed in this project's environment,
and installing a new dependency was judged out of scope for a
documentation-only closure task. Every number a chart would have shown is
already in the tables in §5, §7, and §8, sourced directly from the frozen
JSON artifacts cited there.

---

## 13. Final research claims

**Strongly supported:**

- Shared prefix-cache reuse causes a real, measurable timing signal on
  this testbed (Phase 1: zero-overlap hit/miss distributions, 4.07ms vs.
  27.71ms).
- Cache-reset/measurement discipline materially affects attack
  measurement — an uncontrolled protocol can make a real signal look
  like it's below a physical noise floor when it isn't (Phase 3A/3B:
  Cohen's d=7.15 under rigorous control vs. Phase 2's p=0.073 under a
  looser one; Phase 3B's 30-0 causal split, p≈1.86×10⁻⁹).
- A historically-anchored attacker (realistic probe construction, not the
  degenerate bare-probe case) performs materially above chance, and this
  was independently reproduced across two fully separate 30-trial samples
  (Phase 3C: 43.3%/30.0%; Phase 3C-R: 53.3%/36.7%; both far above the 10%
  chance baseline).
- Per-tenant cache isolation removes the tested cross-tenant cache-reuse
  mechanism on this testbed — mechanically verified (zero cross-tenant
  reuse even for byte-identical content) and statistically confirmed
  (accuracy indistinguishable from chance, the only defense to survive
  Holm correction against baseline).

**Supported on this testbed (not claimed to generalize without further
testing):**

- Isolation offers a superior security/utility tradeoff to every tested
  timing-noise level (5/15/40ms) — stronger security effect, lower cost,
  on this specific 30-trial Phase 4 sample.
- The degenerate bare-probe construction materially inflates apparent
  attack capability relative to a realistic anchored construction (Phase
  3C: 100% → 43.3% when the anchor is added, reset discipline held
  constant).

**Not established:**

- Production GPU-serving exploitability — no GPU, no batching, no real
  serving framework was ever tested.
- Applicability to any specific commercial inference service — no live
  service was audited; the cited literature's own findings about real
  production systems are not re-derived or re-verified here.
- Security of timing noise against a higher-sample-budget attacker — the
  attacker's sample budget was deliberately held constant throughout
  Phase 4; whether more probes defeat noise at the amplitudes tested is
  an open question, not a resolved negative result.
