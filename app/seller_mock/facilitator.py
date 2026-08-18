"""Mock x402 facilitator: verifies and settles mock-scheme payment authorizations.

Mirrors the real facilitator's two-step verify/settle split (see
docs/protocol-notes.md) but runs in-process instead of as a separate HTTP
service, and settles against an in-memory ledger instead of a blockchain.
Nonce tracking is process-lifetime only (a real facilitator/chain persists this).
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

from app.payments.models import PaymentPayload, PaymentRequirements, SettlementResponse
from app.payments.wallet import address_matches_public_key, verify_authorization

REQUIRED_AUTH_FIELDS = ("from", "to", "value", "asset", "nonce", "valid_after", "valid_before")


@dataclass
class MockFacilitator:
    network: str
    _used_nonces: set[tuple[str, str]] = field(default_factory=set)

    def verify(self, payload: PaymentPayload, requirements: PaymentRequirements) -> tuple[bool, str | None]:
        auth = payload.payload
        missing = [f for f in REQUIRED_AUTH_FIELDS if f not in auth]
        if missing or "signature" not in auth or "public_key" not in auth:
            return False, f"malformed payment payload, missing fields: {missing or ['signature/public_key']}"

        if payload.accepted.scheme != requirements.scheme or payload.accepted.network != requirements.network:
            return False, "scheme/network mismatch between payload and requirements"

        if auth["asset"] != requirements.asset or auth["to"] != requirements.pay_to:
            return False, "asset or payee mismatch"

        try:
            if int(auth["value"]) != int(requirements.amount):
                return False, f"amount mismatch: paid {auth['value']}, required {requirements.amount}"
        except (TypeError, ValueError):
            return False, "non-integer payment value"

        now = time.time()
        if not (auth["valid_after"] <= now <= auth["valid_before"]):
            return False, "authorization outside its validity window"

        if not address_matches_public_key(auth["from"], auth["public_key"]):
            return False, "claimed address does not match supplied public key"

        signed_fields = {k: auth[k] for k in REQUIRED_AUTH_FIELDS}
        if not verify_authorization(auth["public_key"], signed_fields, auth["signature"]):
            return False, "signature verification failed"

        nonce_key = (auth["from"], auth["nonce"])
        if nonce_key in self._used_nonces:
            return False, "nonce already used (replay attempt)"

        return True, None

    def verify_and_settle(
        self, payload: PaymentPayload, requirements: PaymentRequirements
    ) -> SettlementResponse:
        ok, reason = self.verify(payload, requirements)
        if not ok:
            return SettlementResponse(success=False, network=self.network, error_reason=reason)

        auth = payload.payload
        self._used_nonces.add((auth["from"], auth["nonce"]))
        return SettlementResponse(
            success=True,
            network=self.network,
            transaction="mocktx_" + uuid.uuid4().hex,
            payer=auth["from"],
        )
