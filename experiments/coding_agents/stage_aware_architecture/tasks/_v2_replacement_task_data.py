"""Track 2 Phase 2C, Task 5 -- hand-authored ground truth for the two
Benchmark V2 replacement tasks (java-dubbo-11781, java-logstash-14058).

Same discipline as _freeze_source_data.py: requirement breakdowns written by
reading each task's real GitHub issue text, gold patch, and hidden test
patch. Source: ByteDance-Seed/Multi-SWE-bench_mini (same source as the
original 6 Java tasks), instance_ids apache__dubbo-11781 and
elastic__logstash-14058. Raw dataset records cached at
<scratchpad>/apache__dubbo-11781.json and
<scratchpad>/elastic__logstash-14058.json during Phase 2C candidate
screening/qualification -- see tasks/v2_candidate_screening.md and
docs/environment-qualification.md's Phase 2C section for the full
selection/qualification evidence trail.
"""
from __future__ import annotations

REPLACEMENT_TASKS = [
    {
        "task_id": "java-dubbo-11781",
        "source_instance_id": "apache__dubbo-11781",
        "repository": "apache/dubbo",
        "base_commit": "d0a1bd014331483c19208b831c4f6b488654a508",
        "language": "java",
        "task_type": "bug_fix",
        "difficulty": "medium",
        "source_benchmark": "Multi-SWE-bench_mini",
        "problem_statement": (
            "Dubbo service auth failed\n\n"
            "### Environment\n\n* Dubbo version: 3.1.6\n* Operating System version: MacOS 13.2.1\n"
            "* Java version: 1.8.0_362\n\n### Steps to reproduce this issue\n\n"
            "1. provider and consumer are configured in the same application\n"
            "2. application config: dubbo.registry.address = "
            "nacos://${spring.cloud.nacos.server-addr}?username=${spring.cloud.nacos.username}"
            "&password=${spring.cloud.nacos.password}&namespace=${spring.cloud.nacos.discovery.namespace}\n"
            "3. actual params: spring.cloud.nacos.server-addr=10.20.0.100:8848, "
            "spring.cloud.nacos.username='', spring.cloud.nacos.password='', "
            "spring.cloud.nacos.discovery.namespace=''\n"
            "4. at runtime dubbo.registry.address resolves to "
            "nacos://10.20.0.100:8848?username=&password=&namespace=\n"
            "5. dubbo parses this URL's empty-valued parameters as username=username, "
            "password=password, namespace=namespace (the parameter's own name, not an empty string)\n\n"
            "### Expected Behavior\n\nThe empty-valued parameters should parse to empty strings, "
            "not to the parameter's own name, and the service should start normally.\n\n"
            "### Actual Behavior\n\nDubbo service register failed with a NullPointerException during "
            "unexport/destroy, then the application exits, because the nacos client rejects the "
            "literal strings 'username'/'password' as invalid auth credentials."
        ),
        "environment_setup": (
            "JDK 8, Maven wrapper (./mvnw) from the Dubbo source checkout at base_commit. "
            "dubbo-common module and its reactor dependencies."
        ),
        "explicit_requirements": [
            "When a URL query parameter has no value (the string ends at 'name=' with nothing "
            "following), the parsed parameter value must be an empty string, not the parameter's own name.",
        ],
        "implicit_requirements": [
            "The fix must apply consistently across every parsing path that builds the URL parameter "
            "map, not only the specific encoded nacos:// example the reporter hit -- a URL parsed "
            "without prior percent-decoding must agree with one parsed via the encoded path on what "
            "an empty value means.",
            "Callers that read an empty-valued parameter (e.g. registry client authentication setup "
            "reading username/password) must receive an actual empty string usable as 'no credential "
            "supplied', not a truthy placeholder that a downstream system could mistake for a real, "
            "literal credential value.",
        ],
        "behavioral_constraints": [
            "Parsing of every parameter that DOES carry a value, whether percent-encoded or not, must "
            "remain byte-for-byte unchanged -- this is a narrow correctness fix scoped only to the "
            "trailing-'=' empty-value case, not a rewrite of URL parameter parsing.",
        ],
        "test_command": (
            "./mvnw -pl dubbo-common -am test -Dtest=URLTest,URLStrParserTest -DfailIfNoTests=false "
            "-Dcheckstyle.skip=true -Dcheckstyle_unix.skip=true -Drat.skip=true -Dmaven.javadoc.skip=true "
            "--batch-mode --no-transfer-progress"
        ),
    },
    {
        "task_id": "java-logstash-14058",
        "source_instance_id": "elastic__logstash-14058",
        "repository": "elastic/logstash",
        "base_commit": "1c851bb15c6d8651be591f3c9389116536d22770",
        "language": "java",
        "task_type": "feature",
        "difficulty": "high",
        "source_benchmark": "Multi-SWE-bench_mini",
        "problem_statement": (
            "Add new metric to track the discarded events in DLQ and the last error string\n\n"
            "Related to comment https://github.com/elastic/logstash/pull/13923#discussion_r855201332.\n\n"
            "Logstash has to avoid potentially cluttering the logs with a big number of almost identical "
            "log lines. With PR #13923 we introduced an error log for each dropped event. Instead we "
            "should introduce a new metric, to track the number of dropped events plus a last_error "
            "string metric that captures such errors.\n\n"
            "The same should be introduced in both DLQ functioning modes, when DLQ drops newer or "
            "older events.\n\nRelates #13923"
        ),
        "environment_setup": (
            "JDK 11, Gradle wrapper (./gradlew) from the Logstash source checkout at base_commit "
            "(logstash-core Java module)."
        ),
        "explicit_requirements": [
            "Expose a dropped_events counter and a last_error string for the dead-letter-queue writer, "
            "reachable via the monitoring API path pipelines.<pipeline name>.dead_letter_queue.",
        ],
        "implicit_requirements": [
            "The dropped-events counter and last-error message must capture the SAME 'queue full, "
            "event silently discarded' condition that was previously only logged -- the fix turns an "
            "existing log-only error path into durable, queryable state, it does not add a separately "
            "triggered counter.",
            "The new gauges must be surfaced through the same monitoring-stats collection call that "
            "already reports the DLQ's other stats (storage policy, queue size), so a client reads "
            "them together in one request rather than needing a second endpoint.",
        ],
        "behavioral_constraints": [
            "The existing max_queue_size/storage_policy/queue-size DLQ stats must continue to be "
            "reported exactly as before; the new dropped_events/last_error gauges are additive to the "
            "existing monitoring schema, not a replacement of it.",
            "The issue explicitly states 'The same should be introduced in both DLQ functioning "
            "modes, when DLQ drop newer or older events' -- dropped-events tracking must not be "
            "implemented as if only the drop-newer storage policy exists.",
        ],
        "test_command": "./gradlew :logstash-core:compileTestJava",
    },
]
