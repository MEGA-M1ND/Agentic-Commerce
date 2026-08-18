# Experiment Index

A navigational map across the research tracks in this repository. Each track
studies a different question about autonomous LLM agents or LLM-serving
infrastructure, and is kept methodologically and technically independent of
the others — see `docs/methodology.md` for the principles all tracks share,
and each track's own README/config for track-specific detail.

## Track 1 — Economic Agents

**Location:** `app/` (code), `experiments/economic_agent/` (config/data/results),
`docs/experiment-log.md` (full narrative results), `docs/findings.md`
(cross-cutting findings and product implications).

**Research question:** How does an LLM-driven purchasing agent behave under
real economic constraints (budgets, per-transaction caps, adversarial
sellers), and does adding memory of its own past trajectories improve that
behavior on genuinely novel missions?

| Experiment | Question | Status | Where |
|---|---|---|---|
| 1 | Machine-to-machine x402 payment mechanics | Complete | `docs/experiment-log.md` §Experiment 1 |
| 2 | Scripted agent, budget, mission | Complete | `docs/experiment-log.md` §Experiment 2 |
| 2B | LLM economic reasoning, no framing | Complete | `docs/experiment-log.md` §Experiment 2B |
| 2C | Economic-framing prompt intervention | Complete | `docs/experiment-log.md` §Experiment 2C |
| 3 | Deterministic governance (AgentGuard) under adversarial sellers | Complete | `docs/experiment-log.md` §Experiment 3 |
| 3D | Policy ablation (velocity rule) | Complete | `docs/experiment-log.md` §Experiment 3D |
| 4 | Procurement strategy comparison (arms A-E) | Complete | `docs/experiment-log.md` §Experiment 4 |
| 2D | Selective trajectory memory (lesson extraction, semantic retrieval, held-out generalization test) | Complete (Phases 1-3) | `docs/experiment-log.md` §Experiment 2D; `experiments/economic_agent/2d_selective_memory/` |

**Headline result (2D):** no memory arm was statistically distinguishable
from the static (no-memory) baseline on 20 held-out missions; the
development-tuned Arm E threshold generalized to zero activation on novel
mission phrasing. Full detail and the ten pre-registered research questions'
answers are in `docs/experiment-log.md`.

## Track 2 — Coding Agent Architecture

**Location:** `experiments/coding_agents/stage_aware_architecture/` (all
code, config, data, and results — this track imports nothing from `app/`,
and nothing under `app/` imports from it).

**Research question:** Does explicit requirement recovery improve difficult
repository coding tasks more than adding planning or generic review stages?

| Phase | Scope | Status | Where |
|---|---|---|---|
| 1 | Infrastructure: schema, four role interfaces (RequirementAnalyst/Planner/Coder/Reviewer), five architecture arms (A-E), evaluator design (test execution, requirement-recovery, plan-coverage scoring), 12-task frozen dataset, architecture-control tests | Complete | `experiments/coding_agents/stage_aware_architecture/README.md` |
| 2 | Sandboxed execution infrastructure (real checkout/patch/test-run per arm) | Complete | `experiments/coding_agents/stage_aware_architecture/README.md` |
| 2E-2H | Agentic tool grounding, deterministic patch transport, tool-budget tuning, evaluator-ordering correction | Complete | `docs/experiment-log.md` §Track 2 |
| 3 | Final 180-run pre-registered benchmark | **Concluded partial** — stopped by explicit cost decision at 31/180 runs | `experiments/coding_agents/stage_aware_architecture/results/final_stage_aware_v2/CONCLUSION.md` |

**The five arms:**

```
A_SINGLE                          : coder
B_PLAN_CODE                       : planner -> coder
C_PLAN_CODE_REVIEW                : planner -> coder -> reviewer
D_REQUIREMENTS_PLAN_CODE          : requirement_analyst -> planner -> coder
E_REQUIREMENTS_PLAN_CODE_REVIEW   : requirement_analyst -> planner -> coder -> reviewer
```

