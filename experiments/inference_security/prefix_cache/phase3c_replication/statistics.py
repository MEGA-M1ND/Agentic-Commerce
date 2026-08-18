"""Phase 3C-R statistics: pure re-export of Phase 3C's own statistics module
(import, not copy) -- the corrected McNemar test (originally Phase 3B's fix,
never Phase 3A's buggy `P(X>=k)` version), Cohen's d, distribution overlap
rate, paired bootstrap, binomial-vs-chance test, and Holm correction. A pure
replication needs no new statistical machinery; adding any here would risk
this phase quietly testing something Phase 3C didn't."""
from __future__ import annotations

from experiments.inference_security.prefix_cache.phase3c.statistics import (  # noqa: F401
    BinomialTestResult,
    CohensD,
    McNemarResult,
    PairedBootstrapResult,
    binomial_test_vs_chance,
    cohens_d,
    exact_binomial_sf,
    holm_correction,
    mcnemar_exact,
    overlap_rate,
    paired_bootstrap_diff,
    spearman_correlation,
)
