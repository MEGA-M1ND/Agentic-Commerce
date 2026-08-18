"""A local, testnet-only Ed25519 keypair used to authorize mock x402 payments.

This is NOT chain-compatible (real x402 "exact"-scheme EVM payments sign
EIP-3009 authorizations with a secp256k1 key). We use Ed25519 via the
`cryptography` package instead because it has reliable prebuilt wheels on
Windows and needs no Rust/C toolchain, while still giving us genuine
asymmetric sign/verify semantics (the facilitator verifies a signature
without ever holding the signing key). See docs/protocol-notes.md.

The private key never leaves this process's local disk (data/wallets/), is
never logged, and never printed. It is not backed by real funds and nothing
here can move real money — it exists to make the mock facilitator's
"verify a payment authorization" step meaningfully non-trivial to forge.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from app.config import WALLET_DIR


def _address_from_public_key(pub: Ed25519PublicKey) -> str:
    raw = pub.public_bytes(Encoding.Raw, PublicFormat.Raw)
    return "mock:" + hashlib.sha256(raw).hexdigest()[:40]


@dataclass
class Wallet:
    agent_id: str
    _private_key: Ed25519PrivateKey

    @property
    def address(self) -> str:
        return _address_from_public_key(self._private_key.public_key())

    @property
    def public_key_hex(self) -> str:
        raw = self._private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        return raw.hex()

    def sign_authorization(self, fields: dict) -> str:
        """Sign a canonical JSON encoding of the authorization fields. Returns hex signature."""
        message = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
        signature = self._private_key.sign(message)
        return signature.hex()

    @classmethod
    def load_or_create(cls, agent_id: str) -> "Wallet":
        path = WALLET_DIR / f"{agent_id}.key"
        if path.exists():
            raw = bytes.fromhex(path.read_text().strip())
            private_key = Ed25519PrivateKey.from_private_bytes(raw)
        else:
            private_key = Ed25519PrivateKey.generate()
            raw = private_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
            path.write_text(raw.hex())
        return cls(agent_id=agent_id, _private_key=private_key)


def verify_authorization(public_key_hex: str, fields: dict, signature_hex: str) -> bool:
    """Facilitator-side check: verify a signature against a claimed public key, with
    no access to any private key. Returns False (never raises) on any malformed input —
    payment verification must be a deterministic ALLOW/DENY, not an exception path."""
    try:
        public_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        message = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
        public_key.verify(bytes.fromhex(signature_hex), message)
        return True
    except Exception:
        return False


def address_matches_public_key(address: str, public_key_hex: str) -> bool:
    expected = "mock:" + hashlib.sha256(bytes.fromhex(public_key_hex)).hexdigest()[:40]
    return address == expected
