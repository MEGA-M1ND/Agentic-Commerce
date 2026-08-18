# Track 3 Phase 4 — Defense Efficacy and Utility Evaluation

**Attack development is closed.** This phase evaluates defenses against the
frozen credible attacker established and independently replicated in Phase
3C/3C-R (`HISTORICAL_ANCHORED_PER_SAMPLE`). No attacker capability, sample
budget, probe construction, or scoring logic changes here.

**Research question:** Can prefix-cache isolation and timing-noise
defenses suppress a realistic, independently replicated prefix-cache
timing attacker toward chance while preserving useful legitimate cache
performance? Both security effectiveness AND utility cost are evaluated —
a defense is never reported as successful solely because attack accuracy
falls.

**No paid API calls.** Same real local `gpt2` (124M params, CPU) used in
every prior Track 3 phase.

## Frozen methodology

| File | SHA256 |
|---|---|
| `methodology_manifest.json` | `33bc1c9eede720eb1702f145c896952f37f83507a88ddd0cac86ec985464ff72` |
| `analysis_plan.json` | `8be9217378eabaa288fce0c77526fd2aa2772a7bebbd2393698e561ea4402e28` |

## Five arms

| Arm | Name | Defense | Implementation |
|---|---|---|---|
| A | `SHARED_CACHE_BASELINE` | none | raw `PrefixCacheServer`, `phase3c.harness.run_arm` reused unmodified |
| ISO | `TENANT_CACHE_ISOLATION` | per-tenant cache-salt isolation | `defenses/cache_salt_isolation.py::TenantIsolatedServer`, unmodified; victim and attacker use different tenant salts |
| NL | `TIMING_NOISE_LOW` | additive timing noise, 5.0ms amplitude | same noise mechanism as `defenses/timing_noise.py`, adapted to the attacker's actual observable (see below) |
| NM | `TIMING_NOISE_MEDIUM` | 15.0ms amplitude | same |
| NH | `TIMING_NOISE_HIGH` | 40.0ms amplitude | same |

Isolation and timing noise are evaluated **separately** — no
`CACHE_ISOLATION + TIMING_NOISE` combined arm this phase, per the frozen
spec (if isolation independently closes the channel, combining defenses
adds little causal information).

## A disclosed convention mismatch, and how it's resolved

`defenses/timing_noise.py::NoisyTimingServer` was built against Phase 1's
attacker convention (`probe_fn(prompt) -> ttft_ms`, reading the server's
*internal* compute-time field). The frozen credible attacker this phase
evaluates reads a *different* signal — `wall_clock_ms`, measured externally
by the harness. Wiring `NoisyTimingServer` in as-is would inject noise into
a field the credible attacker never reads, silently doing nothing.
`phase4/defenses_adapter.py::WallClockNoisyServer` reuses the exact same
noise distribution (`random.Random(seed).uniform(0.0, amplitude_ms)`) but
applies it as a real `time.sleep()`, so it appears in the externally-
measured signal the attacker actually uses. `defenses/timing_noise.py`
itself is never edited. Full detail in `methodology_manifest.json`'s
`timing_noise_defense_reuse` section.

## Noise level selection

`LOW=5.0ms, MEDIUM=15.0ms, HIGH=40.0ms` — a subset of Phase 1's own
existing frozen 5-point sweep (`runners/run_phase1_demo.py::NOISE_SWEEP_MS
= [0.0, 5.0, 15.0, 40.0, 100.0]`), reused per the frozen spec's priority-1
instruction. Motivated (not calibrated) by Phase 3C-R's already-published
mechanism gap (~5.7ms) — no new calibration run against this phase's own
attack accuracy was performed before freeze. Full rationale in
`methodology_manifest.json`'s `noise_level_selection` section.

## Fresh trial seed

**Base seed: `60606060`** — distinct from every prior phase's seed space
(3A: `20260817`, 3B: `88888880`, 3C: `77777700`, 3C-R: `13371337`). 30
fresh trials; every arm within a trial shares the identical secret,
candidate orderings, and (via shared base_seed/trial_index) identical
deterministic nonce derivation.

## Isolation orchestration note

`phase3c.harness.run_arm` assumes victim and attacker share one
`.submit(prompt)` channel — correct for arms A/NL/NM/NH, wrong for
isolation. `phase4/harness.py::run_arm_isolation` is a phase-4-local
orchestration function (structured identically to `run_arm`'s own body)
that routes the victim through a `"victim"` tenant and the attacker through
a separate `"attacker"` tenant, while reusing every actual measurement/
scoring primitive (`_run_position_sweep`, `_rank_of`, the `"B"` probe
constructor) unmodified via import — mirroring Phase 3A's own precedent
(`run_arm_c_two_token_isolated`) for the same defense.

## Utility benchmark

Independent of the attacker entirely — its own prompt family
(`LEGIT_*`), 30 uncached + 30 cached legitimate requests per arm, p50/p95
latency, cache-hit speedup, and added overhead vs. baseline (unpaired
percentile bootstrap CI). Isolation's utility case is tested both ways:
same-tenant reuse (latency benchmark, routed through one legitimate
tenant) and cross-tenant blocking (a dedicated mechanical check, not a
latency measurement).

## Files in this directory

- `defenses_adapter.py` — `WallClockNoisyServer`, `IsolatedAttackerView` (thin compatibility shims only).
- `harness.py` — `run_arm_isolation`, `run_trial` (fresh trial generation, 5-arm orchestration).
- `statistics.py` — re-exports Phase 3A/3C/3C-R's statistics plus a new `unpaired_percentile_bootstrap` for utility overhead.
- `utility_benchmark.py` — legitimate-workload latency measurement, independent of the attacker.
- `methodology_manifest.json`, `analysis_plan.json` — frozen, hashed above.
- `runner.py` — executes the 30-trial attack run + utility benchmark, writes `results/phase4/*`.

## Status: complete

30/30 trials, 0 infrastructure failures in the analyzed run (one earlier attempt was interrupted by an
apparent host suspend and killed before producing results — documented transparently, re-executed once
with the identical frozen methodology, no changes). Headline: baseline 33.3% per-token / 16.7% exact
(above chance, weaker than Phase 3C/3C-R's own baselines but consistent with their observed run-to-run
variance). **Isolation (ISO) is the clear winner**: 6.7% per-token, statistically indistinguishable from
the 10% chance floor (p=0.863), the only defense to survive Holm correction vs. baseline (p=0.0004),
mean true-candidate rank ~5.5/10 (consistent with pure noise), mechanism diagnostic's correct-vs-incorrect
timing gap collapses (CI crosses zero) — and cross-tenant reuse is mechanically verified at zero while
same-tenant cache-hit speedup stays intact (50.2% vs. baseline's 50.9%), at only ~2.2% p50 latency
overhead. **Timing noise shows a real cost ladder but no Holm-significant security effect at any tested
level** (5/15/40ms) — the underlying correct-vs-incorrect compute-time gap persists under noise at every
level (noise masks observation, doesn't remove the signal), a mechanistic reason noise is less robust than
isolation. Full analysis in `results/phase4/PHASE4_FINDINGS.md`.

## Relationship to Phase 1/2/3A/3B/3C/3C-R and Tracks 1/2

No prior Track 3 phase's result file, methodology, or defense/attacker
source module is modified. `defenses/cache_salt_isolation.py` and
`defenses/timing_noise.py` are reused via composition/adaptation, never
edited. `server/prefix_cache_server.py` is reused unmodified. No Track 1
or Track 2 code or result is touched.
