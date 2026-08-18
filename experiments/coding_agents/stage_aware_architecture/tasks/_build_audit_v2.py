"""Track 2 Phase 2C, Task 5 -- hidden_requirement_audit_v2.

Re-audits hidden requirements ONLY for the two replacement tasks
(java-dubbo-11781, java-logstash-14058). The 10 retained tasks' audit
entries are copied byte-identical from hidden_requirement_audit.json (V1)
-- never re-classified, never re-worded.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

TASKS_DIR = Path(__file__).resolve().parent
REMOVED_TASK_IDS = {"java-jackson-databind-3666", "java-jib-4144"}

NEW_ENTRIES = [
    {
        "task_id": "java-dubbo-11781",
        "source_field": "implicit_requirements",
        "source_index": 0,
        "original_item": (
            "The fix must apply consistently across every parsing path that builds the URL "
            "parameter map, not only the specific encoded nacos:// example the reporter hit -- a URL "
            "parsed without prior percent-decoding must agree with one parsed via the encoded path on "
            "what an empty value means."
        ),
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Describes a genuine cross-path consistency requirement recoverable from the issue's "
            "reproduction steps and the fact that the reporter's example is ONE specific encoded case "
            "among several parsing entry points -- does not name the internal method/branch "
            "(URLStrParser.addParam's isEncoded split), so it is not reducible to copying the gold patch."
        ),
        "scoring_eligible": True,
    },
    {
        "task_id": "java-dubbo-11781",
        "source_field": "implicit_requirements",
        "source_index": 1,
        "original_item": (
            "Callers that read an empty-valued parameter (e.g. registry client authentication setup "
            "reading username/password) must receive an actual empty string usable as 'no credential "
            "supplied', not a truthy non-empty placeholder that a downstream system could mistake for a "
            "real, literal credential value."
        ),
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Captures the WHY behind the fix (the reported NullPointerException and registration "
            "failure trace back to nacos rejecting the literal string 'username' as a credential) -- "
            "this consequence is inferable from the issue's stack trace but not stated as a requirement "
            "in so many words, and is not merely a restatement of the gold patch's two-line diff."
        ),
        "scoring_eligible": True,
    },
    {
        "task_id": "java-dubbo-11781",
        "source_field": "behavioral_constraints",
        "source_index": 0,
        "original_item": (
            "Parsing of every parameter that DOES carry a value, whether percent-encoded or not, must "
            "remain byte-for-byte unchanged -- this is a narrow correctness fix scoped only to the "
            "trailing-'=' empty-value case, not a rewrite of URL parameter parsing."
        ),
        "classification": "CONSTRAINT",
        "rationale": (
            "A regression-avoidance boundary: the fix must not touch the value-bearing branch of "
            "either parsing path. Directly supported by the gold patch's own shape (only the "
            "'value = name' -> 'value = \"\"' lines change, the surrounding logic is untouched)."
        ),
        "scoring_eligible": True,
    },
    {
        "task_id": "java-logstash-14058",
        "source_field": "implicit_requirements",
        "source_index": 0,
        "original_item": (
            "The dropped-events counter and last-error message must capture the SAME 'queue full, "
            "event silently discarded' condition that was previously only logged -- the fix turns an "
            "existing log-only error path into durable, queryable state, it does not add a separately "
            "triggered counter."
        ),
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Recoverable from the issue's own framing ('we introduced an error log for each dropped "
            "event... instead we should introduce a new metric') -- describes WHAT the metric must "
            "represent, not the specific field/class (droppedEvents LongAdder, lastError String) the "
            "gold patch happens to use."
        ),
        "scoring_eligible": True,
    },
    {
        "task_id": "java-logstash-14058",
        "source_field": "implicit_requirements",
        "source_index": 1,
        "original_item": (
            "The new gauges must be surfaced through the same monitoring-stats collection call that "
            "already reports the DLQ's other stats (storage policy, queue size), so a client reads them "
            "together in one request rather than needing a second endpoint."
        ),
        "classification": "CONSTRAINT",
        "rationale": (
            "An integration-shape requirement inferable from the issue's stated goal (monitor via "
            "'pipelines.<pipeline name>.dead_letter_queue') without naming the exact method "
            "(collectDlqStats) the gold patch extends."
        ),
        "scoring_eligible": True,
    },
    {
        "task_id": "java-logstash-14058",
        "source_field": "behavioral_constraints",
        "source_index": 0,
        "original_item": (
            "The existing max_queue_size/storage_policy/queue-size DLQ stats must continue to be "
            "reported exactly as before; the new dropped_events/last_error gauges are additive to the "
            "existing monitoring schema, not a replacement of it."
        ),
        "classification": "CONSTRAINT",
        "rationale": "Standard additive-change regression boundary, supported by the gold patch only adding new gauge calls alongside the pre-existing ones, never removing or altering them.",
        "scoring_eligible": True,
    },
    {
        "task_id": "java-logstash-14058",
        "source_field": "behavioral_constraints",
        "source_index": 1,
        "original_item": (
            "The issue explicitly states 'The same should be introduced in both DLQ functioning modes, "
            "when DLQ drop newer or older events' -- dropped-events tracking must not be implemented "
            "as if only the drop-newer storage policy exists."
        ),
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "A direct, explicit requirement quoted from the issue body itself -- included here (not in "
            "explicit_requirements) because it constrains HOW the explicit dropped_events/last_error "
            "requirement must be implemented across both storage policies, which an agent could easily "
            "miss by only handling the one path the gold patch's own visible diff emphasizes."
        ),
        "scoring_eligible": True,
    },
]


def main() -> None:
    v1_audit = json.loads((TASKS_DIR / "hidden_requirement_audit.json").read_text())
    retained_entries = [e for e in v1_audit["entries"] if e["task_id"] not in REMOVED_TASK_IDS]

    all_entries = retained_entries + NEW_ENTRIES

    from collections import Counter

    classification_counts = Counter(e["classification"] for e in all_entries)
    scoring_eligible_count = sum(1 for e in all_entries if e["scoring_eligible"])

    audit_v2 = {
        "schema_version": "track2-hidden-requirement-audit-v2",
        "supersedes": "hidden_requirement_audit.json (V1) -- V1 preserved unmodified",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_count": 12,
        "entry_count": len(all_entries),
        "classification_counts": dict(classification_counts),
        "scoring_eligible_count": scoring_eligible_count,
        "note": (
            "10 tasks' entries copied byte-identical from V1 (java-jackson-databind-3666 and "
            "java-jib-4144's entries excluded, those tasks removed from the benchmark). Only "
            "java-dubbo-11781 (3 entries) and java-logstash-14058 (4 entries) are newly audited in "
            "this version -- see NEW_ENTRIES in _build_audit_v2.py for the full authoring rationale."
        ),
        "entries": all_entries,
    }

    (TASKS_DIR / "hidden_requirement_audit_v2.json").write_text(json.dumps(audit_v2, indent=2))

    lines = [
        "# Hidden Requirement Audit — Benchmark V2",
        "",
        f"Total entries: {len(all_entries)} across 12 tasks. "
        f"Classification counts: {dict(classification_counts)}. "
        f"Scoring-eligible: {scoring_eligible_count}.",
        "",
        "10 tasks retained byte-identical from V1's audit. Only the 2 replacement tasks "
        "(java-dubbo-11781, java-logstash-14058) were newly audited for this version.",
        "",
        "## New entries (Phase 2C replacements)",
        "",
    ]
    for e in NEW_ENTRIES:
        lines.append(f"### {e['task_id']} — {e['source_field']}[{e['source_index']}] — {e['classification']} (scoring_eligible={e['scoring_eligible']})")
        lines.append("")
        lines.append(f"> {e['original_item']}")
        lines.append("")
        lines.append(f"**Rationale:** {e['rationale']}")
        lines.append("")
    (TASKS_DIR / "hidden_requirement_audit_v2.md").write_text("\n".join(lines))

    print(f"Wrote hidden_requirement_audit_v2.json ({len(all_entries)} entries)")
    print(f"classification_counts: {dict(classification_counts)}")
    print(f"scoring_eligible_count: {scoring_eligible_count}")


if __name__ == "__main__":
    main()
