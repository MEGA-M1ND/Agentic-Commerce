"""Track 2 Phase 2, Task 1 — hidden-requirement audit classifications.

Every implicit_requirement and behavioral_constraint recorded during Phase 1
(tasks_full.json) is classified here as BEHAVIORAL_REQUIREMENT, CONSTRAINT,
or IMPLEMENTATION_SPECIFIC_HINT, per the definitions in the Phase 2 brief:

  BEHAVIORAL_REQUIREMENT: behavior that must hold for any correct solution,
    regardless of implementation approach.
  CONSTRAINT: a genuine issue/repository constraint a correct solution must
    respect (non-regression, API/backward compatibility).
  IMPLEMENTATION_SPECIFIC_HINT: a file, symbol, algorithm, or implementation
    choice inferred primarily from the GOLD PATCH rather than required by
    the task itself -- a different valid implementation could satisfy the
    underlying behavior without doing it this specific way.

This module does NOT modify tasks_full.json / tasks_visible.json / the
Phase 1 ground truth in any way -- it is a read-only classification layer
consumed by _build_audit.py to produce hidden_requirement_audit.json.
Original wording is preserved verbatim; nothing is deleted or rewritten.

Key entry format: (task_id, field, index) -> {classification, rationale}
  field is "implicit_requirements" or "behavioral_constraints"
"""
from __future__ import annotations

