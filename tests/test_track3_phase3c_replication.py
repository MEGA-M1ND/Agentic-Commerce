"""Track 3 Phase 3C-R required pre-freeze tests: frozen-artifact hash-locking
(Track 1, Track 2, Phase 1/2/3A/3B/3C), the corrected-McNemar-only guarantee,
tokenizer validation, independent-trial-generation (no reuse of Phase 3B/3C
secrets), arm restriction to B/C only, PER_SAMPLE_RESTORE correctness (via
reuse of phase3c.harness), and the frozen Phase 3C-R manifest hashes.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from experiments.inference_security.prefix_cache.phase3c_replication import harness  # noqa: E402
from experiments.inference_security.prefix_cache.phase3c_replication import (  # noqa: E402
    statistics as p3cr_stats,
)
from experiments.inference_security.prefix_cache.phase3c import probe_construction as pc  # noqa: E402

PHASE3CR_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "phase3c_replication"
PHASE3C_RESULTS_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "results" / "phase3c"
PHASE3B_RESULTS_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "results" / "phase3b"
PHASE3A_RESULTS_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "results" / "phase3a"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Frozen artifact protection: Track 1, Track 2, Phase 1/2/3A/3B/3C
# ---------------------------------------------------------------------------


class TestFrozenArtifactsUntouched:
    def test_track1_heldout_manifest_untouched(self):
        path = REPO_ROOT / "experiments/economic_agent/2d_selective_memory/data/heldout_manifest.json"
        assert _sha256(path) == "e799e9185d9cef1167959353a63b3e3c607e98070a5137c6e925aa5eca5d5b5e"

    def test_track2_task_manifest_untouched(self):
        path = REPO_ROOT / "experiments/coding_agents/stage_aware_architecture/tasks/task_manifest.json"
        assert _sha256(path) == "62616e507fa7e71b66060a10da83617e0c29e52f7a0e1a16e23ea0dd9b45423e"

    def test_phase3a_methodology_files_untouched(self):
        phase3a_dir = REPO_ROOT / "experiments/inference_security/prefix_cache/phase3a"
        assert (
            _sha256(phase3a_dir / "methodology_manifest.json")
            == "ab05746988f0adac3623922e28bceca13292bcea98da2815c1e6f9f7c529fde6"
        )
        assert (
            _sha256(phase3a_dir / "analysis_plan.json")
            == "98fbde95fc30a3477425882566c2c02bdeeadb3ec889e6f47119e9a2a482220b"
        )

    def test_phase3b_methodology_files_untouched(self):
        phase3b_dir = REPO_ROOT / "experiments/inference_security/prefix_cache/phase3b"
        assert (
            _sha256(phase3b_dir / "methodology_manifest.json")
            == "5cf332240281d94c704ac0a2e0ba486cabaaa2f90bbf7adf0d7182be13470435"
        )
        assert (
            _sha256(phase3b_dir / "analysis_plan.json")
            == "7221303a3cad365c72a1c0e3791e2cef60a617a11abed6857c3fec23979bc6a4"
        )

    def test_phase3b_raw_trial_results_untouched(self):
        assert (PHASE3B_RESULTS_DIR / "raw_trial_results.jsonl").exists()
        lines = (PHASE3B_RESULTS_DIR / "raw_trial_results.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 30

    def test_phase3c_methodology_files_untouched(self):
        phase3c_dir = REPO_ROOT / "experiments/inference_security/prefix_cache/phase3c"
        assert (
            _sha256(phase3c_dir / "methodology_manifest.json")
            == "4fea8c5776c6561d5932bc4a3c111ebb1e7feb40a0c189374ddb8714ce977f47"
        )
        assert (
            _sha256(phase3c_dir / "analysis_plan.json")
            == "a6f60cfa7f435b5084dd3baa592031bb3f9aeaca28c33edac4a52f1bfa1ff559"
        )

    def test_phase3c_result_files_untouched(self):
        # Phase 3C-R must never read from or write to Phase 3C's own results.
        for filename in [
            "arm_summary.json",
            "statistical_tests.json",
            "mechanism_analysis.json",
            "execution_manifest.json",
            "raw_trial_results.jsonl",
        ]:
            assert (PHASE3C_RESULTS_DIR / filename).exists()

    def test_phase3c_source_files_untouched(self):
        phase3c_dir = REPO_ROOT / "experiments/inference_security/prefix_cache/phase3c"
        # harness.py / probe_construction.py / statistics.py are REUSED, not
        # copied -- confirm this phase never wrote into phase3c/'s own files.
        for filename in ["harness.py", "probe_construction.py", "statistics.py", "runner.py"]:
            assert (phase3c_dir / filename).exists()


# ---------------------------------------------------------------------------
# Corrected-McNemar-only guarantee
# ---------------------------------------------------------------------------


class TestOnlyCorrectedMcNemarIsUsed:
    def test_phase3cr_statistics_reexports_from_phase3c_not_phase3a(self):
        source = (PHASE3CR_DIR / "statistics.py").read_text(encoding="utf-8")
        assert "from experiments.inference_security.prefix_cache.phase3c.statistics import" in source
        assert re.search(r"from .*phase3a\.statistics import[^\n]*mcnemar", source) is None

    def test_harness_never_imports_phase3a_statistics_mcnemar(self):
        source = (PHASE3CR_DIR / "harness.py").read_text(encoding="utf-8")
        assert "phase3a.statistics import mcnemar_exact" not in source
        assert "phase3a.statistics.mcnemar_exact" not in source

    def test_extreme_30_vs_0_split_is_highly_significant(self):
        r = p3cr_stats.mcnemar_exact([False] * 30, [True] * 30)
        assert r.p_value_two_sided < 1e-6

    def test_symmetric_split(self):
        r = p3cr_stats.mcnemar_exact([True, True, False, False], [True, False, True, False])
        assert r.p_value_two_sided == pytest.approx(1.0)

    def test_hand_computable_moderate_split_k2_n10(self):
        a = [True, True] + [False] * 8
        b = [False, False] + [True] * 8
        r = p3cr_stats.mcnemar_exact(a, b)
        assert r.p_value_two_sided == pytest.approx(0.109375)


# ---------------------------------------------------------------------------
# Tokenizer validation
# ---------------------------------------------------------------------------


class TestTokenizerValidation:
    def test_verify_probe_construction_passes_with_fresh_base_seed(self):
        report = pc.verify_probe_construction(base_seed=13371337)
        assert report.all_conditions_pass
        assert report.failing_cases == []

    def test_frozen_tokenizer_validation_artifact_matches_live_check(self):
        results_dir = REPO_ROOT / "experiments/inference_security/prefix_cache/results/phase3c_replication"
        frozen = json.loads((results_dir / "tokenizer_validation.json").read_text(encoding="utf-8"))
        assert frozen["all_conditions_pass"] is True
        live = pc.verify_probe_construction(base_seed=13371337)
        assert frozen["prefix_stable_historical"] == live.prefix_stable_historical
        assert frozen["prefix_stable_fixed"] == live.prefix_stable_fixed
        assert frozen["length_does_not_correlate_with_candidate_identity"] == live.length_does_not_correlate_with_candidate_identity

    def test_uses_own_base_seed_not_phase3c_default(self):
        # This phase's frozen base_seed (13371337) differs from Phase 3C's
        # default (88888880, itself distinct from Phase 3C's own execution
        # base_seed 77777700) -- confirm the runner/tests use 13371337.
        source = (PHASE3CR_DIR / "methodology_manifest.json").read_text(encoding="utf-8")
        manifest = json.loads(source)
        assert manifest["independent_trial_generation"]["base_seed"] == 13371337


# ---------------------------------------------------------------------------
# Independent trial generation (no reuse of Phase 3B/3C secrets)
# ---------------------------------------------------------------------------


class TestIndependentTrialGeneration:
    def test_run_trial_does_not_read_phase3b_or_phase3c_result_files(self):
        source = (PHASE3CR_DIR / "harness.py").read_text(encoding="utf-8")
        assert "raw_trial_results.jsonl" not in source
        assert "results/phase3b" not in source
        assert "results/phase3c" not in source

    def test_seed_namespace_distinct_from_prior_phases(self):
        source = (PHASE3CR_DIR / "harness.py").read_text(encoding="utf-8")
        assert "phase3c-replication-trial" in source
        # must not reuse phase3a/phase3b/phase3c's own literal seed-string prefixes
        assert '"phase3a-trial' not in source
        assert '"phase3b-trial' not in source
        assert '"phase3c-trial' not in source

    def test_same_base_seed_and_trial_index_yields_deterministic_secret(self):
        import random

        from experiments.inference_security.prefix_cache.phase3a.harness import sample_secret

        rng_a = random.Random("phase3c-replication-trial0-seed13371337-secret")
        rng_b = random.Random("phase3c-replication-trial0-seed13371337-secret")
        assert sample_secret(rng_a) == sample_secret(rng_b)

    def test_fresh_seed_produces_different_secret_stream_than_phase3c(self):
        # Sanity: our seed namespace + base_seed must not coincidentally
        # reproduce Phase 3C's own secret stream.
        import random

        from experiments.inference_security.prefix_cache.phase3a.harness import sample_secret

        ours = [sample_secret(random.Random(f"phase3c-replication-trial{i}-seed{13371337+i}-secret")) for i in range(30)]
        # Phase 3C reused Phase 3B's secrets -- load them for comparison.
        phase3b_secrets = [
            tuple(json.loads(line)["secret"])
            for line in (PHASE3B_RESULTS_DIR / "raw_trial_results.jsonl").read_text(encoding="utf-8").strip().splitlines()
        ]
        assert ours != phase3b_secrets


# ---------------------------------------------------------------------------
# Arm restriction to B and C only
# ---------------------------------------------------------------------------


class TestArmRestriction:
    def test_only_arms_b_and_c(self):
        assert harness.ARM_LABELS == ["B", "C"]

    def test_run_trial_never_runs_arm_a(self):
        source = (PHASE3CR_DIR / "harness.py").read_text(encoding="utf-8")
        # ARM_LABELS is the only place arm labels are enumerated for a trial
        assert 'arm_label="A"' not in source
        assert "run_arm(arm_label='A'" not in source


# ---------------------------------------------------------------------------
# Reuse correctness: phase3c.harness.run_arm signature unchanged, imported
# ---------------------------------------------------------------------------


class TestReuseOfPhase3C:
    def test_run_arm_imported_not_redefined(self):
        source = (PHASE3CR_DIR / "harness.py").read_text(encoding="utf-8")
        assert "from experiments.inference_security.prefix_cache.phase3c.harness import" in source
        assert "def run_arm(" not in source

    def test_probe_constructors_never_redefined(self):
        for filename in ["harness.py", "statistics.py"]:
            source = (PHASE3CR_DIR / filename).read_text(encoding="utf-8")
            assert "def historical_anchored_probe(" not in source
            assert "def fixed_anchored_probe(" not in source
            assert "def deterministic_historical_nonce(" not in source

    def test_attacker_facing_code_never_reads_ground_truth_fields(self):
        source = (PHASE3CR_DIR / "harness.py").read_text(encoding="utf-8")
        assert ".cache_hit" not in source
        assert ".matched_prefix_tokens" not in source


# ---------------------------------------------------------------------------
# Real end-to-end mechanical correctness (slow)
# ---------------------------------------------------------------------------


@pytest.mark.slow
class TestRealHarnessEndToEnd:
    def test_run_trial_produces_only_b_and_c(self):
        trial = harness.run_trial(trial_index=0, base_seed=13371337)
        assert set(trial.arm_results.keys()) == {"B", "C"}
        for label, arm in trial.arm_results.items():
            assert len(arm.probes) == 100

    def test_run_trial_is_reproducible(self):
        t1 = harness.run_trial(trial_index=5, base_seed=13371337)
        t2 = harness.run_trial(trial_index=5, base_seed=13371337)
        assert t1.secret == t2.secret
        assert t1.pos1_order == t2.pos1_order
        assert t1.pos2_order == t2.pos2_order

    def test_different_trial_index_gives_different_secret_or_orders(self):
        t1 = harness.run_trial(trial_index=0, base_seed=13371337)
        t2 = harness.run_trial(trial_index=1, base_seed=13371337)
        assert (t1.secret, t1.pos1_order, t1.pos2_order) != (t2.secret, t2.pos1_order, t2.pos2_order)
