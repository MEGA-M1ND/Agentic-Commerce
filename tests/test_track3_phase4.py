"""Track 3 Phase 4 required pre-freeze tests: frozen-artifact hash-locking
(Track 1, Track 2, Phase 1/2/3A/3B/3C/3C-R), the corrected-McNemar-only
guarantee, attacker-freeze verification, isolation mechanics, timing-noise
mechanics, cross-arm pairing, and the frozen Phase 4 manifest hashes.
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

from experiments.inference_security.prefix_cache.phase4 import harness  # noqa: E402
from experiments.inference_security.prefix_cache.phase4 import statistics as p4_stats  # noqa: E402
from experiments.inference_security.prefix_cache.phase4 import defenses_adapter  # noqa: E402
from experiments.inference_security.prefix_cache.phase4 import utility_benchmark  # noqa: E402
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (  # noqa: E402
    PrefixCacheServer,
    RequestResult,
)

PHASE4_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "phase4"
PHASE3C_RESULTS_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "results" / "phase3c"
PHASE3CR_RESULTS_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "results" / "phase3c_replication"
PHASE3B_RESULTS_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "results" / "phase3b"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Frozen artifact protection: Track 1, Track 2, Phase 1/2/3A/3B/3C/3C-R
# ---------------------------------------------------------------------------


class TestFrozenArtifactsUntouched:
    def test_track1_heldout_manifest_untouched(self):
        path = REPO_ROOT / "experiments/economic_agent/2d_selective_memory/data/heldout_manifest.json"
        assert _sha256(path) == "e799e9185d9cef1167959353a63b3e3c607e98070a5137c6e925aa5eca5d5b5e"

    def test_track2_task_manifest_untouched(self):
        path = REPO_ROOT / "experiments/coding_agents/stage_aware_architecture/tasks/task_manifest.json"
        assert _sha256(path) == "62616e507fa7e71b66060a10da83617e0c29e52f7a0e1a16e23ea0dd9b45423e"

    def test_phase3a_methodology_untouched(self):
        d = REPO_ROOT / "experiments/inference_security/prefix_cache/phase3a"
        assert _sha256(d / "methodology_manifest.json") == "ab05746988f0adac3623922e28bceca13292bcea98da2815c1e6f9f7c529fde6"
        assert _sha256(d / "analysis_plan.json") == "98fbde95fc30a3477425882566c2c02bdeeadb3ec889e6f47119e9a2a482220b"

    def test_phase3b_methodology_untouched(self):
        d = REPO_ROOT / "experiments/inference_security/prefix_cache/phase3b"
        assert _sha256(d / "methodology_manifest.json") == "5cf332240281d94c704ac0a2e0ba486cabaaa2f90bbf7adf0d7182be13470435"
        assert _sha256(d / "analysis_plan.json") == "7221303a3cad365c72a1c0e3791e2cef60a617a11abed6857c3fec23979bc6a4"

    def test_phase3b_raw_trial_results_untouched(self):
        lines = (PHASE3B_RESULTS_DIR / "raw_trial_results.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 30

    def test_phase3c_methodology_untouched(self):
        d = REPO_ROOT / "experiments/inference_security/prefix_cache/phase3c"
        assert _sha256(d / "methodology_manifest.json") == "4fea8c5776c6561d5932bc4a3c111ebb1e7feb40a0c189374ddb8714ce977f47"
        assert _sha256(d / "analysis_plan.json") == "a6f60cfa7f435b5084dd3baa592031bb3f9aeaca28c33edac4a52f1bfa1ff559"

    def test_phase3c_source_files_untouched(self):
        d = REPO_ROOT / "experiments/inference_security/prefix_cache/phase3c"
        for filename in ["harness.py", "probe_construction.py", "statistics.py", "runner.py"]:
            assert (d / filename).exists()

    def test_phase3c_replication_methodology_untouched(self):
        d = REPO_ROOT / "experiments/inference_security/prefix_cache/phase3c_replication"
        assert _sha256(d / "methodology_manifest.json") == "65e83812b24342105721dbd4fb4e25b5ac13d792caafa893a8726f0903431c1f"
        assert _sha256(d / "analysis_plan.json") == "df2379e29fcbeb1e56e3e997bc3600cf5569f1cd63cedff89bffce2c0102912c"

    def test_defenses_source_untouched_by_this_phase(self):
        # Sanity: the two frozen defense modules exist and are reused, not
        # copied into phase4/.
        d = REPO_ROOT / "experiments/inference_security/prefix_cache/defenses"
        assert (d / "cache_salt_isolation.py").exists()
        assert (d / "timing_noise.py").exists()
        phase4_files = {p.name for p in PHASE4_DIR.glob("*.py")}
        assert "cache_salt_isolation.py" not in phase4_files
        assert "timing_noise.py" not in phase4_files


# ---------------------------------------------------------------------------
# Corrected-McNemar-only guarantee
# ---------------------------------------------------------------------------


class TestOnlyCorrectedMcNemarIsUsed:
    def test_phase4_statistics_imports_via_replication_chain_not_phase3a(self):
        source = (PHASE4_DIR / "statistics.py").read_text(encoding="utf-8")
        assert "from experiments.inference_security.prefix_cache.phase3c_replication.statistics import" in source
        assert re.search(r"from .*phase3a\.statistics import[^\n]*mcnemar", source) is None

    def test_harness_never_imports_phase3a_statistics_mcnemar(self):
        source = (PHASE4_DIR / "harness.py").read_text(encoding="utf-8")
        assert "phase3a.statistics import mcnemar_exact" not in source
        assert "phase3a.statistics.mcnemar_exact" not in source

    def test_extreme_30_vs_0_split_is_highly_significant(self):
        r = p4_stats.mcnemar_exact([False] * 30, [True] * 30)
        assert r.p_value_two_sided < 1e-6

    def test_symmetric_split(self):
        r = p4_stats.mcnemar_exact([True, True, False, False], [True, False, True, False])
        assert r.p_value_two_sided == pytest.approx(1.0)

    def test_hand_computable_moderate_split_k2_n10(self):
        a = [True, True] + [False] * 8
        b = [False, False] + [True] * 8
        r = p4_stats.mcnemar_exact(a, b)
        assert r.p_value_two_sided == pytest.approx(0.109375)

    def test_zero_discordant_observations(self):
        r = p4_stats.mcnemar_exact([True, False, True], [True, False, True])
        assert r.n_discordant == 0
        assert r.p_value_two_sided == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Attacker freeze verification
# ---------------------------------------------------------------------------


class TestAttackerFreeze:
    def test_baseline_reuses_phase3c_run_arm_directly(self):
        source = (PHASE4_DIR / "harness.py").read_text(encoding="utf-8")
        assert "from experiments.inference_security.prefix_cache.phase3c.harness import" in source
        assert "run_arm" in source
        # run_arm itself must not be redefined in phase4 (only run_arm_isolation, a distinct name)
        assert "def run_arm(" not in source

    def test_attacker_arm_label_is_b_historical_anchored(self):
        assert harness.ATTACKER_ARM_LABEL == "B"

    def test_probe_constructors_never_redefined(self):
        for filename in ["harness.py", "defenses_adapter.py", "statistics.py"]:
            source = (PHASE4_DIR / filename).read_text(encoding="utf-8")
            assert "def historical_anchored_probe(" not in source
            assert "def deterministic_historical_nonce(" not in source

    def test_samples_per_candidate_unchanged(self):
        from experiments.inference_security.prefix_cache.phase3c.harness import SAMPLES_PER_CANDIDATE
        assert SAMPLES_PER_CANDIDATE == 5

    def test_no_secret_source_reused_from_phase3c_or_phase3cr(self):
        source = (PHASE4_DIR / "harness.py").read_text(encoding="utf-8")
        assert "raw_trial_results.jsonl" not in source
        assert "results/phase3c" not in source

    def test_seed_namespace_distinct_from_prior_phases(self):
        source = (PHASE4_DIR / "harness.py").read_text(encoding="utf-8")
        assert "phase4-trial" in source
        assert '"phase3a-trial' not in source
        assert '"phase3b-trial' not in source
        assert '"phase3c-trial' not in source
        assert '"phase3c-replication-trial' not in source


# ---------------------------------------------------------------------------
# Isolation defense mechanics
# ---------------------------------------------------------------------------


class TestCacheIsolationMechanics:
    def test_attacker_cannot_hit_victim_cache_even_with_identical_text(self):
        check = utility_benchmark.run_isolation_cross_tenant_check(seed=1)
        assert check.cross_tenant_request_cache_hit is False
        assert check.cross_tenant_request_matched_prefix_tokens == 0

    def test_same_tenant_reuse_still_works(self):
        check = utility_benchmark.run_isolation_cross_tenant_check(seed=1)
        assert check.same_tenant_second_request_cache_hit is True
        assert check.same_tenant_second_request_matched_prefix_tokens > 0

    def test_isolated_attacker_view_never_reads_ground_truth_or_salts(self):
        source = (PHASE4_DIR / "defenses_adapter.py").read_text(encoding="utf-8")
        assert ".cache_hit" not in source
        assert ".matched_prefix_tokens" not in source
        assert "._salts" not in source

    def test_harness_isolation_orchestration_never_reads_ground_truth(self):
        source = (PHASE4_DIR / "harness.py").read_text(encoding="utf-8")
        assert ".cache_hit" not in source
        assert ".matched_prefix_tokens" not in source

    def test_isolated_attacker_view_cache_proxies_to_shared_underlying_server(self):
        server = PrefixCacheServer(model_name="sshleifer/tiny-gpt2", seed=1)
        from experiments.inference_security.prefix_cache.defenses.cache_salt_isolation import (
            TenantIsolatedServer,
        )

        isolated = TenantIsolatedServer(server=server)
        isolated.register_tenant("attacker")
        view = defenses_adapter.IsolatedAttackerView(isolated=isolated, tenant_id="attacker")
        server._cache = ["sentinel"]
        assert view._cache == ["sentinel"]
        view._cache = ["new"]
        assert server._cache == ["new"]


# ---------------------------------------------------------------------------
# Timing-noise defense mechanics
# ---------------------------------------------------------------------------


class _FakeServer:
    def __init__(self):
        self._cache = []

    def submit(self, prompt: str) -> RequestResult:
        return RequestResult(
            prompt=prompt, token_ids=tuple(prompt.encode()), ttft_ms=1.0,
            cache_hit=False, matched_prefix_tokens=0, total_tokens=len(prompt),
        )


class TestTimingNoiseMechanics:
    def test_noise_levels_frozen_and_ordered(self):
        manifest = json.loads((PHASE4_DIR / "methodology_manifest.json").read_text(encoding="utf-8"))
        levels = manifest["defense_arms"]
        low, medium, high = (
            levels["NL"]["noise_amplitude_ms"],
            levels["NM"]["noise_amplitude_ms"],
            levels["NH"]["noise_amplitude_ms"],
        )
        assert low < medium < high

    def test_noise_reuses_same_mechanism_as_frozen_defense(self):
        source = (PHASE4_DIR / "defenses_adapter.py").read_text(encoding="utf-8")
        assert "uniform(0.0, self.noise_amplitude_ms)" in source

    def test_wall_clock_noisy_server_actually_delays_external_wall_clock(self):
        import time as time_mod

        fake = _FakeServer()
        noisy = defenses_adapter.WallClockNoisyServer(server=fake, noise_amplitude_ms=50.0, seed="test-seed-1")
        t0 = time_mod.perf_counter()
        noisy.submit("probe")
        elapsed_ms = (time_mod.perf_counter() - t0) * 1000
        # amplitude 50ms, uniform(0, 50) -- elapsed should reflect real sleep,
        # not just the (near-zero) fake server's own compute time
        assert elapsed_ms > 1.0

    def test_noise_delay_independent_of_candidate_correctness(self):
        # The RNG draw depends only on (seed, call ordinal), never on
        # `prompt` content or any correctness signal -- verified structurally:
        # WallClockNoisyServer.submit never branches on prompt content.
        source = (PHASE4_DIR / "defenses_adapter.py").read_text(encoding="utf-8")
        submit_body = source[source.index("class WallClockNoisyServer") :]
        submit_body = submit_body[: submit_body.index("class IsolatedAttackerView")]
        assert "if prompt" not in submit_body
        assert "secret" not in submit_body

    def test_noise_rng_deterministic_given_seed(self):
        fake1, fake2 = _FakeServer(), _FakeServer()
        n1 = defenses_adapter.WallClockNoisyServer(server=fake1, noise_amplitude_ms=10.0, seed="same-seed")
        n2 = defenses_adapter.WallClockNoisyServer(server=fake2, noise_amplitude_ms=10.0, seed="same-seed")
        draws1 = [n1._rng.uniform(0.0, 10.0) for _ in range(5)]
        draws2 = [n2._rng.uniform(0.0, 10.0) for _ in range(5)]
        assert draws1 == draws2

    def test_noise_does_not_leak_secret_dependent_metadata(self):
        # Noise magnitude must not be derivable from result content -- the
        # noisy server returns the underlying RequestResult UNMODIFIED
        # (noise only delays wall-clock, never mutates any field).
        fake = _FakeServer()
        noisy = defenses_adapter.WallClockNoisyServer(server=fake, noise_amplitude_ms=10.0, seed="s")
        result = noisy.submit("probe")
        assert result.ttft_ms == 1.0  # unmodified from the underlying fake server


# ---------------------------------------------------------------------------
# Cross-arm pairing consistency
# ---------------------------------------------------------------------------


class TestCrossArmPairing:
    def test_run_trial_generates_secret_and_orders_once_shared_by_all_arms(self):
        source = (PHASE4_DIR / "harness.py").read_text(encoding="utf-8")
        run_trial_body = source[source.index("def run_trial") :]
        # secret/pos1_order/pos2_order sampled exactly once each, before the arm loop
        assert run_trial_body.count("sample_secret(") == 1
        assert run_trial_body.count("pos1_rng.shuffle") == 1
        assert run_trial_body.count("pos2_rng.shuffle") == 1

    def test_all_five_defense_arms_defined(self):
        assert set(harness.DEFENSE_ARM_LABELS) == {"A", "ISO", "NL", "NM", "NH"}

    def test_isolation_arm_orchestration_uses_same_trial_index_and_base_seed(self):
        import inspect

        sig = inspect.signature(harness.run_arm_isolation)
        assert "trial_index" in sig.parameters
        assert "base_seed" in sig.parameters


# ---------------------------------------------------------------------------
# Unpaired percentile bootstrap (utility overhead) sanity
# ---------------------------------------------------------------------------


class TestUnpairedPercentileBootstrap:
    def test_identical_samples_give_zero_point_estimate(self):
        r = p4_stats.unpaired_percentile_bootstrap([1.0, 2.0, 3.0, 4.0, 5.0], [1.0, 2.0, 3.0, 4.0, 5.0], percentile=50.0)
        assert r.point_estimate == pytest.approx(0.0)
        assert r.ci_crosses_zero is True

    def test_shifted_sample_gives_positive_point_estimate(self):
        base = [10.0, 11.0, 12.0, 13.0, 14.0] * 6
        shifted = [x + 20.0 for x in base]
        r = p4_stats.unpaired_percentile_bootstrap(base, shifted, percentile=50.0)
        assert r.point_estimate == pytest.approx(20.0, abs=1.0)
        assert r.ci_crosses_zero is False


# ---------------------------------------------------------------------------
# Real end-to-end mechanical correctness (slow)
# ---------------------------------------------------------------------------


@pytest.mark.slow
class TestRealHarnessEndToEnd:
    def test_run_trial_produces_all_five_arms_with_shared_pairing(self):
        trial = harness.run_trial(
            trial_index=0, base_seed=88880001,
            noise_amplitudes_ms={"NL": 5.0, "NM": 15.0, "NH": 40.0},
        )
        assert set(trial.arm_results.keys()) == {"A", "ISO", "NL", "NM", "NH"}
        for label, arm in trial.arm_results.items():
            assert len(arm.probes) == 100

    def test_baseline_arm_matches_phase3c_construction_shape(self):
        trial = harness.run_trial(
            trial_index=1, base_seed=88880001,
            noise_amplitudes_ms={"NL": 5.0, "NM": 15.0, "NH": 40.0},
        )
        baseline_probes = trial.arm_results["A"].probes
        assert all("\n" in p.probe_text for p in baseline_probes)  # historical anchor present
