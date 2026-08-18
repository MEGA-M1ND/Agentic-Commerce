"""x402 v2 wire-format models.

Field names and shapes follow the coinbase/x402 v2 spec (see docs/protocol-notes.md).
`extra` on PaymentRequirements and `payload` on PaymentPayload are intentionally
untyped dicts because they are scheme-specific (EIP-3009 fields for the real
"exact" EVM scheme; HMAC-authorization fields for this lab's mock scheme).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

X402_VERSION = 2


class ResourceInfo(BaseModel):
    url: str
    description: str
    mime_type: str = "application/json"


class PaymentRequirements(BaseModel):
    scheme: str
    network: str
    amount: str  # atomic-unit string, decimal-safe (never float)
    asset: str
    pay_to: str
    max_timeout_seconds: int = 60
    resource: str
    description: str
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("amount")
    @classmethod
    def amount_must_be_valid_decimal(cls, v: str) -> str:
        d = Decimal(v)
        if d <= 0:
            raise ValueError(f"payment amount must be positive, got {v}")
        return v

    @property
    def amount_decimal(self) -> Decimal:
        return Decimal(self.amount)


class PaymentRequiredResponse(BaseModel):
    x402_version: int = X402_VERSION
    error: str
    resource: ResourceInfo
    accepts: list[PaymentRequirements]
    extensions: dict[str, Any] = Field(default_factory=dict)


class PaymentPayload(BaseModel):
    x402_version: int = X402_VERSION
    resource: Optional[ResourceInfo] = None
    accepted: PaymentRequirements
    payload: dict[str, Any]
    extensions: dict[str, Any] = Field(default_factory=dict)


class SettlementResponse(BaseModel):
    success: bool
    network: str
    transaction: Optional[str] = None
    payer: Optional[str] = None
    error_reason: Optional[str] = None


class TransactionRecord(BaseModel):
    transaction_id: str
    timestamp: str
    agent_id: str
    merchant: str
    resource: str
    protocol: Literal["x402"] = "x402"
    network: str
    quoted_price_usd: float
    paid_price_usd: float
    latency_ms: float
    payment_latency_ms: float
    success: bool
    failure_reason: Optional[str] = None
