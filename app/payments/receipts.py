from __future__ import annotations

import json

from app.config import TRANSACTIONS_LOG
from app.payments.models import TransactionRecord


def append_transaction(record: TransactionRecord) -> None:
    with open(TRANSACTIONS_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record.model_dump()) + "\n")


def read_all_transactions() -> list[TransactionRecord]:
    if not TRANSACTIONS_LOG.exists():
        return []
    records = []
    with open(TRANSACTIONS_LOG, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(TransactionRecord.model_validate_json(line))
    return records
