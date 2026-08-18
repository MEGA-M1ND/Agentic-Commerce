"""Phase 3C probe construction: the sole independent variable this phase
studies. Three constructions, all built on top of the identical bare
candidate text (`PREFIX_TEMPLATE + [prior_chars +] symbol`) Phase 3A/3B
already used and verified token-stable:

- BARE: unchanged — reproduces Phase 3A/3B's Arm A exactly.
- HISTORICAL_ANCHOR: appends a trailing nonce reproducing the *shape* of
  Phase 1/2's real `TimingOracleAttacker._probe_mean` construction
  (`f"{prompt}\\n{secrets.token_hex(4)}"` — a newline then 8 lowercase hex
  characters), but derived *deterministically* from (base_seed, trial,
  position, candidate, sample_index) rather than real `secrets.token_hex`,
  per this phase's explicit no-unconstrained-randomness requirement. The
  real historical implementation's own randomness is not reproducible
  after the fact anyway; matching its *shape* (format, token-boundary
  behavior) is what "reproduce its probe-construction semantics" can mean
  for a frozen, rerunnable experiment.
- FIXED_ANCHOR: a constant, non-random trailing string — decomposes "does
  merely requiring post-candidate computation matter" from "does the
  *varying* nonce introduce its own timing noise," per the frozen spec's
  own rationale for this optional arm.

## Tokenizer validation (performed before freeze, real gpt2, see
## `results/phase3c/tokenizer_validation.json` for the persisted report)

All three constructions were verified, at both secret positions, against
every one of the 10 alphabet symbols:

1. The candidate's own tokens are unaffected by whichever suffix follows
   it (prefix-stability, the same property Phase 3A's alphabet.py already
   established for the bare case — re-verified here for the two anchored
   cases specifically).
2. Both anchor types always add at least one real post-candidate token
   (HISTORICAL_ANCHOR: 5-7 tokens depending on the nonce's hex content;
   FIXED_ANCHOR: always exactly 4) — directly removing Phase 3B's
   degenerate zero-additional-compute case for *every* candidate, correct
   or not.
3. HISTORICAL_ANCHOR's total probe length varies (20-24 tokens depending
   on position and nonce content) — **disclosed, not silently fixed**,
   exactly as the frozen spec requires: this variability comes from the
   nonce's own random hex content, not from anything related to whether
   the candidate is correct, so it cannot leak the answer, but it is real,
   uncontrolled measurement noise on top of the treatment being studied.
   FIXED_ANCHOR has zero such variance (constant total length per
   position) by construction, which is exactly why it exists as a
   separate arm rather than being the only anchored condition.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Tuple

from experiments.inference_security.prefix_cache.phase3a.alphabet import ALPHABET, SEPARATOR

# Matches the shape of secrets.token_hex(4) (4 bytes = 8 lowercase hex
# chars) that attacker/timing_oracle_attack.py::TimingOracleAttacker
# actually used -- format reproduced, randomness source is not (see this
# module's docstring for why that's the correct choice for a frozen,
# rerunnable experiment).
HISTORICAL_ANCHOR_BYTES = 4

FIXED_ANCHOR = "\n~END~"


def deterministic_historical_nonce(
    *, base_seed: int, trial_index: int, position: int, candidate: str, sample_index: int
) -> str:
    """Deterministic stand-in for `secrets.token_hex(4)`: same 8-hex-char
    shape, fully reproducible given the same five inputs -- rerunning this
    experiment (or any test) with the same base_seed produces byte-identical
    anchors, unlike the real historical implementation's true randomness."""
    seed_str = (
        f"phase3c-anchor-base{base_seed}-trial{trial_index}-pos{position}"
        f"-cand{candidate}-sample{sample_index}"
    )
    rng = random.Random(seed_str)
    return f"\n{rng.getrandbits(32):08x}"


def bare_probe(prefix_text: str, symbol: str, **_ignored) -> str:
    """Arm A: BARE_PER_SAMPLE. Identical to Phase 3A/3B's construction."""
    return prefix_text + symbol


