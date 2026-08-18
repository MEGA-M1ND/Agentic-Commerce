# Phase 2 investigation: is Finding 3's noise floor real, or a fixable bug?

Phase 1 (`PHASE1_FINDINGS.md`) reported that single-token cache-match-depth
differences sit below this testbed's wall-clock measurement-noise floor,
and suggested "a larger model" as a possible Phase 2 fix. This note records
directly testing that, plus a second hypothesis raised while investigating
it — both tested empirically, both real, only one turned out to explain
the original finding.

## Hypothesis 1: a bigger model resolves it — REJECTED

Ran the same diagnostic (correct digit vs. 9 wrong digits, N=15 samples
each) on real `gpt2` (124M params, 124x bigger than Phase 1's
`sshleifer/tiny-gpt2`) instead of the toy model:

| model | correct digit mean TTFT | wrong digits mean TTFT | correct is lowest? |
|---|---|---|---|
| `sshleifer/tiny-gpt2` | 2.18ms | 2.10ms | No |
| `gpt2` (124M) | 39.73ms | 39.24ms | No |

Going 124x bigger did not resolve it — if anything the gap stayed
proportionally similar. Rejected as the fix. See
`run_model_size_diagnostic.py` / `model_size_diagnostic_results.json`.

## Hypothesis 2: same-candidate repeated sampling causes a self-cache-family confound — REAL, but doesn't explain the general finding

Investigating further, found a genuine additional bug: `_probe_mean`
already stops literal-identical-text self-caching (via a per-sample random
suffix — Phase 1's second fix), but same-*digit* repeated samples still
share a prefix *with each other* (`"...PIN=7\n<nonce-A>"` and
`"...PIN=7\n<nonce-B>"` both start with `"...PIN=7"`). Once one sample of a
wrong digit is cached, later samples of that *same* wrong digit can match
against their own sibling sample instead of the victim's real cached
sequence — the wrong digit's own repeated attempts start looking to it like
progressively deeper matches, artificially closing the gap.

Isolating this (always deep-copying a single fixed victim cache entry,
removing all cache-drift) produced a dramatic, completely clean result for
the *degenerate* case — a fully-consumed single-digit secret with nothing
after it:

| digit | mean TTFT (isolated) |
|---|---|
| correct (full match, 0 extra tokens needed) | 0.001ms |
| every wrong digit (1 extra token needed) | 34-37ms |

This looked like confirmation that the confound, not physics, was the
whole story. It wasn't: that comparison is "0 tokens of work" vs. "1 token
of work" — the degenerate case where the correct guess needs *no* forward
pass at all. Re-running the same isolated (confound-free) diagnostic for
the actual multi-position extraction shape — where even the *correct*
candidate always needs to process at least the trailing anchor suffix, so
it's genuinely "N tokens of work" vs. "N+1 tokens of work," never "0 vs.
N" — the signal disappeared again:

| digit | mean TTFT (isolated, realistic N-vs-N+1 shape, gpt2, N=20) |
|---|---|
| 0 | 84.60ms |
| 1 | 84.38ms |
| **4 (correct)** | **87.57ms** |
| 9 | 82.70ms |
| ... | ... |

The correct digit is not the fastest even with the cache-drift confound
completely removed. **Hypothesis 2 is real (and worth having fixed
regardless — self-family cache contamination is a genuine bug in the
original attacker code) but it only explains the degenerate zero-compute
edge case, not the general single-token-resolution finding.**

## Conclusion

Phase 1's Finding 3 stands, now with stronger evidence: single-token
match-depth resolution via simple mean-of-N wall-clock TTFT is genuinely
difficult on this class of testbed (small-to-medium local CPU model, short
prompts), independent of model size (tested up to 124M params) and
independent of the cache-family-contamination bug (tested with it fully
isolated). What would actually be needed to resolve it — not attempted
here, a real Phase 3 scope, not a quick fix:

- A proper statistical test per position (e.g. a two-sample test with an
  effect-size threshold) instead of a raw mean comparison, combined with
  substantially more samples (hundreds, not tens) per candidate.
- Production-scale serving infrastructure (GPU inference, batching, a real
  network round trip) — where the literature's real published attacks
  operate, and where absolute per-token compute cost is large enough
  relative to measurement noise to resolve cleanly.
- Multi-token candidate granularity (guessing several tokens' worth of
  content per step, not one digit at a time) so the per-guess compute delta
  is a bigger, more measurable quantity.

The self-family cache-contamination bug found along the way (Hypothesis 2)
is still worth fixing on its own merits — it's a real bug, just not *this*
bug's explanation.
