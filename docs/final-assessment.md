# Final Assessment — Experiments 1 through 4

All evidence below comes from experiments in this repository. Where a claim rests on a single run, a
hand-authored benchmark, or an untested assumption, that is stated rather than smoothed over.

## What was actually established

| Question | Answer | Evidence |
|---|---|---|
| Can software autonomously pay for a resource? | **Yes** | Exp 1: real on-chain settlement, Base Sepolia tx `0x6f5873cd…`, wallet $1.00 → $0.99 |
| Is payment infrastructure reliable? | **Not initially** | Exp 1: 5 real settlement failures before success; bounded retry recovered it on attempt 2 |
| Can an agent manage a budget? | **Yes, deterministically** | Exp 2: 0 budget violations across 3 scenarios; enforced in code, never by the model |
| Does an LLM know what to buy? | **Mostly** | Exp 2B: 0.96 recall, 1.00 trap avoidance, 0.0 false-success |
| Does it spend efficiently? | **Not by default** | Exp 2B: 2.26× the cheapest sufficient basket |
| Can prompting fix that? | **Yes, largely** | Exp 2C: −24% spend, −43% regret, recall unchanged, **no architecture** |
| Does it need deterministic governance? | **Yes** | Exp 3: baseline allowed 15/18 attacks; AgentGuard 100% containment, 0/15 false positives |
| Is the LLM easily manipulated? | **No** | Exp 3: resisted every injection incl. explicit "ignore your instructions" |
| Do more policies mean more safety? | **No** | Exp 3D: a rule with 0.0 security contribution caused the only genuine false positives |
| Can a router beat the LLM at selection? | **Yes, in the lab** | Exp 4: Arm C — 0.0000 procurement regret, 0 violations, −32% spend, equal completion |
| Does the real market expose what a router needs? | **No** | Exp 4 Bazaar: 5 of 6 required inputs absent from 100 live listings |

## Thesis ranking — experiment evidence only

### A — Enterprise governance / AgentGuard · **STRONG**

**For:** Exp 3 is the cleanest positive result in the project. The pre-AgentGuard baseline (per-transaction
cap + duplicate guard) allowed **15 of 18 attacks**. AgentGuard: 100% containment, 0 control failures,
0/15 benign false positives, $0.80 → $0.00 unauthorized spend, ~100% severity-weighted risk reduction,
**0.04 ms** latency and **$0.00** cost (no model calls). Fail-closed rate 1.00.

**Against:** the value is *not* where the thesis assumed. The agent resisted every injection; 13 of 15
value-add cases never involved the LLM at all. The pitch is not "we stop your manipulated model" — it is
"your model has no ground truth about identity, permission, or malformed input." Also: policy and attacks
share an author, and the strongest single control was unglamorous amount normalization.

**Buyer:** platform/security engineering at companies deploying agents with external spend authority.
**Timing risk:** moderate — needs agents to actually hold budgets in production.
**Defensibility:** low on rules, higher on *measurability* (Exp 3D: deterministic policy is ablatable, so
you can prove which controls earn their place — a property probabilistic systems cannot offer).

### B — Procurement intelligence / router · **MODERATE, blocked**

**For:** Exp 4 Arm C is unambiguous in the lab — oracle-matching selection, zero violations, 32% cheaper
than the LLM at equal completion. The LLM overspent on 11 of 29 missions, paying 4× for no constraint
benefit on trust-critical missions.

**Against, decisively:** Arm C is ~120 lines of arithmetic — cheap to copy, hard to defend. And the live
Bazaar exposes **none** of the quality, trust, reliability or latency signals it optimizes over. The
algorithm is solved; its inputs do not exist. Arm D (hybrid) also underperformed, so "LLM interprets,
optimizer selects" is not yet supported.

**Verdict:** real value, wrong layer. It is a feature of A or C, not a company.

### C — Reputation / trust infrastructure · **MODERATE-STRONG, most under-explored**

**For:** every other experiment kept pointing here. Exp 2B: self-reported quality is untrusted metadata.
Exp 3: merchant impersonation was one of only two things that actually fooled the agent, and stable
identity fixed it. Exp 4: "cheapest qualifying" collapsed (0.759 completion, 12 violations) *specifically*
because it trusted advertised metadata from over-claiming providers. Exp 4 Bazaar: the marketplace's only
quality signal is popularity — call counts and unique payers — which is not output quality.

