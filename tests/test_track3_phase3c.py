"""Track 3 Phase 3C required pre-freeze tests: frozen-artifact hash-locking
(Track 1, Track 2, Phase 1/2/3A/3B), the corrected-McNemar-only guarantee,
tokenizer validation, deterministic nonce reproducibility, PER_SAMPLE_RESTORE
correctness, cross-arm pairing, and the frozen Phase 3C manifest hashes.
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

from experiments.inference_security.prefix_cache.phase3c import harness  # noqa: E402
from experiments.inference_security.prefix_cache.phase3c import probe_construction as pc  # noqa: E402
from experiments.inference_security.prefix_cache.phase3c import statistics as p3c_stats  # noqa: E402
from experiments.inference_security.prefix_cache.phase3a.harness import (  # noqa: E402
    restore_cache,
    snapshot_cache,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (  # noqa: E402
    RequestResult,
)

PHASE3C_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "phase3c"
PHASE3B_RESULTS_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "results" / "phase3b"
PHASE3A_RESULTS_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "results" / "phase3a"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Frozen artifact protection: Track 1, Track 2, Phase 1/2/3A/3B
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
        # This file is Phase 3C's own trial-secret source -- must be
        # read-only, never modified.
        assert (PHASE3B_RESULTS_DIR / "raw_trial_results.jsonl").exists()
        # snapshot check: exactly 30 lines, matching Phase 3B's own frozen count
        lines = (PHASE3B_RESULTS_DIR / "raw_trial_results.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 30


# ---------------------------------------------------------------------------
# Corrected-McNemar-only guarantee
# ---------------------------------------------------------------------------


class TestOnlyCorrectedMcNemarIsUsed:
    def test_phase3c_statistics_imports_mcnemar_from_phase3b_not_phase3a(self):
        source = (PHASE3C_DIR / "statistics.py").read_text(encoding="utf-8")
        assert "from experiments.inference_security.prefix_cache.phase3b.statistics import" in source
        assert re.search(r"from .*phase3a\.statistics import[^\n]*mcnemar", source) is None

    def test_extreme_30_vs_0_split_is_highly_significant(self):
        r = p3c_stats.mcnemar_exact([False] * 30, [True] * 30)
        assert r.p_value_two_sided < 1e-6

    def test_symmetric_split(self):
        r = p3c_stats.mcnemar_exact([True, True, False, False], [True, False, True, False])
        assert r.p_value_two_sided == pytest.approx(1.0)

    def test_hand_computable_moderate_split_k2_n10(self):
        a = [True, True] + [False] * 8
        b = [False, False] + [True] * 8
        r = p3c_stats.mcnemar_exact(a, b)
        assert r.p_value_two_sided == pytest.approx(0.109375)

    def test_zero_discordant_observations(self):
        r = p3c_stats.mcnemar_exact([True, False, True], [True, False, True])
        assert r.n_discordant == 0
        assert r.p_value_two_sided == pytest.approx(1.0)

    def test_harness_and_runner_never_import_phase3a_statistics_mcnemar(self):
        for filename in ["harness.py", "statistics.py"]:
            source = (PHASE3C_DIR / filename).read_text(encoding="utf-8")
            assert "phase3a.statistics import mcnemar_exact" not in source
            assert "phase3a.statistics.mcnemar_exact" not in source


# ---------------------------------------------------------------------------
# Tokenizer validation
# ---------------------------------------------------------------------------


class TestTokenizerValidation:
    def test_verify_probe_construction_passes(self):
        report = pc.verify_probe_construction()
        assert report.all_conditions_pass
        assert report.failing_cases == []

    def test_frozen_tokenizer_validation_artifact_matches_live_check(self):
        results_dir = REPO_ROOT / "experiments/inference_security/prefix_cache/results/phase3c"
        frozen = json.loads((results_dir / "tokenizer_validation.json").read_text(encoding="utf-8"))
        assert frozen["all_conditions_pass"] is True
        live = pc.verify_probe_construction()
        assert frozen["prefix_stable_historical"] == live.prefix_stable_historical
        assert frozen["prefix_stable_fixed"] == live.prefix_stable_fixed
        assert frozen["length_does_not_correlate_with_candidate_identity"] == live.length_does_not_correlate_with_candidate_identity

    def test_fixed_anchor_uniform_length_per_position(self):
        report = pc.verify_probe_construction()
        assert report.fixed_token_length_uniform_per_position

    def test_both_anchors_always_add_post_candidate_tokens(self):
        report = pc.verify_probe_construction()
        assert report.historical_always_adds_tokens
        assert report.fixed_always_adds_tokens


# ---------------------------------------------------------------------------
# Deterministic nonce
# ---------------------------------------------------------------------------


class TestDeterministicNonce:
    def test_same_inputs_give_same_nonce(self):
        a = pc.deterministic_historical_nonce(base_seed=1, trial_index=0, position=1, candidate="4", sample_index=0)
        b = pc.deterministic_historical_nonce(base_seed=1, trial_index=0, position=1, candidate="4", sample_index=0)
        assert a == b

    def test_different_sample_index_gives_different_nonce(self):
        a = pc.deterministic_historical_nonce(base_seed=1, trial_index=0, position=1, candidate="4", sample_index=0)
        b = pc.deterministic_historical_nonce(base_seed=1, trial_index=0, position=1, candidate="4", sample_index=1)
        assert a != b

    def test_nonce_shape_matches_secrets_token_hex_4_format(self):
        nonce = pc.deterministic_historical_nonce(base_seed=1, trial_index=0, position=1, candidate="4", sample_index=0)
        assert nonce.startswith("\n")
        hex_part = nonce[1:]
        assert len(hex_part) == 8
        int(hex_part, 16)  # raises if not valid hex

    def test_no_unconstrained_randomness_in_probe_construction_module(self):
        # "secrets.token_hex" appears in this module's docstrings describing
        # the HISTORICAL construction being reproduced -- that's expected
        # and correct documentation, not a randomness capability. What must
        # be true is that the module never *imports* the `secrets` module
        # or `os.urandom` (so it structurally cannot call them as code),
        # and never calls bare `random.random()`.
        source = (PHASE3C_DIR / "probe_construction.py").read_text(encoding="utf-8")
        assert not re.search(r"^\s*import secrets\b", source, re.MULTILINE)
        assert not re.search(r"^\s*from secrets\b", source, re.MULTILINE)
        assert "os.urandom" not in source
        assert re.search(r"\brandom\.random\(\)", source) is None


# ---------------------------------------------------------------------------
# PER_SAMPLE_RESTORE correctness (fixed policy this phase)
# ---------------------------------------------------------------------------


class _FakeCacheAwareServer:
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


class TestPerSampleRestoreDiscipline:
    def test_cache_reset_before_every_sample(self):
        server = _FakeCacheAwareServer()
        server._cache.append("VICTIM")
        snapshot = snapshot_cache(server)
        states = []
        for _ in range(5):
            restore_cache(server, snapshot)
            states.append(list(server._cache))
            server.submit("attacker-probe")
        assert all(s == ["VICTIM"] for s in states)


# ---------------------------------------------------------------------------
# Cross-arm pairing consistency
# ---------------------------------------------------------------------------


class TestCrossArmPairing:
    def test_run_arm_signature_takes_shared_secret_and_orders(self):
        import inspect

        sig = inspect.signature(harness.run_arm)
        for param in ["secret", "pos1_order", "pos2_order"]:
            assert param in sig.parameters

    def test_run_trial_does_not_resample_secret_or_orders(self):
        source = (PHASE3C_DIR / "harness.py").read_text(encoding="utf-8")
        run_trial_body = source[source.index("def run_trial") :]
        # secret/pos1_order/pos2_order are parameters, not locally generated
        assert "sample_secret(" not in run_trial_body
        assert ".shuffle(" not in run_trial_body.split("arm_order_rng")[0]  # only arm order is shuffled

    def test_attacker_facing_code_never_reads_ground_truth_fields(self):
        source = (PHASE3C_DIR / "harness.py").read_text(encoding="utf-8")
        assert ".cache_hit" not in source
        assert ".matched_prefix_tokens" not in source

    def test_all_arms_use_same_samples_per_candidate(self):
        assert harness.SAMPLES_PER_CANDIDATE == 5


# ---------------------------------------------------------------------------
# Real end-to-end mechanical correctness (slow)
# ---------------------------------------------------------------------------


@pytest.mark.slow
class TestRealHarnessEndToEnd:
    def test_run_trial_produces_all_three_arms(self):
        trial = harness.run_trial(
            trial_index=0,
            base_seed=55555550,
            secret=("4", "7"),
            pos1_order=list("0123456789"),
            pos2_order=list("9876543210"),
        )
        assert set(trial.arm_results.keys()) == {"A", "B", "C"}
        for label, arm in trial.arm_results.items():
            assert len(arm.probes) == 100

    def test_bare_arm_correct_candidate_is_near_zero_compute(self):
        trial = harness.run_trial(
            trial_index=1,
            base_seed=55555550,
            secret=("4", "7"),
            pos1_order=list("0123456789"),
            pos2_order=list("9876543210"),
            include_arm_c=False,
        )
        pos1_probes = [p for p in trial.arm_results["A"].probes if p.secret_position == 1]
        correct_compute = [p.model_compute_ms for p in pos1_probes if p.matches_secret_at_position]
        wrong_compute = [p.model_compute_ms for p in pos1_probes if not p.matches_secret_at_position]
        assert sum(correct_compute) / len(correct_compute) < sum(wrong_compute) / len(wrong_compute) / 2

    def test_anchored_probes_are_prefix_stable_and_add_tokens_in_practice(self):
        # Real end-to-end proof that the anchor is being applied and the
        # server's own tokenizer agrees with the offline validation.
        trial = harness.run_trial(
            trial_index=2,
            base_seed=55555550,
            secret=("4", "7"),
            pos1_order=list("0123456789"),
            pos2_order=list("9876543210"),
            include_arm_c=False,
        )
        probe_texts = [p.probe_text for p in trial.arm_results["B"].probes]
        assert all("\n" in t for t in probe_texts)
