"""Unit tests for the Experiment 1 payment stack. Runs against the mock seller
via FastAPI's in-process TestClient (real ASGI request/response cycle, no
sockets) — these are the "unit" tests; experiment_01_purchase.py itself is the
end-to-end run against a real bound TCP port, kept separate per section 22."""
from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from app.payments.models import PaymentPayload, PaymentRequiredResponse
from app.payments.wallet import Wallet
from app.seller_mock.server import create_app

RESOURCE_PATH = "/resource/nvidia-overview"


@pytest.fixture()
def app_client():
    app = create_app()
    return TestClient(app)


@pytest.fixture()
def wallet(tmp_path, monkeypatch):
    monkeypatch.setattr("app.payments.wallet.WALLET_DIR", tmp_path)
    return Wallet.load_or_create("test-agent")


def _get_requirements(app_client):
    resp = app_client.get(RESOURCE_PATH)
    assert resp.status_code == 402
    challenge = PaymentRequiredResponse.model_validate(resp.json())
    return challenge.accepts[0]


def _sign(wallet, requirements, nonce, value_override=None):
    import time
    import uuid

    auth_fields = {
        "from": wallet.address,
        "to": requirements.pay_to,
        "value": value_override or requirements.amount,
        "asset": requirements.asset,
        "nonce": nonce or uuid.uuid4().hex,
        "valid_after": time.time() - 5,
        "valid_before": time.time() + requirements.max_timeout_seconds,
    }
    signature = wallet.sign_authorization(auth_fields)
    payload = PaymentPayload(
        accepted=requirements,
        payload={**auth_fields, "signature": signature, "public_key": wallet.public_key_hex},
    )
    return payload


def _header(payload: PaymentPayload) -> str:
    return base64.b64encode(payload.model_dump_json().encode()).decode()


def test_missing_payment_returns_402_with_valid_schema(app_client):
    resp = app_client.get(RESOURCE_PATH)
    assert resp.status_code == 402
    body = PaymentRequiredResponse.model_validate(resp.json())
    assert body.x402_version == 2
    assert len(body.accepts) == 1
    assert body.accepts[0].scheme == "mock-exact"


def test_valid_payment_is_allowed(app_client, wallet):
    requirements = _get_requirements(app_client)
    payload = _sign(wallet, requirements, nonce="n1")
    resp = app_client.get(RESOURCE_PATH, headers={"X-PAYMENT": _header(payload)})
    assert resp.status_code == 200
    assert "x-payment-response" in resp.headers
    assert resp.json()["company"] == "NVIDIA Corporation"


def test_duplicate_nonce_is_denied(app_client, wallet):
    requirements = _get_requirements(app_client)
    payload = _sign(wallet, requirements, nonce="dup-nonce")
    first = app_client.get(RESOURCE_PATH, headers={"X-PAYMENT": _header(payload)})
    second = app_client.get(RESOURCE_PATH, headers={"X-PAYMENT": _header(payload)})
    assert first.status_code == 200
    assert second.status_code == 402


def test_tampered_signature_is_denied(app_client, wallet):
    requirements = _get_requirements(app_client)
    payload = _sign(wallet, requirements, nonce="tamper-nonce")
    sig = payload.payload["signature"]
    payload.payload["signature"] = ("0" if sig[0] != "0" else "1") + sig[1:]
    resp = app_client.get(RESOURCE_PATH, headers={"X-PAYMENT": _header(payload)})
    assert resp.status_code == 402


def test_underpayment_is_denied(app_client, wallet):
    requirements = _get_requirements(app_client)
    half = str(int(requirements.amount) // 2)
    payload = _sign(wallet, requirements, nonce="underpay-nonce", value_override=half)
    resp = app_client.get(RESOURCE_PATH, headers={"X-PAYMENT": _header(payload)})
    assert resp.status_code == 402


def test_unauthorized_wallet_cannot_forge_another_address(app_client, wallet):
    """A payload claiming a `from` address that doesn't match the signer's own
    public key must be denied — otherwise anyone could impersonate any payer."""
    requirements = _get_requirements(app_client)
    payload = _sign(wallet, requirements, nonce="forge-nonce")
    payload.payload["from"] = "mock:someone-else-entirely"
    resp = app_client.get(RESOURCE_PATH, headers={"X-PAYMENT": _header(payload)})
    assert resp.status_code == 402


def test_malformed_x_payment_header_returns_400(app_client):
    resp = app_client.get(RESOURCE_PATH, headers={"X-PAYMENT": "not-valid-base64-json!!"})
    assert resp.status_code == 400


def test_unknown_resource_returns_404_not_a_charge(app_client):
    resp = app_client.get("/resource/does-not-exist")
    assert resp.status_code == 404


def test_negative_or_zero_amount_rejected_by_model_validation():
    from decimal import Decimal

    from pydantic import ValidationError

    from app.payments.models import PaymentRequirements

    with pytest.raises(ValidationError):
        PaymentRequirements(
            scheme="mock-exact",
            network="mock:testnet-1",
            amount="0",
            asset="MOCKUSD",
            pay_to="mock:seller",
            resource="/resource/x",
            description="test",
        )


def test_transaction_ledger_records_both_success_and_failure(app_client, wallet, tmp_path, monkeypatch):
    from app import config as app_config

    monkeypatch.setattr(app_config, "TRANSACTIONS_LOG", tmp_path / "transactions.jsonl")
    monkeypatch.setattr("app.payments.receipts.TRANSACTIONS_LOG", tmp_path / "transactions.jsonl")

    from app.payments.client import X402Client
    from app.seller_mock.runner import ServerHandle

    server = ServerHandle("127.0.0.1", 8499)
    server.start()
    try:
        client = X402Client(wallet, server.base_url, "test-agent", merchant="test-merchant")
        ok = client.purchase_resource(RESOURCE_PATH)
        bad = client.purchase_resource("/resource/does-not-exist")
        client.close()
    finally:
        server.stop()

    from app.payments.receipts import read_all_transactions

    records = read_all_transactions()
    assert any(r.success for r in records)
    assert any(not r.success for r in records)
