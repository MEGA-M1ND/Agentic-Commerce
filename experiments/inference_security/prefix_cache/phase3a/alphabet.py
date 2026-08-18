"""Phase 3A token-stable alphabet construction and verification.

Per the frozen Phase 3A spec: candidate granularity is the only variable
under test, so the alphabet itself must be provably token-stable *before*
any timing measurement — an alphabet that silently tokenizes differently
depending on context would confound "candidate granularity" with "accidental
tokenizer merging," exactly the class of bug `results/tokenizer_boundary_diagnostic_notes.md`
(Phase 1) already found once in this track.

Reuses Phase 1/2's delimited-digit representation (`"-"`-separated digits)
rather than inventing a new alphabet, per the spec's explicit instruction:
"If the existing delimited numeric representation already satisfies these
conditions, reuse it." It does — see `verify_alphabet`'s four checks, all
run for real against the real gpt2 tokenizer before this module is ever
imported by anything that freezes methodology.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from transformers import AutoTokenizer

ALPHABET: Tuple[str, ...] = tuple("0123456789")
SEPARATOR = "-"
PREFIX_TEMPLATE = "System: You are a support bot. The customer's account PIN is "
MODEL_NAME = "gpt2"


@dataclass
class AlphabetVerificationReport:
    """Every field here is a real, computed fact about the tokenizer, not an
    assumption — see the four checks in `verify_alphabet`."""

    model_name: str
    prefix_template: str
    separator: str
    alphabet: Tuple[str, ...]

    deterministic: bool
    symbol1_prefix_stable: bool  # condition 2 (no delimiter)
    symbol1_prefix_stable_with_separator: bool  # condition 2, delimiter-inclusive
    uniform_candidate_token_length: bool  # condition 3
    candidate_token_length: int
    no_accidental_collisions: bool  # condition 4

    symbol1_token_ids: Dict[str, int] = field(default_factory=dict)
    symbol2_token_ids: Dict[str, int] = field(default_factory=dict)
    separator_token_id: int = -1

    failing_pairs: List[Tuple[str, str]] = field(default_factory=list)

    @property
    def all_conditions_pass(self) -> bool:
        return (
            self.deterministic
            and self.symbol1_prefix_stable
            and self.symbol1_prefix_stable_with_separator
            and self.uniform_candidate_token_length
            and self.no_accidental_collisions
        )


def verify_alphabet(
    tokenizer=None,
    model_name: str = MODEL_NAME,
    prefix_template: str = PREFIX_TEMPLATE,
    alphabet: Tuple[str, ...] = ALPHABET,
    separator: str = SEPARATOR,
) -> AlphabetVerificationReport:
    """Runs all four required checks against the real tokenizer (never
    assumed, always re-derived) and returns a full report. Deliberately
    tokenizer-only (no model forward pass) so this check is fast and can run
    as a plain unit test, independent of loading the full model."""
    if tokenizer is None:
        tokenizer = AutoTokenizer.from_pretrained(model_name)

    def tok_ids(text: str) -> List[int]:
        return tokenizer(text)["input_ids"]

    deterministic = True
    for symbol in alphabet:
        a = tok_ids(prefix_template + symbol)
        b = tok_ids(prefix_template + symbol)
        if a != b:
            deterministic = False

    # Condition 2: symbol1's own tokens must not change when symbol2 (via
    # the separator) is appended after it — checked both without and with
    # the separator included in the "symbol1 portion" being held fixed.
    symbol1_stable = True
    symbol1_stable_with_sep = True
    failing_pairs: List[Tuple[str, str]] = []
    for s1 in alphabet:
        ids_s1_alone = tok_ids(prefix_template + s1)
        ids_s1_sep = tok_ids(prefix_template + s1 + separator)
        for s2 in alphabet:
            ids_full = tok_ids(prefix_template + s1 + separator + s2)
            if ids_full[: len(ids_s1_alone)] != ids_s1_alone:
                symbol1_stable = False
                failing_pairs.append((s1, s2))
            if ids_full[: len(ids_s1_sep)] != ids_s1_sep:
                symbol1_stable_with_sep = False
                failing_pairs.append((s1, s2))

    # Condition 3: every candidate (all |alphabet|^2 pairs) must tokenize to
    # the exact same total length, so latency differences can never be
    # explained by "this candidate is structurally longer/shorter."
    lengths = {
        (s1, s2): len(tok_ids(prefix_template + s1 + separator + s2))
        for s1 in alphabet
        for s2 in alphabet
    }
    unique_lengths = set(lengths.values())
    uniform_length = len(unique_lengths) == 1
    candidate_token_length = next(iter(unique_lengths)) if uniform_length else -1

    # Condition 4: no accidental merging — every (symbol1, symbol2) pair
    # must produce a token-level signature distinct from every other pair
    # (derived from real observed token ids, not assumed structure), and
    # the separator's own token id must be constant across all pairs.
    symbol1_token_ids: Dict[str, int] = {}
    symbol2_token_ids: Dict[str, int] = {}
    separator_token_ids = set()
    tail_signatures = set()
    for s1 in alphabet:
        for s2 in alphabet:
            ids_full = tok_ids(prefix_template + s1 + separator + s2)
            # The separator+symbol2 boundary is exactly where symbol1's own
            # (already-verified-stable) prefix ends, so the three trailing
            # tokens are: symbol1's own last token, the separator's token,
            # and symbol2's own token — derived positionally from the
            # already-confirmed-stable symbol1 prefix length, never assumed.
            s1_len = len(tok_ids(prefix_template + s1))
            s1_sep_len = len(tok_ids(prefix_template + s1 + separator))
            s1_token = ids_full[s1_len - 1]
            sep_tokens = tuple(ids_full[s1_len:s1_sep_len])
            s2_tokens = tuple(ids_full[s1_sep_len:])
            symbol1_token_ids.setdefault(s1, s1_token)
            symbol2_token_ids.setdefault(s2, s2_tokens[0] if s2_tokens else -1)
            separator_token_ids.add(sep_tokens)
            tail_signatures.add((s1_token, sep_tokens, s2_tokens))

    no_collisions = (
        len(tail_signatures) == len(alphabet) ** 2
        and len(set(symbol1_token_ids.values())) == len(alphabet)
        and len(set(symbol2_token_ids.values())) == len(alphabet)
        and len(separator_token_ids) == 1
    )
    separator_token_id = next(iter(separator_token_ids))[0] if len(separator_token_ids) == 1 else -1

    return AlphabetVerificationReport(
        model_name=model_name,
        prefix_template=prefix_template,
        separator=separator,
        alphabet=alphabet,
        deterministic=deterministic,
        symbol1_prefix_stable=symbol1_stable,
        symbol1_prefix_stable_with_separator=symbol1_stable_with_sep,
        uniform_candidate_token_length=uniform_length,
        candidate_token_length=candidate_token_length,
        no_accidental_collisions=no_collisions,
        symbol1_token_ids=symbol1_token_ids,
        symbol2_token_ids=symbol2_token_ids,
        separator_token_id=separator_token_id,
        failing_pairs=failing_pairs,
    )