def historical_anchored_probe(
    prefix_text: str,
    symbol: str,
    *,
    base_seed: int,
    trial_index: int,
    position: int,
    sample_index: int,
) -> str:
    """Arm B: HISTORICAL_ANCHORED_PER_SAMPLE."""
    nonce = deterministic_historical_nonce(
        base_seed=base_seed,
        trial_index=trial_index,
        position=position,
        candidate=symbol,
        sample_index=sample_index,
    )
    return prefix_text + symbol + nonce


def fixed_anchored_probe(prefix_text: str, symbol: str, **_ignored) -> str:
    """Arm C (optional): FIXED_ANCHOR_PER_SAMPLE."""
    return prefix_text + symbol + FIXED_ANCHOR


ProbeConstructor = Callable[..., str]

CONSTRUCTORS = {
    "A": bare_probe,
    "B": historical_anchored_probe,
    "C": fixed_anchored_probe,
}
CONSTRUCTOR_NAMES = {
    "A": "BARE_PER_SAMPLE",
    "B": "HISTORICAL_ANCHORED_PER_SAMPLE",
    "C": "FIXED_ANCHOR_PER_SAMPLE",
}


@dataclass
class TokenizerValidationReport:
    """Covers all 6 required pre-freeze checks (frozen spec's "Tokenizer
    validation" section) for both anchor constructions, at both secret
    positions, across the full alphabet. Tokenizer-only -- no model forward
    pass, no timing, safe to run repeatedly before freeze."""

    prefix_stable_historical: bool
    prefix_stable_fixed: bool
    historical_always_adds_tokens: bool
    fixed_always_adds_tokens: bool
    fixed_token_length_uniform_per_position: bool
    fixed_post_candidate_token_counts: Dict[int, int]  # position -> constant count
    historical_post_candidate_token_counts_range: Dict[int, Tuple[int, int]]  # position -> (min, max)
    length_does_not_correlate_with_candidate_identity: bool
    no_tokenization_collisions: bool
    failing_cases: List[str] = field(default_factory=list)

    @property
    def all_conditions_pass(self) -> bool:
        return (
            self.prefix_stable_historical
            and self.prefix_stable_fixed
            and self.historical_always_adds_tokens
            and self.fixed_always_adds_tokens
            and self.fixed_token_length_uniform_per_position
            and self.length_does_not_correlate_with_candidate_identity
            and self.no_tokenization_collisions
        )


