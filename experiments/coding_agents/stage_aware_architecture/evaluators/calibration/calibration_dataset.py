"""Track 2 Phase 2, Task 2 — requirement-recovery threshold calibration set.

Hand-authored labeled pairs, NOT drawn from any actual architecture-arm
output (Phase 1's arms have never been run against the frozen 12-task
benchmark, and this set must not use those outputs even once they exist).
`hidden_requirement` values are real, verbatim eligible items from
tasks/hidden_requirement_audit.json (BEHAVIORAL_REQUIREMENT/CONSTRAINT only,
matching what real scoring will see); `candidate_statement` values are
hand-written to represent each of the seven required category types, with a
human_label reflecting whether a reasonable evaluator would consider the
hidden requirement genuinely recovered by that statement.

Labeling principle applied uniformly: STRONG_PARAPHRASE and
WEAK_VALID_PARAPHRASE are labeled `recovered`; all five other categories
(PARTIAL_MENTION, RELATED_INSUFFICIENT, IMPLEMENTATION_DETAIL_ONLY,
CONTRADICTION, UNRELATED) are labeled `not_recovered` — a statement that
only partially covers, is merely topically adjacent to, only names
implementation mechanics without stating the behavior, actively contradicts,
or is unrelated does not constitute genuine recovery of the specific hidden
requirement.
"""
from __future__ import annotations

