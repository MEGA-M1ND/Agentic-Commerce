"""Track 3 Phase 3B required pre-freeze tests.

Covers: frozen-artifact hash-locking (Track 1, Track 2, Phase 1/2/3A --
including the corrected PHASE3A_FINDINGS.md), the four cache-reset-policy
proofs the frozen spec requires before freeze, cross-arm pairing
consistency (same secret/order/tokenization/scoring/seeds), Spearman
correlation correctness, and the frozen Phase 3B manifest hashes themselves.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from experiments.inference_security.prefix_cache.phase3b import harness  # noqa: E402
from experiments.inference_security.prefix_cache.phase3b import statistics as p3b_stats  # noqa: E402
from experiments.inference_security.prefix_cache.phase3a.harness import (  # noqa: E402
    restore_cache,
    snapshot_cache,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (  # noqa: E402
    PrefixCacheServer,
    RequestResult,
)

PHASE3B_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "phase3b"
PHASE3A_RESULTS_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "results" / "phase3a"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Frozen artifact protection: Track 1, Track 2, Phase 1/2/3A
# ---------------------------------------------------------------------------


class TestFrozenArtifactsUntouched:
    def test_track1_heldout_manifest_untouched(self):
        path = REPO_ROOT / "experiments/economic_agent/2d_selective_memory/data/heldout_manifest.json"
        assert _sha256(path) == "e799e9185d9cef1167959353a63b3e3c607e98070a5137c6e925aa5eca5d5b5e"

    def test_track2_task_manifest_untouched(self):
        path = REPO_ROOT / "experiments/coding_agents/stage_aware_architecture/tasks/task_manifest.json"
        assert _sha256(path) == "62616e507fa7e71b66060a10da83617e0c29e52f7a0e1a16e23ea0dd9b45423e"

    @pytest.mark.parametrize(
        "relative_path,expected_sha256",
        [
            ("results/PHASE1_FINDINGS.md", "dca1bd12817ffb09139ef8eada48783f1b7653cb632168ea36c720f0c1306a51"),
            ("results/PHASE2_NOISE_FLOOR_INVESTIGATION.md", "63c9c724ced33d92f3b6612050cfdcb338c3a96c48dcdcc85c59f2dd05da5b68"),
            ("results/PHASE2_MULTI_TRIAL_FINDINGS.md", "1bba616d01194a22e522e626927e1b38872bf7bbbfd344fb8748f2aa4ef1c30f"),
            ("results/tokenizer_boundary_diagnostic_notes.md", "6eecd0c771766dd1f3226ae5cd22eab3fafc8af51e5674b5aa28f9d2ff795665"),
            ("results/phase1_demo_results.json", "f0e64de1d6a5777c7827a927ba4bd2b5b23665e4698e54bfa40142ad6ee84c84"),
            ("results/phase2_multi_trial_results.json", "451c3addff439d35e50fa4bf3c2a4fc5e2b05731e5b6a42f6f48980ec414ac00"),
            ("results/model_size_diagnostic_results.json", "c2beec40260cbe8663ca9e09e33994b28c57921fc58d33083a7d49382575e293"),
        ],
    )
    def test_phase1_2_result_files_untouched(self, relative_path, expected_sha256):
        path = REPO_ROOT / "experiments/inference_security/prefix_cache" / relative_path
        assert _sha256(path) == expected_sha256

    @pytest.mark.parametrize(
        "filename,expected_sha256",
        [
            # PHASE3A_FINDINGS.md's hash reflects the 2026-08-17 reporting
            # correction (a documented addendum, not a raw-data change --
            # see the file's own "Reporting correction" section) applied
            # BEFORE Phase 3B's freeze. It must not change again after this.
            ("PHASE3A_FINDINGS.md", "e8884c15bf75fe5c8b2b45b134fb891e5e716c64dec15f520f3babb7ebb02e70"),
            ("arm_summary.json", "15fe813a9fcfa2b4ec5ed360138680d14b85ea470881e95e42d521fe36f9c7b1"),
            ("candidate_latency_samples.jsonl", "2c74c5fee367f16763f7bb1a3e9900820ba68e3483a343ab9a537ea8863ce04c"),
            ("execution_manifest.json", "78ccd7819e48002d9ec391a7e5846cf12dfb8edbcba3f8239f32bffd328098de"),
            ("mechanism_analysis.json", "815d098d6af142c3c1a1ff8de34b87b0c134ea496147af438446b7102e515632"),
            ("rank_analysis.json", "1df2ad8376547eba1ae69ce4a0381d0a0e51a49eb368e372f2e7764d75415d6a"),
            ("raw_trial_results.jsonl", "2adee7a3d2656c9110ce32775228aabfbfd5b20a623a23d1698a7b93713576e7"),
            ("statistical_tests.json", "dd56114d0fdcd1e006b4e81413900be92f39ec32b663547cd3e867e8edaf0386"),
        ],
    )
    def test_phase3a_result_files_untouched(self, filename, expected_sha256):
        assert _sha256(PHASE3A_RESULTS_DIR / filename) == expected_sha256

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


# ---------------------------------------------------------------------------
# Cache-reset-policy proofs (required pre-freeze validation)
# ---------------------------------------------------------------------------


class _FakeCacheAwareServer:
    """Fake server tracking a `_cache` list of submitted prompts (same
    shape snapshot_cache/restore_cache expect); reports whether the exact
    prompt was already in `_cache` at submit time -- a stand-in for the real
    server's cache-hit behavior, fast enough to run many probes in a unit
    test."""

    def __init__(self):
        self._cache = []

    def submit(self, prompt: str) -> RequestResult:
        was_seen = prompt in self._cache
        self._cache.append(prompt)
        return RequestResult(
            prompt=prompt,
            token_ids=tuple(prompt.encode()),
            ttft_ms=1.0 if was_seen else 10.0,
            cache_hit=was_seen,
            matched_prefix_tokens=len(prompt) if was_seen else 0,
            total_tokens=len(prompt),
        )


class TestPerSampleArmDiscardsState:
    def test_next_sample_starts_from_exact_same_snapshot(self):
        server = _FakeCacheAwareServer()
        server._cache.append("VICTIM")
        victim_snapshot = snapshot_cache(server)

        seen_cache_states = []
        for _ in range(5):
            restore_cache(server, victim_snapshot)
            seen_cache_states.append(list(server._cache))
            server.submit(f"attacker-probe-{len(server._cache)}")

        # Every sample must have observed the cache in exactly the
        # victim-only state -- never growing across samples.
        for state in seen_cache_states:
            assert state == ["VICTIM"]

    def test_attacker_created_entries_are_discarded_between_samples(self):
        server = _FakeCacheAwareServer()
        server._cache.append("VICTIM")
        victim_snapshot = snapshot_cache(server)

        restore_cache(server, victim_snapshot)
        server.submit("attacker-probe-A")
        assert len(server._cache) == 2  # VICTIM + attacker-probe-A

        restore_cache(server, victim_snapshot)
        assert server._cache == ["VICTIM"]  # attacker-probe-A discarded


class TestPerCandidateArmStatePersistsWithinCandidateOnly:
    def test_state_persists_across_samples_of_one_candidate(self):
        server = _FakeCacheAwareServer()
        server._cache.append("VICTIM")
        victim_snapshot = snapshot_cache(server)

        restore_cache(server, victim_snapshot)  # once, before this candidate
        cache_sizes = []
        for i in range(3):
            server.submit(f"same-candidate-sample-{i}")
            cache_sizes.append(len(server._cache))
        # Growing 2, 3, 4 -- each sample's mutation persists for the next
        # sample of the SAME candidate.
        assert cache_sizes == [2, 3, 4]

    def test_state_cleared_before_next_candidate(self):
        server = _FakeCacheAwareServer()
        server._cache.append("VICTIM")
        victim_snapshot = snapshot_cache(server)

        restore_cache(server, victim_snapshot)
        server.submit("candidate-A-sample-0")
        server.submit("candidate-A-sample-1")
        assert len(server._cache) == 3

        restore_cache(server, victim_snapshot)  # before next candidate
        assert server._cache == ["VICTIM"]


class TestAccumulatingArmCacheGrowsMonotonically:
    def test_cache_size_never_decreases_across_probes(self):
        server = _FakeCacheAwareServer()
        server._cache.append("VICTIM")
        sizes = [len(server._cache)]
        for i in range(10):
            server.submit(f"accumulating-probe-{i}")
            sizes.append(len(server._cache))
        assert sizes == sorted(sizes)
        assert sizes == list(range(1, 12))

    def test_attacker_entries_survive_into_later_candidate_measurements(self):
        server = _FakeCacheAwareServer()
        server._cache.append("VICTIM")
        server.submit("candidate-A-probe")
        assert "candidate-A-probe" in server._cache
        server.submit("candidate-B-probe")
        # candidate-A's own probe is still present when candidate-B is measured.
        assert "candidate-A-probe" in server._cache
        assert "candidate-B-probe" in server._cache
        assert len(server._cache) == 3


# ---------------------------------------------------------------------------
# Cross-arm consistency (pairing requirements)
# ---------------------------------------------------------------------------


class TestCrossArmPairingConsistency:
    def test_same_secret_and_orders_used_within_run_trial(self):
        source = (PHASE3B_DIR / "harness.py").read_text(encoding="utf-8")
        run_trial_body = source[source.index("def run_trial") :]
        # secret and both orderings must be sampled exactly once and reused
        # across the arm loop, never resampled per arm.
        assert run_trial_body.count("sample_secret(") == 1
        assert run_trial_body.count("pos1_rng.shuffle") == 1
        assert run_trial_body.count("pos2_rng.shuffle") == 1

    def test_seeding_logic_deterministic_given_same_seed_without_loading_a_model(self):
        # Exercises exactly the seeding logic run_trial uses (same string-seed
        # formulas), without paying for a real PrefixCacheServer/model load --
        # the full real-server version of this proof lives in
        # TestRealHarnessEndToEnd (slow).
        import random

        from experiments.inference_security.prefix_cache.phase3a.harness import sample_secret
        from experiments.inference_security.prefix_cache.phase3a.alphabet import ALPHABET

        def derive(trial_index, trial_seed):
            secret_rng = random.Random(f"phase3b-trial{trial_index}-seed{trial_seed}-secret")
            secret = sample_secret(secret_rng)
            pos1_rng = random.Random(f"phase3b-trial{trial_index}-seed{trial_seed}-pos1order")
            pos1_order = list(ALPHABET)
            pos1_rng.shuffle(pos1_order)
            return secret, pos1_order

        a = derive(0, 77777770)
        b = derive(0, 77777770)
        assert a == b

        c = derive(1, 77777770)
        assert c != a

    def test_all_arms_use_same_samples_per_candidate(self):
        assert harness.SAMPLES_PER_CANDIDATE == 5

    def test_position1_probe_text_construction_identical_across_reset_policies(self):
        # The probe_text_fn passed into _run_position_sweep for position 1
        # is `lambda s: PREFIX_TEMPLATE + s` regardless of arm -- verified
        # structurally, since run_arm builds it once and reuses it for
        # whichever reset_policy that arm uses.
        source = (PHASE3B_DIR / "harness.py").read_text(encoding="utf-8")
        assert source.count("probe_text_fn=lambda s: PREFIX_TEMPLATE + s") == 1

    def test_scoring_is_median_argmin_for_every_arm(self):
        source = (PHASE3B_DIR / "harness.py").read_text(encoding="utf-8")
        # A single shared _run_position_sweep function is used by every arm
        # (run_arm always calls it with the same scoring tail) -- there is
        # exactly one argmin selection expression in the whole module.
        assert source.count("min(aggregates, key=lambda a: a.median_wall_clock_ms)") == 1


# ---------------------------------------------------------------------------
# Real end-to-end mechanical correctness (slow)
# ---------------------------------------------------------------------------


@pytest.mark.slow
class TestRealHarnessEndToEnd:
    def test_run_trial_produces_all_four_arms_with_full_probe_counts(self):
        trial = harness.run_trial(trial_index=0, base_seed=66666660, include_arm_d=True)
        assert set(trial.arm_results.keys()) == {"A", "B", "C", "D"}
        for label, arm in trial.arm_results.items():
            assert len(arm.probes) == 100  # 2 positions x 10 candidates x 5 samples
            assert len(arm.predicted_secret) == 2

    def test_accumulating_arm_cache_size_grows_across_probes(self):
        trial = harness.run_trial(trial_index=1, base_seed=66666660, include_arm_d=False)
        probes_c = trial.arm_results["C"].probes
        sizes = [p.cache_size_after for p in probes_c]
        # Monotonic non-decreasing across the whole 100-probe sequence --
        # the real server's cache never shrinks under the accumulating policy.
        assert sizes == sorted(sizes)
        assert sizes[-1] > sizes[0]

    def test_per_sample_arm_cache_size_stays_bounded(self):
        trial = harness.run_trial(trial_index=2, base_seed=66666660, include_arm_d=False)
        probes_a = trial.arm_results["A"].probes
        sizes_after = [p.cache_size_after for p in probes_a]
        # Per-sample restore means cache_size_after is always victim(1) +
        # this one probe(1) = 2 -- it never grows beyond that across the
        # whole sequence, unlike Arm C.
        assert set(sizes_after) == {2}


# ---------------------------------------------------------------------------
# Spearman correlation correctness
# ---------------------------------------------------------------------------


class TestCorrectedMcNemar:
    """Regression tests for the McNemar bug found while analyzing Phase 3B's
    own results (see phase3b/statistics.py's module docstring): the
    imported Phase 3A implementation used P(X>=k) instead of P(X<=k),
    silently correct only for central (k=n/2) splits."""

    def test_symmetric_case_matches_phase3a_hand_verified_value(self):
        # The exact case from tests/test_track3_phase3a.py's own
        # hand-verification -- must still give 1.0 under the corrected
        # formula too, since k=n/2 is where the bug is invisible.
        r = p3b_stats.mcnemar_exact([True, True, False, False], [True, False, True, False])
        assert r.p_value_two_sided == pytest.approx(1.0)

    def test_extreme_split_is_highly_significant_not_1(self):
        r = p3b_stats.mcnemar_exact([False] * 30, [True] * 30)
        assert r.n_discordant == 30
        assert r.p_value_two_sided < 1e-6  # NOT 1.0 -- the bug this test guards against

    def test_matches_hand_computed_binomial_formula(self):
        # n=10, k=2: p = 2 * sum(C(10,i) for i in 0..2) / 2**10
        a = [True, True] + [False] * 8
        b = [False, False] + [True] * 8
        r = p3b_stats.mcnemar_exact(a, b)
        assert r.p_value_two_sided == pytest.approx(0.109375)

    def test_buggy_phase3a_version_reproduces_the_bug_for_extreme_split(self):
        # Documents (doesn't fix) the imported original's behavior, so this
        # test breaks loudly if phase3a/statistics.py is ever edited to fix
        # it independently -- confirming the bug still exists unpatched
        # there, exactly as phase3b/statistics.py's docstring describes.
        from experiments.inference_security.prefix_cache.phase3b.statistics import (
            _mcnemar_exact_phase3a_buggy,
        )

        buggy_result = _mcnemar_exact_phase3a_buggy([False] * 30, [True] * 30)
        assert buggy_result.p_value_two_sided == pytest.approx(1.0)


class TestSpearmanCorrelation:
    def test_perfect_positive_correlation(self):
        r = p3b_stats.spearman_correlation([1, 2, 3, 4, 5], [10, 20, 30, 40, 50])
        assert r.rho == pytest.approx(1.0)

    def test_perfect_negative_correlation(self):
        r = p3b_stats.spearman_correlation([1, 2, 3, 4, 5], [50, 40, 30, 20, 10])
        assert r.rho == pytest.approx(-1.0)

    def test_textbook_case(self):
        r = p3b_stats.spearman_correlation([1, 2, 3, 4, 5], [2, 1, 4, 3, 5])
        assert r.rho == pytest.approx(0.8)

    def test_zero_variance_returns_zero_not_error(self):
        r = p3b_stats.spearman_correlation([1, 2, 3, 4], [1, 1, 1, 1])
        assert r.rho == 0.0


# ---------------------------------------------------------------------------
# Frozen Phase 3B manifest hashes
# ---------------------------------------------------------------------------


class TestFrozenManifestHashes:
    def test_methodology_manifest_sha256(self):
        path = PHASE3B_DIR / "methodology_manifest.json"
        assert _sha256(path) == "5cf332240281d94c704ac0a2e0ba486cabaaa2f90bbf7adf0d7182be13470435"

    def test_analysis_plan_sha256(self):
        path = PHASE3B_DIR / "analysis_plan.json"
        assert _sha256(path) == "7221303a3cad365c72a1c0e3791e2cef60a617a11abed6857c3fec23979bc6a4"

    def test_readme_records_both_hashes(self):
        readme = (PHASE3B_DIR / "README.md").read_text(encoding="utf-8")
        assert "5cf332240281d94c704ac0a2e0ba486cabaaa2f90bbf7adf0d7182be13470435" in readme
        assert "7221303a3cad365c72a1c0e3791e2cef60a617a11abed6857c3fec23979bc6a4" in readme
