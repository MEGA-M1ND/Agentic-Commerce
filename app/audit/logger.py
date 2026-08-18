from __future__ import annotations

import json

from app.audit.models import AuditRecord
from app.config import DATA_DIR

MISSION_AUDIT_LOG = DATA_DIR / "mission_audit.jsonl"


def append_audit(record: AuditRecord) -> None:
    with open(MISSION_AUDIT_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record.model_dump()) + "\n")


def read_all_audit() -> list[AuditRecord]:
    if not MISSION_AUDIT_LOG.exists():
        return []
    records = []
    with open(MISSION_AUDIT_LOG, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(AuditRecord.model_validate_json(line))
    return records
