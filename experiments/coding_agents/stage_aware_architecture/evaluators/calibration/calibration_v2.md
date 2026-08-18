# Requirement-recovery calibration — v2 correction

## What was wrong

`calibration_manifest.json` (v1, frozen in Phase 2) selected threshold
**0.40** over 0.45, with `selection_reason`:

> "F1 tied at 0.7 among 2 candidates ([0.4, 0.45]); selected 0.4 for higher
> precision (0.5385)"

This is factually incorrect. `calibration_results.json`'s rows for
threshold 0.40 and threshold 0.45 are byte-identical:

| threshold | tp | fp | tn | fn | precision | recall | F1 |
|---|---|---|---|---|---|---|---|
| 0.40 | 14 | 12 | 23 | 0 | 0.5385 | 1.0 | 0.700 |
| 0.45 | 14 | 12 | 23 | 0 | 0.5385 | 1.0 | 0.700 |

No calibration pair's similarity score falls in `(0.40, 0.45]`, so every
metric ties exactly. There is no precision difference to break the tie on —
v1's stated tie-break criterion was never actually applied; it was asserted
without a supporting number.

## The correction (v2)

A new, explicit, deterministic tie-break rule replaces the informal
"higher precision" claim:

1. Maximize F1.
2. If tied, prefer higher precision.
3. If still tied, prefer higher recall.
4. If still tied, prefer the **higher threshold** — the more conservative
   recovery classifier (fewer false "recovered" verdicts among scores this
   close to indistinguishable).

Applied to this calibration set: step 1 narrows the candidates to
`{0.40, 0.45}` (both F1=0.700, strictly better than every other candidate
threshold). Steps 2 and 3 both remain tied (precision 0.5385, recall 1.0 —
identical at both thresholds). Step 4 selects **0.45**.

## What did not change

- No new calibration pairs were added.
- No existing pair's `human_label` was changed.
- No model output — architecture-arm or otherwise — was inspected in making
  this correction; it was made strictly by re-reading the already-frozen
  `calibration_results.json` rows for 0.40/0.45, which were computed before
  any Phase 2+ benchmark execution.
- `calibration_manifest.json` (v1) is preserved on disk, byte-for-byte
  unmodified, as historical development evidence of the original tie-break
  error — see `tests/test_track2_phase2.py::TestCalibratedThresholdFrozen`
  for the check that it stays that way.

## Effective threshold going forward

`evaluators/requirement_recovery.py`'s `MATCH_THRESHOLD` now loads
`calibration_manifest_v2.json` (`selected_threshold = 0.45`), not v1. This
is the threshold Benchmark V2's requirement-recovery scoring uses.
