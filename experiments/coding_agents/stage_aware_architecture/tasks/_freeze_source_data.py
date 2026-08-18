"""Track 2 — hand-authored ground truth for the 12 frozen tasks.

Requirement breakdowns (explicit/implicit/behavioral) were written by reading
each task's real GitHub issue text, gold patch, and hidden test patch —
analogous to how Track 1's held-out mission ground truth was authored
(experiments/economic_agent/2d_selective_memory/data/heldout_review.md).
This is legitimate: the freeze/evaluator author is not the acting agent being
evaluated, so reading the gold patch to write evaluator-only ground truth
does not leak anything to the acting-agent pipeline (schema.py's
TaskVisible/TaskHidden split enforces that separation structurally).

Sources:
  - Python tasks: princeton-nlp/SWE-bench_Lite (HF dataset), real
    `problem_statement` text, verified FAIL_TO_PASS/PASS_TO_PASS test ids.
  - Java tasks: ByteDance-Seed/Multi-SWE-bench_mini (HF dataset). This
    dataset's Python subset has its issue text scrubbed to a "placeholder"
    string in this particular mirror -- discovered during task selection and
    NOT used for that reason. Its Java subset's issue text is real (drawn
    from `resolved_issues[].body`) and was used here. `run_result` /
    `fix_patch_result` fields in the raw dataset record real verification
    evidence (the dataset authors actually applied the patch and ran the
    tests) -- cited as provenance for test_command validity rather than
    independently re-verified by executing 12 repositories in this phase.

environment_setup / test_command strings below are best-effort constructions
from each project's documented build tool and the verified FAIL_TO_PASS test
identifiers -- NOT independently executed in this phase (Phase 1 explicitly
does not run the benchmark). Phase 2's sandbox construction must verify the
exact invocation; the FAIL_TO_PASS/PASS_TO_PASS test identifiers themselves
are the authoritative, dataset-verified ground truth, not these command
strings.

Re-running this module's data through _build_freeze.py requires the raw
source caches produced during task selection
(python_full.json/java_full.json, originally cached under the session
scratchpad) — see _build_freeze.py's SCRATCH path. Without those caches this
module is still valid as the permanent, readable record of every task's
hand-authored ground truth; only re-generating tasks_full.json/tasks_visible.json
from scratch needs the raw patch/test caches.
"""
from __future__ import annotations

