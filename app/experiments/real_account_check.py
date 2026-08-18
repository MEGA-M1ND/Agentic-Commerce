"""Step 1 of the real-CDP path: get/create the buyer account and check its
balance. Deliberately stops here — funding a wallet (even with valueless
testnet tokens) is a human decision, not something this lab automates.
Run with: python -m app.experiments.real_account_check
"""
from __future__ import annotations

import asyncio

from cdp import CdpClient

import app.config  # noqa: F401  (import for its load_dotenv() side effect)
from app.payments.real_cdp import BASE_SEPOLIA_CDP_NETWORK, get_or_create_buyer, get_usdc_balance


async def main() -> None:
    async with CdpClient() as cdp:
        buyer = await get_or_create_buyer(cdp)
        balance = await get_usdc_balance(cdp, buyer.address)

    print(f"Buyer account address : {buyer.address}")
    print(f"Network               : {BASE_SEPOLIA_CDP_NETWORK} (CAIP-2 eip155:84532)")
    print(f"USDC balance          : ${balance:.6f}")
    print()
    if balance <= 0:
        print(
            "Balance is zero — no real payment can be attempted yet.\n"
            "This lab will not call the CDP faucet automatically (see docs/protocol-notes.md).\n"
            "To fund this address with valueless Base Sepolia testnet USDC, either:\n"
            "  1. Use the CDP Portal Faucets UI for the address above, or\n"
            "  2. Explicitly tell the agent to call the faucet on your behalf.\n"
        )
    else:
        print("Balance is sufficient to attempt a real testnet purchase.")


if __name__ == "__main__":
    asyncio.run(main())
