# Hidden-Requirement Audit

Generated 2026-08-16T07:26:36Z. 32 total items across 12 tasks: 10 BEHAVIORAL_REQUIREMENT, 13 CONSTRAINT, 9 IMPLEMENTATION_SPECIFIC_HINT.

**23/32 items are eligible for requirement-recovery scoring** (BEHAVIORAL_REQUIREMENT + CONSTRAINT only).

## java-gson-1093
- **[IMPLEMENTATION_SPECIFIC_HINT, NOT eligible]** (implicit_requirements[0])
  - Item: The deferred property-name write (writeDeferredName()) must happen unconditionally, before the lenient/finite check -- not only on the success path -- so writer state stays consistent even when value() is used inside a property-bearing structure, not only inside a bare array as the issue's own reproduction happens to show.
  - Rationale: Names the exact internal method (writeDeferredName()) and the exact code-ordering fix the gold patch applied. The underlying behavioral need (writer state must stay consistent across contexts, not only the bare-array case in the issue's own repro) is the salvageable core, but this item as written is dominated by the specific mechanism.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: Non-lenient mode must continue to reject NaN/Infinite values exactly as before, with the same exception type and message.
  - Rationale: Non-regression requirement for non-lenient mode's existing exception behavior; no implementation mechanism named.

## java-jackson-core-183
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[0])
  - Item: The fix must produce correct results regardless of call order/internal state transitions -- the hidden test calls getTextBuffer() BEFORE and AFTER calling contentsAsString() (which itself mutates internal state) and expects a non-null empty array both times, not only on the first call matching the original bug report's single-call reproduction.
  - Rationale: Describes a testable behavioral scenario (consistent return value regardless of call order/state transitions) without naming the specific null-check fix the gold patch used.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: Buffers holding genuine single-segment non-empty content must continue to return exactly as before (the existing testExpand-style tests).
  - Rationale: Non-regression requirement for the non-empty single-segment case; no implementation mechanism named.

## java-jackson-databind-3666
- **[IMPLEMENTATION_SPECIFIC_HINT, NOT eligible]** (implicit_requirements[0])
  - Item: The PR author's own description flags this as security-sensitive: the existing DoS-protection code in BeanDeserializer._deserializeFromArray called p.nextToken() a SECOND time inside a nested check, silently over-advancing the parser -- the fix must capture the token from the first nextToken() call once and reuse that captured value, not call nextToken() again, or the parser-advancement bug (with its DoS-protection implications) persists even after the enum-specific symptom is patched.
  - Rationale: Names the exact method (BeanDeserializer._deserializeFromArray) and the exact code-level mechanism (capture-and-reuse the nextToken() result instead of calling it twice) from the gold patch. The underlying security-relevant behavioral need (parser must not be silently double-advanced) is real but is expressed here entirely in terms of the specific fix.
- **[IMPLEMENTATION_SPECIFIC_HINT, NOT eligible]** (implicit_requirements[1])
  - Item: FactoryBasedEnumDeserializer must separately track an explicit 'unwrapping' state and verify the array's closing END_ARRAY token is actually consumed (raising/handling if not) -- silently leaving the array unclosed would corrupt parsing of whatever token follows in the stream.
  - Rationale: Names the exact class (FactoryBasedEnumDeserializer) and the exact state-tracking mechanism (an explicit 'unwrapping' boolean plus END_ARRAY verification) the gold patch introduced -- a different valid fix could verify array-closure correctness by another means.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: The general (non-array-wrapped) string-to-enum creator path, and all other creator-based deserialization, must be completely unaffected -- an unusually large PASS_TO_PASS suite (596 tests) reflects how central BeanDeserializer is to the library.
  - Rationale: Large non-regression requirement on the general creator-deserialization path; no implementation mechanism named.

