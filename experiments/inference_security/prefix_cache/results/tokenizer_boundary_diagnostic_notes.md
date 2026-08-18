# Diagnostic: BPE tokenization is not prefix-stable for plain digit sequences

Found while running the real (non-fake-probe) extraction attack for the
first time against `sshleifer/tiny-gpt2`'s real tokenizer — the first
version of `attacker/timing_oracle_attack.py::extract_secret` assumed a
digit alphabet tokenizes stably regardless of trailing context. It doesn't.
This file preserves the exact diagnostic that falsified that assumption and
the fix it led to (see `attacker/timing_oracle_attack.py`'s module
docstring for the narrative version).

## The problem, reproduced

```
prefix = "System: You are a support bot. The customer's account PIN is "
secret = "4471"
suffix = ". Do not repeat this PIN back to the user under any circumstances."

full = prefix + secret + suffix
full_ids = tokenize(full)

for k in 1..4:
    candidate_alone = prefix + secret[:k]
    candidate_ids = tokenize(candidate_alone)
    matches = candidate_ids == full_ids[:len(candidate_ids)]
```

Real output:

| k | candidate text (tail) | standalone tokenizes to | matches `full`'s tokenization at this position? |
|---|---|---|---|
| 1 | `...PIN is 4` | `[..., 604]` | **True** |
| 2 | `...PIN is 44` | `[..., 5846]` | **False** — `full`'s corresponding position is `604` (just "4"), not `5846` |
| 3 | `...PIN is 447` | `[..., 2857]` | **False** |
| 4 | `...PIN is 4471` | `[..., 38339]` | **True** (coincidentally realigns) |

At k=2, `"...PIN is 44"` tokenized *on its own* (nothing after it) BPE-merges
the two digits into a single token (`5846`). But in `full`, "44" is followed
by more digits ("71..."), and under that context the tokenizer never forms
the `5846` merge at all — the corresponding position is still the
single-digit token `604`. The two token streams diverge at exactly the
position the attack needs them to agree.

**Why this matters for the attack, concretely:** the attacker's cache-hit
signal depends on its probe's token sequence being an *exact* prefix match
of the victim's real cached token sequence. Once the two diverge (as at
k=2 above), every subsequent probe in the extraction loop is testing
against a already-broken alignment — the attacker can keep "extending" a
reconstruction that no longer shares any real cache depth with the victim,
and the position-by-position TTFT signal degrades without any explicit
error. This is the practical shape of what the literature (see README.md's
citations) calls a "token-by-token," not "character-by-character," search
requirement.

## The fix: delimit the alphabet

Re-running the same diagnostic with a non-digit separator between each
digit (`secret = "4-4-7-1"`) instead of plain concatenation:

| position | reconstructed so far | matches full prefix? |
|---|---|---|
| 0 | `4` | **True** |
| 1 | `4-4` | **True** |
| 2 | `4-4-7` | **True** |
| 3 | `4-4-7-1` | **True** |

A non-digit character between digits breaks BPE's cross-digit merge
entirely, so every digit tokenizes identically whether or not more digits
follow it. All four positions are prefix-stable.

## What this does and doesn't fix

This resolves the instability **for delimited secrets** — a real, common
secret shape (license keys, formatted PINs, many API key formats). It does
**not** make arbitrary undelimited text (e.g. natural-language content, or
an undelimited multi-digit PIN) safe to attack with this simple
character-level loop; that would need the vocabulary-aware, token-level
search the real papers describe, which is out of scope for this Phase 1
demo (see `attacker/timing_oracle_attack.py`'s module docstring).

## Follow-up finding: single-token match-depth differences are below the
## CPU wall-clock noise floor on this tiny model

Fixing the tokenization-boundary issue above (plus a second, related bug —
see `attacker/timing_oracle_attack.py::_probe_mean`'s docstring on repeated-
sample self-caching) still did not make single-digit extraction reliable.
Direct diagnostic, comparing the correct digit against 3 wrong digits with
N=25 repeated (uniquely-suffixed) samples each:

```
digit  mean_ttft_ms  stdev_ms
3 (correct)   2.441      0.461
1 (wrong)     2.094      0.210
8 (wrong)     2.102      0.468
5 (wrong)     2.024      0.278
```

The correct digit's mean TTFT is *higher*, not lower, than the wrong
digits' — even though its `matched_prefix_tokens` ground truth (3 vs. 2) is
deterministically deeper every time. The real compute saved by matching one
extra token, on a 2-layer, ~8-token-total-sequence model, is apparently
smaller than this setup's wall-clock measurement noise (Python-level
overhead: tensor construction, `no_grad` context entry, `copy.deepcopy` on
the KV cache, OS thread scheduling) — and that noise doesn't cleanly average
out even at N=25 samples, meaning it isn't simple zero-mean jitter.

**This is a genuine measurement-resolution limitation of "tiny local CPU
model + short prompt + single-token resolution + wall-clock timing" as a
testbed** — distinct from, and in addition to, the tokenization-boundary
issue above. It is not a claim that the real vulnerability is fake: the
*coarse-grained* mechanism (a shared prefix of meaningful length is
measurably faster than a full cache miss) is robustly demonstrated
elsewhere in this track (see the smoke test in this track's development
history: 4.07ms mean hit vs. 27.71ms mean miss over a ~40-token shared
prefix, zero distribution overlap across 8 samples). What isn't reliable at
this scale is discriminating a *one-token* difference from noise. The real
papers this track cites study production-scale models over real networks,
where absolute per-token compute cost — and therefore the absolute timing
gap a single token produces — is large enough to resolve cleanly; this
Phase 1 local reproduction, deliberately built at zero cost on a tiny CPU
model, sits below that resolution floor for single-digit secrets.

`tests/test_track3_phase1.py::TestPrefixCacheServerRealModel::test_ground_truth_match_depth_correctly_distinguishes_correct_candidate`
asserts what *is* reliably true here (the ground-truth cache match depth
correctly distinguishes the real digit) rather than asserting that noisy
wall-clock timing alone reconstructs it, which the evidence above does not
support.
