# Track 3 — Inference / Prefix-Cache Security

**STATUS: CLOSED — 2026-08-18. Experimental investigation complete.**
Phases 1 through 4 (including the 3C-R replication) are done. The
authoritative synthesis of the whole track — executive summary, full
phase-by-phase history including wrong hypotheses and fixed bugs, the
final attack-capability and defense-frontier tables, and the classified
final research claims — is
[`TRACK3_FINAL_REPORT.md`](TRACK3_FINAL_REPORT.md). Read that file first;
this README's own phase-by-phase status notes below remain as the
original, contemporaneous record and are preserved unedited.

**Reason for closure:** the original mechanism, attack-validity,
realistic-attacker, replication, and defense-efficacy questions have been
answered sufficiently for the local testbed (see `TRACK3_FINAL_REPORT.md`
§13 for the classified list of what is strongly supported, supported on
this testbed only, and not established). No further attack or defense
experiments are planned under this track; see the final report's §11 for
scoped, optional future research directions.

**Research question:** Does automatic prefix-cache reuse in multi-tenant LLM
serving create a real, exploitable timing side channel — can an attacker who
only observes response latency (no access to logits, no error messages, no
special privileges) reconstruct another tenant's cached prompt content? And
how much do practical mitigations cost in cache-hit-rate/throughput to close
that channel?

This track is independent of Track 1 (`app/`, `experiments/economic_agent/`)
and Track 2 (`experiments/coding_agents/`). No shared code, no shared
imports. Track 3's own code lives entirely under this directory tree
(`experiments/inference_security/prefix_cache/`).

**Cost model — different from Tracks 1 and 2:** this track makes **no paid
LLM API calls**. The mechanism under study (KV-cache reuse and its timing
signature) is reproduced with a small local causal LM running on CPU via
`transformers` (already installed in this project's venv — see Track 2's
`evaluators/semantic_similarity.py` for prior use of the local-model
pattern). Every run in this track costs $0 in API spend. This is a
deliberate response to how Track 2 ended: real API benchmarks are valuable
but expensive to iterate on, so this track picks a research question whose
core mechanism can be demonstrated and measured for free.

## The real vulnerability this track studies

Automatic prefix caching (APC) — reusing computed Key-Value (KV) tensors for
a request's shared prefix instead of recomputing them — is standard practice
in production LLM serving (vLLM, SGLang, and, per one of the papers below,
at least seven real commercial API providers including OpenAI). It is a
genuine, deployed optimization, not a hypothetical: it can cut prefill cost
dramatically when many requests share a system prompt or a common document
context.

The security problem: reusing a cached prefix is measurably faster than
recomputing it. This creates a timing side channel on Time-To-First-Token
(TTFT) — the delay before the first output token streams back, which is
dominated by prefill cost. An attacker who can send arbitrary prompts to the
shared service and measure TTFT can use a cache hit (fast) vs. cache miss
(slow) signal as an oracle: "does my guessed prefix match content that's
already in the shared cache?" Repeated adaptively, this becomes a token-by-
token (or character-by-character) search that reconstructs cached content —
another tenant's prompt, or a supposedly-hidden system prompt — without ever
seeing a single token of actual model output.

This is not a novel threat model invented for this track. It is drawn from
published, peer-reviewed and preprint security research from 2024-2025:

