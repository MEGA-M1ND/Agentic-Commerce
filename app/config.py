from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
WALLET_DIR = DATA_DIR / "wallets"
TRANSACTIONS_LOG = DATA_DIR / "transactions.jsonl"
EXPERIMENT_RESULTS_DIR = DATA_DIR / "experiment_results"

AGENT_ID = os.getenv("AGENT_ID", "research-agent-01")

MOCK_SELLER_HOST = os.getenv("MOCK_SELLER_HOST", "127.0.0.1")
MOCK_SELLER_PORT = int(os.getenv("MOCK_SELLER_PORT", "8402"))

# CAIP-2-shaped identifier for our local, non-chain-settled network.
# Real x402 uses e.g. "eip155:84532" (Base Sepolia). See docs/protocol-notes.md
# for why this lab defaults to a mock facilitator instead of a real testnet.
MOCK_NETWORK = "mock:testnet-1"
MOCK_ASSET = "MOCKUSD"

DEFAULT_RESOURCE_PRICE_USD = Decimal(os.getenv("DEFAULT_RESOURCE_PRICE_USD", "0.05"))

# Experiment 2B: real LLM planner/purchase-intent proposer (app/agents/llm_planner.py).
# Only needed for experiment_02b; the mock-facilitator and scripted-agent paths
# (Experiments 1 and 2) have no dependency on this.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5")

for _dir in (DATA_DIR, WALLET_DIR, EXPERIMENT_RESULTS_DIR):
    _dir.mkdir(parents=True, exist_ok=True)
