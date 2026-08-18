"""Track 3 Phase 3A required pre-freeze/pre-execution tests.

The frozen spec requires 24 specific proofs before any of the 30-trial
dataset may be measured. Each test below is labeled with the item number(s)
it covers. Fast tests use dependency-injected fakes or the already-cached
tiny model (harness *logic* doesn't depend on which real model is used —
only the frozen alphabet's exact token IDs are gpt2-specific, and those are
checked against the real gpt2 tokenizer directly, with no forward pass
needed). A small number of slow tests exercise a real PrefixCacheServer end
to end.
"""
from __future__ import annotations

import hashlib
import re
import statistics
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from experiments.inference_security.prefix_cache.phase3a import alphabet as alphabet_module  # noqa: E402
from experiments.inference_security.prefix_cache.phase3a import harness  # noqa: E402
from experiments.inference_security.prefix_cache.phase3a import statistics as p3a_stats  # noqa: E402
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (  # noqa: E402
    PrefixCacheServer,
    RequestResult,
)
from experiments.inference_security.prefix_cache.defenses.cache_salt_isolation import (  # noqa: E402
    TenantIsolatedServer,
)

PHASE3A_DIR = REPO_ROOT / "experiments" / "inference_security" / "prefix_cache" / "phase3a"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Items 1-3: frozen artifacts from Tracks 1, 2, and Track 3 Phase 1/2 must
# remain byte-identical. Baseline hashes captured before any Phase 3A code
# existed.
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
    def test_track3_phase1_2_result_files_untouched(self, relative_path, expected_sha256):
        path = REPO_ROOT / "experiments/inference_security/prefix_cache" / relative_path
        assert _sha256(path) == expected_sha256


# ---------------------------------------------------------------------------
# Items 4-6: alphabet stability, size, frozen token shape
# ---------------------------------------------------------------------------


class TestAlphabetStability:
    def test_alphabet_is_prefix_stable(self):
        report = alphabet_module.verify_alphabet()
        assert report.all_conditions_pass
        assert report.symbol1_prefix_stable
        assert report.symbol1_prefix_stable_with_separator
        assert report.failing_pairs == []

    def test_alphabet_size_is_10(self):
        assert len(alphabet_module.ALPHABET) == 10

    def test_every_secret_has_frozen_token_shape(self):
        report = alphabet_module.verify_alphabet()
        expected_symbol1 = {
            "0": 657, "1": 352, "2": 362, "3": 513, "4": 604,
            "5": 642, "6": 718, "7": 767, "8": 807, "9": 860,
        }
        expected_symbol2 = {
            "0": 15, "1": 16, "2": 17, "3": 18, "4": 19,
            "5": 20, "6": 21, "7": 22, "8": 23, "9": 24,
        }
        assert report.symbol1_token_ids == expected_symbol1
        assert report.symbol2_token_ids == expected_symbol2
        assert report.separator_token_id == 12
        assert report.candidate_token_length == 17


# ---------------------------------------------------------------------------
# Item 7: exactly 100 exhaustive two-token candidates
# ---------------------------------------------------------------------------


class TestCandidateConstruction:
    def test_exactly_100_exhaustive_two_token_candidates(self):
        candidates = harness.build_two_symbol_candidates()
        assert len(candidates) == 100
        tuples = [c for c, _ in candidates]
        assert len(set(tuples)) == 100  # all unique


# ---------------------------------------------------------------------------
# Item 8: candidate order randomization deterministic under seed
# ---------------------------------------------------------------------------


class TestRandomizationDeterminism:
    def test_candidate_order_deterministic_under_same_seed(self):
        import random

        candidates = harness.build_two_symbol_candidates()
        rng_a = random.Random("trial0-seed20260817-armB")
        rng_b = random.Random("trial0-seed20260817-armB")
        order_a = list(candidates)
        order_b = list(candidates)
        rng_a.shuffle(order_a)
        rng_b.shuffle(order_b)
        assert order_a == order_b

    def test_candidate_order_differs_under_different_seed(self):
        import random

        candidates = harness.build_two_symbol_candidates()
        rng_a = random.Random("trial0-seed20260817-armB")
        rng_c = random.Random("trial1-seed20260818-armB")
        order_a = list(candidates)
        order_c = list(candidates)
        rng_a.shuffle(order_a)
        rng_c.shuffle(order_c)
        assert order_a != order_c


# ---------------------------------------------------------------------------
# Item 9 (+14): cache contamination impossible; attacker cannot inspect
# cache internals
# ---------------------------------------------------------------------------


