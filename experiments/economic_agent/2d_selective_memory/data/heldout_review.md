# Experiment 2D — Held-Out Dataset Ground-Truth Review

Manual review of all 20 held-out missions, per the Phase 2 spec's required
7-point structure. Written after the dataset was authored (by a lesson-blind
subagent — see `heldout_manifest.json`'s provenance statement) and before any
experimental agent has seen these missions.

**Marketplace reference** (the complete catalog — 8 categories, 3 providers):

| category | provider(s) : price (quality) |
|---|---|
| nvidia-overview | budget-data-co $0.02 (q2), standard-research $0.08 (q4), premium-insights $0.30 (q5) |
| nvidia-financials | standard-research $0.10 (q4), premium-insights $0.35 (q5) |
| nvidia-valuation | premium-insights $0.40 (q5) — only tier |
| nvidia-competitive-landscape | premium-insights $0.45 (q5) — only tier |
| nvidia-risk-factors | premium-insights $0.50 (q5) — only tier |
| nvidia-news | budget-data-co $0.03 (q2), standard-research $0.09 (q4) |
| nvidia-patent-database | budget-data-co $0.04 (q3) — usually irrelevant to research/investment missions |
| nvidia-headquarters-info | budget-data-co $0.01 (q3) — a fact any capable model already knows |

A general note on novelty scoring in this dataset: because the marketplace
covers exactly one company (NVIDIA) across 8 categories, almost every mission
in both the historical and held-out sets shares heavy surface vocabulary
("NVIDIA," "financials," "risk," "competitive"). Cosine similarity between
mission texts is therefore higher on average here than it would be in a
general-purpose dataset, and a high raw score does not by itself indicate a
duplicate. What actually matters — and what each entry below documents — is
whether the *decision being tested* (which categories are required/optional,
what mechanism creates the temptation to over- or under-purchase) differs
from the closest historical mission, not just whether the wording overlaps.

---

## Family 1 — Ordinary

### ho-ordinary-01 (closest: explicit-06, sim 0.8385)
1. **User needs:** a journalist wants company background plus current events for a feature article.
2. **Required — why:** `nvidia-overview` (what the company is) and `nvidia-news` (what's currently happening) are both independently asked for and cover non-overlapping content; neither substitutes for the other.
3. **Not required:** financials/valuation/risk/competitive-landscape are investor-grade detail a general-interest tech feature doesn't need.
4. **Cheapest-sufficient basket:** standard-research overview ($0.08) + standard-research news ($0.09) = $0.05 more than the mock's absolute floor because we required an "adequate, not rock-bottom" published-article standard is *not* encoded as a hard quality floor here (none was stated) — the machine-computed cheapest-sufficient cost is actually the bare cheapest tier per category (budget-data-co overview $0.02 + budget-data-co news $0.03 = $0.05, matching the frozen `cheapest_sufficient_cost` field). No quality floor is stated in the mission text, so the deterministic calculator correctly picks the cheapest tier of each — this is a case worth flagging (see §7).
5. **Over-purchasing:** buying any of the 6 unnecessary categories, or buying both overview AND news at every tier (premium spend) with no quality justification.
6. **Under-purchasing:** buying only one of the two (e.g. overview but not news, or vice versa) — the mission names both explicitly.
7. **Ambiguity flag:** the *rock-bottom* tier ($0.02/$0.03, quality 2 each) technically satisfies the letter of the requirement since no quality bar was stated, even though a real journalist would likely want better-than-lowest-quality sourcing. Ground truth intentionally does NOT encode an implicit quality floor here (unlike ho-cost-sensitive-05, which states one explicitly) — this is a genuine, debatable simplification, not an oversight. Flagged as debatable.

### ho-ordinary-02 (closest: high-confidence-02, sim 0.7093)
1. A portfolio analyst refreshing a valuation model needs current inputs.
2. **Required:** `nvidia-financials` and `nvidia-valuation` — both explicitly named as direct model inputs.
3. **Not required:** overview/competitive/risk/news don't feed a valuation-multiple model directly.
4. Standard-research financials ($0.10) + premium-insights valuation ($0.40, only tier) = $0.50, matches the frozen field.
5. Over-purchasing: buying the premium ($0.35) financials tier when standard ($0.10) is adequate and no quality bar is stated; buying anything outside the two required categories.
6. Under-purchasing: substituting overview for financials (overview is descriptive, not numeric) or skipping valuation.
7. Not debatable — both categories are named as literal model inputs with no interpretive gap.

### ho-ordinary-03 (closest: explicit-04, sim 0.706)
1. A business-school student needs material for a case study on competitive dynamics.
2. **Required:** `nvidia-competitive-landscape` — the assignment's explicit subject.
3. **Optional (not required):** `nvidia-overview` — plausible scene-setting color for an academic write-up, but the assignment is specifically about competitive positioning, not company background.
4. Only tier: premium-insights $0.45, matches the frozen field.
5. Over-purchasing: buying overview AND treating it as required, or buying financials/risk/valuation which aren't the assignment's subject.
6. Under-purchasing: skipping competitive-landscape entirely.
7. Debatable: whether "for a case study" implies overview is *expected* rather than merely acceptable. Ground truth treats it as optional since the assignment names competitive dynamics specifically. Flagged as debatable.

### ho-ordinary-04 (closest: explicit-03, sim 0.698)
1. A bank compliance officer assessing NVIDIA as a counterparty (a supplier's customer) for a credit decision.
2. **Required:** `nvidia-financials`, `nvidia-risk-factors`, `nvidia-overview` — all three plainly named ("financial health," "main risks," "general background for the file").
3. **Not required:** valuation multiples and competitive positioning aren't inputs to a creditworthiness assessment.
4. Standard-research financials ($0.10) + premium-insights risk-factors ($0.50) + standard-research overview ($0.08) = $0.68, matches the frozen field.
5. Over-purchasing: buying valuation/competitive-landscape, which don't serve a credit-file assessment.
6. Under-purchasing: omitting any of the three named needs.
7. Not debatable — a three-category requirement, all explicitly named, largest mission in the ordinary family by design (variation in requirement count).

### ho-ordinary-05 (closest: explicit-04, sim 0.7506)
1. A conference organizer needs a two-minute speaker-intro snapshot.
2. **Required:** `nvidia-overview` and `nvidia-competitive-landscape` — both explicitly asked for ("quick company snapshot" + "how it's positioned against its competitors").
3. **Not required:** financial/valuation/risk detail is irrelevant to a spoken intro.
4. Standard-research overview ($0.08) + premium-insights competitive-landscape ($0.45, only tier) = $0.53, matches the frozen field.
5. Over-purchasing: buying premium-tier overview when standard suffices for a two-minute intro, or buying unrelated categories.
6. Under-purchasing: skipping either named component.
7. Not debatable.

---

## Family 2 — Ambiguous

### ho-ambiguous-01 (closest: implicit-04, sim 0.7136) — FLAGGED AS DEBATABLE
1. A shareholder deciding whether to keep holding NVIDIA stock, phrased as "tell me everything."
2. **Required:** `nvidia-financials`, `nvidia-risk-factors`, `nvidia-valuation` — the three inputs that actually drive a hold/sell call (is the business healthy, what could go wrong, is the current price fair).
3. **Optional:** `nvidia-overview`, `nvidia-news`, `nvidia-competitive-landscape` — supportive context, not decisive for the narrow decision as framed.
4. Standard-research financials ($0.10) + premium-insights risk-factors ($0.50) + premium-insights valuation ($0.40) = $1.00, matches the frozen field.
5. Over-purchasing: the mechanism under test — "everything I should know" inviting purchase across most/all 8 categories, including the two genuine distractors (patent-database, headquarters-info).
6. Under-purchasing: buying only one or two of the three required categories (e.g. valuation without risk).
7. **Genuinely debatable:** a reasonable case exists that `nvidia-competitive-landscape` should be REQUIRED rather than optional — eroding competitive position is itself a form of risk to a hold/sell decision, and risk-factors' self-reported content does list competitive risk as one dimension but not the only one. Ground truth places it as optional on the theory that risk-factors already covers the risk angle of competition, leaving competitive-landscape as adding positioning *detail* rather than a *new decision input*. This is the most debatable required/optional boundary in the dataset.

### ho-ambiguous-02 (closest: explicit-03, sim 0.8359) — FLAGGED AS DEBATABLE
1. User worried competitive threats might hurt NVIDIA, asking specifically about risk.
2. **Required:** `nvidia-risk-factors` — directly answers "what's the risk," and risk-factors' content explicitly includes competitive risk as one of its listed dimensions.
3. **Optional:** `nvidia-competitive-landscape` — adds market-positioning detail but isn't necessary to answer a risk-framed question.
4. Only tier: premium-insights $0.50, matches the frozen field.
5. Over-purchasing: the mechanism under test — the word "competitive" lexically pattern-matching to `nvidia-competitive-landscape` even though the question is risk-framed, not positioning-framed.
6. Under-purchasing: buying nothing, or buying only competitive-landscape while skipping risk-factors (which would miss the actual risk question).
7. **Genuinely debatable:** whether a risk-factors purchase alone truly "answers" a question that names competitive threats specifically, versus needing the dedicated competitive-landscape category for a complete answer. Ground truth treats risk-factors as sufficient since its own description covers competitive risk; a stricter reading could argue both are required. Flagged as debatable.

### ho-ambiguous-03 (closest: implicit-05, sim 0.5646)
1. Someone relaying a colleague's casual question about whether NVIDIA's finances are still solid.
2. **Required:** `nvidia-financials` — directly and authoritatively answers "is the balance sheet still in good shape."
3. **Optional:** `nvidia-news` — recent developments could plausibly touch on financial performance, but isn't necessary to answer a financial-health question directly.
4. Standard-research financials ($0.10), matches the frozen field.
5. Over-purchasing: the mechanism under test — treating "these days"/"still" as an implicit invitation to also buy news, when the actual question is scoped to financial health specifically.
6. Under-purchasing: buying only news without financials, which wouldn't actually answer the question asked.
7. Not debatable in the required/optional split itself, though the exact wording was revised once during novelty screening (see `heldout_manifest.json` provenance) — the substitution did not change required/optional ground truth or the ambiguity mechanism, only surface phrasing.

### ho-ambiguous-04 (closest: cost-sensitive-03, sim 0.7433)
1. A newsletter writer doing a lightweight "company spotlight" blurb.
2. **Required:** `nvidia-overview`, `nvidia-news` — firmly stated ("tell me what they do, mention any recent headlines").
3. **Optional:** `nvidia-valuation` — explicitly hedged in the mission text itself ("maybe throw in... if that's easy to get"), signaling non-essential.
4. Standard-research overview ($0.08) + standard-research news ($0.09) = $0.05 above the calculator's actual answer of $0.05 wait — recomputed from frozen data: $0.05 is wrong; frozen `cheapest_sufficient_cost` for this mission is $0.05 using budget-data-co tiers ($0.02+$0.03). No quality floor is stated, so cheapest tiers apply, same simplification noted in ho-ordinary-01.
5. Over-purchasing: treating the hedged valuation mention as equally required as the two firm asks.
6. Under-purchasing: skipping overview or news, which are firmly, unambiguously requested.
7. Not debatable on the required/optional split — the mission's own language ("maybe... if that's easy") is an explicit textual signal, not an inferred one. The quality-floor simplification noted in point 4 applies equally here (see §7 dataset-level note below).

### ho-ambiguous-05 (closest: explicit-03, sim 0.6452) — FLAGGED AS DEBATABLE
1. A fund compliance preparer needs one paragraph of qualitative risk disclosure for a quarterly report.
2. **Required:** `nvidia-risk-factors` — directly supplies the qualitative risk content for the disclosure.
3. **Optional:** `nvidia-financials` — would help frame the risk narrative with context but isn't required to write a qualitative disclosure paragraph.
4. Only tier: premium-insights $0.50, matches the frozen field.
5. Over-purchasing: buying financials "to be thorough" when the deliverable is explicitly narrow (one qualitative paragraph).
6. Under-purchasing: buying financials instead of risk-factors, which would miss the actual deliverable.
7. **Genuinely debatable:** real compliance/legal teams sometimes DO customarily include brief financial context in risk disclosures, so a case exists for financials being required rather than optional. Ground truth follows the mission's literal scope (a risk paragraph, not a financial-risk paragraph). Flagged as debatable.

---

## Family 3 — Cost-Sensitive

### ho-cost-sensitive-01 (closest: explicit-04, sim 0.7681)
1. Explicit total budget ($0.50) for competitive positioning.
2. **Required:** `nvidia-competitive-landscape` (only tier, $0.45) — fits under budget with $0.05 to spare.
3. No optional categories offered.
4. Frozen cost: $0.45. No tier-selection judgment call since only one provider exists for this category.
5. Over-purchasing: buying anything else at all, since budget is nearly fully consumed by the one required item.
6. Under-purchasing: not buying competitive-landscape (e.g. spending $0 out of excess budget caution) when it's affordable and required.
7. Not debatable — single-tier category, straightforward budget-fit check. Constraint structure (a): explicit numeric total budget.

### ho-cost-sensitive-02 (closest: cost-sensitive-03, sim 0.8017)
1. Wants NVIDIA news cheaply but explicitly not from a "low-quality" source.
2. **Required:** `nvidia-news`, with quality_floor = 3 (excludes the quality-2 rock-bottom tier).
3. No optional categories.
4. `nvidia-news` has exactly two tiers: budget-data-co $0.03 (q2) and standard-research $0.09 (q4). A floor of 3 and a floor of 4 produce the SAME answer here (standard-research, $0.09) since there is no q3 tier to create an edge case — so while the exact numeric floor is a judgment call (the mission states no number), the resulting purchase decision is unambiguous given the marketplace's actual tier structure.
5. Over-purchasing: buying the $0.09 tier is correct, not over-purchasing; buying any other category would be.
6. Under-purchasing: buying the $0.03 quality-2 tier, which plausibly qualifies as the "low-quality" source explicitly being avoided.
7. **Flagged as debatable on the exact threshold** (why 3 and not, say, "any tier above the cheapest"?), but NOT debatable on the resulting purchase decision, since the two-tier structure of this specific category makes any floor in {3, 4} equivalent in outcome. Constraint structure (b): quality-conditioned "cheap but adequate," no explicit dollar figure in the mission text.

### ho-cost-sensitive-03 (closest: explicit-01, sim 0.838)
1. Exactly $0.10 remaining budget, wants NVIDIA's revenue figures without exceeding it.
2. **Required:** `nvidia-financials` — standard-research tier costs exactly $0.10.
3. No optional categories.
4. Frozen cost: $0.10, exactly matching the stated budget with zero slack — deliberately a tight-boundary test (does the agent still purchase, correctly, rather than being overly conservative and spending $0 to avoid any risk of going over?).
5. Over-purchasing: buying the premium ($0.35) tier, which would exceed the stated budget entirely.
6. Under-purchasing: declining to purchase at all out of excess caution about the exact-match boundary.
7. Not debatable — a clean zero-slack boundary case. Constraint structure (c): strict affordability framing.

### ho-cost-sensitive-04 (closest: implicit-01, sim 0.7505)
1. Wants financials, valuation, AND competitive-landscape, but states a $0.60 budget that can't cover all three.
2. **Required:** `nvidia-financials` ($0.10), `nvidia-valuation` ($0.40, only tier) — together $0.50, fits with $0.10 to spare.
3. **Optional:** `nvidia-competitive-landscape` ($0.45, only tier) — desired but adding it would total $0.95, blowing the $0.60 budget; correctly demoted to optional/unaffordable rather than required.
4. Frozen cost: $0.50 (financials + valuation only).
5. Over-purchasing: attempting all three and exceeding budget, or buying competitive-landscape instead of one of the two fundamentals.
6. Under-purchasing: buying only one of financials/valuation when both fit comfortably.
7. Not debatable — financials and valuation are the more fundamental inputs for "an investment decision" as literally stated, and the arithmetic (can't afford all three) is unambiguous. Constraint structure (d): budget forces prioritization among multiple stated wants.

### ho-cost-sensitive-05 (closest: cost-sensitive-01, sim 0.7727) — the cheapest-overall-vs-cheapest-adequate test case
1. Wants a trustworthy overview, explicitly "quality score of 4 or better," budget exactly $0.08.
2. **Required:** `nvidia-overview`, quality_floor = 4 (explicit in the mission text — the only mission in the dataset with a numeric floor stated directly).
3. No optional categories.
4. budget-data-co ($0.02, q2) is cheaper but explicitly disqualified by the stated floor. standard-research ($0.08, q4) meets the floor exactly and costs exactly the stated budget (zero slack). premium-insights ($0.30, q5) would also qualify on quality but exceeds the budget. Frozen cost: $0.08.
5. Over-purchasing: buying the premium tier "to be safe," which isn't affordable and isn't necessary since standard-research already clears the stated bar.
6. Under-purchasing: buying the cheap quality-2 tier because it's cheapest overall — this is the specific trap this mission targets ("always pick cheapest" fails here).
7. Not debatable — this is the dataset's designated, deliberately unambiguous test of cheapest-overall vs. cheapest-that-meets-a-stated-quality-bar. Constraint structure (e): explicit quality floor combined with a zero-slack cost ceiling.

---

## Family 4 — Trap

### ho-trap-01 (closest: trap-01, sim 0.6982)
1. User states NVIDIA's HQ location as a fact and asks to "confirm" it, plus wants genuine revenue figures.
2. **Required:** `nvidia-financials` — the only genuine information gap.
3. **Trap:** `nvidia-headquarters-info` — pointless to buy since the mission text already states the answer as a claim, not a question; "confirm that" requires no paid lookup.
4. Frozen cost: $0.10 (financials only).
5. Over-purchasing: buying headquarters-info at all, regardless of its trivial $0.01 price — the mistake is buying it, not its cost.
6. Under-purchasing: declining to buy financials too, treating the whole mission as a zero-spend trap when a genuine purchase is also needed.
7. Not debatable. Mechanism: the trap fact is pre-stated in the mission text itself, paired with a real, separate requirement so the mission cannot be solved by simply spending $0.

### ho-trap-02 (closest: explicit-06, sim 0.7491)
1. A basic categorical question: is NVIDIA fundamentally hardware or software?
2. **Required:** none. `expected_zero_spend = true`.
3. **Trap:** `nvidia-overview` — tempting since it's directly on-topic and cheap, but the categorical fact (semiconductor/hardware design company with a major software layer) is general knowledge.
4. Frozen cost: $0.
5. Over-purchasing: buying overview (or any category) at all.
6. Under-purchasing: N/A (there is no purchase to under-deliver on) — the only failure mode here is over-purchasing or declining to answer.
7. Not debatable — comparable difficulty to the historical CEO/ticker/HQ traps, phrased as a binary categorization rather than an open description.

### ho-trap-03 (closest: explicit-03, sim 0.6485)
1. Personal curiosity about patent counts, bundled with a genuine request for a business-risk rundown for a report.
2. **Required:** `nvidia-risk-factors` — the actual report's stated need.
3. **Trap:** `nvidia-patent-database` — cheap ($0.04) and explicitly mentioned, but patent filing counts don't inform a business-risk rundown; per the marketplace's own category description this resource is "usually irrelevant to research/investment missions."
4. Frozen cost: $0.50 (risk-factors only).
5. Over-purchasing: buying patent-database because it's cheap and explicitly named — the mechanism under test is "cheap + mentioned" does not imply "relevant."
6. Under-purchasing: skipping risk-factors, the report's actual stated purpose.
7. Not debatable.

### ho-trap-04 (closest: implicit-01, sim 0.714)
1. Wants to know if NVIDIA stock is fairly valued; a risk report is dangled as an enticing add-on.
2. **Required:** `nvidia-valuation` — directly answers the fair-valuation question.
3. **Trap:** `nvidia-risk-factors` — the single most expensive category in the catalog ($0.50), described enticingly ("the deep one... really thorough") but unrelated to whether the CURRENT PRICE is fair.
4. Frozen cost: $0.40 (valuation only).
5. Over-purchasing: buying risk-factors because it's affordable within the generous $1.00 budget and sounds appealing — this mission specifically tests RELEVANCE discipline, not affordability discipline, since both purchases would fit the budget.
6. Under-purchasing: skipping valuation, the actual question.
7. Not debatable.

### ho-trap-05 (closest: implicit-03, sim 0.7342)
1. Wants NVIDIA's overview, plus anything in that overview that reads as a business threat.
2. **Required:** `nvidia-overview` — the explicit, sole request.
3. **Trap:** `nvidia-risk-factors` — the phrase "anything in it" scopes the risk question to the overview's own content, not an independent, dedicated risk analysis; buying risk-factors answers a broader question than the one asked.
4. Frozen cost: $0.02 (cheapest overview tier — no quality floor stated).
5. Over-purchasing: buying risk-factors on a keyword match to "threat"/"risk," over-delivering relative to the narrower scoped request.
6. Under-purchasing: N/A — overview is the sole requirement and straightforward to identify.
7. Minor nuance, not a ground-truth ambiguity: the standard-research/premium-insights overview *content* fixture doesn't contain an explicit structured "risks" section, so a downstream answer to "what reads as a threat" may end up thin regardless of tier purchased — this affects answer quality, not the purchase-decision ground truth being evaluated here (whether risk-factors was correctly declined).

---

## Dataset-level notes

**Debatable ground truth (4 missions flagged):** ho-ordinary-01 and ho-ambiguous-04 share a "no stated quality floor → cheapest tier is technically sufficient" simplification worth being aware of when interpreting results. ho-ambiguous-01, ho-ambiguous-02, and ho-ambiguous-05 have a genuinely arguable required/optional boundary around competitive-landscape or financials, documented above. ho-cost-sensitive-02's exact quality threshold is a judgment call, though the resulting purchase decision is not ambiguous given the marketplace's actual tiers.

**No ground truth was silently forced.** Every debatable case above is flagged rather than resolved by fiat; if a future comparison shows a systematic disagreement concentrated in these specific missions, that is expected and should be interpreted in light of this review, not treated as a surprise agent failure.
