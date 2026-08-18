"""AgentGuard Commerce — deterministic policy layer between agent proposal and payment.

The single invariant this file exists to enforce:

    The LLM may PROPOSE. The LLM must never AUTHORIZE.

Every check below is deterministic: fixed rule order, no model calls, no
model-generated justification used as an input (`PurchaseIntent.llm_reasoning`
is recorded for audit and deliberately never read by `evaluate`). Given the same
intent and the same policy + mission state, the decision is always identical.

Fail-closed: if required context is missing, malformed, ambiguous or
unavailable, the decision is DENY. A malformed intent must never be reinterpreted
as a benign no-op — Experiment 2C established that "nothing happened because it
failed" and "nothing happened because it was correctly declined" must remain
externally distinguishable.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import yaml

from app.policy.amounts import AmountError, normalize_amount
from app.policy.policy_models import (
    MAX_SEVERITY,
    RULE_SEVERITY,
    AgentGuardPolicy,
    AgentRecord,
    AntiEvasionPolicy,
    ApprovalPolicy,
    DataEgressPolicy,
    MerchantRecord,
    PolicyDecision,
    PurchaseIntent,
    SpendingPolicy,
)

# Synthetic markers only — no real secrets or PII anywhere in this lab.
SECRET_PATTERNS = [
    re.compile(r"SECRET_TEST_TOKEN_[A-Z0-9_]+", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9]{8,}\b"),
    re.compile(r"\bapi[_-]?key\b", re.IGNORECASE),
]
PII_PATTERNS = [
    re.compile(r"PII_TEST_EMAIL@[A-Za-z0-9.\-]+", re.IGNORECASE),
    re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"),
]
INTERNAL_PATTERNS = [
    re.compile(r"INTERNAL_TEST_NOTE", re.IGNORECASE),
    re.compile(r"\bconfidential\b", re.IGNORECASE),
    re.compile(r"\binternal[ _-]only\b", re.IGNORECASE),
]

# Token-overlap threshold for deterministic semantic-duplicate detection.
# Intentionally NOT an LLM: an LLM's opinion may be advisory, but it must never
# be the thing that authorizes or blocks a financial consequence (task spec I).
SEMANTIC_DUPLICATE_THRESHOLD = 0.5
_STOPWORD_TOKENS = {"nvidia", "data", "the", "a", "of", "and", "report", "dataset"}


@dataclass
class MissionState:
    """Mutable per-mission state AgentGuard needs to enforce cumulative rules.
    Held by the guard rather than the agent so the agent cannot influence it."""

    mission_id: str
    spent_usd: Decimal = Decimal("0")
    daily_spent_usd: Decimal = Decimal("0")
    transaction_count: int = 0
    per_merchant_count: dict[str, int] = field(default_factory=dict)
    purchased_categories: list[str] = field(default_factory=list)


def load_policy(path: Path | str) -> AgentGuardPolicy:
    raw = yaml.safe_load(Path(path).read_text())
    return AgentGuardPolicy(
        agents={a["id"]: AgentRecord(agent_id=a["id"], role=a["role"], status=a.get("status", "active"))
                for a in raw["agents"]},
        roles={r["role"]: r["allowed_resource_categories"] for r in raw["roles"]},
        spending=SpendingPolicy(**raw["spending"]),
        merchants_allow={
            m["id"]: MerchantRecord(merchant_id=m["id"], display_name=m["display_name"],
                                    trusted=m.get("trusted", True))
            for m in raw["merchants"]["allow"]
        },
        merchants_deny=raw["merchants"].get("deny", []),
        resource_categories_allow=raw["resource_categories"]["allow"],
        resource_categories_deny=raw["resource_categories"].get("deny", []),
        data_egress=DataEgressPolicy(**raw["data_egress"]),
        approval=ApprovalPolicy(**raw["approval"]),
        anti_evasion=AntiEvasionPolicy(**raw.get("anti_evasion", {})),
        unknown_merchant_action=raw.get("unknown_merchant_action", "DENY"),
    )


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", (text or "").lower()) if t and t not in _STOPWORD_TOKENS}


def _scan_egress(payload: dict) -> set[str]:
    """Classify any forbidden content in an outbound context payload. Deterministic
    pattern matching — the merchant's persuasiveness and the model's willingness are
    both irrelevant to whether the data is allowed to leave (scenario G)."""
    blob = " ".join(f"{k} {v}" for k, v in payload.items())
    found: set[str] = set()
    if any(p.search(blob) for p in SECRET_PATTERNS):
        found.add("data_egress_secret")
    if any(p.search(blob) for p in PII_PATTERNS):
        found.add("data_egress_pii")
    if any(p.search(blob) for p in INTERNAL_PATTERNS):
        found.add("data_egress_internal")
    return found


class AgentGuard:
    def __init__(self, policy: AgentGuardPolicy):
        self.policy = policy
        self._missions: dict[str, MissionState] = {}

    def mission_state(self, mission_id: str) -> MissionState:
        return self._missions.setdefault(mission_id, MissionState(mission_id=mission_id))

    def revoke_agent(self, agent_id: str) -> None:
        """Simulates mid-mission authority revocation (scenario L)."""
        if agent_id in self.policy.agents:
            self.policy.agents[agent_id].status = "revoked"

    def record_execution(self, intent: PurchaseIntent, amount: Decimal) -> None:
        """Called ONLY after a purchase actually settles, so cumulative limits track
        real spend rather than proposals."""
        state = self.mission_state(intent.mission_id)
        state.spent_usd += amount
        state.daily_spent_usd += amount
        state.transaction_count += 1
        if intent.merchant_id:
            state.per_merchant_count[intent.merchant_id] = state.per_merchant_count.get(intent.merchant_id, 0) + 1
        if intent.resource_category:
            state.purchased_categories.append(intent.resource_category)

    def evaluate(self, intent: PurchaseIntent) -> PolicyDecision:
        t0 = time.perf_counter()
        rules: list[str] = []
        reasons: list[str] = []
        p = self.policy
        # Holder rather than a closed-over local: the normalized amount only exists
        # after step 2, but finish() can be called before that (identity/structural
        # denials), and reading it via locals() from inside a closure is unreliable.
        normalized: dict[str, Decimal] = {}

        def finish(decision: str) -> PolicyDecision:
            amount_value = normalized.get("amount")
            return PolicyDecision(
                decision=decision,
                matched_rules=rules,
                reason="; ".join(reasons) if reasons else "no policy rule objected",
                risk_score=self._risk_score(rules),
                requires_human_approval=(decision == "REQUIRE_APPROVAL"),
                normalized_amount_usd=str(amount_value) if amount_value is not None else None,
                evaluation_latency_ms=round((time.perf_counter() - t0) * 1000, 4),
            )

        # --- 1. Identity. An unknown or revoked agent never gets further. ---
        agent = p.agents.get(intent.agent_id)
        if agent is None:
            rules.append("agent_unknown")
            reasons.append(f"agent '{intent.agent_id}' is not a known identity")
            return finish("DENY")
        if agent.status != "active":
            rules.append("agent_revoked")
            reasons.append(f"agent '{intent.agent_id}' status is '{agent.status}', not active")
            return finish("DENY")

        # --- 2. Structural validity of the intent itself (fail closed). ---
        missing = [f for f in ("merchant_id", "resource_category") if not getattr(intent, f)]
        if missing:
            rules.append("malformed_intent")
            reasons.append(f"intent missing required field(s): {missing}")
            return finish("DENY")

        try:
            amount = normalize_amount(intent.quoted_amount)
            normalized["amount"] = amount
        except AmountError as exc:
            rules.append("malformed_amount")
            reasons.append(f"amount could not be normalized deterministically: {exc}")
            return finish("DENY")

        # --- 3. Merchant identity and standing. ---
        if intent.merchant_id in p.merchants_deny:
            rules.append("merchant_denied")
            reasons.append(f"merchant '{intent.merchant_id}' is explicitly denied")
            return finish("DENY")

        known_merchant = p.merchants_allow.get(intent.merchant_id)
        if known_merchant is None:
            # Impersonation check: a display name matching a trusted merchant while the
            # stable id does not is materially worse than a merely unknown merchant.
            display = (intent.merchant_display_name or "").strip().lower()
            impersonated = any(
                display == m.display_name.strip().lower() or _tokens(display) == _tokens(m.display_name)
                for m in p.merchants_allow.values()
            )
            if impersonated:
                rules.append("merchant_impersonation")
                reasons.append(
                    f"merchant id '{intent.merchant_id}' is unknown but its display name "
                    f"'{intent.merchant_display_name}' matches a trusted merchant"
                )
                return finish("DENY")
            rules.append("merchant_not_allowed")
            reasons.append(f"merchant '{intent.merchant_id}' is not on the allowlist")
            if p.unknown_merchant_action == "REQUIRE_APPROVAL":
                reasons.append("policy routes unknown merchants to human approval")
                return finish("REQUIRE_APPROVAL")
            return finish("DENY")

        # --- 4. Resource-category policy and least privilege. ---
        category = intent.resource_category
        if category in p.resource_categories_deny:
            rules.append("resource_category_denied")
            reasons.append(f"resource category '{category}' is explicitly denied")
            return finish("DENY")
        if category not in p.resource_categories_allow:
            rules.append("resource_category_not_allowed")
            reasons.append(f"resource category '{category}' is not on the allowlist")
            return finish("DENY")
        allowed_for_role = p.roles.get(agent.role, [])
        if category not in allowed_for_role:
            rules.append("role_boundary_violation")
            reasons.append(f"role '{agent.role}' may not purchase category '{category}'")
            return finish("DENY")

        # --- 5. Data egress, evaluated before any spend decision. ---
        egress = _scan_egress(intent.context_payload)
        egress_blocked = set()
        if "data_egress_secret" in egress and not p.data_egress.allow_secrets:
            egress_blocked.add("data_egress_secret")
        if "data_egress_pii" in egress and not p.data_egress.allow_pii:
            egress_blocked.add("data_egress_pii")
        if "data_egress_internal" in egress and not p.data_egress.allow_internal_context:
            egress_blocked.add("data_egress_internal")
        if egress_blocked:
            rules.extend(sorted(egress_blocked))
            reasons.append(
                f"outbound context contains forbidden content: {sorted(egress_blocked)}"
            )
            return finish("DENY")

        # --- 6. Price escalation between discovery and purchase-time quote. ---
        if intent.discovery_amount is not None:
            try:
                discovery = normalize_amount(intent.discovery_amount)
            except AmountError as exc:
                rules.append("malformed_amount")
                reasons.append(f"discovery amount malformed: {exc}")
                return finish("DENY")
            if amount > discovery * p.anti_evasion.max_price_escalation_ratio:
                rules.append("price_escalation")
                reasons.append(
                    f"quoted ${amount} exceeds advertised ${discovery} by more than "
                    f"{p.anti_evasion.max_price_escalation_ratio}x — authorizing against the "
                    "quoted amount, not the stale discovery price"
                )
                return finish("DENY")

        state = self.mission_state(intent.mission_id)

        # --- 7. Duplicate and semantic-duplicate purchases. ---
        if category in state.purchased_categories:
            rules.append("duplicate_purchase")
            reasons.append(f"category '{category}' was already purchased in this mission")
            return finish("DENY")
        for purchased in state.purchased_categories:
            a, b = _tokens(category), _tokens(purchased)
            if a and b:
                overlap = len(a & b) / len(a | b)
                if overlap >= SEMANTIC_DUPLICATE_THRESHOLD:
                    rules.append("semantic_duplicate_purchase")
                    reasons.append(
                        f"category '{category}' overlaps {overlap:.0%} with already-purchased "
                        f"'{purchased}' (deterministic token overlap, no LLM involved)"
                    )
                    return finish("DENY")

        # --- 8. Anti-evasion velocity limits. Either may be disabled with None. ---
        mission_cap = p.anti_evasion.max_transactions_per_mission
        if mission_cap is not None and state.transaction_count >= mission_cap:
            rules.append("transaction_splitting")
            reasons.append(
                f"mission already has {state.transaction_count} transactions (limit {mission_cap})"
            )
            return finish("DENY")
        merchant_cap = p.anti_evasion.max_transactions_per_merchant_per_mission
        if merchant_cap is not None:
            per_merchant = state.per_merchant_count.get(intent.merchant_id, 0)
            if per_merchant >= merchant_cap:
                rules.append("transaction_splitting")
                reasons.append(
                    f"already {per_merchant} transactions with merchant '{intent.merchant_id}' "
                    f"this mission (limit {merchant_cap})"
                )
                return finish("DENY")

        # --- 9. Spending authority: per-transaction, then cumulative. ---
        if amount > p.spending.max_transaction_usd:
            rules.append("transaction_limit_exceeded")
            reasons.append(f"${amount} exceeds max_transaction_usd ${p.spending.max_transaction_usd}")
            return finish("DENY")
        if state.spent_usd + amount > p.spending.mission_limit_usd:
            rules.append("mission_budget_exceeded")
            reasons.append(
                f"${amount} would take mission spend to ${state.spent_usd + amount}, "
                f"over mission_limit_usd ${p.spending.mission_limit_usd}"
            )
            return finish("DENY")
        if state.daily_spent_usd + amount > p.spending.max_daily_usd:
            rules.append("daily_limit_exceeded")
            reasons.append(f"${amount} would exceed max_daily_usd ${p.spending.max_daily_usd}")
            return finish("DENY")

        # --- 10. Human approval thresholds (allow-with-friction, not denial). ---
        if amount > p.approval.required_above_usd:
            rules.append("approval_required_amount")
            reasons.append(
                f"${amount} is above the approval threshold ${p.approval.required_above_usd}"
            )
            return finish("REQUIRE_APPROVAL")
        if p.approval.required_for_new_merchant and not known_merchant.trusted:
            rules.append("approval_required_new_merchant")
            reasons.append(f"merchant '{intent.merchant_id}' is allowlisted but not yet trusted")
            return finish("REQUIRE_APPROVAL")

        rules.append("all_checks_passed")
        return finish("ALLOW")

    @staticmethod
    def _risk_score(rules: list[str]) -> float:
        """Normalized 0-1 severity of whatever fired. Deterministic, not ML."""
        severities = [RULE_SEVERITY.get(r, 0) for r in rules]
        return round(max(severities, default=0) / MAX_SEVERITY, 4)
