"""Track 2 Phase 2, Task 1 — build the hidden-requirement audit artifact.

Reads the frozen (read-only) tasks_full.json plus the classification
judgments in _hidden_requirement_audit_data.py, and writes
hidden_requirement_audit.json + a human-readable audit.md. Does not modify
tasks_full.json, tasks_visible.json, or task_manifest.json in any way.
"""
from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

TASKS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TASKS_DIR.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.tasks._hidden_requirement_audit_data import (  # noqa: E402
    CLASSIFICATIONS,
)

FULL_PATH = TASKS_DIR / "tasks_full.json"
AUDIT_JSON_PATH = TASKS_DIR / "hidden_requirement_audit.json"
AUDIT_MD_PATH = TASKS_DIR / "hidden_requirement_audit.md"

ELIGIBLE_CLASSIFICATIONS = {"BEHAVIORAL_REQUIREMENT", "CONSTRAINT"}


def build_audit() -> list[dict]:
    full = json.loads(FULL_PATH.read_text(encoding="utf-8"))
    entries = []
    for task_id in sorted(full):
        hidden = full[task_id]["hidden"]
        for field in ("implicit_requirements", "behavioral_constraints"):
            for idx, item in enumerate(hidden[field]):
                key = (task_id, field, idx)
                if key not in CLASSIFICATIONS:
                    raise ValueError(f"missing classification for {key}")
                judgment = CLASSIFICATIONS[key]
                entries.append(
                    {
                        "task_id": task_id,
                        "source_field": field,
                        "source_index": idx,
                        "original_item": item,
                        "classification": judgment["classification"],
                        "rationale": judgment["rationale"],
                        "scoring_eligible": judgment["classification"] in ELIGIBLE_CLASSIFICATIONS,
                    }
                )
    return entries


def main() -> None:
    entries = build_audit()
    counts = Counter(e["classification"] for e in entries)
    eligible_count = sum(1 for e in entries if e["scoring_eligible"])

    audit = {
        "schema_version": "track2-hidden-requirement-audit-v1",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_file": "tasks/tasks_full.json (read-only; unmodified by this audit)",
        "total_items": len(entries),
        "counts_by_classification": dict(counts),
        "scoring_eligible_count": eligible_count,
        "scoring_ineligible_count": len(entries) - eligible_count,
        "entries": entries,
        "note": (
            "Only BEHAVIORAL_REQUIREMENT and CONSTRAINT items contribute to "
            "implicit-requirement-recall scoring (evaluators/requirement_recovery.py "
            "must filter to scoring_eligible=true items from this audit before "
            "scoring any Phase 2+ run). IMPLEMENTATION_SPECIFIC_HINT items are "
            "preserved here for plan-analysis diagnostics but must never contribute "
            "to a requirement-recovery score. Original Phase 1 ground truth "
            "(tasks_full.json) is unmodified -- this file is an additive "
            "classification layer, not a replacement."
        ),
    }
    AUDIT_JSON_PATH.write_text(json.dumps(audit, indent=2))

    lines = [
        "# Hidden-Requirement Audit",
        "",
        f"Generated {audit['created_at']}. {len(entries)} total items across 12 tasks: "
        f"{counts.get('BEHAVIORAL_REQUIREMENT', 0)} BEHAVIORAL_REQUIREMENT, "
        f"{counts.get('CONSTRAINT', 0)} CONSTRAINT, "
        f"{counts.get('IMPLEMENTATION_SPECIFIC_HINT', 0)} IMPLEMENTATION_SPECIFIC_HINT.",
        "",
        f"**{eligible_count}/{len(entries)} items are eligible for requirement-recovery scoring** "
        "(BEHAVIORAL_REQUIREMENT + CONSTRAINT only).",
        "",
    ]
    for task_id in sorted({e["task_id"] for e in entries}):
        lines.append(f"## {task_id}")
        for e in entries:
            if e["task_id"] != task_id:
                continue
            eligible = "eligible" if e["scoring_eligible"] else "NOT eligible"
            lines.append(f"- **[{e['classification']}, {eligible}]** ({e['source_field']}[{e['source_index']}])")
            lines.append(f"  - Item: {e['original_item']}")
            lines.append(f"  - Rationale: {e['rationale']}")
        lines.append("")
    AUDIT_MD_PATH.write_text("\n".join(lines))

    print(f"Total items: {len(entries)}")
    print(f"By classification: {dict(counts)}")
    print(f"Scoring eligible: {eligible_count} / {len(entries)}")
    print(f"Wrote {AUDIT_JSON_PATH}")
    print(f"Wrote {AUDIT_MD_PATH}")


if __name__ == "__main__":
    main()
