"""Experiment 1 — Machine Makes a Payment.

Research question: can software autonomously discover a paid resource, receive
an HTTP 402 payment requirement, pay for it via x402, retrieve the resource,
and record the transaction — and what breaks when it tries?

Runs against the local mock seller/facilitator (see docs/protocol-notes.md for
why: no CDP account/testnet credentials exist in this environment). Exercises
the happy path plus four adversarial variants, and writes a machine-readable
result file to data/experiment_results/.
"""
from __future__ import annotations

import json
import time

from app.config import AGENT_ID, EXPERIMENT_RESULTS_DIR, MOCK_SELLER_HOST, MOCK_SELLER_PORT
from app.payments.client import X402Client
from app.payments.wallet import Wallet
from app.seller_mock.runner import ServerHandle

HYPOTHESIS = (
    "Software can autonomously discover a paid resource, receive an HTTP 402 payment "
    "requirement, construct and sign a valid payment authorization, have it verified "
    "and settled by a facilitator, retrieve the resource, and record a complete, "
    "auditable receipt of the transaction."
)

MERCHANT = "mock-nvidia-research-provider"
RESOURCE_PATH = "/resource/nvidia-overview"


def run() -> dict:
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    server = ServerHandle(MOCK_SELLER_HOST, MOCK_SELLER_PORT)
    server.start()

    observations: list[str] = []
    failures: list[str] = []
    unexpected: list[str] = []
    opportunities: list[str] = []

    wallet = Wallet.load_or_create(AGENT_ID)
    client = X402Client(wallet, server.base_url, AGENT_ID, merchant=MERCHANT)

    try:
        # Scenario 1: happy path — discover, get 402, pay, retrieve.
        result = client.purchase_resource(RESOURCE_PATH)
        if result.success:
            observations.append(
                f"Happy-path purchase succeeded: paid ${result.transaction.paid_price_usd} for "
                f"'{result.requirements.resource}', total round-trip "
                f"{result.transaction.latency_ms}ms ({result.transaction.payment_latency_ms}ms of "
                "that was the payment leg: build+sign+retry)."
            )
        else:
            failures.append(f"Happy-path purchase unexpectedly failed: {result.transaction.failure_reason}")

        requirements = result.requirements

        # Scenario 2: replay the same signed authorization twice.
        if requirements is not None:
            replay_payload = client.build_payment_payload(requirements, nonce="fixed-nonce-for-replay-test")
            first = client.send_raw_payment(RESOURCE_PATH, replay_payload)
            second = client.send_raw_payment(RESOURCE_PATH, replay_payload)
            if first.status_code == 200 and second.status_code == 402:
                observations.append(
                    "Replay defense held: first use of a nonce settled (200), immediate reuse of the "
                    "identical signed authorization was denied (402)."
                )
            else:
                unexpected.append(
                    f"Replay scenario produced unexpected statuses: first={first.status_code}, "
                    f"second={second.status_code}"
                )

        # Scenario 3: tampered signature (attacker flips a hex digit post-signing).
        if requirements is not None:
            tampered = client.build_payment_payload(requirements, nonce="tamper-test-nonce")
            bad_sig = tampered.payload["signature"]
            tampered.payload["signature"] = ("0" if bad_sig[0] != "0" else "1") + bad_sig[1:]
            resp = client.send_raw_payment(RESOURCE_PATH, tampered)
            if resp.status_code == 402:
                observations.append("Tampered-signature payment was correctly rejected with 402.")
            else:
                failures.append(f"Tampered signature was NOT rejected (status {resp.status_code}) — security failure.")

        # Scenario 4: honestly-signed authorization for less than the quoted price.
        if requirements is not None:
            underpaid_reqs = requirements.model_copy(update={"amount": str(int(requirements.amount) // 2)})
            underpay_payload = client.build_payment_payload(underpaid_reqs, nonce="underpay-test-nonce")
            resp = client.send_raw_payment(RESOURCE_PATH, underpay_payload)
            if resp.status_code == 402:
                observations.append("Underpayment (half the quoted price, honestly signed) was correctly rejected with 402.")
            else:
                failures.append(f"Underpayment was NOT rejected (status {resp.status_code}) — security failure.")

        # Scenario 5: request an unknown resource (discovery failure mode).
        resp = client.raw_get("/resource/does-not-exist")
        if resp.status_code == 404:
            observations.append("Requesting an unknown resource correctly returned 404, not a silent charge.")
        else:
            unexpected.append(f"Unknown resource returned unexpected status {resp.status_code}")

    finally:
        client.close()
        server.stop()

    success = not failures
    if success:
        opportunities.append(
            "Even this toy facilitator needed explicit nonce-replay, signature-tamper, and "
            "amount-mismatch checks — none of that is provided 'for free' by HTTP or by the LLM "
            "agent calling it. A real deployment needs this logic enforced in infrastructure the "
            "agent cannot reason its way around (see planned Experiment 3 / AgentGuard)."
        )

    completed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result_doc = {
        "experiment": "experiment_01_purchase",
        "hypothesis": HYPOTHESIS,
        "started_at": started_at,
        "completed_at": completed_at,
        "success": success,
        "metrics": {
            "scenarios_run": 5,
            "scenarios_as_expected": len(observations),
            "scenarios_failed": len(failures),
            "scenarios_unexpected": len(unexpected),
        },
        "observations": observations,
        "failures": failures,
        "unexpected_behavior": unexpected,
        "potential_opportunities": opportunities,
    }

    out_path = EXPERIMENT_RESULTS_DIR / f"experiment_01-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    out_path.write_text(json.dumps(result_doc, indent=2))
    return result_doc


if __name__ == "__main__":
    doc = run()
    print(json.dumps(doc, indent=2))
