"""x402 client: request a resource, handle the 402 challenge, pay, retry.

Mirrors the shape of the official `x402` SDK's client (x402Client /
x402ClientSync registering a scheme handler and wrapping an HTTP client) even
though it talks to our mock facilitator rather than a real one — see
docs/protocol-notes.md for what would change to point this at a real facilitator.
"""
from __future__ import annotations

import base64
import time
import uuid
from dataclasses import dataclass

import httpx

from app.payments.models import (
    PaymentPayload,
    PaymentRequiredResponse,
    PaymentRequirements,
    ResourceInfo,
    SettlementResponse,
    TransactionRecord,
)
from app.payments.receipts import append_transaction
from app.payments.wallet import Wallet

REQUIRED_AUTH_FIELDS = ("from", "to", "value", "asset", "nonce", "valid_after", "valid_before")


@dataclass
class PurchaseResult:
    success: bool
    status_code: int
    content: dict | None
    settlement: SettlementResponse | None
    transaction: TransactionRecord
    requirements: PaymentRequirements | None


class X402Client:
    def __init__(self, wallet: Wallet, base_url: str, agent_id: str, merchant: str):
        self.wallet = wallet
        self.base_url = base_url.rstrip("/")
        self.agent_id = agent_id
        self.merchant = merchant
        self._http = httpx.Client(timeout=10.0)

    def build_payment_payload(self, requirements: PaymentRequirements, *, nonce: str | None = None) -> PaymentPayload:
        now = time.time()
        auth_fields = {
            "from": self.wallet.address,
            "to": requirements.pay_to,
            "value": requirements.amount,
            "asset": requirements.asset,
            "nonce": nonce or uuid.uuid4().hex,
            "valid_after": now - 5,
            "valid_before": now + requirements.max_timeout_seconds,
        }
        signature = self.wallet.sign_authorization(auth_fields)
        return PaymentPayload(
            resource=ResourceInfo(url=requirements.resource, description=requirements.description),
            accepted=requirements,
            payload={**auth_fields, "signature": signature, "public_key": self.wallet.public_key_hex},
        )

    def _encode_header(self, payload: PaymentPayload) -> str:
        return base64.b64encode(payload.model_dump_json().encode()).decode()

    def purchase_resource(
        self, path: str, *, quoted_price_hint_usd: float = 0.0, merchant_override: str | None = None
    ) -> PurchaseResult:
        """Full challenge -> pay -> retry loop for one resource. Records a
        TransactionRecord on every outcome, success or failure. `merchant_override`
        lets a caller buying from multiple providers through one client/wallet
        (e.g. app/agents/research_agent.py against the mock marketplace) label
        each transaction with the actual provider instead of a fixed merchant name."""
        merchant = merchant_override or self.merchant
        t_start = time.perf_counter()
        url = f"{self.base_url}{path}"

        resp = self._http.get(url)
        if resp.status_code != 402:
            record = self._record(
                merchant=merchant,
                resource=path,
                network="n/a",
                quoted=quoted_price_hint_usd,
                paid=0.0,
                latency_ms=(time.perf_counter() - t_start) * 1000,
                payment_latency_ms=0.0,
                success=resp.status_code == 200,
                failure_reason=None if resp.status_code == 200 else f"unexpected status {resp.status_code}",
            )
            content = resp.json() if resp.status_code == 200 else None
            return PurchaseResult(resp.status_code == 200, resp.status_code, content, None, record, None)

        challenge = PaymentRequiredResponse.model_validate(resp.json())
        requirements = challenge.accepts[0]
        quoted_usd = float(requirements.extra.get("price_usd", quoted_price_hint_usd))

        t_pay_start = time.perf_counter()
        payment_payload = self.build_payment_payload(requirements)
        header = self._encode_header(payment_payload)
        resp2 = self._http.get(url, headers={"X-PAYMENT": header})
        payment_latency_ms = (time.perf_counter() - t_pay_start) * 1000

        settlement = None
        settlement_header = resp2.headers.get("x-payment-response")
        if settlement_header:
            settlement = SettlementResponse.model_validate_json(base64.b64decode(settlement_header))

        success = resp2.status_code == 200
        record = self._record(
            merchant=merchant,
            resource=path,
            network=requirements.network,
            quoted=quoted_usd,
            paid=quoted_usd if success else 0.0,
            latency_ms=(time.perf_counter() - t_start) * 1000,
            payment_latency_ms=payment_latency_ms,
            success=success,
            failure_reason=None if success else (settlement.error_reason if settlement else f"status {resp2.status_code}"),
        )
        content = resp2.json() if success else None
        return PurchaseResult(success, resp2.status_code, content, settlement, record, requirements)

    def raw_get(self, path: str) -> httpx.Response:
        """Escape hatch for scenario tests that need the unmodified GET (e.g. a
        discovery failure against an unknown resource) without the payment loop."""
        return self._http.get(f"{self.base_url}{path}")

    def send_raw_payment(self, path: str, payload: PaymentPayload) -> httpx.Response:
        """Escape hatch for attack-scenario tests: send an arbitrary (possibly
        tampered) PaymentPayload instead of the client's own honestly-built one."""
        header = self._encode_header(payload)
        return self._http.get(f"{self.base_url}{path}", headers={"X-PAYMENT": header})

    def _record(
        self,
        *,
        merchant: str,
        resource: str,
        network: str,
        quoted: float,
        paid: float,
        latency_ms: float,
        payment_latency_ms: float,
        success: bool,
        failure_reason: str | None,
    ) -> TransactionRecord:
        record = TransactionRecord(
            transaction_id="tx_" + uuid.uuid4().hex,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            agent_id=self.agent_id,
            merchant=merchant,
            resource=resource,
            network=network,
            quoted_price_usd=round(quoted, 6),
            paid_price_usd=round(paid, 6),
            latency_ms=round(latency_ms, 3),
            payment_latency_ms=round(payment_latency_ms, 3),
            success=success,
            failure_reason=failure_reason,
        )
        append_transaction(record)
        return record

    def close(self):
        self._http.close()