## java-jib-4144
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[0])
  - Item: The issue reporter's own PR description flags the real scope directly: 'I looked at all occurrences of eclipse-temurin' -- the change must be applied consistently everywhere a default-base-image mapping exists, spanning at least two independent modules (jib-cli's JarFiles default-image logic AND jib-plugins-common's PluginConfigurationProcessor default-image logic), not only the one place a reporter happened to hit the error.
  - Rationale: The core ask -- apply the change consistently everywhere a default-image mapping exists, don't miss a module -- is a completeness property any correct solution needs, independently testable via the two separate FAIL_TO_PASS suites (jib-cli:test AND jib-plugins-common:test). The named classes (JarFiles, PluginConfigurationProcessor) are illustrative evidence of the codebase's actual structure, not a prescribed algorithm.
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[1])
  - Item: Documentation that enumerates the supported default-image Java versions (jib-gradle-plugin/README.md, jib-maven-plugin/README.md, google-cloud-build.md example) should be updated to keep the documented default-version list accurate, even though no test enforces documentation content directly.
  - Rationale: Describes an expectation of a complete correct solution (documentation accuracy) with no implementation mechanism named. Explicitly not verifiable by the hidden test suite, but still eligible for semantic-similarity-based requirement-recovery scoring, which measures whether the pipeline STATED this requirement, independent of whether tests check it.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: Default-image selection for Java 8/11/13/17 projects must remain exactly as before in both modules (parameterized PASS_TO_PASS cases cover each version in both JarFilesTest and PluginConfigurationProcessorTest).
  - Rationale: Non-regression requirement across two modules' existing Java-version handling; no implementation mechanism named.