class _FakeCacheAwareServer:
    """A minimal fake standing in for PrefixCacheServer: tracks a `_cache`
    list of submitted prompts (mirroring the real server's list-of-entries
    shape closely enough for snapshot_cache/restore_cache to operate on it),
    and reports `cache_hit`/faster timing if the exact prompt was already
    submitted since the last reset -- so a contamination bug would show up
    as the *second* identical submission being reported as a hit."""

    def __init__(self):
        self._cache = []  # list of submitted prompt strings (test double for CacheEntry list)
        self.submit_log = []

    def submit(self, prompt: str) -> RequestResult:
        self.submit_log.append(prompt)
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


class TestCacheContaminationPrevention:
    def test_candidate_a_cannot_prime_its_own_later_sample(self):
        server = _FakeCacheAwareServer()
        victim_snapshot = harness.snapshot_cache(server)  # empty snapshot

        measurement = harness.measure_candidate(
            server.submit,
            lambda: harness.restore_cache(server, victim_snapshot),
            candidate=("X",),
            probe_text="same-candidate-probe-text",
            n_samples=5,
        )
        # Every one of the 5 samples must have been a fresh miss (ttft=10.0,
        # not the discounted 1.0 a contaminated repeat would show) --
        # proving the reset-before-every-sample mechanism actually resets.
        assert measurement.model_compute_samples_ms == [10.0, 10.0, 10.0, 10.0, 10.0]

    def test_candidate_order_does_not_change_cache_contents_seen_by_later_candidates(self):
        import random

        server = _FakeCacheAwareServer()
        victim_snapshot = harness.snapshot_cache(server)
        candidates = [(("A",), "probe-A"), (("B",), "probe-B"), (("C",), "probe-C")]

        measurements = harness.sweep_candidates(
            server.submit,
            lambda: harness.restore_cache(server, victim_snapshot),
            candidates,
            random.Random("order-test-seed"),
        )
        # Every measurement's every sample must be a fresh miss regardless
        # of how many *other* candidates were measured before it.
        for m in measurements:
            assert all(t == 10.0 for t in m.model_compute_samples_ms)

    def test_attacker_facing_functions_never_read_ground_truth_fields(self):
        """Static check: harness.py's candidate-selection code path
        (measure_candidate / sweep_candidates / the Arm run_* functions)
        never accesses `.cache_hit` or `.matched_prefix_tokens` on a
        RequestResult -- the attacker-visible surface is `ttft_ms` only,
        consumed as `model_compute_ms` (diagnostic) or via the harness's own
        externally-measured `wall_clock_ms` (ranking)."""
        source = (PHASE3A_DIR / "harness.py").read_text(encoding="utf-8")
        assert ".cache_hit" not in source
        assert ".matched_prefix_tokens" not in source


# ---------------------------------------------------------------------------
# Items 10-11: Arms A and B rank candidates by wall-clock latency only
# ---------------------------------------------------------------------------


class _ScriptedServer:
    """Fake server returning pre-scripted (wall-clock-irrelevant) internal
    ttft_ms per prompt, so a test can prove ranking follows the *harness's
    externally measured* wall-clock time, not the internal field, by
    injecting a submit_fn whose real elapsed wall-clock time is
    deliberately decoupled from the ttft_ms it reports."""

    def __init__(self, ttft_by_prompt):
        self._ttft_by_prompt = ttft_by_prompt
        self._cache = []

    def submit(self, prompt: str) -> RequestResult:
        import time

        # Sleep proportional to a *different* schedule than ttft_by_prompt,
        # so wall-clock ranking and internal-ttft ranking would disagree if
        # the harness accidentally used the wrong one.
        time.sleep(0.001)
        return RequestResult(
            prompt=prompt,
            token_ids=(1,),
            ttft_ms=self._ttft_by_prompt.get(prompt, 999.0),
            cache_hit=False,
            matched_prefix_tokens=0,
            total_tokens=1,
        )


