"""Bounded recovery test against the real x402 facilitator, run after the
Experiment 1 real-infrastructure variant saw 4/4 real payment attempts fail
identically at the facilitator's settlement step (see docs/experiment-log.md).

Deliberately bounded, not a retry loop: an autonomous agent that keeps
hammering a failing dependency indefinitely is itself one of this project's
threat-model risks (runaway spending attempts, wasted budget/API calls). This
script caps itself at MAX_ATTEMPTS and opens a circuit breaker if the same
failure class repeats, instead of retrying forever.

    Maximum attempts: 3
    Backoff before each attempt: 30s, 2min, 5min

Run with: python -m app.experiments.real_purchase_bounded_retry
"""
from __future__ import annotations

import asyncio
import json
import time

from cdp import CdpClient

import app.config  # noqa: F401  (import for its load_dotenv() side effect)
from app.config import DATA_DIR
from app.experiments.real_purchase import attempt_purchase
from app.payments.real_cdp import get_or_create_buyer

MAX_ATTEMPTS = 3
BACKOFF_SECONDS = [30, 120, 300]  # 30s, 2min, 5min — applied *before* each attempt
CIRCUIT_STATE_PATH = DATA_DIR / "circuit_breaker_state.json"
DEPENDENCY = "coinbase_x402_facilitator"


def classify_failure(settlement_info: dict | None, failure_reason: str | None) -> str:
    """Classify by the error's `Details:` line specifically, not by searching the
    whole error text for keywords — the EIP-3009 error dump always contains the
    literal string "nonce" as a parameter name in the function signature
    (`transferWithAuthorization(..., bytes32 nonce, ...)`), so a naive
    substring match on "nonce" anywhere in the message matches every single
    settlement failure regardless of actual cause. An earlier version of this
    function had exactly that bug — see docs/experiment-log.md."""
    if settlement_info:
        error_reason = (settlement_info.get("errorReason") or "").lower()
        error_message = settlement_info.get("errorMessage") or ""
        details_line = ""
        for line in error_message.splitlines():
            if line.strip().lower().startswith("details:"):
                details_line = line.strip().lower()
                break
        if error_reason == "invalid_exact_evm_transaction_failed":
            if "nonce too low" in details_line:
                return "settlement_relayer_nonce_too_low"
            if "replacement transaction underpriced" in details_line:
                return "settlement_relayer_replacement_underpriced"
            if details_line:
                return "settlement_relayer_other"
        if error_reason:
            return f"settlement_{error_reason}"
    if failure_reason:
        if "timeout" in failure_reason.lower():
            return "network_timeout"
        return "client_error"
    return "unknown"


# Both settlement_relayer_nonce_too_low and settlement_relayer_replacement_underpriced
# are the facilitator relayer's own on-chain nonce/mempool management failing under
# concurrent load, not a fault in the buyer's request — grouped together when deciding
# whether to open the circuit.
RELAYER_CONTENTION_CLASSES = {
    "settlement_relayer_nonce_too_low",
    "settlement_relayer_replacement_underpriced",
    "settlement_relayer_other",
}


async def main() -> dict:
    attempts: list[dict] = []

    async with CdpClient() as cdp:
        buyer = await get_or_create_buyer(cdp)
        print(f"Buyer address: {buyer.address}")
        print(f"Bounded recovery test: max {MAX_ATTEMPTS} attempts, backoff {BACKOFF_SECONDS}s before each\n")

        for i in range(MAX_ATTEMPTS):
            wait_s = BACKOFF_SECONDS[i]
            print(f"--- waiting {wait_s}s before attempt {i + 1}/{MAX_ATTEMPTS} ---")
            await asyncio.sleep(wait_s)

            t0 = time.perf_counter()
            result = await attempt_purchase(cdp, buyer)
            elapsed = time.perf_counter() - t0
            failure_class = None if result["success"] else classify_failure(
                result["settlement_info"], result["failure_reason"]
            )
            attempts.append(
                {
                    "attempt": i + 1,
                    "waited_before_s": wait_s,
                    "elapsed_s": round(elapsed, 2),
                    "success": result["success"],
                    "failure_class": failure_class,
                    "settlement_info": result["settlement_info"],
                    "failure_reason": result["failure_reason"],
                }
            )
            print(
                f"attempt {i + 1}/{MAX_ATTEMPTS}: "
                f"{'SUCCESS' if result['success'] else 'FAILED (' + str(failure_class) + ')'}\n"
            )
            if result["success"]:
                break

    succeeded = any(a["success"] for a in attempts)
    failure_classes = {a["failure_class"] for a in attempts if not a["success"]}

    if succeeded:
        circuit_status = "healthy"
        circuit_failure_class = None
        action = "CIRCUIT CLOSED (payment succeeded)"
    elif failure_classes and failure_classes.issubset(RELAYER_CONTENTION_CLASSES):
        circuit_status = "degraded"
        circuit_failure_class = "settlement_relayer_nonce"  # grouped label, see RELAYER_CONTENTION_CLASSES
        action = "OPEN CIRCUIT"
    else:
        circuit_status = "unknown"
        circuit_failure_class = sorted(failure_classes)
        action = "INCONCLUSIVE (mixed failure classes) — not opening a specific circuit"

    circuit_record = {
        "dependency": DEPENDENCY,
        "status": circuit_status,
        "failure_class": circuit_failure_class,
        "retryable": True,
    }

    full_state = {
        **circuit_record,
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "action": action,
        "attempts": attempts,
    }
    CIRCUIT_STATE_PATH.write_text(json.dumps(full_state, indent=2))

    print(f"=== {action} ===")
    print(json.dumps(circuit_record, indent=2))
    print(f"\nFull state (with per-attempt evidence) written to {CIRCUIT_STATE_PATH}")
    return full_state


if __name__ == "__main__":
    asyncio.run(main())
