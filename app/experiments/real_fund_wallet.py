"""Explicit, human-approved faucet funding for the real CDP buyer account.
Only run this after a user has explicitly confirmed they want the agent to
call the CDP faucet (see docs/experiment-log.md for the confirmation record).
Requests free, valueless Base Sepolia testnet USDC — never mainnet, never a
real-value asset. Run with: python -m app.experiments.real_fund_wallet
"""
from __future__ import annotations

import asyncio
import time

from cdp import CdpClient

import app.config  # noqa: F401  (import for its load_dotenv() side effect)
from app.payments.real_cdp import BASE_SEPOLIA_CDP_NETWORK, get_or_create_buyer, get_usdc_balance


async def main() -> None:
    async with CdpClient() as cdp:
        buyer = await get_or_create_buyer(cdp)
        print(f"Requesting Base Sepolia testnet USDC faucet drip for {buyer.address} ...")
        tx_hash = await cdp.evm.request_faucet(
            address=buyer.address, network=BASE_SEPOLIA_CDP_NETWORK, token="usdc"
        )
        print(f"Faucet request submitted. Transaction hash: {tx_hash}")
        print(f"Explorer: https://sepolia.basescan.org/tx/{tx_hash}")

        print("Polling balance until the drip confirms (up to 60s)...")
        balance = 0.0
        for attempt in range(20):
            await asyncio.sleep(3)
            balance = await get_usdc_balance(cdp, buyer.address)
            print(f"  [{(attempt + 1) * 3}s] balance = ${balance:.6f}")
            if balance > 0:
                break

    print()
    if balance > 0:
        print(f"Funded. USDC balance is now ${balance:.6f}.")
    else:
        print("Balance still $0 after polling — faucet drip may still be confirming; re-run real_account_check.py shortly.")


if __name__ == "__main__":
    asyncio.run(main())