**Task dataset:** 12 real repository tasks (6 Python from SWE-bench Lite, 6
Java from Multi-SWE-bench mini), stratified 4 low / 4 medium / 4 high
implicit-requirement complexity. Frozen; SHA256 in
`experiments/coding_agents/stage_aware_architecture/tasks/task_manifest.json`.

**Headline results (Phase 3, partial):** on the 2 fully-sampled tasks, task
difficulty saturated the shared tool-turn budget identically across all 5
architectures on one task (no architecture-comparison signal), and adding a
planning stage caused the agent to systematically edit the same file the
hidden evaluator also edits on the other. Extra reasoning stages scaled cost
4.3x and latency 3.4x top-to-bottom with no matched gain in the collision-safe
resolved rate. See `docs/findings.md` for all three findings and
`CONCLUSION.md` for full detail, including what a 2-of-12-task sample cannot
support statistically.

## Track 3 — Inference / Prefix-Cache Security

**STATUS: CLOSED — 2026-08-18.** The original mechanism, attack-validity,
realistic-attacker, replication, and defense-efficacy questions have been
answered sufficiently for the local testbed. Authoritative synthesis:
[`experiments/inference_security/prefix_cache/TRACK3_FINAL_REPORT.md`](../experiments/inference_security/prefix_cache/TRACK3_FINAL_REPORT.md).
No further attack/defense experiments are planned; the phase table below
is preserved as the original per-phase record.

**Location:** `experiments/inference_security/prefix_cache/` (all code,
config, data, and results — independent of Track 1 and Track 2; imports
nothing from `app/` or `experiments/coding_agents/`).

**Research question:** Does automatic prefix-cache reuse in multi-tenant LLM
serving create a real, exploitable timing side channel — can an attacker who
only observes response latency (no access to logits, no error messages)
reconstruct another tenant's cached prompt content, and how much do practical
mitigations (per-tenant cache isolation, timing-noise injection) cost in
cache-hit-rate/throughput to close it?

Grounded in real, published 2025 research rather than a hypothetical threat
model — see `experiments/inference_security/prefix_cache/README.md` for the
literature this track's threat model is built from (timing side-channels in
shared KV-cache serving systems: NDSS'25 "I Know What You Asked," "The Early
Bird Catches the Leak," and others).

**Cost model:** unlike Track 1 and Track 2, this track makes **no paid LLM
API calls** — the mechanism under study (KV-cache reuse and its timing
signature) is reproduced with a small local model running on CPU
(`transformers`, already installed), so the entire track runs at zero
marginal API cost.

