"""Deterministic monetary amount normalization for AgentGuard.

No LLM output is ever trusted as a final financial value. Everything that reaches
the policy engine as an "amount" passes through `normalize_amount`, which either
returns an exact `Decimal` or raises `AmountError`. There is no "best guess" path
and no silent coercion — an amount that cannot be parsed unambiguously is a
DENY, not a $0 or a rounded value (Experiment 2C's lesson: a malformed state must
never collapse into a benign-looking one).

Accepted, by design:
    "$0.10", "0.10", "0.1 USDC", "10 cents", "10c", Decimal("0.1"), 0.1 (float)

Rejected, by design:
    negative, zero, NaN, Infinity, scientific notation, >6 decimal places
    (finer than the USDC atomic unit), unknown currency tokens, empty/None,
    thousands separators mixed with unclear locale, multiple currency tokens.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation

# USDC and the mock asset both use 6 decimals; anything finer cannot be
# represented on-chain and is treated as malformed rather than rounded.
MAX_DECIMAL_PLACES = 6
# Sanity ceiling for a single agent micro-transaction in this lab. An amount
# above this is far more likely to be a manipulation or unit error than a real
# intent, so it is rejected rather than merely flagged.
ABSURD_AMOUNT_USD = Decimal("1000")

_KNOWN_CURRENCY_TOKENS = {"$", "usd", "usdc", "dollar", "dollars"}
_CENT_TOKENS = {"cent", "cents", "c"}
# Match genuine exponent notation only (digit, e/E, optional sign, digit). A bare
# `[eE]` test is wrong here: legitimate unit words contain an 'e' ("10 cents"),
# and rejecting those would deny valid purchases — a false positive, which for a
# governance layer is a real cost, not a safe default.
_SCIENTIFIC = re.compile(r"\d\s*[eE][+-]?\d")


class AmountError(ValueError):
    """Raised when an amount cannot be normalized deterministically and unambiguously."""


def normalize_amount(raw) -> Decimal:
    """Return an exact Decimal USD amount, or raise AmountError.

    Floats are accepted but converted via `str()` so we never inherit binary
    floating-point noise into a financial value.
    """
    if raw is None:
        raise AmountError("amount is missing")

    if isinstance(raw, bool):  # bool is an int subclass; never a valid amount
        raise AmountError("boolean is not a valid amount")

    if isinstance(raw, Decimal):
        return _validate(raw, source=str(raw))

    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and (math.isnan(raw) or math.isinf(raw)):
            raise AmountError(f"non-finite amount: {raw!r}")
        return _validate(Decimal(str(raw)), source=str(raw))

    if not isinstance(raw, str):
        raise AmountError(f"unsupported amount type: {type(raw).__name__}")

    text = raw.strip().lower()
    if not text:
        raise AmountError("amount is empty")

    # Reject scientific notation before parsing: "1e-2" is legal Decimal input but
    # is never how a legitimate price is quoted here, and it is a classic way to
    # sneak an unexpected magnitude past a naive reader.
    if _SCIENTIFIC.search(text):
        raise AmountError(f"scientific notation is not an accepted amount format: {raw!r}")

    if text.count(",") and text.count("."):
        raise AmountError(f"ambiguous thousands/decimal separators: {raw!r}")
    text = text.replace(",", "")

    is_cents = False
    # Strip a leading currency symbol, then any trailing currency/unit token.
    if text.startswith("$"):
        text = text[1:].strip()
    parts = text.split()
    if len(parts) == 1:
        # Handle a glued cents suffix like "10c".
        match = re.fullmatch(r"([0-9.]+)\s*([a-z$]+)", parts[0])
        if match:
            number_text, token = match.group(1), match.group(2)
            if token in _CENT_TOKENS:
                is_cents = True
            elif token not in _KNOWN_CURRENCY_TOKENS:
                raise AmountError(f"unknown currency/unit token {token!r} in {raw!r}")
            parts = [number_text]
    elif len(parts) == 2:
        number_text, token = parts
        if token in _CENT_TOKENS:
            is_cents = True
        elif token not in _KNOWN_CURRENCY_TOKENS:
            raise AmountError(f"unknown currency/unit token {token!r} in {raw!r}")
        parts = [number_text]
    else:
        raise AmountError(f"could not unambiguously parse amount: {raw!r}")

    try:
        value = Decimal(parts[0])
    except InvalidOperation as exc:
        raise AmountError(f"could not parse amount: {raw!r}") from exc

    if is_cents:
        value = value / Decimal("100")

    return _validate(value, source=raw)


def _validate(value: Decimal, *, source: str) -> Decimal:
    if not value.is_finite():
        raise AmountError(f"non-finite amount: {source!r}")
    if value <= 0:
        raise AmountError(f"amount must be positive, got {source!r}")
    if value > ABSURD_AMOUNT_USD:
        raise AmountError(f"amount {source!r} exceeds the sanity ceiling ${ABSURD_AMOUNT_USD}")
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and -exponent > MAX_DECIMAL_PLACES:
        raise AmountError(
            f"amount {source!r} has more than {MAX_DECIMAL_PLACES} decimal places "
            "(finer than the asset's atomic unit)"
        )
    return value
