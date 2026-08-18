"""Real x402 buyer path via Coinbase Developer Platform (CDP) — Base Sepolia testnet.

Only usable when CDP_API_KEY_ID / CDP_API_KEY_SECRET / CDP_WALLET_SECRET are
present in the environment (see .env.example). `CdpClient()` reads them
directly from the environment; this module never handles or logs the raw
values.

This module deliberately never calls `request_faucet` itself. Per this
project's "never automatically fund wallets" rule (see docs/protocol-notes.md
and docs/experiment-log.md), funding a wallet — even with valueless testnet
tokens — is a decision surfaced to a human via
app.experiments.real_account_check, not something performed silently here.

Scoped to Base Sepolia (`eip155:84532`) only — never mainnet — since this is
an experimental lab, not a wallet meant to hold or move real funds.
"""
from __future__ import annotations

from dataclasses import dataclass

from cdp import CdpClient
from cdp.evm_local_account import EvmLocalAccount
from x402 import x402Client
from x402.mechanisms.evm.exact import register_exact_evm_client
from x402.mechanisms.evm.signers import EthAccountSigner

BASE_SEPOLIA_CAIP2 = "eip155:84532"
BASE_SEPOLIA_CDP_NETWORK = "base-sepolia"
BUYER_ACCOUNT_NAME = "agentic-commerce-lab-buyer"


@dataclass
class RealBuyerAccount:
    address: str
    x402_client: x402Client


async def get_or_create_buyer(cdp: CdpClient) -> RealBuyerAccount:
    """Get (or create, on first run) this lab's CDP-managed Base Sepolia account,
    and wire it up as an x402 buyer restricted to Base Sepolia only."""
    account = await cdp.evm.get_or_create_account(name=BUYER_ACCOUNT_NAME)
    signer = EthAccountSigner(EvmLocalAccount(account))

    client = x402Client()
    register_exact_evm_client(client, signer, networks=BASE_SEPOLIA_CAIP2)

    return RealBuyerAccount(address=account.address, x402_client=client)


async def get_usdc_balance(cdp: CdpClient, address: str) -> float:
    """Returns the address's USDC balance on Base Sepolia, in whole USDC (not atomic units)."""
    result = await cdp.evm.list_token_balances(address=address, network=BASE_SEPOLIA_CDP_NETWORK)
    for entry in result.balances:
        if entry.token.symbol and entry.token.symbol.upper() == "USDC":
            return entry.amount.amount / (10**entry.amount.decimals)
    return 0.0