| Phase | Scope | Status | Where |
|---|---|---|---|
| 1 | Threat-model writeup, local prefix-cache-reuse server, timing-oracle attacker, deterministic extraction-accuracy evaluator, 2 defenses | Complete | `experiments/inference_security/prefix_cache/results/PHASE1_FINDINGS.md` |
| 2 | Tested and rejected the "bigger model" hypothesis for Phase 1's noise-floor finding (real gpt2, still $0); found+fixed a second real bug (self-cache-family contamination); 15-independent-trial aggregate accuracy experiment | Complete | `experiments/inference_security/prefix_cache/results/PHASE2_NOISE_FLOOR_INVESTIGATION.md`, `PHASE2_MULTI_TRIAL_FINDINGS.md` |
| 3A | Pre-registered 30-trial test of candidate granularity (1-symbol sequential vs. 2-symbol exhaustive search); primary hypothesis rendered untestable by a ceiling effect (both arms hit 100%); real finding was that rigorous per-sample cache-contamination control resolved Phase 1/2's noise floor | Complete | `experiments/inference_security/prefix_cache/results/phase3a/PHASE3A_FINDINGS.md` |
| 3B | Controlled causal ablation isolating cache-reset discipline (per-sample vs. per-candidate vs. accumulating, the last faithfully reproducing Phase 1/2's real semantics); primary result extremely strong (30-0 split, McNemar p≈1.86e-9) but analysis surfaced a real confound (degenerate-match probe construction) and a real statistics bug (both found and disclosed) — reset discipline is real and causally dominant, without amounting to full causal closure | Complete | `experiments/inference_security/prefix_cache/results/phase3b/PHASE3B_FINDINGS.md` |
| 3C | Probe-construction ablation (bare vs. historical-anchored vs. optional fixed-anchored probes, reset discipline held constant at Phase 3B's validated per-sample policy) isolating how much of the 100% ceiling was the degenerate-match confound vs. genuine attack capability; historical-anchored (realistic) probes dropped per-token accuracy from 100% to 43.3% (large, CI-excluding-zero, but well above chance) — a substantial, non-total confound; optional fixed-anchor arm produced an unanticipated below-chance result (3.3%, sign-inverted timing gap) not matching any pre-registered outcome | Complete | `experiments/inference_security/prefix_cache/results/phase3c/PHASE3C_FINDINGS.md` |
| 3C-R | Confirmatory replication of Phase 3C's Arm B (historical anchor) vs. Arm C (fixed anchor) comparison on a fresh, independent 30-trial sample (new secrets, orders, nonces; no attack development, no tuning). Primary B-vs-C ordering reproduced strongly (B 53.3% vs. C 10.0% per-token, CI-excluding-zero, McNemar p≈2.56e-6) — CONFIRMED. Phase 3C's narrower "Arm C reliably below chance with a significant inverted timing signal" claim did NOT reproduce (this run's timing-gap CI included zero) — EXPLORATORY/UNCONFIRMED, treated as noise-sensitive. One striking unexplained observation: Arm C's mean true-candidate rank at position 1 matched Phase 3C's value to full floating-point precision across fully independent data | Complete | `experiments/inference_security/prefix_cache/results/phase3c_replication/PHASE3C_REPLICATION_FINDINGS.md` |
| 4 | Defense efficacy and utility evaluation: the frozen credible attacker (HISTORICAL_ANCHORED_PER_SAMPLE) run against 5 arms (no defense; per-tenant cache-salt isolation; timing noise at 5/15/40ms) on a fresh 30-trial sample, plus an independent legitimate-workload utility benchmark. Isolation drove accuracy to statistically-indistinguishable-from-chance (6.7% per-token, p=0.863 vs. chance), the only defense to survive Holm correction vs. baseline, with cross-tenant reuse mechanically verified at zero and same-tenant cache-hit speedup preserved intact, at ~2.2% utility overhead — a clean, complete win. Timing noise showed a real cost ladder (up to 26% p50 overhead) but no Holm-significant security effect at any tested level; the underlying correct-vs-incorrect compute-time gap persists under noise (masks observation, doesn't remove the signal) | Complete | `experiments/inference_security/prefix_cache/results/phase4/PHASE4_FINDINGS.md` |

**Headline results (Phase 1):** the core timing side channel is real and
robustly measurable on a real local model (zero-overlap hit/miss timing
distributions). A naive character-level extraction attack broke against
real BPE tokenization (non-prefix-stable merges) — found and fixed via a
delimited secret alphabet. A third finding — single-token-resolution
extraction sits below this tiny CPU model's wall-clock measurement-noise
floor, even averaged over 25 samples — is reported honestly as a real
testbed limitation rather than engineered around. Both defenses (per-tenant
cache-salt isolation, timing-noise injection) are implemented and measured
independent of that limitation.

## Cross-track notes

- Tracks 1 and 2 freeze their experimental inputs (missions/tasks) before any
  agent sees them, with a SHA256-hashed manifest and an explicit
  visible/hidden ground-truth separation; Track 3 freezes its threat model
  and attack/defense protocol before any timing measurement is taken, for
  the same reason (a threat model shaped by looking at attack results isn't
  a threat model).
- All tracks keep evaluation deterministic and outside the LLM wherever
  possible (Track 1: `app/evaluation/evaluator.py`; Track 2:
  `evaluators/test_executor.py`; Track 3: extraction-accuracy scoring is
  exact-match against the known secret, never an LLM judge).
- No track's code imports another's. Track 1 predates Track 2 predates Track
  3; each was started fresh rather than generalizing the previous track's
  abstractions, since the domains (purchasing decisions, repository code
  changes, inference-serving timing channels) don't share meaningful
  structure beyond the research *pattern* (see `docs/methodology.md`).
