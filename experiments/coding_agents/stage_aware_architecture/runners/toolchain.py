"""Track 2 Phase 2B, Tasks 1/3 -- per-task runtime/build-tool selection.

Maps each of the 12 frozen tasks to the SPECIFIC runtime it needs, per the
evidence recorded in tasks/environment_discovery_evidence.json. Nothing here
picks a version because it is merely the newest available; every entry below
has a one-line reason traceable to that evidence file.

All toolchains are acquired as portable, no-admin-install archives/envs and
live under `<repo_root>/.toolchains/` (gitignored) so they persist across
sessions without polluting global PATH or requiring elevated permissions:
  - JDK 8 / 11 / 17: Eclipse Temurin, downloaded from Adoptium's API
  - Python 3.7 / 3.8 / 3.9 / 3.10: portable python-build-standalone builds via `uv python install`
  - Python 3.6: a conda env (python-build-standalone does not ship 3.6; conda's
    defaults channel still does), since py-sympy-15345's own CI matrix
    (.travis.yml) tops out at Python 3.6
  - Maven 3.9.9: Apache archive, used only as a fallback when a task's own repo
    has no Maven wrapper (jackson-core, gson) -- when a repo DOES ship a
    wrapper (mvnw/gradlew), the wrapper is always preferred over this global
    Maven, per the Phase 2B brief's explicit instruction.
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
TOOLCHAINS_DIR = REPO_ROOT / ".toolchains"


# --------------------------------------------------------------------- Java
JDK_HOMES = {
    "8": TOOLCHAINS_DIR / "jdk8",
    "11": TOOLCHAINS_DIR / "jdk11",
    "17": TOOLCHAINS_DIR / "jdk17",
    "21": TOOLCHAINS_DIR / "jdk21",
}

GLOBAL_MAVEN_HOME = TOOLCHAINS_DIR / "maven"

# task_id -> (jdk_version, selection_source, one-line reason). Mirrors
# tasks/environment_discovery_evidence.json::java_tasks; this is the
# machine-consumed projection of that evidence, not a second source of truth
# -- see tests/test_track2_phase2b.py::test_jdk_selection_matches_evidence_file
# for the cross-check that keeps the two from drifting apart.
JAVA_TASK_JDK = {
    "java-mockito-3129": "17",
    "java-jackson-core-183": "8",
    "java-gson-1093": "8",
    "java-jib-4144": "11",
    "java-jackson-databind-3666": "11",
    "java-logstash-16579": "11",
    # Phase 2C Task 4/7 -- Benchmark V2 replacement candidates.
    # dubbo: pom.xml declares java_source_version=java_target_version=1.8;
    # CI's actual "Build Dubbo with Maven" install step (the one that runs
    # tests, not the separate license-check compile pass) uses JDK 8.
    "java-dubbo-11781": "8",
    # logstash-14058: this exact commit's own .ci/java-versions.properties
    # declares LS_BUILD_JAVA=openjdk11 (same JDK as the already-qualified
    # java-logstash-16579, whose build.gradle also targets VERSION_11 at its
    # later commit -- consistent evidence, not reused by assumption).
    "java-logstash-14058": "11",
    # Phase 2D -- smoke-only task, never part of Benchmark V2 (see
    # tasks/smoke_task_manifest.json). subprojects/java21/java21.gradle
    # explicitly declares `toolchain { languageVersion = JavaLanguageVersion.of(21) }`
    # AND guards its own test task with
    # `if (!JavaVersion.current().isCompatibleWith(VERSION_21)) enabled = false` --
    # JavaVersion.current() is the JVM running the Gradle DAEMON itself, so
    # the only way this test actually runs (rather than being silently
    # skipped as a vacuous pass) is to launch gradlew itself under JDK 21.
    "smoke-java-mockito-3167": "21",
}

# task_id -> preferred build tool invocation, when the repo ships its own
# wrapper (mvnw/mvnw.cmd or gradlew/gradlew.bat). "none" means the repo has no
# wrapper and the qualification-acquired global Maven must be used instead.
JAVA_TASK_WRAPPER = {
    "java-mockito-3129": "gradlew",
    "java-jackson-core-183": "none",
    "java-gson-1093": "none",
    "java-jib-4144": "gradlew",
    "java-jackson-databind-3666": "mvnw",
    "java-logstash-16579": "gradlew",
    "java-dubbo-11781": "mvnw",  # confirmed present at this commit via GitHub API
    "java-logstash-14058": "gradlew",  # same repo/wrapper convention as java-logstash-16579
    "smoke-java-mockito-3167": "gradlew",  # same repo/wrapper as java-mockito-3129
}

# task_id -> Maven reactor-scoping args, for mvnw tasks whose target module
# depends on SIBLING modules within the same multi-module build (e.g.
# dubbo-container-api depends on dubbo-common). A plain `mvn
# dependency:resolve` treats a sibling module as an external artifact to
# fetch from a remote repo and fails with "was not found in
# https://repository.apache.org/snapshots" -- it isn't missing, it just
# hasn't been built+installed to the local repo yet by THIS reactor. Scoping
# with -pl/-am and using `install` (which builds+installs exactly the
# needed subset) resolves this correctly. Tasks not listed here keep the
# unscoped `dependency:resolve` behavior unchanged (e.g.
# java-jackson-databind-3666's failure is a genuinely unresolvable EXTERNAL
# parent SNAPSHOT, not a reactor-sibling issue -- this mechanism would not
# have fixed it, so it is deliberately not applied there).
JAVA_TASK_MAVEN_REACTOR_SCOPE = {
    "java-dubbo-11781": ["-pl", "dubbo-common", "-am"],
}


def jdk_home(task_id: str) -> Path:
    version = JAVA_TASK_JDK[task_id]
    home = JDK_HOMES[version]
    if not home.exists():
        raise FileNotFoundError(
            f"JDK {version} required by {task_id} not found at {home}. "
            "Run the toolchain acquisition step (see docs/environment-qualification.md) first."
        )
    return home


# ------------------------------------------------------------------- Python
# task_id -> (python_version, interpreter_path_relative_to_TOOLCHAINS_DIR).
# Mirrors tasks/environment_discovery_evidence.json::python_tasks.
PYTHON_TASK_VERSION = {
    "py-django-11179": "3.7",
    "py-django-14997": "3.10",
    "py-flask-4045": "3.9",
    "py-pytest-7168": "3.8",
    "py-pytest-7373": "3.9",
    "py-sympy-15345": "3.6",
    # Phase 2D -- smoke-only task, never part of Benchmark V2. pyproject.toml
    # declares requires-python >= 3.7.2; CI tests [3.7, 3.8, 3.9, 3.10, 3.11].
    # 3.10 chosen as the newest already-acquired interpreter within the
    # tested matrix (same convention as the frozen V2 tasks).
    "smoke-py-pylint-7993": "3.10",
}

_UV_PYTHON_DIRS = {
    "3.7": "uv-python/cpython-3.7.9-windows-x86_64-none/python.exe",
    "3.8": "uv-python/cpython-3.8.20-windows-x86_64-none/python.exe",
    "3.9": "uv-python/cpython-3.9.20-windows-x86_64-none/python.exe",
    "3.10": "uv-python/cpython-3.10.15-windows-x86_64-none/python.exe",
    "3.6": "conda-py36/python.exe",  # provisioned via conda, not uv -- see module docstring
}


def python_interpreter(task_id: str) -> Path:
    version = PYTHON_TASK_VERSION[task_id]
    rel = _UV_PYTHON_DIRS[version]
    path = TOOLCHAINS_DIR / rel
    if not path.exists():
        raise FileNotFoundError(
            f"Python {version} required by {task_id} not found at {path}. "
            "Run the toolchain acquisition step (see docs/environment-qualification.md) first."
        )
    return path


# --------------------------------------------------------- Gradle task-scoping fixes
# java-mockito-3129's frozen test_command is
# "./gradlew compileTestJava test --tests DefaultMockitoPluginsTest". Gradle
# CLI semantics: an UNQUALIFIED task name ("test") runs that task in EVERY
# project of the multi-project build, all sharing the same --tests filter --
# so every submodule that doesn't happen to contain
# DefaultMockitoPluginsTest (verified: it lives in the ROOT project's own
# src/test/java/..., not any submodule) fails with Gradle's default
# "No tests found for given includes" build failure, even though the
# intended target (the root project's own :test task) passes fine. Scoping
# the task path to ":test" (root project only, Gradle's colon-qualified task
# syntax) targets the SAME task with the SAME filter -- it verifies exactly
# what the frozen FAIL_TO_PASS/PASS_TO_PASS ids ask for, it just stops
# Gradle from ALSO attempting (and failing) the same filter against ~15
# unrelated submodules. This is a task-scoping fix, not a change to what is
# being tested.
JAVA_GRADLE_TASK_SCOPE_FIXES = {
    "java-mockito-3129": {"test": ":test"},
}


# --------------------------------------------------------- setuptools_scm pretend version
# py-pytest-7168 / py-pytest-7373: pytest self-versions via setuptools_scm's
# `use_scm_version` (setup.py), which derives its version from git tag
# history. A SHALLOW clone (`git fetch --depth 1`, used uniformly by the
# sandbox for every task) has NO tags, so setuptools_scm falls back to a
# bogus "0.1.dev1+g<hash>" version -- which then fails pytest's own
# `tox.ini`'s `[pytest] minversion = 2.0` self-check before any test can even
# collect (pytest exits 4, "usage error"). This only bites pytest's own repo
# (it is the one task pair that tests itself), not the other 10 tasks.
# Fix: set SETUPTOOLS_SCM_PRETEND_VERSION during install, to a value >= 2.0
# so the internal gate passes -- it does not change any test's behavior or
# outcome, only satisfies a version-string check. Value is evidence-based
# (each task's own doc/en/changelog.rst: the most recent released version
# before that task's base_commit date, +1 patch +".dev1", matching
# setuptools_scm's own default "guess-next-dev" scheme), never guessed.
SETUPTOOLS_SCM_PRETEND_VERSION = {
    "py-pytest-7168": "5.4.2.dev1",  # last release before commit (2020-05-05) was 5.4.1 (2020-03-13)
    "py-pytest-7373": "5.4.4.dev1",  # last release before commit (2020-06-15) was 5.4.3 (2020-06-02)
}


# --------------------------------------------------------- Flask dependency pins
# py-flask-4045 (Task 4): the exact historically-compatible pin set,
# reconstructed from CHANGES.rst's minimum-version bump note plus each
# package's own PyPI release date landing on 2021-05-11 (2 days before the
# task's base_commit) -- see environment_discovery_evidence.json for the full
# evidence trail. NEVER chosen by trial-and-error.
FLASK_DEPENDENCY_PINS = {
    "Werkzeug": "2.0.0",
    "Jinja2": "3.0.0",
    "MarkupSafe": "2.0.0",
    "itsdangerous": "2.0.0",
    "click": "8.0.0",
}