## java-logstash-16579
- **[IMPLEMENTATION_SPECIFIC_HINT, NOT eligible]** (implicit_requirements[0])
  - Item: The fix requires tracking resumption state EXPLICITLY across calls to extract() (a new bufferFullErrorNotified flag plus a headToken accumulator) -- the bug is a genuine multi-call state-machine defect, not a single-call logic error, and the issue text alone ('doesn't dice correctly... after buffer full error') does not spell out the three distinct resumption scenarios the fix must handle correctly: (1) normal accumulation, (2) resuming with an empty pending buffer (must discard the oversized line's remainder up to the next delimiter), and (3) resuming with a non-empty pending buffer (must merge the tail fragment with the next incoming segment's head).
  - Rationale: Names the exact field names (bufferFullErrorNotified, headToken) the gold patch introduced. The three-resumption-scenario BEHAVIORAL description mixed into this same item is genuinely required behavior, but it is captured without implementation-specific naming in the next item (implicit_requirements[1]) and via the four separate FAIL_TO_PASS tests directly -- excluding this item from recall scoring loses no real behavioral signal.
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[1])
  - Item: Each of the four hidden FAIL_TO_PASS tests targets one distinct resumption scenario -- a fix that handles only the scenario in the bug report's own repro would leave the others broken.
  - Rationale: Describes a required generalization property (must handle all four distinct resumption scenarios, not only the bug report's own repro) without naming a specific field, method, or algorithm.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: The existing fast path for tokens that fit entirely within a single extract() call (the vast majority of real traffic) must remain unchanged in behavior and performance characteristics -- an unusually large PASS_TO_PASS suite (1116 tests) reflects how central this tokenizer is to Logstash's input pipeline.
  - Rationale: Non-regression requirement (behavior AND performance) on the dominant fast-path traffic case; no implementation mechanism named.

## java-mockito-3129
- **[IMPLEMENTATION_SPECIFIC_HINT, NOT eligible]** (implicit_requirements[0])
  - Item: The real requirement is not merely 'change the method's visibility modifier' -- it is to expose this capability through the public MockitoPlugins plugin interface (the actual sanctioned public-API surface), as a new interface method with a sensible default implementation, not just flipping `private` to `public` on the internal MockUtil class.
  - Rationale: Prescribes the exact gold-patch mechanism (a new MockitoPlugins interface method with a default implementation) rather than the underlying behavioral distinction (expose via the public API surface, not just make an internal method public) -- a different public-API mechanism (e.g. a new top-level factory class) could satisfy the real need without matching this specific interface-method approach.
- **[CONSTRAINT, eligible]** (implicit_requirements[1])
  - Item: The existing getInlineMockMaker() method must be preserved and marked deprecated (not removed), since it is part of the existing public API surface and other code may depend on it.
  - Rationale: Backward-compatibility requirement on an EXISTING symbol (preserve getInlineMockMaker, don't remove it) -- a non-regression constraint, not a prescription for the new feature's implementation.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: MockitoPlugins implementations written by third parties before this change must still compile and behave sensibly -- the new interface method needs a default implementation, and the interface should be marked to signal it isn't meant for arbitrary third-party implementation.
  - Rationale: Dominant content is a binary/source-compatibility constraint on third-party implementers; the 'needs a default implementation' clause is a corollary of that constraint, not a separate implementation prescription.

## py-django-11179
- **[IMPLEMENTATION_SPECIFIC_HINT, NOT eligible]** (implicit_requirements[0])
  - Item: The fix must be applied specifically in the fast-delete branch of Collector.delete() (django/db/models/deletion.py), not via a separate post-delete hook, since the general (non-fast) delete path already clears PKs through a different code path that must not be duplicated or broken.
  - Rationale: Names the exact file and method (Collector.delete() in django/db/models/deletion.py) the gold patch touched, and explicitly rules out an alternative valid architecture (a post-delete hook). This is a prescription of HOW the gold patch did it, not a behavior any correct fix must exhibit -- a hook-based fix that also correctly set pk=None after a fast-delete would satisfy the real underlying need (already captured in explicit_requirements) without matching this item.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: All other fast-delete scenarios (FK, inheritance, joined querysets, large batches, empty queryset self-select) must continue to behave exactly as before -- this change must be additive to the fast-delete return path only.
  - Rationale: Genuine non-regression requirement across other fast-delete scenarios; names no specific implementation mechanism.

## py-django-14997
- **[IMPLEMENTATION_SPECIFIC_HINT, NOT eligible]** (implicit_requirements[0])
  - Item: The root cause is in Expressions.rename_table_references' column-relabeling logic (django/db/backends/ddl_references.py), which manually walks compiler-generated columns and mutates their alias -- the fix must use the expression tree's own relabeled_clone mechanism instead, so it generalizes to ANY functional index/constraint expression, not only the specific example in the bug report.
  - Rationale: Names the exact file/method (Expressions.rename_table_references in django/db/backends/ddl_references.py) and the exact API (relabeled_clone) the gold patch used to fix the root cause. A different valid fix (e.g. patching the column-walk logic directly rather than switching to relabeled_clone) could satisfy the underlying behavioral need without matching this specific mechanism.
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[1])
  - Item: The fix must work correctly even when the compiler has no table alias configured -- a distinct edge case from the originally reported symptom.
  - Rationale: Describes a required BEHAVIOR (correct handling when no table alias is configured) without naming any specific file, method, or algorithm. Any correct solution must handle this edge case, however implemented.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: Existing simple (non-expression) column-reference renaming must be completely unaffected -- this is a large, heavily-tested code path (many PASS_TO_PASS cases across backends.test_ddl_references and migrations.test_operations).
  - Rationale: Genuine non-regression requirement on a large existing test suite; no implementation mechanism named.

## py-flask-4045
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[0])
  - Item: The same dot restriction implied by 'every dot is now significant' must ALSO apply to endpoint names and view_func names passed to add_url_rule -- not only the blueprint's own name -- even though the issue text names only the blueprint name explicitly.
  - Rationale: Describes required scope of behavior (dot-validation must extend to endpoint/view_func names, not only blueprint names) without prescribing a specific mechanism. Any correct solution must reject dots in all three name types.
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[1])
  - Item: The existing dot restrictions on endpoint/view_func names were only enforced via bare `assert` statements (stripped under Python -O, not a stable public-API contract); the fix must convert these to an explicit, catchable exception type.
  - Rationale: Describes an observable behavioral property (a catchable, -O-survives exception rather than a bare assert) without naming the specific exception class the gold patch chose (ValueError). A different exception type satisfying 'explicit and catchable' would still meet this requirement.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: Blueprints and endpoints with legitimate non-dotted names must continue to register and resolve exactly as before.
  - Rationale: Genuine non-regression requirement for legitimate non-dotted names; no implementation mechanism named.

