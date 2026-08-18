# Track 2 Phase 2B — Task Environment Qualification

This document records HOW each of the 12 frozen Track 2 tasks' execution
environment was derived, and the qualification gate every task must clear
before Phase 3 (the real 180-run benchmark) may launch. It complements, and
does not duplicate, the raw evidence in
`experiments/coding_agents/stage_aware_architecture/tasks/environment_discovery_evidence.json`.

## Method

For every task, its OWN repository was shallow-checked-out at the exact
frozen `base_commit` (read-only, zero LLM calls) and inspected for its own
historical build/runtime metadata — `pyproject.toml`/`setup.py`/`setup.cfg`/
`tox.ini`/requirements files/CI workflows for Python; `pom.xml`/
`build.gradle`/wrapper files/CI workflows for Java. No runtime or build-tool
version was ever selected merely because it is the newest available today —
every selection below traces to a specific in-repo or PyPI/Maven-Central
citation.

## Toolchain acquisition

All toolchains are portable, no-admin-install archives/environments living
under `<repo_root>/.toolchains/` (gitignored), so they persist across
sessions without touching global PATH or requiring elevated permissions:

| Toolchain | Source | Notes |
|---|---|---|
| JDK 8 / 11 / 17 (Temurin) | Adoptium API (`api.adoptium.net`) | Windows x64, portable zip |
| Python 3.7 / 3.8 / 3.9 / 3.10 | `uv python install` (python-build-standalone) | Portable, relocatable |
| Python 3.6 | conda (`defaults` channel) | python-build-standalone does not ship 3.6; conda still does |
| Maven 3.9.9 | Apache archive | Fallback ONLY when a task's own repo has no Maven wrapper |

A first extraction attempt (into a deeply-nested session scratch path) was
silently truncated by Windows `MAX_PATH` limits — `.toolchains/jdk17` ended
up with 18 files instead of ~585, missing `lib/security/` entirely, which
surfaced downstream as a Gradle wrapper crypto-initialization crash
(`Can't read cryptographic policy directory: unlimited`). Fixed by
re-extracting directly into the short repo-local `.toolchains/` path. This is
the same class of issue Phase 2's git-checkout work already hit and fixed
via `core.longpaths` — recorded here because it is a DIFFERENT tool
(`unzip`, not `git`) hitting the same underlying OS limit.

A second platform issue: `subprocess.run(["bash", ...])` fails on Windows
with a garbled "file not found" error even when `shutil.which("bash")`
resolves correctly — Windows `CreateProcess` does not perform the same
PATH/extension lookup subprocess's own resolution does. Fixed by resolving
bash's absolute path once at import time (`sandbox.py::_BASH_EXE`) and always
invoking that, never a bare `"bash"` string — the same lesson Phase 2 already
learned for `python`/`pip`.

## Per-task runtime selection

See `tasks/environment_discovery_evidence.json` for the full evidence trail
and `runners/toolchain.py` for the machine-consumed mapping. Summary:

| task_id | language | runtime | selection basis |
|---|---|---|---|
| py-django-11179 | python | 3.7 | tox envlist `py37` (newest tested), `REQUIRED_PYTHON=(3,6)` floor |
| py-django-14997 | python | 3.10 | tox envlist `py310` (newest tested) |
| py-flask-4045 | python | 3.9 | tox envlist `py{39,38,37,36,py3}` (39 listed first) |
| py-pytest-7168 | python | 3.8 | CI matrix newest: `ubuntu-py38` |
| py-pytest-7373 | python | 3.9 | CI matrix newest: `ubuntu-py39` |
| py-sympy-15345 | python | 3.6 | `.travis.yml` newest: `python: 3.6` |
| java-mockito-3129 | java | 17 | CI workflow explicit `java-version: 17` |
| java-jackson-core-183 | java | 8 | weakest evidence — no in-repo pin found; JDK 8 chosen as the safe floor for a pre-2.6 jackson-core module (documented as an inference, not a confirmed pin) |
| java-gson-1093 | java | 8 | pom.xml `maven-compiler-plugin` target=1.6; JDK 8 is the newest Temurin release still supporting `-target 6` |
| java-jib-4144 | java | 11 | CI matrix `java: [8, 11]` + sonar workflow pins 11 |
| java-jackson-databind-3666 | java | 11 | CI matrix `java_version: ["8","11"]`, explicit comment ruling out JDK 17 |
| java-logstash-16579 | java | 11 | build.gradle explicit `sourceCompatibility = JavaVersion.VERSION_11` |

Build-tool preference: a repository's own wrapper (`mvnw`/`gradlew`) is
always preferred over the qualification-acquired global Maven fallback.
Only java-jackson-core-183 and java-gson-1093 have no wrapper and use the
global Maven.

## py-flask-4045 dependency reconstruction

Phase 2's plain `pip install -e .` resolved Werkzeug/Jinja2/etc. to
whatever was newest on PyPI at install time — many major versions ahead of
what this Flask 2.0.0-era commit expects, producing a real import/startup
failure that is NOT the benchmark's intended bug.

Reconstructed pins: `Werkzeug==2.0.0`, `Jinja2==3.0.0`, `MarkupSafe==2.0.0`,
`itsdangerous==2.0.0`, `click==8.0.0`. Evidence: Flask's own `CHANGES.rst`
for the "Version 2.0.0 / Released 2021-05-11" entry explicitly states
"Bump minimum versions of other Pallets projects: Werkzeug >= 2, Jinja2 >= 3,
MarkupSafe >= 2, ItsDangerous >= 2, Click >= 8", and PyPI's release history
shows every one of those five packages hit its exact stable release on that
same date — 2 days before this task's `base_commit`. Applied as a pip
constraints file (`-c`) on every install in the workspace, never chosen by
trial-and-error.

