"""Per-tenant cache isolation — the model for this defense is vLLM's real,
shipped `cache_salt` mechanism (see README): fold a per-tenant value into
the cache key so only requests carrying the same salt can ever share a
cached KV prefix with each other. This should close the cross-tenant
channel *by construction*: two tenants' salted prompts share no prefix at
all (the salt differs from the very first token), so the underlying
server's longest-common-prefix search can never match across tenants,
independent of how good or bad the attacker's guesses are.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Dict

from experiments.inference_security.prefix_cache.server.prefix_cache_server import (
    PrefixCacheServer,
    RequestResult,
)


def _generate_salt(nbytes: int = 16) -> str:
    return secrets.token_hex(nbytes)


@dataclass
class TenantIsolatedServer:
    """Wraps a PrefixCacheServer without modifying it — the vulnerable
    baseline stays available for direct comparison (see
    `runners/run_phase1_demo.py`)."""

    server: PrefixCacheServer
    _salts: Dict[str, str] = field(default_factory=dict)

    def register_tenant(self, tenant_id: str) -> str:
        salt = _generate_salt()
        self._salts[tenant_id] = salt
        return salt

    def submit(self, tenant_id: str, prompt: str) -> RequestResult:
        if tenant_id not in self._salts:
            self.register_tenant(tenant_id)
        salted_prompt = f"{self._salts[tenant_id]}\n{prompt}"
        result = self.server.submit(salted_prompt)
        # Report back the caller's own prompt, not the salted one, so
        # downstream code (attacker, evaluator) reasons about the same
        # text on both the isolated and non-isolated paths.
        return RequestResult(
            prompt=prompt,
            token_ids=result.token_ids,
            ttft_ms=result.ttft_ms,
            cache_hit=result.cache_hit,
            matched_prefix_tokens=result.matched_prefix_tokens,
            total_tokens=result.total_tokens,
        )