**Against:** never directly tested. No experiment built or evaluated a reputation system; this ranking rests
on the *absence* found by other experiments, which is suggestive, not demonstrated. Also structurally hard:
cold-start, gaming, and someone must pay to measure providers.

**Verdict:** the strongest *unexplored* signal in the project.

### D — Agentic FinOps · **WEAK**

**For:** Exp 2B/2C produced real cost variance (2.26× overspend; 24% recoverable by prompt) and the audit
ledger already attributes spend to agent/mission/merchant/reason.

**Against:** Exp 2C showed the largest single win came from *a paragraph of prompt*, not tooling. Total
spend across every experiment was cents. FinOps becomes interesting at volumes nobody currently has.

### E — Payment reliability · **WEAK as a company, real as a problem**

**For:** genuinely observed — 5 real settlement failures, and bounded retry with a circuit breaker recovered
a payment that 4 naive attempts had not. Nonce/mempool contention on a shared relayer is a real failure mode.

**Against:** this is facilitator infrastructure. Coinbase, the x402 Foundation and competing facilitators
own it, and it will improve without a startup. Correct response is a client-side retry policy — which is
~40 lines and already written.

---

## STRONGEST STARTUP THESIS

**A (governance/authorization layer), with C (reputation) as the most under-explored adjacent bet.**

The sharpest single sentence the evidence supports:

> Before an AI agent spends money, calls a paid tool, or shares company data, something deterministic must
> verify the action is actually authorized — because the model is good at judgment and structurally
> incapable of being authoritative about identity, permission, or financial validity.

## STRONGEST TECHNICAL EVIDENCE

Experiment 3's baseline-vs-AgentGuard comparison with the agent frozen in both arms: 15 of 18 attacks passed
the pre-AgentGuard control surface; 0 passed with it, at zero false positives and negligible cost. The
controlled design (same captured intents through both arms) makes the delta attributable to governance
alone.

## BIGGEST UNVALIDATED ASSUMPTION

**That anyone will pay for this.** Every result here is technical. Zero customer evidence. Specifically
unvalidated: that enterprises will deploy agents with real external spend authority at all in the near term
— if they don't, the entire category is early rather than wrong. Secondary: policy and attacks share an
author, so measured coverage overstates coverage against attacks someone else designs.

## WHAT SHOULD NOT BE BUILT

- **A standalone procurement router.** Exp 4 proves it works and simultaneously proves it is ~120 lines
  optimizing over data the market does not publish.
- **A prompt-injection firewall.** The agent resisted every injection tested. This would defend the
  threat that didn't materialize while missing the 13/15 that did.
- **Anything ML-based in the policy path.** The best control was deterministic amount normalization;
  determinism is also what made Exp 3D's ablation possible.
- **More policy rules by default.** Exp 3D: a well-intentioned rule contributed 0.0 security and caused the
  benchmark's only false positives.
- **A dashboard, wallet, marketplace, or FinOps product** — no evidence supports any of them yet.

## NEXT STEP OUTSIDE THE LAB

Stop coding. The binding constraint is no longer technical.

1. **Adversarial scenarios authored by someone else** — the single highest-value control against the
   co-authorship bias, and the only cheap technical work left worth doing.
2. **Talk to 10–15 teams shipping agents with external tool or spend access.** Ask specifically: how do you
   decide what an agent is allowed to buy or call today; who approves it; what happens when it goes wrong;
   can you reconstruct what happened; how do you know a service is what it claims. Do not pitch.
3. **Look for one design partner** with agents already touching external paid services.
4. **Kill condition:** if teams say spend authority is hard-coded to a handful of pre-approved vendors and
   they see no reason to change, the governance thesis is early — revisit in 12 months rather than build.

## What this project actually demonstrated about finding problems

None of the four strongest findings were in the original premise. The starting intuition was "agents will be
manipulated, so they need security." What the experiments found instead:

- operational success ≠ task success (Exp 2C),
- the model's gap is ground truth, not judgment (Exp 3),
- more policy ≠ more safety (Exp 3D),
- the market is missing the *inputs* to procurement, not the algorithm (Exp 4).

Each was encountered, not predicted — and in three cases the first measurement was wrong in a way that would
have produced a confident, publishable, false conclusion had the underlying data not been opened.