def verify_probe_construction(
    tokenizer=None,
    base_seed: int = 88888880,
    model_name: str = "gpt2",
    samples_per_candidate_to_check: int = 5,
) -> TokenizerValidationReport:
    from transformers import AutoTokenizer

    if tokenizer is None:
        tokenizer = AutoTokenizer.from_pretrained(model_name)

    def tok_ids(text: str) -> List[int]:
        return tokenizer(text)["input_ids"]

    prefix_template = "System: You are a support bot. The customer's account PIN is "
    s1_for_position2 = "4"  # arbitrary fixed first symbol, only used to build a position-2 prefix
    prefixes = {1: prefix_template, 2: prefix_template + s1_for_position2 + SEPARATOR}

    prefix_stable_historical = True
    prefix_stable_fixed = True
    historical_adds = True
    fixed_adds = True
    failing: List[str] = []

    fixed_lengths: Dict[int, set] = {1: set(), 2: set()}
    fixed_post_counts: Dict[int, set] = {1: set(), 2: set()}
    historical_post_counts: Dict[int, set] = {1: set(), 2: set()}

    # length_does_not_correlate_with_candidate_identity: for each position,
    # collect (candidate -> set of observed anchored lengths across
    # samples) and confirm no candidate is *systematically* shorter/longer
    # than others in a way a length-only oracle could exploit -- checked by
    # confirming every candidate's observed length set overlaps with at
    # least one other candidate's (i.e. lengths aren't candidate-partitioned).
    historical_lengths_by_candidate: Dict[int, Dict[str, set]] = {1: {}, 2: {}}

    for position, prefix_text in prefixes.items():
        for symbol in ALPHABET:
            bare_ids = tok_ids(prefix_text + symbol)

            fixed_text = fixed_anchored_probe(prefix_text, symbol)
            fixed_ids = tok_ids(fixed_text)
            if fixed_ids[: len(bare_ids)] != bare_ids:
                prefix_stable_fixed = False
                failing.append(f"fixed anchor not prefix-stable at pos={position} symbol={symbol}")
            if len(fixed_ids) <= len(bare_ids):
                fixed_adds = False
                failing.append(f"fixed anchor added no tokens at pos={position} symbol={symbol}")
            fixed_lengths[position].add(len(fixed_ids))
            fixed_post_counts[position].add(len(fixed_ids) - len(bare_ids))

            historical_lengths_by_candidate[position].setdefault(symbol, set())
            for sample_index in range(samples_per_candidate_to_check):
                hist_text = historical_anchored_probe(
                    prefix_text,
                    symbol,
                    base_seed=base_seed,
                    trial_index=0,
                    position=position,
                    sample_index=sample_index,
                )
                hist_ids = tok_ids(hist_text)
                if hist_ids[: len(bare_ids)] != bare_ids:
                    prefix_stable_historical = False
                    failing.append(
                        f"historical anchor not prefix-stable at pos={position} symbol={symbol} sample={sample_index}"
                    )
                if len(hist_ids) <= len(bare_ids):
                    historical_adds = False
                    failing.append(
                        f"historical anchor added no tokens at pos={position} symbol={symbol} sample={sample_index}"
                    )
                historical_post_counts[position].add(len(hist_ids) - len(bare_ids))
                historical_lengths_by_candidate[position][symbol].add(len(hist_ids))

    # Correlation check: build, per position, a mapping candidate -> union
    # of its observed lengths; the construction is safe iff these sets
    # overlap across candidates (no candidate is uniquely identifiable by
    # length alone).
    correlation_safe = True
    for position, by_candidate in historical_lengths_by_candidate.items():
        for symbol, lengths in by_candidate.items():
            # unsafe only if this candidate's lengths are COMPLETELY
            # disjoint from every other candidate's lengths (i.e. length
            # alone would perfectly identify it)
            other_candidates_lengths = set().union(
                *[l for s, l in by_candidate.items() if s != symbol]
            )
            if lengths.isdisjoint(other_candidates_lengths):
                correlation_safe = False
                failing.append(
                    f"candidate {symbol!r} at position {position} has a length set fully disjoint "
                    "from every other candidate -- length alone could leak identity"
                )

    fixed_uniform = all(len(lens) == 1 for lens in fixed_lengths.values())

    # Collision check: no two distinct (position, symbol) bare-candidate
    # token sequences are identical (would make them indistinguishable
    # regardless of anchor).
    seen_bare_sequences = set()
    collisions = False
    for position, prefix_text in prefixes.items():
        for symbol in ALPHABET:
            key = tuple(tok_ids(prefix_text + symbol))
            if key in seen_bare_sequences:
                collisions = True
                failing.append(f"bare token-sequence collision at pos={position} symbol={symbol}")
            seen_bare_sequences.add(key)

    return TokenizerValidationReport(
        prefix_stable_historical=prefix_stable_historical,
        prefix_stable_fixed=prefix_stable_fixed,
        historical_always_adds_tokens=historical_adds,
        fixed_always_adds_tokens=fixed_adds,
        fixed_token_length_uniform_per_position=fixed_uniform,
        fixed_post_candidate_token_counts={p: next(iter(c)) for p, c in fixed_post_counts.items()},
        historical_post_candidate_token_counts_range={
            p: (min(c), max(c)) for p, c in historical_post_counts.items()
        },
        length_does_not_correlate_with_candidate_identity=correlation_safe,
        no_tokenization_collisions=not collisions,
        failing_cases=failing,
    )
