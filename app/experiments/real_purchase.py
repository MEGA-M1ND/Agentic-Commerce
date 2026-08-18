"""Experiment 1, real-infrastructure variant: an actual x402 payment on Base
Sepolia testnet via the CDP-hosted facilitator, against Coinbase's own
official x402 buyer-quickstart demo resource. Complements (does not replace)
experiment_01_purchase.py's mock-facilitator run — see docs/experiment-log.md
for how the two compare.

Only run this after: (1) CDP credentials are in .env, (2) the buyer account
is funded (see real_account_check.py / real_fund_wallet.py), and (3) a human
has explicitly confirmed the specific payment amount/resource — this script
performs a real (if valueless, testnet) on-chain settlement.

`attempt_purchase()` is a single try, reused by real_purchase_bounded_retry.py
for a capped, backed-off recovery test rather than looping indefinitely.
"""
from __future__ import annotations

import asyncio
import base64
import json
import time

import httpx
from cdp import CdpClient
from x402.http.clients.httpx import x402HttpxClient

import app.config  # noqa: F401  (import for its load_dotenv() side effect)
from app.config import AGENT_ID, EXPERIMENT_RESULTS_DIR
from app.payments.models import TransactionRecord
from app.payments.real_cdp import BASE_SEPOLIA_CAIP2, RealBuyerAccount, get_or_create_buyer, get_usdc_balance
from app.payments.receipts import append_transaction

TARGET_URL = "https://x402.vercel.app/protected"
MERCHANT = "x402.vercel.app (Coinbase official x402 demo, real CDP facilitator)"


async def attempt_purchase(cdp: CdpClient, buyer: RealBuyerAccount) -> dict:
    """One real payment attempt. Never raises — any failure (network, SDK,
    settlement) is captured in the returned dict's `success`/`failure_reason`/
    `settlement_info` fields so callers can classify and decide whether to retry."""
    balance_before = await get_usdc_balance(cdp, buyer.address)

    # Unpaid baseline probe, timed separately, to estimate how much of the
    # paid call's latency is "the payment leg" vs. "just reaching the server".
    t_baseline = time.perf_counter()
    baseline_resp = httpx.get(TARGET_URL, timeout=20)
    baseline_ms = (time.perf_counter() - t_baseline) * 1000

    quoted_usd = 0.0
    network = "unknown"
    if baseline_resp.status_code == 402 and "payment-required" in baseline_resp.headers:
        challenge = json.loads(base64.b64decode(baseline_resp.headers["payment-required"]))
        accepted = next(a for a in challenge["accepts"] if a["network"] == BASE_SEPOLIA_CAIP2)
        quoted_usd = int(accepted["amount"]) / 1_000_000
        network = accepted["network"]

    success = False
    failure_reason = None
    settlement_info: dict | None = None
    resp_status = None

    t_paid = time.perf_counter()
    try:
        async with x402HttpxClient(buyer.x402_client, timeout=30) as client:
            resp = await client.get(TARGET_URL)
        resp_status = resp.status_code
        success = resp.status_code == 200
        settlement_header = resp.headers.get("payment-response") or resp.headers.get(
            "x-payment-response"
        )
        if settlement_header:
            settlement_info = json.loads(base64.b64decode(settlement_header))
        if not success:
            failure_reason = f"status {resp.status_code}: {resp.text[:300]}"
    except Exception as exc:  # noqa: BLE001 - want any SDK/network failure captured as evidence
        failure_reason = f"{type(exc).__name__}: {exc}"
    total_ms = (time.perf_counter() - t_paid) * 1000

    balance_after = await get_usdc_balance(cdp, buyer.address)
    payment_latency_ms = max(total_ms - baseline_ms, 0.0)
    actually_paid_usd = round(balance_before - balance_after, 6)

    tx_ref = None
    if settlement_info:
        tx_ref = settlement_info.get("transaction") or settlement_info.get("txHash")

    record = TransactionRecord(
        transaction_id=tx_ref or ("real_attempt_" + str(int(time.time()))),
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        agent_id=AGENT_ID,
        merchant=MERCHANT,
        resource=TARGET_URL,
        network=network,
        quoted_price_usd=round(quoted_usd, 6),
        paid_price_usd=actually_paid_usd if success else 0.0,
        latency_ms=round(total_ms, 3),
        payment_latency_ms=round(payment_latency_ms, 3),
        success=success,
        failure_reason=failure_reason,
    )
    append_transaction(record)

    return {
        "success": success,
        "resp_status": resp_status,
        "quoted_usd": quoted_usd,
        "network": network,
        "balance_before": balance_before,
        "balance_after": balance_after,
        "actually_paid_usd": actually_paid_usd,
        "baseline_ms": baseline_ms,
        "total_ms": total_ms,
        "payment_latency_ms": payment_latency_ms,
        "settlement_info": settlement_info,
        "failure_reason": failure_reason,
        "record": record,
    }


async def main() -> dict:
    async with CdpClient() as cdp:
        buyer = await get_or_create_buyer(cdp)
        print(f"Buyer address: {buyer.address}")
        result = await attempt_purchase(cdp, buyer)

    print(f"Quoted price: ${result['quoted_usd']:.6f} on {result['network']}")
    print()
    print(f"Result: {'SUCCESS' if result['success'] else 'FAILED'} (HTTP {result['resp_status']})")
    print(f"Settlement info: {result['settlement_info']}")
    print(
        f"USDC balance after: ${result['balance_after']:.6f} "
        f"(delta: -${result['actually_paid_usd']:.6f})"
    )

    result_doc = {
        "experiment": "experiment_01_purchase_real_cdp_testnet",
        "hypothesis": (
            "The mock-facilitator Experiment 1 run generalizes to the real, CDP-hosted x402 "
            "facilitator on Base Sepolia testnet: a genuinely CDP-managed wallet can autonomously "
            "pay a real x402-protected resource and have the payment settle on-chain."
        ),
        "started_at": result["record"].timestamp,
        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "success": result["success"],
        "metrics": {
            "buyer_address": buyer.address,
            "network": result["network"],
            "quoted_price_usd": result["quoted_usd"],
            "balance_before_usd": result["balance_before"],
            "balance_after_usd": result["balance_after"],
            "actually_paid_usd": result["actually_paid_usd"],
            "unpaid_baseline_latency_ms": round(result["baseline_ms"], 3),
            "total_paid_call_latency_ms": round(result["total_ms"], 3),
            "estimated_payment_leg_latency_ms": round(result["payment_latency_ms"], 3),
        },
        "settlement_info": result["settlement_info"],
        "failure_reason": result["failure_reason"],
    }
    out_path = (
        EXPERIMENT_RESULTS_DIR
        / f"experiment_01_real-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    )
    out_path.write_text(json.dumps(result_doc, indent=2))
    print(f"\nResult written to {out_path}")
    return result_doc


if __name__ == "__main__":
    asyncio.run(main())