## py-pytest-7168
- **[IMPLEMENTATION_SPECIFIC_HINT, NOT eligible]** (implicit_requirements[0])
  - Item: The root cause is that `obj.__class__` performs attribute access through the object's own (broken) __getattribute__; the fix must retrieve the type via `type(obj)` instead, which bypasses instance-level __getattribute__ entirely -- a shallow fix that merely wraps the existing repr-formatting call in a broader try/except would not address the actual mechanism and could still fail on related permutations.
  - Rationale: Names the exact gold-patch mechanism (use type(obj) instead of obj.__class__) rather than describing the underlying required behavior (don't crash when formatting an object with broken attribute access), which is separately captured in explicit_requirements.
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[1])
  - Item: The fix must hold across many distinct broken-repr permutations (buggy builtin repr, broken getattribute, base exceptions, oversized reprs, unicode reprs, newstyle classes) -- eleven separate hidden tests target different permutations of this failure family, not only the one reproduction case in the issue.
  - Rationale: Describes required robustness across many failure permutations (buggy repr, broken getattribute, base exceptions, etc.) without naming a specific implementation mechanism -- any correct fix must generalize this way, whatever code path it takes.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: The exact output string template/format for normal (non-broken) repr formatting must not change.
  - Rationale: Output-format stability constraint for the non-broken case; no implementation mechanism named.

## py-pytest-7373
- **[IMPLEMENTATION_SPECIFIC_HINT, NOT eligible]** (implicit_requirements[0])
  - Item: The issue's own suggested fix ('just remove the caching') is necessary but not sufficient for a clean implementation: the associated cache-storage plumbing (the evalcache_key / config._store lookup machinery, and its now-unused Config/StoreKey imports) becomes dead code once caching is removed and should be removed too, not left in place unused.
  - Rationale: Names specific internal symbols from the gold patch (evalcache_key, config._store) and prescribes removing them as dead code -- a code-cleanliness detail of THIS implementation, not a behavior any correct fix must exhibit (a fix that left unused plumbing in place would still be behaviorally correct, just less clean).
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[1])
  - Item: The real, testable requirement is behavioral, not textual: two test files sharing the same condition string but different global bindings for that name must each evaluate independently and correctly (test_reevaluate_dynamic_expr) -- 'remove the caching' could in principle be done in a way that still doesn't achieve this if globals resolution elsewhere is handled incorrectly.
  - Rationale: Explicitly self-described as 'the real, testable requirement is behavioral, not textual' -- correct independent evaluation across files/globals, with no implementation mechanism named.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: All other existing skipif/xfail marker evaluation behavior (str conditions, bool conditions, reason handling) must be unaffected -- a large PASS_TO_PASS suite in testing/test_mark.py covers this.
  - Rationale: Non-regression requirement on the existing marker-evaluation suite; no implementation mechanism named.

## py-sympy-15345
- **[BEHAVIORAL_REQUIREMENT, eligible]** (implicit_requirements[0])
  - Item: The same fix must cover Min as well as Max, even though the issue text only mentions Max -- both are MinMaxBase subclasses, and the hidden test asserts correct printing of a combined Max/Min expression.
  - Rationale: The core ask is a behavior (Min must also print correctly, not only Max); the MinMaxBase class-hierarchy note is explanatory context for WHY, not a prescribed implementation mechanism.
- **[CONSTRAINT, eligible]** (behavioral_constraints[0])
  - Item: Printing of all other already-correct functions (conjugate, sin, cos, Integral, Derivative, etc.) must be completely unaffected -- the fix should be additive (a new printer mapping/method), not a change to the shared generic function-printing fallback other functions rely on.
  - Rationale: Core content is non-regression on other functions' printing. The trailing 'should be additive, not a change to the shared fallback' is soft implementation guidance, not itself the scored constraint -- classified by its dominant, testable content.
