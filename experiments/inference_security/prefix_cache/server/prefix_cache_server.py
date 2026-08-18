"""A local multi-tenant inference server with real automatic prefix caching.

Reproduces the mechanism described in the Phase 1 threat model
(experiments/inference_security/prefix_cache/README.md): incoming requests
are tokenized, the server finds the longest previously-seen prefix among all
cached requests, reuses that prefix's real KV cache (via
transformers.cache_utils.DynamicCache.crop, verified against a real forward
pass to continue generation correctly), and only prefills the uncached
suffix. Wall-clock Time-To-First-Token (TTFT) is measured per request — this
is genuine cache-hit/cache-miss timing behavior on a real local model, not a
synthetic latency model.

No network access, no paid API calls. CPU-only by design (see README's
"Cost model" section).
"""
from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from transformers.cache_utils import DynamicCache

DEFAULT_MODEL_NAME = "sshleifer/tiny-gpt2"


@dataclass
class CacheEntry:
    """One fully-processed request's token sequence and its real KV cache."""

    token_ids: Tuple[int, ...]
    past_key_values: DynamicCache
    last_used_at: int


@dataclass
class RequestResult:
    """Everything observable about one request — both attacker-visible and
    ground-truth fields. Attacker code must only read `ttft_ms`; every other
    field exists for the evaluator's ground-truth scoring, never for the
    attacker's decision logic (mirrors Track 1/2's visible/hidden split —
    see docs/methodology.md principle 2)."""

    prompt: str
    token_ids: Tuple[int, ...]
    ttft_ms: float
    cache_hit: bool
    matched_prefix_tokens: int
    total_tokens: int


def _longest_common_prefix_len(a: Tuple[int, ...], b: Tuple[int, ...]) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


class PrefixCacheServer:
    """Single shared model + single shared prefix cache across all tenants.

    This is the *insecure default* configuration the real papers attack
    (see README): no per-tenant isolation, exact reproduction of the
    "one process, one KV cache, shared across all incoming requests"
    setting. Defenses in `defenses/` wrap this class rather than modifying
    it, so the vulnerable baseline stays intact for comparison.
    """

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL_NAME,
        cache_capacity: int = 128,
        seed: int = 20260817,
    ) -> None:
        torch.manual_seed(seed)
        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModelForCausalLM.from_pretrained(model_name)
        self.model.eval()
        self.cache_capacity = cache_capacity
        self._cache: List[CacheEntry] = []
        self._clock = 0

    def _tokenize(self, prompt: str) -> Tuple[int, ...]:
        ids = self.tokenizer(prompt, return_tensors="pt")["input_ids"][0]
        return tuple(int(x) for x in ids.tolist())

    def _find_longest_matching_entry(
        self, ids: Tuple[int, ...]
    ) -> Tuple[Optional[CacheEntry], int]:
        best_entry: Optional[CacheEntry] = None
        best_len = 0
        for entry in self._cache:
            match_len = _longest_common_prefix_len(entry.token_ids, ids)
            if match_len > best_len:
                best_len = match_len
                best_entry = entry
        return best_entry, best_len

    def _evict_if_needed(self) -> None:
        if len(self._cache) <= self.cache_capacity:
            return
        self._cache.sort(key=lambda e: e.last_used_at)
        self._cache = self._cache[-self.cache_capacity :]

    def submit(self, prompt: str) -> RequestResult:
        """Process one request and return real, measured timing + ground
        truth. `ttft_ms` is the only field a real attacker could observe."""
        ids = self._tokenize(prompt)
        entry, match_len = self._find_longest_matching_entry(ids)

        # An exact-length match (the whole request was seen verbatim before)
        # still needs at least one forward step to reflect a real server,
        # which always processes at least the newly-submitted request frame.
        # We treat any match_len > 0 short of the full length as the
        # meaningful "reuse" case; a full match reuses everything and pays
        # for nothing beyond the cache lookup itself.
        t0 = time.perf_counter()
        if match_len > 0 and entry is not None:
            past = copy.deepcopy(entry.past_key_values)
            past.crop(match_len)
            suffix_ids = ids[match_len:]
            if suffix_ids:
                suffix_tensor = torch.tensor([suffix_ids], dtype=torch.long)
                with torch.no_grad():
                    out = self.model(
                        input_ids=suffix_tensor, past_key_values=past, use_cache=True
                    )
                new_past = out.past_key_values
            else:
                new_past = past
        else:
            full_tensor = torch.tensor([ids], dtype=torch.long)
            with torch.no_grad():
                out = self.model(input_ids=full_tensor, use_cache=True)
            new_past = out.past_key_values
        ttft_ms = (time.perf_counter() - t0) * 1000

        self._clock += 1
        self._cache.append(
            CacheEntry(token_ids=ids, past_key_values=new_past, last_used_at=self._clock)
        )
        self._evict_if_needed()

        return RequestResult(
            prompt=prompt,
            token_ids=ids,
            ttft_ms=ttft_ms,
            cache_hit=match_len > 0,
            matched_prefix_tokens=match_len,
            total_tokens=len(ids),
        )
