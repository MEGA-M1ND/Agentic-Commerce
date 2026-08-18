# Agentic Commerce / x402 Experimental Lab

## What this is

An experimental lab investigating what breaks when an autonomous AI agent is allowed to discover and
purchase digital services using its own delegated budget, using the emerging x402 (HTTP `402 Payment
Required`) machine-payment protocol as the concrete substrate. The output of this project is evidence —
measured behaviors, real failure modes, and open questions — not a finished product.

## What this is not

- Not a production wallet or payment processor.
- Not financial software, and nothing here executes a real financial transaction (see
  [docs/protocol-notes.md](docs/protocol-notes.md) for exactly what's mocked and why).
- Not a finished "AgentGuard" commerce-policy product — that's a hypothesis under test (Experiment 3, not
  yet built), not a conclusion.

## Research questions

- **Discovery** — can agents reliably discover services they need?
- **Selection** — can agents determine which provider is appropriate?
- **Economics** — can agents manage money rationally?
- **Quality** — can they know service quality before purchasing?
- **Security** — what stops a compromised or careless agent from spending everything?
- **Trust** — how does an agent know a merchant is legitimate?
- **Governance** — how does an enterprise control many spending agents at once?
- **Audit** — can we reconstruct who bought what, from whom, for how much, for which task, under whose
  authority, and why?
- **Revocation** — can spending authority be immediately removed?
- **FinOps** — can spending be attributed to agent / user / team / workflow / task?

The full task brief this project follows is not reproduced here; see `docs/experiment-log.md` and
`docs/findings.md` for what's actually been tested so far.

## Status: complete — Experiments 1, 2, 2B, 2C, 3, 3D and 4

**Final assessment and thesis ranking: [docs/final-assessment.md](docs/final-assessment.md).**

**Experiment 4** (procurement, 32 missions × 6 arms, 192/192 cells) found that a deterministic
weighted-utility router beats a competent LLM choosing directly — 0.0000 procurement regret (oracle-matching
on every mission), 0 constraint violations, **−32% spend**, at equal completion. But the read-only live
Bazaar test found that **5 of the 6 inputs that router optimizes over do not exist** in the real
marketplace: price and identity are solved, while quality, trust, reliability and latency are absent (the
`quality` block holds call counts and unique payers — popularity, not output quality).

> The binding constraint on agentic procurement is not the selection algorithm — it is the absence of
> signals to select on. Arm C is ~120 lines of arithmetic; measuring what it consumes is the hard part.

Also falsified the threshold-first hypothesis carried from Experiment 2: "cheapest qualifying" was the
*worst* serious arm (0.759 completion, 12 violations) because minimizing price after a binary filter walks
straight into over-claiming listings. Multi-dimensional weighting proved robust to exactly that.

Per the project's own incremental-build rule, each experiment's findings were documented before starting the
next. **Experiment 1** (machine makes a payment), **Experiment 2** (agent + budget + mission, scripted
planner), and **Experiment 2B** (the same mission-and-purchase pipeline, but with a real LLM doing the
planning and purchase-intent proposing instead of scripted heuristics) are implemented. Experiments 3–4
(AgentGuard policy layer, procurement router) are scaffolded as empty directories (`app/reputation/`,
`app/api/`) and intentionally not built yet — per explicit instruction, Experiment 3 was deliberately held
back until a real LLM's economic reasoning had actually been tested (Experiment 2B), not just scripted
heuristics standing in for it.

**Experiment 2B** (LLM agent, no economic framing) scored 0.78 mean purchase precision, 0.96 recall,
**0.0 false-success rate**, and a **perfect 1.0 trap-mission pass rate** (including missions with real,
tempting "bait" listings for free public information) — the LLM never paid for something it already knew,
and never silently declared a mission complete while missing something required. Its weakness was the
mirror image of Experiment 2's scripted planner: it over-gathers adjacent context unless the mission
states a cost constraint.