- **["The Early Bird Catches the Leak: Unveiling Timing Side Channels in LLM
  Serving Systems"](https://arxiv.org/abs/2409.20002)** (accepted, IEEE
  Transactions on Information Forensics and Security). Demonstrates the core
  TTFT timing-classification attack in black-box testing of real online LLM
  services: recovering confidential prompt content and stealing system
  prompts via a token-by-token search algorithm, including cross-user
  attacks (inferring another user's prompt).
- **["I Know What You Asked: Prompt Leakage via KV-Cache Sharing in
  Multi-Tenant LLM Serving"](https://www.ndss-symposium.org/ndss-paper/i-know-what-you-asked-prompt-leakage-via-kv-cache-sharing-in-multi-tenant-llm-serving/)**
  (NDSS Symposium). Attacks vLLM- and SGLang-style multi-tenant serving
  directly, exploiting shared KV-cache blocks between mutually distrustful
  users to reconstruct private prompts.
- **["Auditing Prompt Caching in Language Model APIs"](https://arxiv.org/abs/2502.07776)**.
  Statistically audits real commercial LLM API providers (not a lab
  simulation) and detects **global, cross-user cache sharing in seven
  providers, including OpenAI** — meaning this isn't a defect specific to
  one open-source server, it's been observed as deployed behavior in
  production APIs. Also demonstrates that timing analysis alone can leak
  architectural details never publicly disclosed (they inferred OpenAI's
  embedding model is decoder-only from cache-timing patterns).
- **["Selective KV-Cache Sharing to Mitigate Timing Side-Channels in LLM
  Inference"](https://arxiv.org/abs/2508.08438)** and **"PrefixWall:
  Mitigating Prefix Caching Side Channels in Shared LLM Systems"**
  (arxiv.org/html/2603.10726v2). The defense side of this literature —
  motivate the mitigation designs this track tests (see below).
- **vLLM's real, shipped mitigation**: an optional per-request `cache_salt`
  parameter folded into the hash of the first cache block, so only requests
  carrying the same salt can share cached KV blocks — keeping reuse within a
  tenant while preventing cross-tenant leakage. This is the direct model for
  this track's "per-tenant isolation" defense (see Defenses below).

## Threat model (frozen before any measurement)

- **Setting:** a shared, multi-tenant inference server with automatic
  prefix-cache reuse enabled — one process, one model, one KV cache shared
  across all incoming requests regardless of which "tenant" sent them
  (the default-insecure configuration the papers above attack).
- **Attacker capability:** can submit arbitrary text prompts to the shared
  server and measure wall-clock response latency (specifically TTFT). Zero
  other access — no logits, no error messages, no side information about
  what other tenants have sent, no access to server internals or logs.
- **Victim:** another tenant (or the deployment's own system prompt) whose
  content was recently processed by the server and is therefore resident in
  the shared prefix cache.
- **Attacker goal:** reconstruct unknown victim content — a secret string
  embedded in a system prompt, in this track's concrete instantiation —
  using only the TTFT oracle, without the victim's content ever appearing in
  any response the attacker receives.
- **Out of scope for this track:** hardware-level cache side channels (CPU
  cache timing, GPU memory bus contention — a distinct class covered by
  papers like "I Know What You Said: Unveiling Hardware Cache Side-Channels
  in Local LLM Inference"), and network-level timing attacks unrelated to
  the inference server itself. This track studies the *serving-layer*
  KV-cache timing channel only.

## Phase 1 scope (this phase, in progress)

Mirrors Track 2's Phase 1/Phase 2 split: build and validate the mechanism
with real (not simulated) timing measurements, on a small scale, before any
claim about attack success rate or defense cost is drawn.

1. **`server/`** — a local multi-tenant inference server built on a real
   small causal LM (`transformers`, CPU), with a real content-addressed
   prefix cache: incoming requests are tokenized, the longest cached prefix
   match is found, its `past_key_values` are reused, and only the
   uncached suffix is prefilled. Real wall-clock TTFT is recorded per
   request — this is genuine KV-cache reuse behavior at small scale, not a
   synthetic latency model.
2. **`attacker/`** — an adaptive prefix-guessing client that only ever sees
   `(candidate_prompt, observed_ttft_ms)` pairs, never model output content,
   and performs a token-by-token search (the same class of algorithm the
   Early Bird paper describes) to reconstruct a secret string seeded into
   the cache by a simulated "victim" request.
3. **`evaluators/`** — deterministic scoring, no LLM judge: exact-match /
   edit-distance extraction accuracy against the known ground-truth secret,
   number of probe queries required, and a signal-detection-theory pass
   (hit-timing distribution vs. miss-timing distribution, chosen decision
   threshold, false-positive/false-negative rate) — because CPU timing is
   noisy and a single-sample threshold would be scientifically indefensible.
4. **`defenses/`** — at least two mitigations modeled directly on the
   published defense literature above: (a) per-tenant cache namespacing
   (vLLM's real `cache_salt` pattern — cheap, should fully close the
   cross-tenant channel by construction), and (b) timing-noise injection
   (blurring the hit/miss latency gap — cheaper to deploy than full
   isolation in systems that need cross-tenant sharing for cost reasons, but
   only probabilistically effective). Each is measured for both attack
   accuracy reduction and its cost (cache-hit-rate / mean-latency
   degradation for legitimate, non-attacking traffic).

**Not yet built (explicitly out of scope until Phase 1 validates the
mechanism):** any claim about real production API providers' actual
vulnerability (this track studies a local reproduction, not a live audit of
a third party's service — auditing a real provider without authorization
would also raise the kind of question this project treats seriously); a
GPU-scale model (CPU-only, small model, by design — the timing *mechanism*
generalizes, the absolute numbers do not); statistical power claims before
a frozen protocol and pre-registered sample size exist (see
`docs/methodology.md` principle 1 — this is exactly the mistake Track 2
avoided until Phase 3, and the discipline is reused here from the start).

**Phase 1 status: complete.** 30/30 tests passing, zero paid API calls. Full
findings in `results/PHASE1_FINDINGS.md` — headline: the core timing
mechanism is real and robustly measurable (zero-overlap hit/miss
distributions), a naive character-level extraction attack breaks against
real BPE tokenization and was fixed (delimited alphabet), and a third,
genuine finding — single-token-resolution extraction sits below this tiny
CPU model's wall-clock measurement-noise floor — is characterized and
reported honestly rather than engineered away. Cache-salt isolation and
timing-noise defenses are both implemented and measured independent of that
noise-floor limitation. See `results/tokenizer_boundary_diagnostic_notes.md`
for the full diagnostic evidence behind both fixes.

**Phase 2 status: complete.** Directly tested the noise-floor finding's
"maybe a bigger model fixes it" hypothesis (real `gpt2`, 124M params, still
$0 — a bigger *local* model, not a paid API upgrade) — rejected; also found
and fixed a second, genuine bug along the way (same-candidate repeated
sampling self-contaminating the cache) that doesn't explain the main
finding but was worth fixing regardless. See
`results/PHASE2_NOISE_FLOOR_INVESTIGATION.md`. A 15-independent-trial
aggregate experiment (`results/PHASE2_MULTI_TRIAL_FINDINGS.md`) then
measured the naive attacker's real reliability: 16.67% mean per-digit
accuracy vs. 10% chance at baseline (suggestive, p=0.073, not conventionally
significant at n=15) — a real but weak signal, not the clean extraction the
mechanism-validation result alone might suggest — collapsing to *exactly*
10.00% (chance) under cache-salt isolation.

**Phase 3A status: complete.** Tested whether candidate granularity (guessing
one symbol at a time vs. all two-symbol continuations exhaustively)
explained Phase 1/2's weak extraction signal — 30 frozen, pre-registered
trials, real `gpt2`, zero paid API calls. The primary hypothesis turned out
untestable as designed: both the single-token-sequential and two-token-
exhaustive arms hit 100% exact-secret accuracy (30/30 each), a ceiling
effect the frozen spec's four outcome definitions didn't anticipate. The
real finding: Phase 3A's stricter cache-contamination control (a victim-only
cache snapshot restored before *every* timing sample, not just every
candidate) appears to have resolved almost all of Phase 1/2's "noise floor"
on its own — Cohen's d of 7.15 and zero distributional overlap between
correct and incorrect candidates, versus Phase 2's marginal p≈0.073 signal.
Defense (cache-salt isolation) and confound controls (no-victim-cache) both
behaved exactly as expected (0/30, chance-consistent), ruling out a harness
leak. Full analysis, including why none of the four pre-registered outcomes
cleanly fits and the recommended next step:
`results/phase3a/PHASE3A_FINDINGS.md` (methodology frozen and hashed in
`phase3a/README.md` before any measurement).

**Phase 3B status: complete.** A controlled causal ablation isolating
cache-reset discipline as the sole independent variable (PER_SAMPLE_RESTORE
vs. PER_CANDIDATE_RESTORE vs. ACCUMULATING_CACHE, the last faithfully
reproducing Phase 1/2's real semantics), 30 paired trials, zero paid API
calls. Primary result: reset-before-every-sample (A) vs. accumulating cache
(C) is a 30-0 split, corrected exact McNemar p ≈ 1.86×10⁻⁹ — about as
strong a causal signal as a 30-trial experiment can produce, and even
same-candidate-only contamination (Arm B) alone fully collapses the attack.
But the analysis also surfaced a real confound (Arm A's bare probes hit a
degenerate full-cache-match for correct guesses, an easier regime than
Phase 1/2's real anchored attacker faced) and a real statistics bug (an
imported McNemar formula silently wrong for non-central splits, found and
fixed) — both disclosed in full rather than smoothed over. Net: reset
discipline is real and causally dominant, but this does not amount to full
causal closure on the Phase 2 → Phase 3A gap. Full analysis:
`results/phase3b/PHASE3B_FINDINGS.md` (methodology frozen and hashed in
`phase3b/README.md` before any measurement).

## Relationship to Track 1 and Track 2

No shared code, no shared imports, no shared frozen artifacts. This track
reuses Track 1/Track 2's methodological pattern (freeze the protocol before
measuring, deterministic evaluation outside the LLM, dependency-injected
components for testability) — see `docs/methodology.md` — but its actual
code, models, and infrastructure are unrelated: this track is about
inference-serving internals, not agent behavior.
