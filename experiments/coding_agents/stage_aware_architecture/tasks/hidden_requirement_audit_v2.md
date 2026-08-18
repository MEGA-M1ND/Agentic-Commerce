# Hidden Requirement Audit — Benchmark V2

Total entries: 33 across 12 tasks. Classification counts: {'IMPLEMENTATION_SPECIFIC_HINT': 7, 'CONSTRAINT': 14, 'BEHAVIORAL_REQUIREMENT': 12}. Scoring-eligible: 26.

10 tasks retained byte-identical from V1's audit. Only the 2 replacement tasks (java-dubbo-11781, java-logstash-14058) were newly audited for this version.

## New entries (Phase 2C replacements)

### java-dubbo-11781 — implicit_requirements[0] — BEHAVIORAL_REQUIREMENT (scoring_eligible=True)

> The fix must apply consistently across every parsing path that builds the URL parameter map, not only the specific encoded nacos:// example the reporter hit -- a URL parsed without prior percent-decoding must agree with one parsed via the encoded path on what an empty value means.

**Rationale:** Describes a genuine cross-path consistency requirement recoverable from the issue's reproduction steps and the fact that the reporter's example is ONE specific encoded case among several parsing entry points -- does not name the internal method/branch (URLStrParser.addParam's isEncoded split), so it is not reducible to copying the gold patch.

### java-dubbo-11781 — implicit_requirements[1] — BEHAVIORAL_REQUIREMENT (scoring_eligible=True)

> Callers that read an empty-valued parameter (e.g. registry client authentication setup reading username/password) must receive an actual empty string usable as 'no credential supplied', not a truthy non-empty placeholder that a downstream system could mistake for a real, literal credential value.

**Rationale:** Captures the WHY behind the fix (the reported NullPointerException and registration failure trace back to nacos rejecting the literal string 'username' as a credential) -- this consequence is inferable from the issue's stack trace but not stated as a requirement in so many words, and is not merely a restatement of the gold patch's two-line diff.

### java-dubbo-11781 — behavioral_constraints[0] — CONSTRAINT (scoring_eligible=True)

> Parsing of every parameter that DOES carry a value, whether percent-encoded or not, must remain byte-for-byte unchanged -- this is a narrow correctness fix scoped only to the trailing-'=' empty-value case, not a rewrite of URL parameter parsing.

**Rationale:** A regression-avoidance boundary: the fix must not touch the value-bearing branch of either parsing path. Directly supported by the gold patch's own shape (only the 'value = name' -> 'value = ""' lines change, the surrounding logic is untouched).

### java-logstash-14058 — implicit_requirements[0] — BEHAVIORAL_REQUIREMENT (scoring_eligible=True)

> The dropped-events counter and last-error message must capture the SAME 'queue full, event silently discarded' condition that was previously only logged -- the fix turns an existing log-only error path into durable, queryable state, it does not add a separately triggered counter.

**Rationale:** Recoverable from the issue's own framing ('we introduced an error log for each dropped event... instead we should introduce a new metric') -- describes WHAT the metric must represent, not the specific field/class (droppedEvents LongAdder, lastError String) the gold patch happens to use.

### java-logstash-14058 — implicit_requirements[1] — CONSTRAINT (scoring_eligible=True)

> The new gauges must be surfaced through the same monitoring-stats collection call that already reports the DLQ's other stats (storage policy, queue size), so a client reads them together in one request rather than needing a second endpoint.

**Rationale:** An integration-shape requirement inferable from the issue's stated goal (monitor via 'pipelines.<pipeline name>.dead_letter_queue') without naming the exact method (collectDlqStats) the gold patch extends.

### java-logstash-14058 — behavioral_constraints[0] — CONSTRAINT (scoring_eligible=True)

> The existing max_queue_size/storage_policy/queue-size DLQ stats must continue to be reported exactly as before; the new dropped_events/last_error gauges are additive to the existing monitoring schema, not a replacement of it.

**Rationale:** Standard additive-change regression boundary, supported by the gold patch only adding new gauge calls alongside the pre-existing ones, never removing or altering them.

### java-logstash-14058 — behavioral_constraints[1] — BEHAVIORAL_REQUIREMENT (scoring_eligible=True)

> The issue explicitly states 'The same should be introduced in both DLQ functioning modes, when DLQ drop newer or older events' -- dropped-events tracking must not be implemented as if only the drop-newer storage policy exists.

**Rationale:** A direct, explicit requirement quoted from the issue body itself -- included here (not in explicit_requirements) because it constrains HOW the explicit dropped_events/last_error requirement must be implemented across both storage policies, which an agent could easily miss by only handling the one path the gold patch's own visible diff emphasizes.