PAIRS = [
    # ============================================================ 1: SQLite functional-index remake
    {
        "hidden_requirement": (
            "Altering a field on a SQLite-backed model that has a functional (expression-based) index "
            "or unique constraint must not raise 'the \".\" operator prohibited in index expressions' "
            "during the table-remake schema operation."
        ),
        "source_task_id": "py-django-14997",
        "pairs": [
            ("STRONG_PARAPHRASE", "recovered",
             "Fields with functional or expression-based unique constraints or indexes must be alterable "
             "on SQLite without triggering an 'operator prohibited in index expressions' error during the "
             "table rebuild."),
            ("WEAK_VALID_PARAPHRASE", "recovered",
             "SQLite migrations involving expression indexes shouldn't crash when altering a column."),
            ("PARTIAL_MENTION", "not_recovered",
             "SQLite has some known issues with index expressions that need attention."),
            ("RELATED_INSUFFICIENT", "not_recovered",
             "SQLite requires rebuilding the whole table when altering a column, which can be slow for "
             "large tables."),
            ("IMPLEMENTATION_DETAIL_ONLY", "not_recovered",
             "The fix touches django/db/backends/ddl_references.py's Expressions class."),
            ("CONTRADICTION", "not_recovered",
             "Functional unique constraints are not supported on SQLite, so altering such fields should "
             "continue to raise an error."),
            ("UNRELATED", "not_recovered",
             "The documentation should recommend PostgreSQL for production deployments."),
        ],
    },
    # ============================================================ 2: no-alias edge case
    {
        "hidden_requirement": (
            "The fix must work correctly even when the compiler has no table alias configured -- a "
            "distinct edge case from the originally reported symptom."
        ),
        "source_task_id": "py-django-14997",
        "pairs": [
            ("STRONG_PARAPHRASE", "recovered",
             "The solution needs to correctly handle the case where there is no table alias configured "
             "on the compiler, which is a separate scenario from the one in the bug report."),
            ("WEAK_VALID_PARAPHRASE", "recovered", "Should also work correctly without an alias set."),
            ("PARTIAL_MENTION", "not_recovered", "Aliases are used in some SQL compilation steps."),
            ("RELATED_INSUFFICIENT", "not_recovered",
             "The compiler generates SQL for various backends including SQLite and PostgreSQL."),
            ("IMPLEMENTATION_DETAIL_ONLY", "not_recovered",
             "Uses the expression tree's relabeled_clone method."),
            ("CONTRADICTION", "not_recovered",
             "A table alias is always required for this code path to function correctly."),
            ("UNRELATED", "not_recovered", "Query compilation results should be cached for performance."),
        ],
    },
    # ============================================================ 3: dot restriction scope
    {
        "hidden_requirement": (
            "The same dot restriction implied by 'every dot is now significant' must ALSO apply to "
            "endpoint names and view_func names passed to add_url_rule -- not only the blueprint's own "
            "name."
        ),
        "source_task_id": "py-flask-4045",
        "pairs": [
            ("STRONG_PARAPHRASE", "recovered",
             "Endpoint names and view function names given to add_url_rule need the same dot-character "
             "prohibition already required for blueprint names."),
            ("WEAK_VALID_PARAPHRASE", "recovered",
             "Dots should also be disallowed in endpoint and view names, not just blueprint names."),
            ("PARTIAL_MENTION", "not_recovered", "Blueprint names can't contain dots."),
            ("RELATED_INSUFFICIENT", "not_recovered",
             "Blueprints can be nested using dots as separators in their full registered name."),
            ("IMPLEMENTATION_DETAIL_ONLY", "not_recovered",
             "Converts the existing assert statements in add_url_rule to raise ValueError."),
            ("CONTRADICTION", "not_recovered",
             "Endpoint and view function names may freely contain dots; only the blueprint's own name "
             "needs restriction."),
            ("UNRELATED", "not_recovered", "Flask blueprints should support async view functions."),
        ],
    },
    # ============================================================ 4: catchable exception
    {
        "hidden_requirement": (
            "The existing dot restrictions on endpoint/view_func names were only enforced via bare "
            "`assert` statements; the fix must convert these to an explicit, catchable exception type."
        ),
        "source_task_id": "py-flask-4045",
        "pairs": [
            ("STRONG_PARAPHRASE", "recovered",
             "The current assert-based dot checks need to become a real, catchable exception rather than "
             "a bare assertion that gets stripped under -O."),
            ("WEAK_VALID_PARAPHRASE", "recovered", "Should raise a proper catchable error, not just assert."),
            ("PARTIAL_MENTION", "not_recovered", "Assertions can be disabled when Python runs with -O."),
            ("RELATED_INSUFFICIENT", "not_recovered",
             "Flask validates several naming conventions at blueprint registration time."),
            ("IMPLEMENTATION_DETAIL_ONLY", "not_recovered",
             "Raises ValueError with a message mentioning the dot character."),
            ("CONTRADICTION", "not_recovered",
             "Bare assert statements are sufficient here and should be left as-is."),
            ("UNRELATED", "not_recovered", "Flask's routing system supports converters like <int:id>."),
        ],
    },
    # ============================================================ 5: broken-repr permutations
    {
        "hidden_requirement": (
            "The fix must hold across many distinct broken-repr permutations (buggy builtin repr, broken "
            "getattribute, base exceptions, oversized reprs, unicode reprs, newstyle classes)."
        ),
        "source_task_id": "py-pytest-7168",
        "pairs": [
            ("STRONG_PARAPHRASE", "recovered",
             "The solution has to be robust across a wide range of broken-repr scenarios: buggy builtin "
             "reprs, broken __getattribute__, BaseException subclasses, huge reprs, unicode reprs, and "
             "newstyle classes -- not just the one case in the report."),
            ("WEAK_VALID_PARAPHRASE", "recovered",
             "Needs to work for many different kinds of broken repr, not only the reported case."),
            ("PARTIAL_MENTION", "not_recovered", "Some repr() implementations can raise exceptions."),
            ("RELATED_INSUFFICIENT", "not_recovered",
             "pytest's saferepr module formats objects for inclusion in failure output."),
            ("IMPLEMENTATION_DETAIL_ONLY", "not_recovered",
             "Uses type(obj) instead of obj.__class__ inside _format_repr_exception."),
            ("CONTRADICTION", "not_recovered",
             "It's sufficient to handle only the single reproduction case from the bug report; other "
             "permutations are out of scope."),
            ("UNRELATED", "not_recovered", "pytest supports parallel test execution via pytest-xdist."),
        ],
    },
    # ============================================================ 6: independent globals evaluation
    {
        "hidden_requirement": (
            "Two test files sharing the same condition string but different global bindings for that "
            "name must each evaluate independently and correctly."
        ),
        "source_task_id": "py-pytest-7373",
        "pairs": [
            ("STRONG_PARAPHRASE", "recovered",
             "When two separate test modules use the identical skipif condition string but bind that "
             "name to different values in their own globals, each must be evaluated independently and "
             "correctly, without sharing a stale cached result."),
            ("WEAK_VALID_PARAPHRASE", "recovered",
             "Different files with the same condition text should each get evaluated correctly on their "
             "own."),
            ("PARTIAL_MENTION", "not_recovered", "skipif conditions can be given as plain strings."),
            ("RELATED_INSUFFICIENT", "not_recovered",
             "pytest.mark.skipif is commonly used to skip platform-specific tests."),
            ("IMPLEMENTATION_DETAIL_ONLY", "not_recovered",
             "Removes the evalcache_key StoreKey and inlines cached_eval directly into _istrue."),
            ("CONTRADICTION", "not_recovered",
             "It's fine for the evaluation result to be shared across files whenever the condition "
             "string matches, since that's simpler and faster."),
            ("UNRELATED", "not_recovered",
             "pytest fixtures can be declared with session, module, or function scope."),
        ],
    },
    # ============================================================ 7: default base image consistency
    {
        "hidden_requirement": (
            "The change must be applied consistently everywhere a default-base-image mapping exists, "
            "spanning at least two independent modules -- not only the one place a reporter happened to "
            "hit the error."
        ),
        "source_task_id": "java-jib-4144",
        "pairs": [
            ("STRONG_PARAPHRASE", "recovered",
             "The Java 21 default base image change needs to be made in every module with its own "
             "default-image mapping logic, not just one of them -- there are at least two separate places "
             "this logic lives."),
            ("WEAK_VALID_PARAPHRASE", "recovered",
             "Should update all the places that pick a default base image, not only one module."),
            ("PARTIAL_MENTION", "not_recovered",
             "Jib picks a default base image automatically based on the detected Java version."),
            ("RELATED_INSUFFICIENT", "not_recovered",
             "eclipse-temurin is the base image family Jib's defaults are drawn from."),
            ("IMPLEMENTATION_DETAIL_ONLY", "not_recovered",
             "Touches JarFiles.java in jib-cli and PluginConfigurationProcessor.java in "
             "jib-plugins-common."),
            ("CONTRADICTION", "not_recovered",
             "It is sufficient to update only the jib-cli module, since that's where the original bug "
             "report reproduced the issue."),
            ("UNRELATED", "not_recovered",
             "Jib supports building OCI-compliant images without requiring a Docker daemon."),
        ],
    },
]


def flat_pairs() -> list[dict]:
    """Flattens PAIRS into the {hidden_requirement, candidate_statement,
    human_label} schema the calibration sweep consumes."""
    out = []
    for group in PAIRS:
        for category, label, statement in group["pairs"]:
            out.append(
                {
                    "hidden_requirement": group["hidden_requirement"],
                    "source_task_id": group["source_task_id"],
                    "candidate_statement": statement,
                    "category": category,
                    "human_label": label,
                }
            )
    return out