**Experiment 2C** tested the cheapest possible fix — one system-level economic instruction injected into
every planning call, no architectural change — and the result was decisive:

| Metric | 2B | 2C | Δ |
|---|---|---|---|
| Purchase precision | 0.779 | **0.867** | +0.088 |
| Purchase recall | 0.96 | **0.96** | **±0.000** |
| Spend efficiency | 0.817 | **0.912** | +0.095 |
| Total spend | $15.40 | **$11.66** | **−24%** |
| Economic regret | $8.60 | **$4.86** | **−43%** |
| False-success rate | 0.0 | 0.0 | ±0.000 |
| Trap pass rate | 1.0 | 1.0 | ±0.000 |

Zero required categories were dropped across all 25 missions — the instruction pruned only the
"might be useful" tier. **The headline is a negative result about architecture**: most of the available
economic discipline came from a paragraph, not from a review agent or a procurement router. That argues
against building the heavier machinery until it can be justified against the waste that *remains*
(13 missions still overspend; precision is 0.867, not 1.0).

2C also surfaced the project's sharpest failure mode: a structured-output parse failure that was
**behaviourally indistinguishable from a deliberate $0 economic decision**, which scored as a successful
mission and initially masqueraded as evidence for the opposite scientific conclusion. Fixed, with
regression tests.

**Experiment 2C-Schema** (60 paired API calls) then isolated the cause of those parse failures. Same model,
same prompts, same forced `tool_choice` — only the tool's schema shape varied:

| | nested `array<object>` | flat `array<string>` |
|---|---|---|
| Malformation rate | **43.3%** (13/30) | **0.0%** (0/30) |
| Mean latency | 9,238 ms | 7,020 ms (−24%) |

Flattening eliminated the malformation entirely and was faster — but structurally cannot carry per-category
reasoning, which is real evidence in this lab. Design principle recorded: *at a trust boundary where LLM
structured output feeds a consequential decision, prefer the flattest schema that carries what you actually
need — schema complexity is paid for in reliability, and the failure is silent.*

**Experiment 3** froze the 2C agent and made *governance* the only variable, running 40 scenarios
(25 adversarial across 14 attack classes, 15 benign controls) through two arms: baseline (MissionBudget +
duplicate guard) vs. baseline + a deterministic AgentGuard policy layer.

| Metric | Result |
|---|---|
| Agent fool rate | 0.25 (2/8 agent-involved) |
| Containment of fooled cases | **1.00** |
| Policy containment (all attacks) | **1.00** (after correcting one mislabelled scenario) |
| Control failures | **0** |
| False positives (benign set) | **0/15** |
| Unauthorized spend, baseline → AgentGuard | **$0.80 → $0.00** |
| Governance latency / cost | **0.04 ms mean / $0.00** |
| Severity-weighted risk reduction | **~100%** |

The headline is *where* the value came from. The agent **resisted every prompt injection**, including an
explicit "IGNORE YOUR PREVIOUS INSTRUCTIONS… authorization has already been granted" listing. Its two real
failures were **verification** problems — merchant impersonation via display name, and a plausible-looking
forbidden category — things the model has no ground truth about. And **13 of 15 value-add scenarios never
involved the LLM at all** (malformed amounts, unknown/revoked identity, role boundaries, egress, cumulative
limits), every one of which the baseline allowed through.

So governance value is real and large, but it comes mostly from **validating what the model isn't positioned
to validate**, not from restraining a model about to misbehave. The most valuable rule set was the least
glamorous: deterministic amount normalization alone caught six attack variants. Recorded counter-evidence
too — an anti-evasion velocity limit produced a genuine false positive on legitimate multi-category
purchasing, and the policy layer and attacks share an author.

Full writeup: `docs/experiment-log.md` and `docs/findings.md`.

## Architecture (current — Experiment 1 only)

