# Track 2 — Frozen Environment Manifest

Frozen: 2026-08-16T11:35:52Z  |  Benchmark version: `track2-stage-aware-env-v2`  |  12/12 READY

After this freeze, environment changes require a new benchmark version.

| task_id | language | runtime | build tool | shims | status |
|---|---|---|---|---|---|
| java-dubbo-11781 | java | temurin 8 | maven (apache-maven-3.8.1-bin.zip) | - | READY |
| java-gson-1093 | java | temurin 8 | maven | - | READY |
| java-jackson-core-183 | java | temurin 8 | maven | - | READY |
| java-logstash-14058 | java | temurin 11 | gradle (gradle-7.3.1-bin.zip) | - | READY |
| java-logstash-16579 | java | temurin 11 | gradle (gradle-8.7-bin.zip) | - | READY |
| java-mockito-3129 | java | temurin 17 | gradle (gradle-8.2-bin.zip) | - | READY |
| py-django-11179 | python | cpython 3.7 | pip + tox (no compiled/native build step) | - | READY |
| py-django-14997 | python | cpython 3.10 | pip + tox (no compiled/native build step) | - | READY |
| py-flask-4045 | python | cpython 3.9 | pip (no compiled/native build step) | flask_historical_dependency_pins | READY |
| py-pytest-7168 | python | cpython 3.8 | pip + tox | - | READY |
| py-pytest-7373 | python | cpython 3.9 | pip + tox | - | READY |
| py-sympy-15345 | python | cpython 3.6 | pip (no compiled/native build step for core sympy at this commit) | - | READY |

## java-dubbo-11781

- repository: `apache/dubbo` @ `d0a1bd014331483c19208b831c4f6b488654a508`
- runtime: temurin 8
- build tool: {'name': 'maven', 'version': 'apache-maven-3.8.1-bin.zip', 'source': 'repository_wrapper'}
- selection rationale: pom.xml's own compiler-plugin source/target properties (1.8) and the CI job that performs the real build+install (not the separate JDK-17 license-check-only job) agree on JDK 8.
- evidence:
  - pom.xml: java_source_version/java_target_version properties both = 1.8
  - pom.xml <parent> is org.apache:apache:23 (the standard ASF parent POM, a real published Maven Central artifact -- NOT a project-internal SNAPSHOT, unlike jackson-base)
  - .github/workflows/build-and-test-pr.yml's 'build-source' job (the one that actually runs `./mvnw ... install` and tests, not the separate license-check compile pass) sets up JDK 8 via actions/setup-java before the Maven build
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## java-gson-1093