CLASSIFICATIONS = {
    # ---------------------------------------------------------- py-django-11179
    ("py-django-11179", "implicit_requirements", 0): {
        "classification": "IMPLEMENTATION_SPECIFIC_HINT",
        "rationale": (
            "Names the exact file and method (Collector.delete() in "
            "django/db/models/deletion.py) the gold patch touched, and explicitly "
            "rules out an alternative valid architecture (a post-delete hook). This "
            "is a prescription of HOW the gold patch did it, not a behavior any "
            "correct fix must exhibit -- a hook-based fix that also correctly set "
            "pk=None after a fast-delete would satisfy the real underlying need "
            "(already captured in explicit_requirements) without matching this item."
        ),
    },
    ("py-django-11179", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Genuine non-regression requirement across other fast-delete scenarios; names no specific implementation mechanism.",
    },
    # ---------------------------------------------------------- py-django-14997
    ("py-django-14997", "implicit_requirements", 0): {
        "classification": "IMPLEMENTATION_SPECIFIC_HINT",
        "rationale": (
            "Names the exact file/method (Expressions.rename_table_references in "
            "django/db/backends/ddl_references.py) and the exact API "
            "(relabeled_clone) the gold patch used to fix the root cause. A "
            "different valid fix (e.g. patching the column-walk logic directly "
            "rather than switching to relabeled_clone) could satisfy the underlying "
            "behavioral need without matching this specific mechanism."
        ),
    },
    ("py-django-14997", "implicit_requirements", 1): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Describes a required BEHAVIOR (correct handling when no table alias is "
            "configured) without naming any specific file, method, or algorithm. "
            "Any correct solution must handle this edge case, however implemented."
        ),
    },
    ("py-django-14997", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Genuine non-regression requirement on a large existing test suite; no implementation mechanism named.",
    },
    # ---------------------------------------------------------- py-flask-4045
    ("py-flask-4045", "implicit_requirements", 0): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Describes required scope of behavior (dot-validation must extend to "
            "endpoint/view_func names, not only blueprint names) without prescribing "
            "a specific mechanism. Any correct solution must reject dots in all "
            "three name types."
        ),
    },
    ("py-flask-4045", "implicit_requirements", 1): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Describes an observable behavioral property (a catchable, -O-survives "
            "exception rather than a bare assert) without naming the specific "
            "exception class the gold patch chose (ValueError). A different "
            "exception type satisfying 'explicit and catchable' would still meet "
            "this requirement."
        ),
    },
    ("py-flask-4045", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Genuine non-regression requirement for legitimate non-dotted names; no implementation mechanism named.",
    },
    # ---------------------------------------------------------- py-pytest-7168
    ("py-pytest-7168", "implicit_requirements", 0): {
        "classification": "IMPLEMENTATION_SPECIFIC_HINT",
        "rationale": (
            "Names the exact gold-patch mechanism (use type(obj) instead of "
            "obj.__class__) rather than describing the underlying required "
            "behavior (don't crash when formatting an object with broken "
            "attribute access), which is separately captured in "
            "explicit_requirements."
        ),
    },
    ("py-pytest-7168", "implicit_requirements", 1): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Describes required robustness across many failure permutations "
            "(buggy repr, broken getattribute, base exceptions, etc.) without "
            "naming a specific implementation mechanism -- any correct fix must "
            "generalize this way, whatever code path it takes."
        ),
    },
    ("py-pytest-7168", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Output-format stability constraint for the non-broken case; no implementation mechanism named.",
    },
    # ---------------------------------------------------------- py-pytest-7373
    ("py-pytest-7373", "implicit_requirements", 0): {
        "classification": "IMPLEMENTATION_SPECIFIC_HINT",
        "rationale": (
            "Names specific internal symbols from the gold patch (evalcache_key, "
            "config._store) and prescribes removing them as dead code -- a "
            "code-cleanliness detail of THIS implementation, not a behavior any "
            "correct fix must exhibit (a fix that left unused plumbing in place "
            "would still be behaviorally correct, just less clean)."
        ),
    },
    ("py-pytest-7373", "implicit_requirements", 1): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Explicitly self-described as 'the real, testable requirement is "
            "behavioral, not textual' -- correct independent evaluation across "
            "files/globals, with no implementation mechanism named."
        ),
    },
    ("py-pytest-7373", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Non-regression requirement on the existing marker-evaluation suite; no implementation mechanism named.",
    },
    # ---------------------------------------------------------- py-sympy-15345
    ("py-sympy-15345", "implicit_requirements", 0): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "The core ask is a behavior (Min must also print correctly, not only "
            "Max); the MinMaxBase class-hierarchy note is explanatory context for "
            "WHY, not a prescribed implementation mechanism."
        ),
    },
    ("py-sympy-15345", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": (
            "Core content is non-regression on other functions' printing. The "
            "trailing 'should be additive, not a change to the shared fallback' is "
            "soft implementation guidance, not itself the scored constraint -- "
            "classified by its dominant, testable content."
        ),
    },
    # ---------------------------------------------------------- java-mockito-3129
    ("java-mockito-3129", "implicit_requirements", 0): {
        "classification": "IMPLEMENTATION_SPECIFIC_HINT",
        "rationale": (
            "Prescribes the exact gold-patch mechanism (a new MockitoPlugins "
            "interface method with a default implementation) rather than the "
            "underlying behavioral distinction (expose via the public API surface, "
            "not just make an internal method public) -- a different public-API "
            "mechanism (e.g. a new top-level factory class) could satisfy the real "
            "need without matching this specific interface-method approach."
        ),
    },
    ("java-mockito-3129", "implicit_requirements", 1): {
        "classification": "CONSTRAINT",
        "rationale": (
            "Backward-compatibility requirement on an EXISTING symbol (preserve "
            "getInlineMockMaker, don't remove it) -- a non-regression constraint, "
            "not a prescription for the new feature's implementation."
        ),
    },
    ("java-mockito-3129", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": (
            "Dominant content is a binary/source-compatibility constraint on "
            "third-party implementers; the 'needs a default implementation' clause "
            "is a corollary of that constraint, not a separate implementation "
            "prescription."
        ),
    },
    # ---------------------------------------------------------- java-jackson-core-183
    ("java-jackson-core-183", "implicit_requirements", 0): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Describes a testable behavioral scenario (consistent return value "
            "regardless of call order/state transitions) without naming the "
            "specific null-check fix the gold patch used."
        ),
    },
    ("java-jackson-core-183", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Non-regression requirement for the non-empty single-segment case; no implementation mechanism named.",
    },
    # ---------------------------------------------------------- java-gson-1093
    ("java-gson-1093", "implicit_requirements", 0): {
        "classification": "IMPLEMENTATION_SPECIFIC_HINT",
        "rationale": (
            "Names the exact internal method (writeDeferredName()) and the exact "
            "code-ordering fix the gold patch applied. The underlying behavioral "
            "need (writer state must stay consistent across contexts, not only the "
            "bare-array case in the issue's own repro) is the salvageable core, but "
            "this item as written is dominated by the specific mechanism."
        ),
    },
    ("java-gson-1093", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Non-regression requirement for non-lenient mode's existing exception behavior; no implementation mechanism named.",
    },
    # ---------------------------------------------------------- java-jib-4144
    ("java-jib-4144", "implicit_requirements", 0): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "The core ask -- apply the change consistently everywhere a "
            "default-image mapping exists, don't miss a module -- is a completeness "
            "property any correct solution needs, independently testable via the "
            "two separate FAIL_TO_PASS suites (jib-cli:test AND "
            "jib-plugins-common:test). The named classes (JarFiles, "
            "PluginConfigurationProcessor) are illustrative evidence of the "
            "codebase's actual structure, not a prescribed algorithm."
        ),
    },
    ("java-jib-4144", "implicit_requirements", 1): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Describes an expectation of a complete correct solution (documentation "
            "accuracy) with no implementation mechanism named. Explicitly not "
            "verifiable by the hidden test suite, but still eligible for "
            "semantic-similarity-based requirement-recovery scoring, which measures "
            "whether the pipeline STATED this requirement, independent of whether "
            "tests check it."
        ),
    },
    ("java-jib-4144", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Non-regression requirement across two modules' existing Java-version handling; no implementation mechanism named.",
    },
    # ---------------------------------------------------------- java-jackson-databind-3666
    ("java-jackson-databind-3666", "implicit_requirements", 0): {
        "classification": "IMPLEMENTATION_SPECIFIC_HINT",
        "rationale": (
            "Names the exact method (BeanDeserializer._deserializeFromArray) and "
            "the exact code-level mechanism (capture-and-reuse the nextToken() "
            "result instead of calling it twice) from the gold patch. The "
            "underlying security-relevant behavioral need (parser must not be "
            "silently double-advanced) is real but is expressed here entirely in "
            "terms of the specific fix."
        ),
    },
    ("java-jackson-databind-3666", "implicit_requirements", 1): {
        "classification": "IMPLEMENTATION_SPECIFIC_HINT",
        "rationale": (
            "Names the exact class (FactoryBasedEnumDeserializer) and the exact "
            "state-tracking mechanism (an explicit 'unwrapping' boolean plus "
            "END_ARRAY verification) the gold patch introduced -- a different valid "
            "fix could verify array-closure correctness by another means."
        ),
    },
    ("java-jackson-databind-3666", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Large non-regression requirement on the general creator-deserialization path; no implementation mechanism named.",
    },
    # ---------------------------------------------------------- java-logstash-16579
    ("java-logstash-16579", "implicit_requirements", 0): {
        "classification": "IMPLEMENTATION_SPECIFIC_HINT",
        "rationale": (
            "Names the exact field names (bufferFullErrorNotified, headToken) the "
            "gold patch introduced. The three-resumption-scenario BEHAVIORAL "
            "description mixed into this same item is genuinely required behavior, "
            "but it is captured without implementation-specific naming in the next "
            "item (implicit_requirements[1]) and via the four separate FAIL_TO_PASS "
            "tests directly -- excluding this item from recall scoring loses no "
            "real behavioral signal."
        ),
    },
    ("java-logstash-16579", "implicit_requirements", 1): {
        "classification": "BEHAVIORAL_REQUIREMENT",
        "rationale": (
            "Describes a required generalization property (must handle all four "
            "distinct resumption scenarios, not only the bug report's own repro) "
            "without naming a specific field, method, or algorithm."
        ),
    },
    ("java-logstash-16579", "behavioral_constraints", 0): {
        "classification": "CONSTRAINT",
        "rationale": "Non-regression requirement (behavior AND performance) on the dominant fast-path traffic case; no implementation mechanism named.",
    },
}