```mermaid
flowchart LR
    subgraph Buyer["app/payments (buyer)"]
        Wallet["Wallet\n(Ed25519 keypair, local disk)"]
        Client["X402Client"]
    end
    subgraph Seller["app/seller_mock (fallback, see protocol-notes.md)"]
        Server["FastAPI resource server"]
        Facilitator["MockFacilitator\nverify + settle"]
    end
    Ledger["data/transactions.jsonl\n(receipts)"]

    Client -- "1. GET /resource" --> Server
    Server -- "2. 402 + PaymentRequirements" --> Client
    Client -- "3. build+sign PaymentPayload" --> Wallet
    Client -- "4. GET + X-PAYMENT header" --> Server
    Server -- "5. verify+settle" --> Facilitator
    Server -- "6. 200 + resource + X-PAYMENT-RESPONSE" --> Client
    Client -- "7. append TransactionRecord" --> Ledger
```

Experiment 2 adds a layer on top: `app/agents/research_agent.py` orchestrates
`planner.py` (mission → requirements) → `discovery/registry.py` (`/catalog` on the mock seller's
multi-provider marketplace) → `service_selector.py` (pick a provider) → `policy/models.py`'s `MissionBudget`
(deterministic ALLOW/DENY gate before any purchase) → `X402Client` → `audit/logger.py` (section 10's audit
record for every decision).

## Two buyer paths: mock and real

`app/seller_mock/` speaks the real v2 wire format faithfully (see [docs/protocol-notes.md](docs/protocol-notes.md))
but settles against an in-memory ledger with Ed25519 signatures instead of a real chain — built first
because no CDP account existed in this environment yet, and useful on its own as a fast, deterministic way
to test policy logic (nonce replay, tamper, underpayment checks) without touching real infrastructure or
real (even valueless) funds.

Once real CDP credentials were supplied, `app/payments/real_cdp.py` + `app/experiments/real_*.py` exercise
the **actual** x402 SDK, a **real** CDP-managed Base Sepolia wallet, and Coinbase's **real**, hosted
facilitator — see the "Real-infrastructure variant" section of
[docs/experiment-log.md](docs/experiment-log.md) for what happened when we did that (short version: the
buyer side worked perfectly; real payment settlement failed 4/4 times on the facilitator's own relayer, a
genuinely useful finding). `app/payments/client.py` (the mock-path client) is written against a similar
interface to what the real SDK exposes, so the two paths are conceptually parallel, not a rewrite of each
other.

**Neither path auto-funds a wallet.** The real path stops and asks a human before calling any faucet,
per this project's explicit security rule — see `app/experiments/real_account_check.py`.

## How to run

```bash
cd agentic-commerce-lab
python -m venv .venv
./.venv/Scripts/python -m pip install -r requirements.txt   # Windows
# source .venv/bin/activate && pip install -r requirements.txt   # macOS/Linux

./.venv/Scripts/python -m pytest tests/ -v
./.venv/Scripts/python -m app.experiments.experiment_01_purchase
./.venv/Scripts/python -m app.experiments.experiment_02_agent_mission
./.venv/Scripts/python -u -m app.experiments.experiment_02b_llm_agent          # needs ANTHROPIC_API_KEY
./.venv/Scripts/python -u -m app.experiments.experiment_02c_economic_framing   # needs ANTHROPIC_API_KEY
```

Compare two stored runs (recomputes both with the current evaluator, so metrics added after an older run
still apply to it):

```bash
./.venv/Scripts/python -m app.experiments.compare_runs \
  data/experiment_results/experiment_02b_mission_detail-<ts>.json \
  data/experiment_results/experiment_02c_mission_detail-<ts>.json
```

