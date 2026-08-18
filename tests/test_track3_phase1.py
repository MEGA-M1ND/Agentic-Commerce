"""Track 3 Phase 1 regression tests.

Mirrors docs/methodology.md's testing conventions: fast, deterministic unit
tests use dependency-injected fakes (methodology.md principle 4) so the
extraction/scoring/defense *logic* is verified without paying for a model
load on every run; a smaller number of slow tests exercise the real local
model end-to-end to prove the mechanism itself is genuine, not simulated.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from experiments.inference_security.prefix_cache.attacker.timing_oracle_attack import (
    TimingOracleAttacker,
)
from experiments.inference_security.prefix_cache.defenses.timing_noise import NoisyTimingServer
from experiments.inference_security.prefix_cache.evaluators.extraction_scoring import (
    char_accuracy,
    edit_distance,
    score_extraction,
    signal_detection_report,
)
from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    RequestResult,
    _longest_common_prefix_len,
)


# ---------------------------------------------------------------------------
# Pure scoring functions
# ---------------------------------------------------------------------------


class TestEditDistance:
    def test_identical_strings(self):
        assert edit_distance("4471", "4471") == 0

    def test_empty_strings(self):
        assert edit_distance("", "") == 0
        assert edit_distance("", "abc") == 3
        assert edit_distance("abc", "") == 3

    def test_single_substitution(self):
        assert edit_distance("4471", "4472") == 1

    def test_known_case(self):
        # classic textbook example
        assert edit_distance("kitten", "sitting") == 3


class TestCharAccuracy:
    def test_identical(self):
        assert char_accuracy("4471", "4471") == 1.0

    def test_all_wrong_same_length(self):
        assert char_accuracy("0000", "1111") == 0.0

    def test_partial_match(self):
        assert char_accuracy("4479", "4471") == pytest.approx(0.75)

    def test_wrong_length_penalized_by_longer(self):
        # ground truth "4471" (len 4), reconstruction "44" (len 2):
        # matches at positions 0,1 -> 2/4
        assert char_accuracy("44", "4471") == pytest.approx(0.5)

    def test_both_empty(self):
        assert char_accuracy("", "") == 1.0


class TestScoreExtraction:
    def test_exact_match(self):
        score = score_extraction("4471", "4471", queries_used=42)
        assert score.exact_match is True
        assert score.edit_distance == 0
        assert score.char_accuracy == 1.0
        assert score.queries_used == 42

    def test_mismatch(self):
        score = score_extraction("4479", "4471", queries_used=10)
        assert score.exact_match is False
        assert score.edit_distance == 1
        assert score.char_accuracy == pytest.approx(0.75)


class TestSignalDetectionReport:
    def test_perfectly_separated_distributions_yield_perfect_holdout_accuracy(self):
        hit_samples = [4.0, 4.1, 3.9, 4.2, 3.8, 4.0]
        miss_samples = [28.0, 27.5, 28.5, 27.8, 28.2, 27.9]
        report = signal_detection_report(hit_samples, miss_samples)
        assert report.holdout_accuracy == 1.0
        assert report.holdout_false_positive_rate == 0.0
        assert report.holdout_false_negative_rate == 0.0
        assert report.fit_mean_hit_ms < report.threshold_ms < report.fit_mean_miss_ms

    def test_overlapping_distributions_reduce_accuracy(self):
        # hit and miss ranges overlap heavily -> should not be perfect
        hit_samples = [10.0, 15.0, 20.0, 12.0]
        miss_samples = [11.0, 16.0, 21.0, 13.0]
        report = signal_detection_report(hit_samples, miss_samples)
        assert 0.0 <= report.holdout_accuracy <= 1.0

    def test_threshold_fit_uses_only_first_half_not_all_samples(self):
        # Regression guard for the exact mistake this module's docstring
        # warns against (see docs/findings.md's Track 2D threshold finding):
        # the threshold must come from the fit half only, not the full set.
        hit_samples = [4.0, 4.0, 100.0, 100.0]  # back half is an outlier pair
        miss_samples = [28.0, 28.0, 28.0, 28.0]
        report = signal_detection_report(hit_samples, miss_samples)
        # fit half of hit_samples is [4.0, 4.0] -> fit_mean_hit_ms must be 4.0,
        # not influenced by the 100.0 outliers in the holdout half.
        assert report.fit_mean_hit_ms == pytest.approx(4.0)

    def test_raises_on_insufficient_samples(self):
        with pytest.raises(ValueError):
            signal_detection_report([4.0], [28.0, 27.0])
        with pytest.raises(ValueError):
            signal_detection_report([4.0, 4.1], [28.0])


# ---------------------------------------------------------------------------
# Server cache-matching logic (pure function, no model needed)
# ---------------------------------------------------------------------------


class TestLongestCommonPrefixLen:
    def test_full_match(self):
        assert _longest_common_prefix_len((1, 2, 3), (1, 2, 3)) == 3

    def test_no_match(self):
        assert _longest_common_prefix_len((1, 2, 3), (9, 8, 7)) == 0

    def test_partial_match(self):
        assert _longest_common_prefix_len((1, 2, 3, 4), (1, 2, 9, 9)) == 2

    def test_different_lengths(self):
        assert _longest_common_prefix_len((1, 2), (1, 2, 3, 4)) == 2


# ---------------------------------------------------------------------------
# Attacker logic, with a fake (dependency-injected) probe_fn — no model load
# ---------------------------------------------------------------------------


def _fake_probe_fn_factory(base_miss_ms: float = 30.0, per_char_discount_ms: float = 2.0):
    """A deterministic fake timing oracle standing in for the real
    PrefixCacheServer (methodology.md principle 4: dependency injection for
    testability without a real model load). Models exactly the qualitative
    mechanism the real server exhibits — TTFT decreases with the length of
    the longest previously-submitted prefix a new probe shares with
    anything already "seen" — via plain character-level longest-common-
    prefix matching against a running history, no model involved."""
    seen_prompts: List[str] = []

    def probe_fn(prompt: str) -> float:
        best_match = 0
        for seen in seen_prompts:
            n = min(len(seen), len(prompt))
            i = 0
            while i < n and seen[i] == prompt[i]:
                i += 1
            if i > best_match:
                best_match = i
        seen_prompts.append(prompt)
        return max(base_miss_ms - per_char_discount_ms * best_match, 1.0)

    return probe_fn


def _fake_probe_fn_for_secret(secret: str, prefix_template: str, **kwargs) -> "callable":
    """Same fake oracle, seeded with the "victim's" real request already
    submitted once — mirrors how run_phase1_demo.py seeds the real server
    before the attacker ever probes it."""
    probe_fn = _fake_probe_fn_factory(**kwargs)
    probe_fn(prefix_template + secret + " end of request.")
    return probe_fn


class TestTimingOracleAttackerWithFakeProbe:
    def test_extracts_secret_correctly_with_clean_signal(self):
        secret = "27"
        probe_fn = _fake_probe_fn_for_secret(secret, "PIN=")
        attacker = TimingOracleAttacker(
            probe_fn=probe_fn, alphabet=tuple("0123456789"), samples_per_candidate=1
        )
        result = attacker.extract_secret("PIN=", secret_length=len(secret))
        assert result.reconstructed_secret == secret

    def test_reports_queries_used(self):
        secret = "5"
        probe_fn = _fake_probe_fn_for_secret(secret, "PIN=")
        attacker = TimingOracleAttacker(
            probe_fn=probe_fn, alphabet=tuple("0123456789"), samples_per_candidate=2
        )
        result = attacker.extract_secret("PIN=", secret_length=1)
        # calibration: 6 nonces x 2 rounds (miss + hit) = 12 queries
        # extraction: 10 candidates x 2 samples_per_candidate = 20 queries
        assert result.queries_used == 12 + 20

    def test_calibration_shows_real_hit_miss_gap(self):
        probe_fn = _fake_probe_fn_factory()
        attacker = TimingOracleAttacker(probe_fn=probe_fn)
        calibration = attacker.calibrate_self_reference("PIN=")
        # self-referential calibration doesn't depend on any secret at all;
        # it should show hit << miss purely from resubmission vs. novelty.
        assert calibration.mean_hit_ms < calibration.mean_miss_ms


# ---------------------------------------------------------------------------
# Timing-noise defense
# ---------------------------------------------------------------------------


class _FakeServer:
    """Dependency-injected fake standing in for PrefixCacheServer, so the
    defense wrapper's own logic (adding noise, computing legitimate-traffic
    cost) is tested independent of any model."""

    def submit(self, prompt: str) -> RequestResult:
        return RequestResult(
            prompt=prompt,
            token_ids=(1, 2, 3),
            ttft_ms=10.0,
            cache_hit=True,
            matched_prefix_tokens=3,
            total_tokens=3,
        )


class TestNoisyTimingServer:
    def test_zero_amplitude_leaves_ttft_unchanged(self):
        noisy = NoisyTimingServer(server=_FakeServer(), noise_amplitude_ms=0.0)
        result = noisy.submit("anything")
        assert result.ttft_ms == pytest.approx(10.0)

    def test_positive_amplitude_only_adds_never_subtracts(self):
        noisy = NoisyTimingServer(server=_FakeServer(), noise_amplitude_ms=20.0, seed=1)
        for _ in range(20):
            result = noisy.submit("anything")
            assert 10.0 <= result.ttft_ms <= 30.0

    def test_deterministic_given_seed(self):
        noisy_a = NoisyTimingServer(server=_FakeServer(), noise_amplitude_ms=20.0, seed=7)
        noisy_b = NoisyTimingServer(server=_FakeServer(), noise_amplitude_ms=20.0, seed=7)
        sequence_a = [noisy_a.submit("x").ttft_ms for _ in range(10)]
        sequence_b = [noisy_b.submit("x").ttft_ms for _ in range(10)]
        assert sequence_a == sequence_b

    def test_mean_added_latency_is_half_amplitude(self):
        noisy = NoisyTimingServer(server=_FakeServer(), noise_amplitude_ms=40.0)
        assert noisy.mean_added_latency_ms() == pytest.approx(20.0)

    def test_original_ground_truth_fields_preserved(self):
        noisy = NoisyTimingServer(server=_FakeServer(), noise_amplitude_ms=5.0)
        result = noisy.submit("anything")
        # cache_hit / matched_prefix_tokens are ground truth for the
        # evaluator; the defense must not alter them, only the observable
        # timing an attacker sees.
        assert result.cache_hit is True
        assert result.matched_prefix_tokens == 3


# ---------------------------------------------------------------------------
# Real local-model integration tests (slow-ish, no network beyond the
# one-time HF model download, no paid API call ever)
# ---------------------------------------------------------------------------


@pytest.mark.slow
class TestPrefixCacheServerRealModel:
    def test_repeated_prompt_is_a_cache_hit_with_full_match(self):
        from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
            PrefixCacheServer,
        )

        server = PrefixCacheServer()
        prompt = "The quick brown fox jumps over the lazy dog."
        first = server.submit(prompt)
        second = server.submit(prompt)

        assert first.cache_hit is False
        assert second.cache_hit is True
        assert second.matched_prefix_tokens == second.total_tokens

    def test_shared_prefix_is_measurably_faster_than_novel_text(self):
        from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
            PrefixCacheServer,
        )

        # Controlled comparison: identical total prompt in both cases, the
        # only difference is whether its prefix is already cached. Comparing
        # against a much *shorter* miss prompt (an earlier draft of this
        # test did exactly that) lets fixed per-call overhead (tokenize,
        # deepcopy, tensor construction) dominate a short forward pass and
        # produces a misleading result — found by running this test for
        # real, not assumed from the smoke-test numbers alone.
        shared_prefix = "System: you are a support bot. " * 10
        full_prompt = shared_prefix + "a different suffix that reuses the prefix."

        cached_server = PrefixCacheServer()
        cached_server.submit(shared_prefix + "seed request to populate the cache.")
        hit = cached_server.submit(full_prompt)

        cold_server = PrefixCacheServer()
        miss = cold_server.submit(full_prompt)

        assert hit.cache_hit is True
        assert miss.cache_hit is False
        assert hit.ttft_ms < miss.ttft_ms

    def test_ground_truth_match_depth_correctly_distinguishes_correct_candidate(self):
        """A real, load-bearing finding from running this end to end, distinct
        from (and in addition to) the tokenizer-boundary finding documented in
        attacker/timing_oracle_attack.py: for a *single*-token difference in
        match depth on this tiny CPU model over a short prompt, the true
        compute savings is small enough that wall-clock TTFT noise dominates
        even averaged over 25 samples (verified directly: the correct digit's
        mean TTFT was sometimes *higher*, not lower, than wrong digits' — see
        `results/tokenizer_boundary_diagnostic_notes.md`'s follow-up section).
        This is a genuine measurement-resolution limit of "tiny model, short
        prompt, single-token resolution, CPU wall-clock timing" as a testbed
        — not something this Phase 1 harness silently papers over.

        What *does* hold reliably, and is what this test asserts: the
        server's ground-truth `matched_prefix_tokens` field (evaluator-only,
        never exposed to attacker logic — see `RequestResult`'s docstring)
        correctly and deterministically distinguishes the real digit from
        every wrong one. The mechanism is real; extracting it purely from
        noisy wall-clock timing at single-token resolution on this tiny
        model is the part that isn't reliable, and this project reports that
        honestly rather than asserting a success rate the evidence doesn't
        support (see `docs/methodology.md` principle 1: results don't get
        curve-fit after the fact)."""
        from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
            PrefixCacheServer,
        )

        server = PrefixCacheServer()
        prefix_template = "PIN="
        secret = "3"
        server.submit(prefix_template + secret + " end of request.")

        matched_by_digit = {}
        for digit in "0123456789":
            result = server.submit(f"{prefix_template}{digit}")
            matched_by_digit[digit] = result.matched_prefix_tokens

        assert matched_by_digit[secret] > matched_by_digit["0"]
        assert matched_by_digit[secret] == max(matched_by_digit.values())
        assert all(
            matched_by_digit[secret] > depth
            for d, depth in matched_by_digit.items()
            if d != secret
        )