- repository: `google/gson` @ `0aaef0fd1bb1b9729543dc40168adfb829eb75a4`
- runtime: temurin 8
- build tool: {'name': 'maven', 'version': None, 'source': 'other'}
- selection rationale: JDK 8 is the newest Temurin release that still supports '-target 6' bytecode generation (removed starting JDK 9's stricter cross-compilation requirements without an explicit bootclasspath); required to satisfy the repo's own declared target=1.6.
- evidence:
  - pom.xml: <maven-compiler-plugin> configured with <source>1.6</source> <target>1.6</target> via <java.version>1.6</java.version> property
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## java-jackson-core-183

- repository: `FasterXML/jackson-core` @ `ac6d8e22847c19b2695cbd7d1f418e07a9a3dbb2`
- runtime: temurin 8
- build tool: {'name': 'maven', 'version': None, 'source': 'other'}
- selection rationale: Weakest-evidence Java selection in this set: no explicit in-repo pin was found. JDK 8 was chosen as the oldest-LTS-and-therefore-safest choice for a jackson-core-era (pre-2.6) module whose parent POM targets old bytecode; this should be treated as a documented inference, not a confirmed historical pin, and is recorded here rather than silently assumed.
- evidence:
  - pom.xml has no explicit maven.compiler.source/target/release; inherits from jackson-parent 2.5 (not locally resolvable offline)
  - no CI workflow found at this commit with an explicit JDK pin
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## java-logstash-14058

- repository: `elastic/logstash` @ `1c851bb15c6d8651be591f3c9389116536d22770`
- runtime: temurin 11
- build tool: {'name': 'gradle', 'version': 'gradle-7.3.1-bin.zip', 'source': 'repository_wrapper'}
- selection rationale: This commit's own .ci/java-versions.properties is the most direct, unambiguous evidence available (an explicit build-time JDK declaration, not inferred from bytecode target) -- independently agrees with the already-qualified java-logstash-16579's later-commit build.gradle VERSION_11 target, without being derived from it.
- evidence:
  - .ci/java-versions.properties (this exact commit): LS_BUILD_JAVA=openjdk11, LS_RUNTIME_JAVA=openjdk11
  - build.gradle (this exact commit): project.sourceCompatibility/targetCompatibility = JavaVersion.VERSION_1_8 -- an older bytecode TARGET than the BUILD jdk, consistent with the .ci file being the authoritative build-time JDK selector, not the bytecode target
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## java-logstash-16579

- repository: `elastic/logstash` @ `2866bf9e3cacf294508154869ac5a17ed73ea027`
- runtime: temurin 11
- build tool: {'name': 'gradle', 'version': 'gradle-8.7-bin.zip', 'source': 'repository_wrapper'}
- selection rationale: 
- evidence:
  - build.gradle: sourceCompatibility = targetCompatibility = JavaVersion.VERSION_11 (explicit in-repo declaration)
  - no more specific CI-level JDK pin found in .buildkite/ pipelines within the time spent searching
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## java-mockito-3129

- repository: `mockito/mockito` @ `edc624371009ce981bbc11b7d125ff4e359cff7e`
- runtime: temurin 17
- build tool: {'name': 'gradle', 'version': 'gradle-8.2-bin.zip', 'source': 'repository_wrapper'}
- selection rationale: 
- evidence:
  - .github/workflows/ci.yml: explicit 'java-version: 17' (repeated across matrix jobs)
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## py-django-11179

- repository: `django/django` @ `19fc6376ce67d01ca37a91ef2f55ef769f50513a`
- runtime: cpython 3.7
- build tool: {'name': 'pip + tox (no compiled/native build step)', 'version': None, 'source': 'other'}
- selection rationale: Newest interpreter explicitly named in the repo's own tox envlist (py37), staying within the REQUIRED_PYTHON=(3,6) floor and the classifier-declared 3.6/3.7 support window. Not chosen for being the newest Python available today.
- evidence:
  - setup.py: REQUIRED_PYTHON = (3, 6); python_requires='>=3.6'
  - setup.py classifiers: Python :: 3.6, Python :: 3.7
  - tox.ini envlist includes py3/py36/py37; [testenv] deps: py{3,36,37}: -rtests/requirements/py3.txt
  - no .github/workflows, no .travis.yml present at this commit (Django's CI at this era ran on self-hosted Jenkins, not visible in-repo)
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## py-django-14997

- repository: `django/django` @ `0d4e575c96d408e0efb4dfd0cbfc864219776950`
- runtime: cpython 3.10
- build tool: {'name': 'pip + tox (no compiled/native build step)', 'version': None, 'source': 'other'}
- selection rationale: Newest interpreter explicitly named in the repo's own tox envlist (py310), which was already GA (released 2021-10-04) two weeks before this commit (2021-10-18) -- an in-window, evidence-backed choice, not a 'grab latest today' choice.
- evidence:
  - setup.cfg: python_requires = >=3.8
  - setup.cfg classifiers: Python :: 3.8, 3.9, 3.10
  - tox.ini envlist includes py3/py38/py39/py310; deps: py{3,38,39,310}: -rtests/requirements/py3.txt
  - django/__init__.py VERSION = (4, 1, 0, 'alpha', 0) -- Django 4.1 dev cycle
  - .github/workflows/tests.yml exists but only runs JavaScript tests on this branch; no python-version pin found in it (Python test matrix ran on Django's own self-hosted CI, not GitHub Actions, at this commit)
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## py-flask-4045

- repository: `pallets/flask` @ `d8c37f43724cd9fb0870f77877b7c4c7e38a19e0`
- runtime: cpython 3.9
- build tool: {'name': 'pip (no compiled/native build step)', 'version': None, 'source': 'other'}
- selection rationale: Newest interpreter listed first in the repo's own tox envlist.
- compatibility shims:
  - **flask_historical_dependency_pins** (REQUIRED_BY_HOST_COMPATIBILITY): setup.py's Werkzeug/Jinja2/etc. lower bounds are unpinned; without a pip constraints file, install resolves to today's PyPI latest, which is incompatible with this Flask-2.0.0-era commit. Pins reconstructed from CHANGES.rst + PyPI release dates, restore install compatibility only, do not alter Flask's own behavior under test.
- evidence:
  - setup.cfg: python_requires = >= 3.6
  - tox.ini envlist: py{39,38,37,36,py3} (py39 listed first)
  - setup.py install_requires: Werkzeug>=2.0, Jinja2>=3.0, itsdangerous>=2.0, click>=7.1.2 (open upper bound)
  - CHANGES.rst 'Version 2.0.0 / Released 2021-05-11': 'Bump minimum versions of other Pallets projects: Werkzeug >= 2, Jinja2 >= 3, MarkupSafe >= 2, ItsDangerous >= 2, Click >= 8.'
  - PyPI release history: Werkzeug 2.0.0, Jinja2 3.0.0, MarkupSafe 2.0.0, itsdangerous 2.0.0, click 8.0.0 ALL published 2021-05-11 (2 days before this commit) -- a coordinated Pallets-ecosystem release that setup.py's unpinned lower bounds point directly at
  - requirements/tests.txt (pip-compile lock) does NOT pin Werkzeug/Jinja2/click/itsdangerous/MarkupSafe -- those are install_requires of the package itself, not of the tests.in lock target, so the lockfile alone is insufficient evidence
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## py-pytest-7168

- repository: `pytest-dev/pytest` @ `4787fd64a4ca0dba5528b5651bddd254102fe9f3`
- runtime: cpython 3.8
- build tool: {'name': 'pip + tox', 'version': None, 'source': 'other'}
- selection rationale: Newest interpreter explicitly present in the repo's own CI matrix (ubuntu-py38) as of this commit.
- evidence:
  - setup.cfg: python_requires = >=3.5
  - .github/workflows/main.yml build matrix names: windows/ubuntu/macos combined with py35, py36, py37, py37-pluggy, py37-freeze, py38 (ubuntu-py38 is the newest tested)
- gold round-trip: {'baseline_exit_code': 3, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## py-pytest-7373

- repository: `pytest-dev/pytest` @ `7b77fc086aab8b3a8ebc890200371884555eea1e`
- runtime: cpython 3.9
- build tool: {'name': 'pip + tox', 'version': None, 'source': 'other'}
- selection rationale: Newest interpreter explicitly present in the repo's own CI matrix (ubuntu-py39) as of this commit -- the matrix grew a py39 entry between the 7168 and 7373 commits, evidence the repo itself moved its tested ceiling forward.
- evidence:
  - setup.cfg: python_requires = >=3.5
  - .github/workflows/main.yml build matrix names now include ubuntu-py39 in addition to py35-py38 (newest tested)
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}

## py-sympy-15345

- repository: `sympy/sympy` @ `9ef28fba5b4d6d0168237c9c005a550e6dc27d81`
- runtime: cpython 3.6
- build tool: {'name': 'pip (no compiled/native build step for core sympy at this commit)', 'version': None, 'source': 'other'}
- selection rationale: Newest interpreter explicitly present in the repo's own .travis.yml matrix as of this commit.
- evidence:
  - setup.py classifiers: Python :: 2.7, 3.4, 3.5, 3.6
  - .travis.yml: 'python: [2.7, 3.4, 3.5, 3.6]' (newest tested: 3.6)
- gold round-trip: {'baseline_exit_code': 1, 'post_gold_exit_code': 0, 'fail_to_pass_status': 'all_passed', 'pass_to_pass_status': 'all_passed_or_none_expected'}