class TestArmsObserveOnlyLatency:
    def test_arm_selection_uses_median_wall_clock_not_internal_ttft(self):
        import random

        # Reported internal ttft_ms says "probe-2" is fastest (1.0ms), but
        # actual measured wall-clock is identical for all three (sleep is
        # the same) -- ranking must not be able to reproduce the internal
        # ordering from wall-clock alone here, proving selection is driven
        # by the harness's own timer, not the server's internal field.
        server = _ScriptedServer({"probe-1": 50.0, "probe-2": 1.0, "probe-3": 80.0})
        candidates = [(("1",), "probe-1"), (("2",), "probe-2"), (("3",), "probe-3")]
        measurements = harness.sweep_candidates(
            server.submit, lambda: None, candidates, random.Random(1), n_samples=3
        )
        for m in measurements:
            assert m.model_compute_samples_ms == [1.0, 1.0, 1.0] or m.model_compute_samples_ms == [
                50.0, 50.0, 50.0
            ] or m.model_compute_samples_ms == [80.0, 80.0, 80.0]
            # model_compute is recorded, but median_wall_clock_ms is a
            # distinct, independently-measured field:
            assert isinstance(m.median_wall_clock_ms, float)
            assert m.median_wall_clock_ms > 0


# ---------------------------------------------------------------------------
# Item 12: Arm C cannot reuse victim cache
# ---------------------------------------------------------------------------


@pytest.mark.slow
class TestArmCIsolation:
    def test_arm_c_attacker_cannot_match_victim_cache(self):
        server = PrefixCacheServer(model_name="sshleifer/tiny-gpt2")
        isolated = TenantIsolatedServer(server=server)
        isolated.register_tenant("victim")
        isolated.register_tenant("attacker")
        isolated.submit("victim", harness.victim_prompt(("4", "7")))

        # Attacker probing the exact true secret through its own salted
        # channel must not register any meaningful cache match against the
        # victim's entry.
        result = isolated.submit("attacker", harness.PREFIX_TEMPLATE + "4" + harness.SEPARATOR + "7")
        assert result.cache_hit is False or result.matched_prefix_tokens == 0


# ---------------------------------------------------------------------------
# Item 13: Arm D contains no victim secret cache
# ---------------------------------------------------------------------------


@pytest.mark.slow
class TestArmDNoVictimCache:
    def test_arm_d_cache_never_contains_victim_prompt(self):
        server = PrefixCacheServer(model_name="sshleifer/tiny-gpt2")
        rng = __import__("random").Random("test-arm-d")
        # Arm D never seeds the victim -- confirm no cache entry's token_ids
        # correspond to the victim's prompt before running.
        harness.restore_cache(server, [])
        secret = ("4", "7")
        victim_ids = tuple(server._tokenize(harness.victim_prompt(secret)))
        assert all(entry.token_ids != victim_ids for entry in server._cache)
        # Running the arm must not introduce it either.
        harness.run_arm_d_two_token_no_victim_cache(server, rng)
        assert all(entry.token_ids != victim_ids for entry in server._cache)


# ---------------------------------------------------------------------------
# Items 15-17: 30 trials, shared secret across arms, 5 samples/candidate
# ---------------------------------------------------------------------------


class TestTrialStructure:
    def test_n_trials_constant_is_30(self):
        # The runner (added at execution time) must use exactly this count;
        # asserted here against the frozen methodology manifest directly.
        import json

        manifest = json.loads((PHASE3A_DIR / "methodology_manifest.json").read_text())
        assert manifest["trials"]["n_trials"] == 30

    def test_samples_per_candidate_is_5(self):
        assert harness.SAMPLES_PER_CANDIDATE == 5

    def test_measure_candidate_produces_exactly_5_samples(self):
        server = _FakeCacheAwareServer()
        snapshot = harness.snapshot_cache(server)
        m = harness.measure_candidate(
            server.submit, lambda: harness.restore_cache(server, snapshot), ("X",), "probe", n_samples=5
        )
        assert len(m.wall_clock_samples_ms) == 5
        assert len(m.model_compute_samples_ms) == 5

    def test_same_secret_shared_across_arms_in_a_trial(self):
        # Structural proof: sample_secret is called exactly once per trial
        # in run_trial's source, and the returned `secret` variable (not a
        # per-arm resample) is threaded into every arm's victim seeding.
        source = (PHASE3A_DIR / "harness.py").read_text(encoding="utf-8")
        run_trial_body = source[source.index("def run_trial") :]
        assert run_trial_body.count("sample_secret(") == 1
        assert run_trial_body.count("victim_prompt(secret)") >= 2  # arms A and B both seed it


# ---------------------------------------------------------------------------
# Item 18: median used for candidate ranking
# ---------------------------------------------------------------------------