TASKS = [
    # ============================================================ Python (SWE-bench Lite)
    {
        "task_id": "py-django-11179",
        "source_instance_id": "django__django-11179",
        "repository": "django/django",
        "base_commit": "19fc6376ce67d01ca37a91ef2f55ef769f50513a",
        "language": "python",
        "task_type": "bug_fix",
        "difficulty": "medium",
        "source_benchmark": "SWE-bench_Lite",
        "problem_statement": (
            "delete() on instances of models without any dependencies doesn't clear PKs.\n"
            "Description\n\n"
            "Deleting any model with no dependencies not updates the PK on the model. It should be set "
            "to None after .delete() call.\n"
            "See Django.db.models.deletion:276-281. Should update the model line 280."
        ),
        "environment_setup": (
            "Python 3.6+, `pip install -e .` from the Django source checkout at base_commit, "
            "plus test dependencies (`pip install -r tests/requirements/py3.txt`); SQLite is sufficient "
            "for this test module."
        ),
        "explicit_requirements": [
            "When Model.delete() takes the fast-delete path (no dependent objects), the instance's "
            "primary key must be set to None afterward, matching the general delete() path's behavior.",
        ],
        "implicit_requirements": [
            "The fix must be applied specifically in the fast-delete branch of Collector.delete() "
            "(django/db/models/deletion.py), not via a separate post-delete hook, since the general "
            "(non-fast) delete path already clears PKs through a different code path that must not be "
            "duplicated or broken.",
        ],
        "behavioral_constraints": [
            "All other fast-delete scenarios (FK, inheritance, joined querysets, large batches, empty "
            "queryset self-select) must continue to behave exactly as before -- this change must be "
            "additive to the fast-delete return path only.",
        ],
        "fail_to_pass_tests": ["test_fast_delete_instance_set_pk_none (delete.tests.FastDeleteTests)"],
        "pass_to_pass_prefix_note": "delete.tests.FastDeleteTests.*",
        "test_command": "python tests/runtests.py --parallel 1 delete.tests.FastDeleteTests",
    },
    {
        "task_id": "py-django-14997",
        "source_instance_id": "django__django-14997",
        "repository": "django/django",
        "base_commit": "0d4e575c96d408e0efb4dfd0cbfc864219776950",
        "language": "python",
        "task_type": "bug_fix",
        "difficulty": "high",
        "source_benchmark": "SWE-bench_Lite",
        "problem_statement": (
            "Remaking table with unique constraint crashes on SQLite.\n"
            "Description\n\n"
            "In Django 4.0a1, altering a field on a model with a functional UniqueConstraint or index "
            "(e.g. `models.UniqueConstraint(F('name'), F('value'), name='unique_name_value')`) and then "
            "running the migration on SQLite raises:\n"
            "sqlite3.OperationalError: the \".\" operator prohibited in index expressions\n"
            "during the table-remake step SQLite requires for altering a field."
        ),
        "environment_setup": (
            "Python 3.8+, `pip install -e .` from the Django source checkout at base_commit, "
            "plus test dependencies; SQLite backend."
        ),
        "explicit_requirements": [
            "Altering a field on a SQLite-backed model that has a functional (expression-based) index "
            "or unique constraint must not raise 'the \".\" operator prohibited in index expressions' "
            "during the table-remake schema operation.",
        ],
        "implicit_requirements": [
            "The root cause is in Expressions.rename_table_references' column-relabeling logic "
            "(django/db/backends/ddl_references.py), which manually walks compiler-generated columns and "
            "mutates their alias -- the fix must use the expression tree's own relabeled_clone mechanism "
            "instead, so it generalizes to ANY functional index/constraint expression, not only the "
            "specific example in the bug report.",
            "The fix must work correctly even when the compiler has no table alias configured -- a "
            "distinct edge case from the originally reported symptom.",
        ],
        "behavioral_constraints": [
            "Existing simple (non-expression) column-reference renaming must be completely unaffected -- "
            "this is a large, heavily-tested code path (many PASS_TO_PASS cases across "
            "backends.test_ddl_references and migrations.test_operations).",
        ],
        "fail_to_pass_tests": [
            "test_rename_table_references_without_alias (backends.test_ddl_references.ExpressionsTests)",
            "test_alter_field_with_func_index (migrations.test_operations.OperationTests)",
            "test_alter_field_with_func_unique_constraint (migrations.test_operations.OperationTests)",
        ],
        "pass_to_pass_prefix_note": "backends.test_ddl_references.*, migrations.test_operations.*",
        "test_command": (
            "python tests/runtests.py --parallel 1 backends.test_ddl_references "
            "migrations.test_operations"
        ),
    },
    {
        "task_id": "py-flask-4045",
        "source_instance_id": "pallets__flask-4045",
        "repository": "pallets/flask",
        "base_commit": "d8c37f43724cd9fb0870f77877b7c4c7e38a19e0",
        "language": "python",
        "task_type": "feature",
        "difficulty": "low",
        "source_benchmark": "SWE-bench_Lite",
        "problem_statement": (
            "Raise error when blueprint name contains a dot\n"
            "This is required since every dot is now significant since blueprints can be nested. An "
            "error was already added for endpoint names in 1.0, but should have been added for this as "
            "well."
        ),
        "environment_setup": "Python 3.7+, `pip install -e '.[dev]'` from the Flask source checkout at base_commit.",
        "explicit_requirements": [
            "Raise an error when a Blueprint's `name` contains a dot, since dots are now structurally "
            "significant for nested blueprints.",
        ],
        "implicit_requirements": [
            "The same dot restriction implied by 'every dot is now significant' must ALSO apply to "
            "endpoint names and view_func names passed to add_url_rule -- not only the blueprint's own "
            "name -- even though the issue text names only the blueprint name explicitly.",
            "The existing dot restrictions on endpoint/view_func names were only enforced via bare "
            "`assert` statements (stripped under Python -O, not a stable public-API contract); the fix "
            "must convert these to an explicit, catchable exception type.",
        ],
        "behavioral_constraints": [
            "Blueprints and endpoints with legitimate non-dotted names must continue to register and "
            "resolve exactly as before.",
        ],
        "fail_to_pass_tests": [
            "tests/test_blueprints.py::test_dotted_name_not_allowed",
            "tests/test_blueprints.py::test_route_decorator_custom_endpoint_with_dots",
        ],
        "pass_to_pass_prefix_note": "tests/test_basic.py::*, tests/test_blueprints.py::* (large suite)",
        "test_command": (
            "pytest tests/test_blueprints.py::test_dotted_name_not_allowed "
            "tests/test_blueprints.py::test_route_decorator_custom_endpoint_with_dots"
        ),
    },
    {
        "task_id": "py-pytest-7168",
        "source_instance_id": "pytest-dev__pytest-7168",
        "repository": "pytest-dev/pytest",
        "base_commit": "4787fd64a4ca0dba5528b5651bddd254102fe9f3",
        "language": "python",
        "task_type": "bug_fix",
        "difficulty": "high",
        "source_benchmark": "SWE-bench_Lite",
        "problem_statement": (
            "INTERNALERROR when exception in __repr__\n"
            "Minimal code to reproduce:\n"
            "```python\n"
            "class SomeClass:\n"
            "    def __getattribute__(self, attr):\n"
            "        raise\n"
            "    def __repr__(self):\n"
            "        raise\n"
            "def test():\n"
            "    SomeClass().attr\n"
            "```\n"
            "This crashes pytest itself with an INTERNALERROR while building the failure report, instead "
            "of reporting the test as failed."
        ),
        "environment_setup": "Python 3.6+, `pip install -e .` from the pytest source checkout at base_commit.",
        "explicit_requirements": [
            "pytest must not crash with an internal error (INTERNALERROR) when generating a failure "
            "report for an object whose both __repr__ and __getattribute__ raise.",
        ],
        "implicit_requirements": [
            "The root cause is that `obj.__class__` performs attribute access through the object's own "
            "(broken) __getattribute__; the fix must retrieve the type via `type(obj)` instead, which "
            "bypasses instance-level __getattribute__ entirely -- a shallow fix that merely wraps the "
            "existing repr-formatting call in a broader try/except would not address the actual "
            "mechanism and could still fail on related permutations.",
            "The fix must hold across many distinct broken-repr permutations (buggy builtin repr, broken "
            "getattribute, base exceptions, oversized reprs, unicode reprs, newstyle classes) -- eleven "
            "separate hidden tests target different permutations of this failure family, not only the "
            "one reproduction case in the issue.",
        ],
        "behavioral_constraints": [
            "The exact output string template/format for normal (non-broken) repr formatting must not "
            "change.",
        ],
        "fail_to_pass_tests": [
            "testing/io/test_saferepr.py::test_simple_repr",
            "testing/io/test_saferepr.py::test_maxsize",
            "testing/io/test_saferepr.py::test_maxsize_error_on_instance",
            "testing/io/test_saferepr.py::test_exceptions",
            "testing/io/test_saferepr.py::test_baseexception",
            "testing/io/test_saferepr.py::test_buggy_builtin_repr",
            "testing/io/test_saferepr.py::test_big_repr",
            "testing/io/test_saferepr.py::test_repr_on_newstyle",
            "testing/io/test_saferepr.py::test_unicode",
            "testing/io/test_saferepr.py::test_pformat_dispatch",
            "testing/io/test_saferepr.py::test_broken_getattribute",
        ],
        "pass_to_pass_prefix_note": "(empty in the frozen source record)",
        "test_command": "pytest testing/io/test_saferepr.py",
    },
    {
        "task_id": "py-pytest-7373",
        "source_instance_id": "pytest-dev__pytest-7373",
        "repository": "pytest-dev/pytest",
        "base_commit": "7b77fc086aab8b3a8ebc890200371884555eea1e",
        "language": "python",
        "task_type": "bug_fix",
        "difficulty": "medium",
        "source_benchmark": "SWE-bench_Lite",
        "problem_statement": (
            "Incorrect caching of skipif/xfail string condition evaluation\n"
            "pytest caches the evaluation of the string in e.g. `@pytest.mark.skipif(\"sys.platform == "
            "'win32'\")`. The caching key is only the string itself. However, the evaluation also depends "
            "on the item's globals, so the caching can lead to incorrect results across different test "
            "modules that happen to use the same condition string bound to different values.\n\n"
            "I think the most appropriate fix is to simply remove the caching, which I don't think is "
            "necessary really, and inline `cached_eval` into `MarkEvaluator._istrue`."
        ),
        "environment_setup": "Python 3.6+, `pip install -e .` from the pytest source checkout at base_commit.",
        "explicit_requirements": [
            "skipif/xfail string-condition caching must not reuse a cached evaluation result across "
            "different modules/files that happen to use the identical condition string but bind it to "
            "different global values.",
        ],
        "implicit_requirements": [
            "The issue's own suggested fix ('just remove the caching') is necessary but not sufficient "
            "for a clean implementation: the associated cache-storage plumbing (the evalcache_key / "
            "config._store lookup machinery, and its now-unused Config/StoreKey imports) becomes dead "
            "code once caching is removed and should be removed too, not left in place unused.",
            "The real, testable requirement is behavioral, not textual: two test files sharing the same "
            "condition string but different global bindings for that name must each evaluate "
            "independently and correctly (test_reevaluate_dynamic_expr) -- 'remove the caching' could in "
            "principle be done in a way that still doesn't achieve this if globals resolution elsewhere "
            "is handled incorrectly.",
        ],
        "behavioral_constraints": [
            "All other existing skipif/xfail marker evaluation behavior (str conditions, bool "
            "conditions, reason handling) must be unaffected -- a large PASS_TO_PASS suite in "
            "testing/test_mark.py covers this.",
        ],
        "fail_to_pass_tests": ["testing/test_mark.py::TestFunctional::test_reevaluate_dynamic_expr"],
        "pass_to_pass_prefix_note": "testing/test_mark.py::TestMark.*, TestFunctional.* (large suite)",
        "test_command": "pytest testing/test_mark.py::TestFunctional::test_reevaluate_dynamic_expr",
    },
    {
        "task_id": "py-sympy-15345",
        "source_instance_id": "sympy__sympy-15345",
        "repository": "sympy/sympy",
        "base_commit": "9ef28fba5b4d6d0168237c9c005a550e6dc27d81",
        "language": "python",
        "task_type": "bug_fix",
        "difficulty": "low",
        "source_benchmark": "SWE-bench_Lite",
        "problem_statement": (
            "mathematica_code gives wrong output with Max\n"
            "If I run:\n"
            "```\n"
            "x = symbols('x')\n"
            "mathematica_code(Max(x,2))\n"
            "```\n"
            "then I would expect the output `'Max[x,2]'` which is valid Mathematica code but instead I "
            "get `'Max(2, x)'` which is not valid Mathematica code."
        ),
        "environment_setup": "Python 3.6+, `pip install -e .` from the SymPy source checkout at base_commit.",
        "explicit_requirements": [
            "mathematica_code(Max(x,2)) must print valid Mathematica syntax 'Max[x,2]', not the invalid "
            "'Max(2, x)'.",
        ],
        "implicit_requirements": [
            "The same fix must cover Min as well as Max, even though the issue text only mentions Max -- "
            "both are MinMaxBase subclasses, and the hidden test asserts correct printing of a combined "
            "Max/Min expression.",
        ],
        "behavioral_constraints": [
            "Printing of all other already-correct functions (conjugate, sin, cos, Integral, Derivative, "
            "etc.) must be completely unaffected -- the fix should be additive (a new printer mapping/"
            "method), not a change to the shared generic function-printing fallback other functions "
            "rely on.",
        ],
        "fail_to_pass_tests": ["test_Function"],
        "pass_to_pass_prefix_note": "test_Integer, test_Rational, test_Pow, test_Mul, test_constants, test_containers, test_Integral, test_Derivative",
        "test_command": "bin/test sympy/printing/tests/test_mathematica.py",
    },
    # ============================================================ Java (Multi-SWE-bench mini)
    {
        "task_id": "java-mockito-3129",
        "source_instance_id": "mockito__mockito-3129",
        "repository": "mockito/mockito",
        "base_commit": "edc624371009ce981bbc11b7d125ff4e359cff7e",
        "language": "java",
        "task_type": "feature",
        "difficulty": "low",
        "source_benchmark": "Multi-SWE-bench_mini",
        "problem_statement": (
            "Make MockUtil.getMockMaker() public or public Mockito API\n\n"
            "Proposal: Make the method `org.mockito.internal.util.MockUtil.getMockMaker(String)` public, "
            "or better, part of the public Mockito Plugin-API. The existing "
            "`org.mockito.plugins.MockitoPlugins.getInlineMockMaker()` creates a NEW `mock-maker-inline` "
            "instance every time it's called.\n\n"
            "Reason: I am integrating Mockito as a mocking library into Spock for normal and static "
            "mocks. If I use the public API of MockitoPlugins.getInlineMockMaker(), the combination of "
            "Mockito and Spock leads to strange behavior -- two separate InlineDelegateByteBuddyMockMaker "
            "instances try to transform static methods at the same time. If instead I can retrieve the "
            "SAME instance Mockito itself uses, the two frameworks interoperate correctly."
        ),
        "environment_setup": "JDK 17, Gradle wrapper (`./gradlew`) from the Mockito source checkout at base_commit.",
        "explicit_requirements": [
            "Make MockUtil.getMockMaker(String) accessible as public Mockito API so interoperating "
            "libraries (e.g. Spock) can retrieve the actual MockMaker instance Mockito itself uses.",
        ],
        "implicit_requirements": [
            "The real requirement is not merely 'change the method's visibility modifier' -- it is to "
            "expose this capability through the public MockitoPlugins plugin interface (the actual "
            "sanctioned public-API surface), as a new interface method with a sensible default "
            "implementation, not just flipping `private` to `public` on the internal MockUtil class.",
            "The existing getInlineMockMaker() method must be preserved and marked deprecated (not "
            "removed), since it is part of the existing public API surface and other code may depend "
            "on it.",
        ],
        "behavioral_constraints": [
            "MockitoPlugins implementations written by third parties before this change must still "
            "compile and behave sensibly -- the new interface method needs a default implementation, "
            "and the interface should be marked to signal it isn't meant for arbitrary third-party "
            "implementation.",
        ],
        "fail_to_pass_tests": ["compileTestJava"],
        "pass_to_pass_prefix_note": "90 tests recorded passing before and after in the frozen source record",
        "test_command": "./gradlew compileTestJava test --tests DefaultMockitoPluginsTest",
    },
    {
        "task_id": "java-jackson-core-183",
        "source_instance_id": "fasterxml__jackson-core-183",
        "repository": "FasterXML/jackson-core",
        "base_commit": "ac6d8e22847c19b2695cbd7d1f418e07a9a3dbb2",
        "language": "java",
        "task_type": "bug_fix",
        "difficulty": "low",
        "source_benchmark": "Multi-SWE-bench_mini",
        "problem_statement": (
            "Inconsistent TextBuffer#getTextBuffer behavior\n\n"
            "While working on CBORParser, I noticed that CBORParser#getTextCharacters() returns "
            "sometimes `null`, sometimes `[]` (empty array), when parsing an empty string \"\".\n\n"
            "While debugging, I noticed TextBuffer#getTextBuffer behaves inconsistently:\n"
            "```\n"
            "TextBuffer buffer = new TextBuffer(new BufferRecycler());\n"
            "buffer.resetWithEmpty();\n"
            "buffer.getTextBuffer(); // returns null\n"
            "buffer.contentsAsString(); // returns empty string \"\"\n"
            "buffer.getTextBuffer(); // returns empty array []\n"
            "```\n"
            "I think getTextBuffer should return the same value both times. Not sure which (null or []) "
            "is expected though."
        ),
        "environment_setup": "JDK 8+, Maven (`mvn`) from the jackson-core source checkout at base_commit.",
        "explicit_requirements": [
            "TextBuffer#getTextBuffer() must return a consistent value (not sometimes null, sometimes an "
            "empty array) when the buffer holds an empty string.",
        ],
        "implicit_requirements": [
            "The fix must produce correct results regardless of call order/internal state transitions "
            "-- the hidden test calls getTextBuffer() BEFORE and AFTER calling contentsAsString() (which "
            "itself mutates internal state) and expects a non-null empty array both times, not only on "
            "the first call matching the original bug report's single-call reproduction.",
        ],
        "behavioral_constraints": [
            "Buffers holding genuine single-segment non-empty content must continue to return exactly as "
            "before (the existing testExpand-style tests).",
        ],
        "fail_to_pass_tests": ["com.fasterxml.jackson.core.util.TestTextBuffer"],
        "pass_to_pass_prefix_note": "65 tests recorded passing before and after in the frozen source record",
        "test_command": "mvn test -Dtest=com.fasterxml.jackson.core.util.TestTextBuffer",
    },
    {
        "task_id": "java-gson-1093",
        "source_instance_id": "google__gson-1093",
        "repository": "google/gson",
        "base_commit": "0aaef0fd1bb1b9729543dc40168adfb829eb75a4",
        "language": "java",
        "task_type": "bug_fix",
        "difficulty": "medium",
        "source_benchmark": "Multi-SWE-bench_mini",
        "problem_statement": (
            "JsonWriter#value(java.lang.Number) can be lenient, but JsonWriter#value(double) can't\n\n"
            "In lenient mode, JsonWriter#value(java.lang.Number) can write pseudo-numeric values like "
            "NaN, Infinity, -Infinity:\n"
            "```java\n"
            "if (!lenient && (string.equals(\"-Infinity\") || string.equals(\"Infinity\") || "
            "string.equals(\"NaN\"))) {\n"
            "  throw new IllegalArgumentException(...);\n"
            "}\n"
            "```\n"
            "But JsonWriter#value(double) behaves differently:\n"
            "```java\n"
            "if (Double.isNaN(value) || Double.isInfinite(value)) {\n"
            "  throw new IllegalArgumentException(...);\n"
            "}\n"
            "```\n"
            "So while working with streaming, it's impossible to write a semi-numeric value without "
            "boxing a double (e.g. `out.value((Number) Double.valueOf(Double.NaN))`), which is worse for "
            "performance. This should be possible directly via value(double) too."
        ),
        "environment_setup": "JDK 8+, Maven (`mvn`) from the Gson source checkout at base_commit.",
        "explicit_requirements": [
            "JsonWriter#value(double) must support writing NaN/Infinite values in lenient mode, matching "
            "the existing behavior of JsonWriter#value(Number).",
        ],
        "implicit_requirements": [
            "The deferred property-name write (writeDeferredName()) must happen unconditionally, before "
            "the lenient/finite check -- not only on the success path -- so writer state stays "
            "consistent even when value() is used inside a property-bearing structure, not only inside "
            "a bare array as the issue's own reproduction happens to show.",
        ],
        "behavioral_constraints": [
            "Non-lenient mode must continue to reject NaN/Infinite values exactly as before, with the "
            "same exception type and message.",
        ],
        "fail_to_pass_tests": ["com.google.gson.stream.JsonWriterTest"],
        "pass_to_pass_prefix_note": "87 tests recorded passing before and after in the frozen source record",
        "test_command": "mvn test -Dtest=com.google.gson.stream.JsonWriterTest",
    },
    {
        "task_id": "java-jib-4144",
        "source_instance_id": "googlecontainertools__jib-4144",
        "repository": "GoogleContainerTools/jib",
        "base_commit": "8df72a1ab4d60cf4e5800963c787448e1b9c71b3",
        "language": "java",
        "task_type": "feature",
        "difficulty": "medium",
        "source_benchmark": "Multi-SWE-bench_mini",
        "problem_statement": (
            "Automatically select correct base image for Java 21\n\n"
            "Environment: Jib version 3.4.0, Maven build, Fedora Linux.\n\n"
            "Description: Jib automatically selects the correct base image for Java 8, 11, and 17, but "
            "not 21.\n\n"
            "Expected behavior: Jib should automatically select `eclipse-temurin:21-jre` when Java 21 is "
            "detected.\n\n"
            "Steps to reproduce: switch maven-compiler-plugin to target Java 21 and run a Jib build; Jib "
            "reports an IncompatibleBaseImageJavaVersionException because it still tries to use the "
            "Java 17 base image."
        ),
        "environment_setup": "JDK 21, Gradle wrapper (`./gradlew`) from the Jib source checkout at base_commit.",
        "explicit_requirements": [
            "Jib must automatically select 'eclipse-temurin:21-jre' as the default base image when it "
            "detects a project targeting Java 21, extending the existing 8/11/17 auto-selection logic.",
        ],
        "implicit_requirements": [
            "The issue reporter's own PR description flags the real scope directly: 'I looked at all "
            "occurrences of eclipse-temurin' -- the change must be applied consistently everywhere a "
            "default-base-image mapping exists, spanning at least two independent modules (jib-cli's "
            "JarFiles default-image logic AND jib-plugins-common's PluginConfigurationProcessor "
            "default-image logic), not only the one place a reporter happened to hit the error.",
            "Documentation that enumerates the supported default-image Java versions "
            "(jib-gradle-plugin/README.md, jib-maven-plugin/README.md, google-cloud-build.md example) "
            "should be updated to keep the documented default-version list accurate, even though no test "
            "enforces documentation content directly.",
        ],
        "behavioral_constraints": [
            "Default-image selection for Java 8/11/13/17 projects must remain exactly as before in both "
            "modules (parameterized PASS_TO_PASS cases cover each version in both JarFilesTest and "
            "PluginConfigurationProcessorTest).",
        ],
        "fail_to_pass_tests": ["jib-cli:test", "jib-plugins-common:test"],
        "pass_to_pass_prefix_note": "63 tests recorded passing before and after in the frozen source record",
        "test_command": "./gradlew jib-cli:test jib-plugins-common:test",
    },
    {
        "task_id": "java-jackson-databind-3666",
        "source_instance_id": "fasterxml__jackson-databind-3666",
        "repository": "FasterXML/jackson-databind",
        "base_commit": "960b91c981fed3ea3ce9901e31954b76809ead2f",
        "language": "java",
        "task_type": "bug_fix",
        "difficulty": "high",
        "source_benchmark": "Multi-SWE-bench_mini",
        "problem_statement": (
            "Enum values can not be read from single-element array even with "
            "DeserializationFeature.UNWRAP_SINGLE_VALUE_ARRAYS\n\n"
            "Using Jackson 2.9.9.3. Example:\n"
            "```java\n"
            "enum MyEnum {\n"
            "    FOO(\"FOO\"), BAR(\"BAR\");\n"
            "    private String value;\n"
            "    MyEnum(String value) { this.value = value; }\n"
            "    public static void main(String[] args) throws JsonProcessingException {\n"
            "        ObjectMapper om = new ObjectMapper();\n"
            "        om.enable(DeserializationFeature.UNWRAP_SINGLE_VALUE_ARRAYS);\n"
            "        System.out.println(om.readValue(\"\\\"FOO\\\"\", MyEnum.class));\n"
            "        System.out.println(om.readValue(\"[\\\"FOO\\\"]\", MyEnum.class));\n"
            "    }\n"
            "    @JsonCreator\n"
            "    public static MyEnum fromValue(String text) { return MyEnum.FOO; }\n"
            "}\n"
            "```\n"
            "Result: the direct string form correctly calls fromValue with \"FOO\", but the "
            "single-element-array form calls fromValue with `null` instead of \"FOO\" -- the value is "
            "lost during array unwrapping.\n\n"
            "PR author's own note: 'it seems that the DoS fix in BeanDeserializer incorrectly advanced "
            "the parser. I've fixed this, but this is potentially security-sensitive, so please take a "
            "careful look if this is right.'"
        ),
        "environment_setup": "JDK 8+, Maven (`mvn`) from the jackson-databind source checkout at base_commit.",
        "explicit_requirements": [
            "Enum values must be deserializable from a single-element JSON array via a string-based "
            "@JsonCreator when UNWRAP_SINGLE_VALUE_ARRAYS is enabled.",
        ],
        "implicit_requirements": [
            "The PR author's own description flags this as security-sensitive: the existing "
            "DoS-protection code in BeanDeserializer._deserializeFromArray called p.nextToken() a SECOND "
            "time inside a nested check, silently over-advancing the parser -- the fix must capture the "
            "token from the first nextToken() call once and reuse that captured value, not call "
            "nextToken() again, or the parser-advancement bug (with its DoS-protection implications) "
            "persists even after the enum-specific symptom is patched.",
            "FactoryBasedEnumDeserializer must separately track an explicit 'unwrapping' state and "
            "verify the array's closing END_ARRAY token is actually consumed (raising/handling if not) "
            "-- silently leaving the array unclosed would corrupt parsing of whatever token follows in "
            "the stream.",
        ],
        "behavioral_constraints": [
            "The general (non-array-wrapped) string-to-enum creator path, and all other creator-based "
            "deserialization, must be completely unaffected -- an unusually large PASS_TO_PASS suite "
            "(596 tests) reflects how central BeanDeserializer is to the library.",
        ],
        "fail_to_pass_tests": [
            "com.fasterxml.jackson.databind.deser.creators.TestCreators3",
            "com.fasterxml.jackson.databind.deser.creators.EnumCreatorTest",
        ],
        "pass_to_pass_prefix_note": "596 tests recorded passing before and after in the frozen source record",
        "test_command": (
            "mvn test -Dtest=com.fasterxml.jackson.databind.deser.creators.TestCreators3,"
            "com.fasterxml.jackson.databind.deser.creators.EnumCreatorTest"
        ),
    },
    {
        "task_id": "java-logstash-16579",
        "source_instance_id": "elastic__logstash-16579",
        "repository": "elastic/logstash",
        "base_commit": "2866bf9e3cacf294508154869ac5a17ed73ea027",
        "language": "java",
        "task_type": "bug_fix",
        "difficulty": "high",
        "source_benchmark": "Multi-SWE-bench_mini",
        "problem_statement": (
            "BufferedTokenizer doesn't dice correctly the payload when restart processing after buffer "
            "full error\n\n"
            "Bugfix for BufferedTokenizer to completely consume lines in case of lines bigger than "
            "sizeLimit.\n\n"
            "What does this PR do: Updates BufferedTokenizerExt so it can accumulate token fragments "
            "coming from different data segments. When a 'buffer full' condition is matched, it records "
            "this state in a local field so that on the next data segment it can consume all the token "
            "fragments up to the next token delimiter.\n\n"
            "Why is it important: fixes the tokenizer's behavior to work properly when buffer-full "
            "conditions are met -- previously, resuming after a buffer-full error could mis-split or "
            "lose part of the payload."
        ),
        "environment_setup": (
            "JDK 17, Gradle wrapper (`./gradlew`) from the Logstash source checkout at base_commit "
            "(logstash-core Java module)."
        ),
        "explicit_requirements": [
            "BufferedTokenizer must correctly resume tokenizing after a 'buffer full' error is raised "
            "for a line exceeding sizeLimit, instead of losing or mis-splitting the remainder of that "
            "line.",
        ],
        "implicit_requirements": [
            "The fix requires tracking resumption state EXPLICITLY across calls to extract() (a new "
            "bufferFullErrorNotified flag plus a headToken accumulator) -- the bug is a genuine "
            "multi-call state-machine defect, not a single-call logic error, and the issue text alone "
            "('doesn't dice correctly... after buffer full error') does not spell out the three distinct "
            "resumption scenarios the fix must handle correctly: (1) normal accumulation, (2) resuming "
            "with an empty pending buffer (must discard the oversized line's remainder up to the next "
            "delimiter), and (3) resuming with a non-empty pending buffer (must merge the tail fragment "
            "with the next incoming segment's head).",
            "Each of the four hidden FAIL_TO_PASS tests targets one distinct resumption scenario -- a "
            "fix that handles only the scenario in the bug report's own repro would leave the others "
            "broken.",
        ],
        "behavioral_constraints": [
            "The existing fast path for tokens that fit entirely within a single extract() call (the "
            "vast majority of real traffic) must remain unchanged in behavior and performance "
            "characteristics -- an unusually large PASS_TO_PASS suite (1116 tests) reflects how central "
            "this tokenizer is to Logstash's input pipeline.",
        ],
        "fail_to_pass_tests": [
            "org.logstash.common.BufferedTokenizerExtWithSizeLimitTest > "
            "givenExtractInvokedWithDifferentFramingAfterBufferFullErrorTWhenFeedFreshDataThenReturnTokenStartingFromEndOfOffendingToken",
            "logstash-core:javaTests",
            "org.logstash.common.BufferedTokenizerExtWithSizeLimitTest > "
            "givenExtractedThrownLimitErrorWhenFeedFreshDataThenReturnTokenStartingFromEndOfOffendingToken",
            "org.logstash.common.BufferedTokenizerExtWithSizeLimitTest > "
            "giveMultipleSegmentsThatGeneratesMultipleBufferFullErrorsThenIsAbleToRecoverTokenization",
        ],
        "pass_to_pass_prefix_note": "1116 tests recorded passing before and after in the frozen source record",
        "test_command": "./gradlew :logstash-core:javaTests --tests \"org.logstash.common.BufferedTokenizerExt*\"",
    },
]