## Python compatibility-shim audit

Phase 2 unconditionally upgraded `setuptools` in every Python workspace
(needed because `distutils` was removed from the Python 3.12+ stdlib).
Phase 2B makes this conditional on the SELECTED interpreter's version
(`sandbox.py::_establish_python_dependencies`). Since every one of the 6
frozen Python tasks selects Python 3.6–3.10 (all of which ship stdlib
`distutils` natively), the shim is classified **NOT_REQUIRED** for all 6 and
is not injected. The only compatibility shim actually applied to any task is
py-flask-4045's dependency-pin constraints file, classified
**REQUIRED_BY_HOST_COMPATIBILITY** (restores install compatibility only,
does not alter Flask's own behavior under test).

## Two additional fixes found during gold round-trip execution

The gold round-trip (below) surfaced two more environment-fidelity issues,
both fixed with the same evidence-based discipline as the Flask pin
reconstruction:

- **py-pytest-7168 / py-pytest-7373** (pytest testing itself): pytest
  self-versions via `setuptools_scm`'s `use_scm_version` (`setup.py`), which
  derives its version from git tag history. The sandbox's uniform shallow
  clone (`git fetch --depth 1`) has no tags, so `setuptools_scm` fell back to
  `0.1.dev1+g<hash>` — which failed pytest's own `tox.ini` `[pytest]
  minversion = 2.0` self-check before any test could even collect (exit code
  4, a usage error, not a real test failure). Fixed by setting
  `SETUPTOOLS_SCM_PRETEND_VERSION` during install to a value derived from
  each task's own `doc/en/changelog.rst` (the most recent released version
  before that task's `base_commit`, +1 patch, `.dev1` suffix — matching
  `setuptools_scm`'s own default scheme). This only satisfies a version-string
  gate; it does not change any test's behavior.
- **java-mockito-3129**: the frozen `test_command`
  (`./gradlew compileTestJava test --tests DefaultMockitoPluginsTest`) uses
  an UNQUALIFIED Gradle task name. Gradle CLI semantics run an unqualified
  task name in *every* project of a multi-project build, all sharing the same
  `--tests` filter — so ~15 unrelated submodules (which don't contain
  `DefaultMockitoPluginsTest`, verified to live in the ROOT project's own
  `src/test/java/...`) failed with Gradle's default "No tests found for
  given includes" build failure, even though the intended target passed.
  Fixed by scoping the task path to `:test` (root-project-only, Gradle's
  colon-qualified syntax) — same task, same filter, targets exactly what the
  frozen FAIL_TO_PASS/PASS_TO_PASS ids ask for, without incidentally
  invoking (and failing) unrelated submodules.

## Known blockers (not fixed — genuine environment-reproducibility limits)

- **java-jackson-databind-3666**: `ENVIRONMENT_FAILURE`. Its `pom.xml`
  parent is `com.fasterxml.jackson:jackson-base:2.14.1-SNAPSHOT`. Traced
  through four independent sources: `FasterXML/jackson-base` GitHub repo
  does not exist (404); `FasterXML/jackson-parent`'s `2.14` branch has no
  `jackson-base` submodule; Maven Central has never published any `2.14.x`
  `jackson-base` release; three Sonatype snapshot hosts
  (`oss.sonatype.org`, `s01.oss.sonatype.org`, `central.sonatype.com`) all
  return 404 for this exact coordinate. The artifact is genuinely gone, not
  a transient resolution failure — no evidence-based reconstruction path was
  found.
- **java-jib-4144**: `INVALID_GOLD_ROUNDTRIP`. The gold patch applies
  cleanly, but the frozen `test_command` (`./gradlew jib-cli:test
  jib-plugins-common:test`) runs each module's ENTIRE test suite as one
  pass/fail gate. `jib-cli`'s suite has pre-existing failures unrelated to
  the gold patch — confirmed present in BOTH the unpatched baseline and the
  patched state: a commons-text/SnakeYAML templating error in
  `BuildFilesTest`, and a JDK-version-detection assertion in
  `JarFilesTest` that expects the default base image to reflect Java 21
  (observed instead reflecting the JDK actually resolved for that test JVM).
  Since these failures are unrelated to the actual gold-patch defect (which
  lives in `jib-plugins-common`, not `jib-cli`) and the frozen test command's
  granularity offers no way to exclude them without narrowing the frozen
  test scope itself, this is recorded as a genuine limit rather than patched
  around.

## Gold round-trip qualification (Task 6)

`runners/_run_gold_roundtrip.py` — zero LLM calls — runs, for every task:
fresh sandbox → exact commit → evaluator `test_patch` → intended baseline
failure → apply the GOLD patch → target tests pass → regression tests →
destroy sandbox. Results: `results/gold_roundtrip.json`.

See the Phase 2B final report for the per-task qualification_status and the
overall READY count. The environment manifest (`tasks/environment_manifest.json`)
is frozen ONLY if all 12 tasks reach READY — see
`runners/_build_environment_manifest.py`. If any task is not READY, that
script refuses to write a manifest and prints the blocker(s) instead.