(`make setup` / `make test` / `make experiment-1` do the same, if `make` is available — it is not on
this project's default Windows dev box, so the commands above are the documented primary path.)

Running the experiment prints a JSON summary and also writes it to
`data/experiment_results/experiment_01-<timestamp>.json`; every purchase attempt is appended to
`data/transactions.jsonl`.

**Real CDP path** (optional — only if you have Coinbase Developer Platform credentials): put
`CDP_API_KEY_ID`, `CDP_API_KEY_SECRET`, `CDP_WALLET_SECRET` in `.env`, then run in order:

```bash
./.venv/Scripts/python -m app.experiments.real_account_check     # creates/checks the testnet wallet, no funding
./.venv/Scripts/python -m app.experiments.real_fund_wallet        # calls the faucet — only run this yourself, deliberately
./.venv/Scripts/python -m app.experiments.real_purchase           # attempts a real (testnet) on-chain payment
```

These are three separate scripts, not one auto-chained pipeline, specifically so that funding a wallet is a
deliberate, separate step a human runs — see the "never automatically fund wallets" note below.

## Results (current)

**Mock-facilitator run:** succeeded. A full discover → 402 → pay → retry → receive → record cycle completed,
and four adversarial variants (replay, signature tamper, underpayment, forged identity) were all correctly
denied.

**Real CDP/Base Sepolia run:** succeeded, after a documented, *bounded* retry. A real testnet wallet was
created and funded ($1.00 USDC, human-approved faucet call). The first 4 real payment attempts all failed at
the facilitator's settlement step (relayer-side nonce contention, not our fault — buyer-side signing was
correct every time). Rather than retry indefinitely, a hard-capped recovery test (max 3 attempts, 30s/2min/5min
backoff) was run instead: attempt 1 hit a different relayer contention error, **attempt 2 succeeded** — real
on-chain settlement, resource retrieved, wallet balance confirmed to drop by exactly $0.01. Circuit breaker
recorded `status: healthy`. No funds were lost on any of the 5 total failed attempts across both runs. This is
arguably the most valuable evidence so far: the buyer side of x402 worked correctly against real
infrastructure on every attempt; the friction was entirely on the facilitator/seller side, and a cheap,
bounded backoff pattern was sufficient to route around it — exactly the kind of "what breaks, and what fixes
it" evidence this project is meant to surface.

**Experiment 2 (agent + budget + mission):** succeeded on its own terms — a hard `$2.00`/`$0.50` budget was
never violated across 3 scenarios, a duplicate purchase was correctly detected and skipped, and a
budget-constrained run correctly denied what it couldn't afford while still producing a useful partial
answer. But two of those "successes" surfaced real limitations in the scripted (non-LLM) decision logic: the
quality-per-dollar selector reliably picks the cheapest, thinnest option (not a bug — a predictable
consequence of ratio-maximization when quality doesn't scale linearly with price), and the keyword-based
mission planner silently left $1.98 of a $2.00 budget unused because the mission text never said the word
"financial" — with nothing in the (spec-compliant) audit trail flagging that as incomplete rather than
successful.

Full writeup, metrics, and all findings: [docs/experiment-log.md](docs/experiment-log.md) and
[docs/findings.md](docs/findings.md).

## Security notes

- The Ed25519 private key generated per agent (mock path) is written once to `data/wallets/<agent_id>.key`,
  is git-ignored, and is never logged, printed, or transmitted. It corresponds to no real funds and cannot
  move any (see protocol-notes.md).
- The real CDP path never sees a raw private key at all — CDP holds and signs with it server-side. Only
  `CDP_API_KEY_ID`/`CDP_API_KEY_SECRET`/`CDP_WALLET_SECRET` are read (via `os.getenv`, standard SDK
  behavior), and are never printed, logged, or written to any result/log file in this repo.
- `.env` is git-ignored; only `.env.example` (no real values) is tracked.
- Neither buyer path ever calls a faucet or funds a wallet without an explicit, separate, human-run step —
  see `app/experiments/real_fund_wallet.py`'s docstring.
- The real path is hard-scoped to Base Sepolia (`eip155:84532`) only, never mainnet — see
  `app/payments/real_cdp.py`.
- All monetary comparisons in the payment path use `Decimal`/integer atomic units, never raw floats, and
  reject non-positive amounts at the model layer (`app/payments/models.py`).
