"""Track 2 Phase 2D, Task 1 -- two disposable SMOKE_ONLY tasks.

Neither task is among Benchmark V2's 12 frozen tasks. Both are marked
SMOKE_ONLY = true and can never be added to Benchmark V2 after model output
has been observed on them (Phase 2D's explicit constraint).

Sources: same benchmark families as V2 (SWE-bench_Lite for Python,
Multi-SWE-bench_mini for Java), so both exercise realistic repository-scale
infrastructure identical in kind to the final benchmark.
"""
from __future__ import annotations

SMOKE_TASKS = [
    {
        "task_id": "smoke-py-pylint-7993",
        "SMOKE_ONLY": True,
        "source_instance_id": "pylint-dev__pylint-7993",
        "repository": "pylint-dev/pylint",
        "base_commit": "e90702074e68e20dc8e5df5013ee3ecf22139c3e",
        "language": "python",
        "task_type": "bug_fix",
        "difficulty": "medium",
        "source_benchmark": "SWE-bench_Lite",
        "problem_statement": (
            "Using custom braces in message template does not work\n"
            "### Bug description\n\n"
            "Have any list of errors:\n\n"
            "On pylint 1.7 w/ python3.6 - I am able to use this as my message template\n"
            "```\n"
            "$ pylint test.py --msg-template='{{ \"Category\": \"{category}\" }}'\n"
            "No config file found, using default configuration\n"
            "************* Module [redacted].test\n"
            "{ \"Category\": \"convention\" }\n"
            "{ \"Category\": \"error\" }\n"
            "```\n\n"
            "However, on Python3.9 with Pylint 2.12.2, I get the following:\n"
            "```\n"
            "$ pylint test.py --msg-template='{{ \"Category\": \"{category}\" }}'\n"
            "[redacted]/site-packages/pylint/reporters/text.py:206: UserWarning: Don't recognize the "
            "argument '{ \"Category\"' in the --msg-template. Are you sure it is supported on the current "
            "version of pylint?\n"
            "  warnings.warn(\n"
            "************* Module [redacted].test\n"
            "\" }\n\" }\n"
            "```\n\n"
            "Is this intentional or a bug?\n\n"
            "### Expected behavior\n\n"
            "Expect the dictionary to print out with \"Category\" as the key.\n\n"
            "### Pylint version\n\n"
            "Affected Version: pylint 2.12.2, astroid 2.9.2, Python 3.9.9\n"
            "Previously working version: pylint 1.7.4, astroid 1.6.6, Python 3.6.8"
        ),
        "environment_setup": "Python 3.10 (CI-tested range 3.7-3.11), `pip install -e .[testutils]` from the pylint source checkout at base_commit.",
        "explicit_requirements": [
            "A message template containing literal curly-brace characters (used for embedding JSON-like "
            "output, e.g. '{{ \"Category\": \"{category}\" }}') must not trigger a spurious "
            "'unrecognized argument' warning and must not corrupt the rendered output.",
        ],
        "implicit_requirements": [
            "The argument-name parser must distinguish a REAL template field name (a bare identifier "
            "like 'category') from literal brace characters used for other purposes in the template "
            "string -- the old regex captured anything between braces, including non-identifier text.",
        ],
        "behavioral_constraints": [
            "Existing simple templates (e.g. '{path}:{line}:{category}') must continue to render "
            "exactly as before -- this is a narrowing of what counts as a recognized field name, not a "
            "change to how recognized fields are rendered.",
        ],
        "gold_patch": None,  # filled from raw record
        "test_patch": None,
        "fail_to_pass_tests": None,
        "pass_to_pass_tests": None,
        "test_command": "pytest tests/reporters/unittest_reporting.py",
    },
    {
        "task_id": "smoke-java-mockito-3167",
        "SMOKE_ONLY": True,
        "source_instance_id": "mockito__mockito-3167",
        "repository": "mockito/mockito",
        "base_commit": "b6554b29ed6c204a0dd4b8a670877fe0ba2e808b",
        "language": "java",
        "task_type": "bug_fix",
        "difficulty": "medium",
        "source_benchmark": "Multi-SWE-bench_mini",
        "problem_statement": (
            "Deep Stubs Incompatible With Mocking Enum\n\n"
            "The following code works:\n\n"
            "```java\n"
            "@Mock\n"
            "Piece piece;\n"
            "...\n"
            "when(piece.getPiece()).thenReturn(PieceType.SQUARE);\n"
            "```\n\n"
            "The following code fails:\n\n"
            "```java\n"
            "@Mock(answer = RETURNS_DEEP_STUBS)\n"
            "Piece piece;\n"
            "...\n"
            "when(piece.getPiece().getCostPerPieceSpace()).thenReturn(2.5d);\n"
            "```\n\n"
            "with the following error:\n\n"
            "```\n"
            "org.mockito.exceptions.base.MockitoException:\n"
            "Mockito cannot mock this class: class com.senorpez.game.PieceType\n"
            "```\n\n"
            "Mockito Version: 5.3.0"
        ),
        "environment_setup": "JDK 21 (required specifically by the java21 subproject's Gradle toolchain), Gradle wrapper (./gradlew) from the Mockito source checkout at base_commit.",
        "explicit_requirements": [
            "Deep-stub mocking (RETURNS_DEEP_STUBS) must work when an intermediate call in the chain "
            "returns an enum type, not only when it returns a regular mockable class.",
        ],
        "implicit_requirements": [
            "The fix must apply to enum types specifically -- Mockito legitimately cannot mock final "
            "classes in general (a deliberate limitation), so the fix must special-case enums (which "
            "are implicitly final in Java) as a mockable exception for deep-stub chains, not remove the "
            "final-class restriction entirely.",
        ],
        "behavioral_constraints": [
            "Deep-stub behavior for every other already-supported return type (interfaces, non-final "
            "classes) must remain unchanged; mocking of genuinely final, non-enum classes must continue "
            "to raise the same MockitoException as before.",
        ],
        "gold_patch": None,
        "test_patch": None,
        "fail_to_pass_tests": None,
        "pass_to_pass_tests": None,
        "test_command": "./gradlew :java21:test",
    },
]