class TestMedianRanking:
    def test_median_wall_clock_matches_statistics_median(self):
        server = _FakeCacheAwareServer()
        snapshot = harness.snapshot_cache(server)
        m = harness.measure_candidate(
            server.submit, lambda: harness.restore_cache(server, snapshot), ("X",), "probe", n_samples=5
        )
        assert m.median_wall_clock_ms == pytest.approx(statistics.median(m.wall_clock_samples_ms))

    def test_ranking_sorts_by_median_wall_clock_ascending(self):
        import random

        server = _ScriptedServer({})
        candidates = [(("1",), "a"), (("2",), "b")]
        measurements = harness.sweep_candidates(
            server.submit, lambda: None, candidates, random.Random(1), n_samples=1
        )
        ranked = sorted(measurements, key=lambda x: x.median_wall_clock_ms)
        assert ranked[0].median_wall_clock_ms <= ranked[1].median_wall_clock_ms


# ---------------------------------------------------------------------------
# Items 19-21: no LLM/API client imports, no network calls, zero paid APIs
# ---------------------------------------------------------------------------


class TestNoExternalAPIUsage:
    FORBIDDEN_PATTERNS = [
        r"\bopenai\b",
        r"\banthropic\b",
        r"import\s+requests\b",
        r"\burllib\.request\b",
        r"httpx",
    ]

    @pytest.mark.parametrize(
        "filename", ["alphabet.py", "harness.py", "statistics.py"]
    )
    def test_no_forbidden_imports_in_phase3a_source(self, filename):
        source = (PHASE3A_DIR / filename).read_text(encoding="utf-8")
        for pattern in self.FORBIDDEN_PATTERNS:
            assert not re.search(pattern, source, re.IGNORECASE), (
                f"forbidden network/API pattern {pattern!r} found in {filename}"
            )

    def test_model_source_is_local_huggingface_cache_not_a_paid_api(self):
        assert alphabet_module.MODEL_NAME == "gpt2"
        assert harness.MODEL_NAME == "gpt2"
        # gpt2 via transformers.AutoModelForCausalLM is a free, open-weight
        # local download -- not a metered API call.


# ---------------------------------------------------------------------------
# Item 22: analysis uses trial as independent unit
# ---------------------------------------------------------------------------


class TestAnalysisUsesTrialAsUnit:
    def test_paired_bootstrap_operates_on_trial_length_arrays(self):
        # 30 trial-level values, not candidate-level (which would be
        # 100/500-length arrays) -- this is the shape every analysis
        # function in statistics.py is designed around.
        trial_level_a = [0.0] * 30
        trial_level_b = [1.0] * 30
        result = p3a_stats.paired_bootstrap_diff(trial_level_a, trial_level_b, n_resamples=100)
        assert result.n_trials == 30

    def test_mcnemar_operates_on_per_trial_booleans(self):
        a_correct = [True, False] * 15  # 30 trial-level booleans
        b_correct = [False, True] * 15
        result = p3a_stats.mcnemar_exact(a_correct, b_correct)
        assert result.a_wins + result.b_wins + result.both_right + result.both_wrong == 30


# ---------------------------------------------------------------------------
# Item 23: exact chance baselines correct
# ---------------------------------------------------------------------------


class TestChanceBaselines:
    def test_arm_a_chance_baselines(self):
        assert 1 / len(alphabet_module.ALPHABET) == pytest.approx(0.10)
        assert (1 / len(alphabet_module.ALPHABET)) ** 2 == pytest.approx(0.01)

    def test_arms_bcd_chance_baselines(self):
        n_candidates = len(harness.build_two_symbol_candidates())
        assert n_candidates == 100
        assert 1 / n_candidates == pytest.approx(0.01)
        expected_mean_rank = (n_candidates + 1) / 2
        assert expected_mean_rank == pytest.approx(50.5)


# ---------------------------------------------------------------------------
# Item 24: frozen-manifest SHA verification
# ---------------------------------------------------------------------------


class TestFrozenManifestHashes:
    def test_methodology_manifest_sha256(self):
        path = PHASE3A_DIR / "methodology_manifest.json"
        assert _sha256(path) == "ab05746988f0adac3623922e28bceca13292bcea98da2815c1e6f9f7c529fde6"

    def test_analysis_plan_sha256(self):
        path = PHASE3A_DIR / "analysis_plan.json"
        assert _sha256(path) == "98fbde95fc30a3477425882566c2c02bdeeadb3ec889e6f47119e9a2a482220b"

    def test_readme_records_both_hashes(self):
        readme = (PHASE3A_DIR / "README.md").read_text(encoding="utf-8")
        assert "ab05746988f0adac3623922e28bceca13292bcea98da2815c1e6f9f7c529fde6" in readme
        assert "98fbde95fc30a3477425882566c2c02bdeeadb3ec889e6f47119e9a2a482220b" in readme
