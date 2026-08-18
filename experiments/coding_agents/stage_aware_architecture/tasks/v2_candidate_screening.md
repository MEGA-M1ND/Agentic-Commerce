# Benchmark V2 — replacement candidate screening (Phase 2C, Tasks 2/3)

Source: `ByteDance-Seed/Multi-SWE-bench_mini` (same source as all 6 original
Java tasks), `multi_swe_bench_mini.jsonl`, filtered to `language == "java"`
(50 total Java instances). Screening used ONLY dataset metadata (repo,
title, issue body, difficulty, `f2p_tests`/`p2p_tests` counts), each
repository's own `pom.xml`/`build.gradle`/CI configuration fetched via the
GitHub API/raw content, and — where noted — real gold-round-trip execution.
**No model output of any kind was used to select or rank candidates.**

Both open slots need to preserve V1's exact removed-task profile to hit
4 low / 4 medium / 4 high and 9 bug_fix / 3 feature overall: one **medium
difficulty** replacement (mirrors `java-jib-4144`) and one **high
difficulty** replacement (mirrors `java-jackson-databind-3666`).

## Systemic finding that shaped screening

Checked the `<parent>` POM of `java-jackson-databind-3666` (the artifact
that made it `ENVIRONMENT_FAILURE`) against two other Jackson-family
candidates at different eras:

| task | branch | parent artifact | resolvable? |
|---|---|---|---|
| java-jackson-core-183 (already-qualified, V1) | — | `jackson-parent:2.5` | yes — real published Maven Central release |
| fasterxml/jackson-databind-3666 (being replaced) | 2.14 | `jackson-base:2.14.1-SNAPSHOT` | **no** |
| fasterxml/jackson-databind-4228 | 2.17 | `jackson-base:2.17.0-SNAPSHOT` | **no** |
| fasterxml/jackson-databind-3371 | 2.14 | `jackson-base:2.14.0-SNAPSHOT` | **no** |
| fasterxml/jackson-core-1016 | — | `jackson-base:2.16.0-SNAPSHOT` | **no** |
| fasterxml/jackson-dataformat-xml-590 | 2.15 | `jackson-base:2.15.0-rc3-SNAPSHOT` | **no** |

This means the `java-jackson-databind-3666` failure is **not specific to
that one instance** — it's a property of FasterXML's entire post-2014
"jackson-base" reactor-parent convention (an internal SNAPSHOT artifact
never published standalone; normally resolved by building the whole
`jackson-parent` superproject locally, which this dataset's per-instance
task framing doesn't include). Any Jackson-family instance from this era —
core, databind, dataformat-xml, or otherwise — inherits the same
unresolvable-parent risk. **The entire 2023-era Jackson-family candidate
pool was excluded on this basis**, not case-by-case guessing.

## MEDIUM slot candidates (>=3)

| candidate | repo | f2p/p2p | build system | required JDK | risk |
|---|---|---|---|---|---|
| **apache/dubbo-11781** (SELECTED) | apache/dubbo | 1/188 | Maven wrapper (`mvnw` confirmed present) | 8 (evidence below) | new repo, unproven build, but real published parent (`org.apache:apache:23`) |
| fasterxml/jackson-core-1016 | FasterXML/jackson-core | 1/172 | Maven, no wrapper | n/a | **excluded**: `jackson-base:2.16.0-SNAPSHOT` parent, same systemic issue as the task being replaced |
| googlecontainertools/jib-4035 | GoogleContainerTools/jib | 1/60 | Gradle wrapper | 11 (same as jib-4144) | **excluded**: same repo/module (`jib-cli`) as `java-jib-4144`, the task being replaced for containing pre-existing unrelated test failures in that exact module's test suite — reusing it carries the same class of risk |

dubbo evidence: `pom.xml` declares `java_source_version=1.8`/
`java_target_version=1.8`; `.github/workflows/build-and-test-pr.yml`'s
`build-source` job (the one that actually runs `./mvnw ... install`, not
the separate license-check compile pass) sets up JDK 8. `<parent>` is
`org.apache:apache:23` — the standard, always-available ASF parent POM
(not a project-internal SNAPSHOT).

## HIGH slot candidates (>=3)

| candidate | repo | f2p/p2p | build system | required JDK | risk |
|---|---|---|---|---|---|
| **elastic/logstash-14058** (SELECTED) | elastic/logstash | 1/154 | Gradle wrapper (same repo as `java-logstash-16579`) | 11 (evidence below) | low — same repo/toolchain as an already-READY V1 task; content is a distinct DLQ-metrics feature, not overlapping with 16579's BufferedTokenizer fix |
| elastic/logstash-13997 | elastic/logstash | 1/154 | Gradle wrapper | 11 (same repo) | reserve alternate — distinct content (secret-leak-in-debug-log fix), not attempted since the primary candidate succeeded |
| fasterxml/jackson-databind-4228 | FasterXML/jackson-databind | 1/634 | Maven, no wrapper | n/a | **excluded**: `jackson-base:2.17.0-SNAPSHOT` parent, same systemic issue |

Also considered and rejected without gold-round-trip attempt:
`elastic/logstash-16968` and `elastic/logstash-17020` — both are the
*original fix* and an *8.18 backport* of the exact same BufferedTokenizer
bug already represented by the retained `java-logstash-16579` (an 8.15
backport of that same fix); using either would create near-duplicate task
content rather than genuine benchmark diversity, independent of
environment risk.

logstash-14058 evidence: this exact commit's own `.ci/java-versions.properties`
declares `LS_BUILD_JAVA=openjdk11` / `LS_RUNTIME_JAVA=openjdk11` —
authoritative, commit-specific evidence (not reused by assumption from
`java-logstash-16579`, which is a different, later commit; that task's own
`build.gradle` independently targets `VERSION_11` too, so the two lines of
evidence agree without one being derived from the other).

## Selected replacements

- **java-dubbo-11781** — replaces `java-jib-4144` (medium, feature -> bug_fix; see distribution note below)
- **java-logstash-14058** — replaces `java-jackson-databind-3666` (high, bug_fix -> feature; see distribution note below)

Difficulty is preserved exactly (medium-for-medium, high-for-high).
Task-type is preserved in aggregate (9 bug_fix / 3 feature across all 12,
same as V1) even though it flips per-slot: `java-jib-4144` (feature) is
replaced by `java-dubbo-11781` (bug_fix), and
`java-jackson-databind-3666` (bug_fix) is replaced by
`java-logstash-14058` (feature) — net zero change to the 9/3 split.
