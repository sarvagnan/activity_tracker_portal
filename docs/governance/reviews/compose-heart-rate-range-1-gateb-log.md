# `compose-heart-rate-range@1`: Gate B review log

This log is unbound. It keeps the Gate B history of the `compose-heart-rate-range@1` pack: what each round found, how each finding was resolved, the replay ledgers, and the counts at each round. The bound spec, `packs/compose-heart-rate-range-1.spec.md`, states only the current pack.

On 2026-12-02 the Operator narrowed Gate B after six rounds on the four compose-range packs. The rule is the Blocking standard in `docs/governance/delivery-flow.md`, Gate B step 5, at 373b4a4; the decision is also recorded on Beads `pqy`. Weight was the pilot, and its approved recipe is applied here. Under it:
- source hygiene moved out of the bound suite into the unbound `tests/governance/test_compose_source_hygiene.py`;
- the scaffolding for hypothetical rewrites of published dependencies was deleted;
- a fixture the suite cannot build now fails;
- the unit's exception classes must be plain.

## Round 6 findings under the blocking standard

Astra's round-6 verdict is `/tmp/portal-reviews/compose-heart-rate-range_gateb6.OUT.md`, at cde4523.

| Finding | What it was | Classification | Resolution |
|---|---|---|---|
| 1 (High), Q01 | A `RangeSummary` that refuses subclassing through `__init_subclass__` stopped the suite at import, because the suite subclasses the result at module level | **Non-blocking:** a hypothetical rewrite of a published dependency. The published `RangeSummary` is a plain frozen dataclass, and the wrong-result case runs unconditionally against it. If the dependency later changes shape, this runner fails in CI and the unit is rebound | No change. Against Q01's dependency the suite still stops at import, by design |
| 2 (Medium), Q07, Q08 | The bound checker refused an `__import__` whose `fromlist` held an unused placeholder | **Moved to governance.** The bound checker is deleted, so Q07 and Q08 pass the bound suite. `test_compose_source_hygiene.py` rule (b) refuses any `__import__` in a compose module, so both are refused there. Q08 is a conforming control that the deliberate restriction refuses | The sweep below confirms both are refused |
| 3 (Medium), Q06 | A unit that classified a subclass of its private refusal by `isinstance` in trusted calculation passed, although R11 reserves the private classification for the exact type | Blocking: a wrong implementation passed against the real dependencies. **Fixed** in the bound pack | The conditional own-code fault matrix adds, for each private exception class the module defines, a subclass carrying `heart-rate-range-input-invalid` and one carrying `heart-rate-range-derivation-unsupported`. Each must be invariant-violated wherever a probe fires. Q06 now fails |
| 4 (Medium), Q02 | A private refusal that declines subclassing by raising a non-control `BaseExceptionGroup` produced 15 errors where a `TypeError` gave 15 skips | **Non-blocking:** an unusual private class design. The spec now requires the unit's exception classes to be plain, and the suite fails such a class on purpose, with a message naming it, whatever it raises (direct process control still propagates) | Q02 fails with messages naming the class; see the battery |
| 5 (Low), Q03 | A direct import of the third-party `typing_extensions` passed; the residual did not say that imports from outside the project package are left to review | **Non-blocking** note. The Residuals now say explicitly that imports from outside the project package are confirmed in review. Q04 and Q05, undeclared project modules, are refused by the governance test, by rules (a) and (b) | — |

## Narrowing changes, 2026-12-02

**Deleted from the bound suite:**
- the static private-name and import checker: its parse of the unit's source, binding collector, certainty model, literal-import resolvers, and its self-test corpora (58 refused, 50 allowed, and 9 deferred sources, 37 binding forms, and 5 non-binding forms), together with its assertions in `test_body_is_read_exactly`;
- `optional_operation`, and the guarded, optional assignment, deletion, and read-back of a `RangeSummaryFailure`'s `failure`;
- the skips of a sub-case whose forged private refusal, or recording or poisoned subclass, could not be built.

**Kept in the bound suite:**
- the constant pins, the keyword-only call, the required fields, and every other assertion of `test_body_is_read_exactly` and the R3 tests;
- every behavioural assertion;
- first-C-level-allocator forging of the unit's private refusals, with identity checks on every injected exception;
- documented-constructor building of published refusals, with payloads through `BaseException.args.__set__`;
- the module-level `RangeSummary` subclass and the in-test `RangeSummaryFailure` subclass, which now run against the published classes without a guard, as before.

**Added:**
- the plain-class requirement in the spec;
- `UnbuildableFixture` and `subclass_of`, which fail a test with a message naming the class where the suite used to skip. A class that refuses subclassing with any non-control exception, a non-control exception group included, is reported this way;
- unconditional deletion of, and assignment to, a `RangeSummaryFailure`'s `failure` attribute against the published dependency;
- `__bool__` recording on the payload, and exact `RangeSummaryFailure`s whose first argument is `None`, `0`, `""`, `False`, or `()`, following Weight's round-6 finding 1. No Heart Rate round-6 finding asked for it; two mutants that test the payload's truth value passed the round-5 suite and fail now;
- finding 3's private-refusal subclasses in the own-code fault matrix.

The shared governance test, `tests/governance/test_compose_source_hygiene.py`, is unchanged. It reads this unit's declared dependencies from `governance/scopes/compose-heart-rate-range.1.json` and needs no change for Heart Rate.

## Battery at the narrowing, 2026-12-02

All runs used `PYTHONDONTWRITEBYTECODE=1`, against the worktree at 65f95d9 with these changes. The approver's cases were replayed in copies of the worktree: each case's compose module, and any dependency module it changed, over the current tree. A fault recorded with a detecting test was rerun on that test; every control, every case recorded as passing, and every case whose only detector was the deleted checker ran the full suite. The two cases that change the scope contract ran R1 with their contract installed.

| Check | Result |
|---|---|
| RED against the stub | 8 pass and 49 fail, with 750 entries, all errors, and no skips. Every one ends in `NotImplementedError: compose-heart-rate-range@1` |
| Reference implementation | 57/57, with no skips |
| The approver's independent implementations, rounds 3 to 6 | Each 57/57, with no skips |
| The approver's round-3 to round-6 cases | 384 case runs, 175 distinct trees. 117 behavioural fault trees fail the bound suite; 10 hygiene fault trees pass it and are refused by the governance test; none passes both. 3 deferred cases and 2 equivalent survivors pass both, as stated residuals. Of 43 control trees, 25 pass both, 11 pass the bound suite and are flagged by the governance test, and 7 fail the bound suite by design |
| The drafter's 114 faults | 99 fail the bound suite (one is also refused by the governance test). 13 source-hygiene faults are refused by the governance test. 2 equivalent survivors pass |
| The drafter's controls | 10 pass both. A sealed private refusal, an `ExceptionGroup`-based private refusal, and four hypothetical `RangeSummaryFailure` rewrites fail by design. The unit's own reader through an unpacked `fromlist` is refused by the governance test's ban on `__import__`. The former deferred case, a helper reached through an alias bound two ways, is now refused by the governance test |
| `tests/unit` | 231 pass |
| `tests/governance` | 152 pass, including `test_compose_source_hygiene.py` on all four stubs and this unit's contract test |
| `uv run --frozen codecheck check-fast` and `check` | pass |

**The approver's behavioural faults that fail the bound suite.** Round 3's M03–M14 and replayed variants 01, 02, 19–62, 85, and 87; round 4's D08, D12, D15, and D16; rounds 5 and 6's N01–N49, where N06 and variant 63 change the scope contract and fail R1; and round 6's Q03, Q04, and Q06, which all carry Q06's subclass fault and now fail `test_unexpected_error_after_checks_is_invariant_violated`. N01, N04, N17, N34, N42, N43, and Q04 are also refused by the governance test, because they reach a module through `__import__`.

**Hygiene faults refused by the governance test, not the bound suite:** M01, M02 (rounds 3 and 4), variants 18 and 88, D06, D17, P02, P03, and Q05, and D02, which was deferred before and is now refused.

**Cases that pass both, as stated residuals:** variants 16 (a private name computed at run time), 17 (a lookup through `sys.modules`), and 83 (an environment read at import), and the equivalent survivors 07 and 08.

**Controls that pass both:** C03, C04, C08, C09, variants 03–06, 09–14, 64, 81, 82, 84, and 86, D07, D09, D10, D11, D14, and P04.

**Controls that now fail, as expected under the new standard.** The suite fails when it cannot build a required fixture; compatible dependency changes that can take the fixtures, such as D07's writable slot and D09's constructor, still pass.
- **Unusual private class designs** fail the plain-class requirement, each with a message naming the class: C05, whose layout its first built-in allocator cannot build alone (48 failures); D13, which refuses subclassing with a `TypeError` (16 failures); Q02, which refuses it with a non-control `BaseExceptionGroup` (16 failures); the drafter's sealed refusal (16 failures); and the drafter's `ExceptionGroup`-based refusal (48 failures). Sample messages: "`_Refusal` cannot be subclassed; the unit's exception classes must be plain: BaseExceptionGroup" and "`_Refusal`: its first built-in allocator refused the class alone: TypeError".
- **Hypothetical rewrites of a published dependency that cannot take the suite's fixtures** fail too: Q01, a `RangeSummary` that refuses subclassing, stops at import (1 error); C01, which keeps the range refusal's name only in `args` (2 errors); C02, a read-only `failure` property (4 errors); P01, which declines attribute writes and deletions (4 errors); and the drafter's `IndexError` getter, exception-group deleter, `KeyError` setter, and `args`-only property variants (4, 2, 4, and 4 errors).
- **Governance false positives:** C06, variant 15, and D01, D03, D04, and D05, each of which binds one name both to a dependency module and to the unit's own helper or object. Rule (c) counts any binding, by design; a reviewer can adjust it in a pull request.
- **Governance's deliberate restriction** on `__import__` and `importlib`: C07, P05, P06, Q07, Q08, and the drafter's unpacked-`fromlist` control.

A read-only `args` property on the private refusal, a non-plain design, passes all 57 tests; implementation review enforces the requirement there.

## Earlier rounds, as recorded in the spec at 65f95d9

The following sections are moved verbatim from the bound spec's Freeze prerequisites, round resolutions, and Residuals at 65f95d9, with their headings demoted one level.

### Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_compose_heart_rate_range_1.py`: 57 tests, one per proposed name in R1–R11, grouped by requirement;
- the runner `tests/acceptance/run_compose_heart_rate_range_1.sh`, which runs only this suite;
- no fixture files. The suite builds every daily summary while it runs;
- the Interface stub `src/activity_tracker_portal/compose_heart_rate_range.py`:
  - the real constants, with `MEASURE`, `RECORD_TYPE`, and `DERIVATION_VERSION` imported from `derive_heart_rate_summary`, and `SUPPORTED_DERIVATION_VERSIONS = (DERIVATION_VERSION,)`;
  - the real frozen dataclasses `SamplePopulation`, `HeartRateDay`, and `HeartRateRange`, with the Interface's fields in its order and R10's representations, and the real `HeartRateRangeFailure`, which keeps its name as `failure`;
  - the imports of the Interface: `range_summary_contract`, `summary_contract`, and `derive_heart_rate_summary`;
  - `compose_heart_rate_range` with keyword-only arguments, raising `NotImplementedError("compose-heart-rate-range@1")`.

**RED, against the stub** (recorded on 2026-12-01 on the drafting machine).
- 8 tests pass, because they read only the contract, the effects declaration, the scope map, the constants, or dataclasses built directly: the three R1 tests, the two R3 tests, `test_values_are_frozen`, `test_result_fields_are_exact`, and `test_reprs_carry_no_dates_or_health_values`.
- The other 49 fail, and the only cause of every one is the stub's `NotImplementedError("compose-heart-rate-range@1")`, including inside subtests. Tests that loop over subtests first compose one unchanged input outside them, so no count assertion fails afterwards. The failures include `test_real_derived_bodies_are_accepted`; the stand-in tests of R11, because the stub never reaches its stand-in for `summarize_range` or its own value classes; `test_process_control_propagates`, because the stub never reads the raising iterable; and the subprocess tests, which compute their expected results in the test process first.
- `tests/unit`, `tests/governance`, and the bound runners of the three dependencies still pass.

**Passability** (current, at Gate B round 5). A throwaway reference implementation, kept outside the repository, passes all 57 tests with no skipped sub-case. It runs against the published dependencies as they stand at `12a7cf6`, after the repository's lint and type passes. Of 111 wrong-implementation mutants, 109 fail at least one test. They include:
- the five wrong-field-type mutants of the implementer's pack review, and the two interface mutants of Gate B round 1;
- private helpers or undeclared project modules reached by static import, fully qualified, through `getattr` or `setattr`, through module-level and local assignment aliases, through an `import_module` alias, through a literal module assignment, through a private or undeclared entry in an `__import__` `fromlist`, through a copied `__import__`, or through `getattr` imported from `builtins`;
- exceptions inspected through `repr`, equality, or `isinstance`, and an exact `RangeSummaryFailure`'s payload read through `str` or its `failure` attribute;
- an exact `RangeSummaryFailure` treated as input-invalid only with non-empty `args`, only with a stored `failure`, or only while it still has a `failure` attribute;
- environment aliases bound at import, and environment copies or `dict(...)` reads;
- a cached failure per name;
- an own-code digest or construction fault reported as input-invalid, and a digest fault swallowed so that the header is trusted;
- a public-derived private refusal trusted when the range dependency raises it.

Thirteen variants must pass, and do:
- value constructors bound at import, and day entries built through `dataclasses.replace`;
- `hashlib.sha256` bound at import, and looked up through the module at call time;
- private refusals whose `__init__` or `__new__` takes two arguments, one based on `OSError`, one deriving from the public failure with a two-argument `__init__`, and one with its own `args` property, all with no skipped sub-case;
- one that refuses subclassing, which skips only its 15 recording and poisoned sub-cases, each with its reason;
- a prebound constructor with exact-type population selection;
- the unit's own reader imported through an unpacked `fromlist`;
- a dependency helper reached through an uncertain alias, which the static check leaves to implementation review by design.

Compatible dependency changes leave the suite passing.
- With no skipped sub-case:
  - renaming `summary_contract._digest`, and moving `_condition_names`' body into another private function;
  - a date-free `RangeSummary` repr, and a slotted `RangePeriod`;
  - a `RangeSummaryFailure` whose `__new__` takes its documented argument, one storing its name in a writable slot, and one whose constructor assigns `args` itself;
  - a range contract that hashes processor versions, and a `RangeDay` that hashes while it is built;
  - a range module without `__all__`.
- Skipping only the optional `failure` sub-cases, each with its reason:
  - a `RangeSummaryFailure` that keeps its name only in `args` (2 skips);
  - one with a read-only `failure` property (4);
  - one whose `failure` getter raises `IndexError` (4);
  - one whose deleter raises a non-control exception group (2);
  - one whose setter raises `KeyError` (4);
  - one whose setter and deleter raise a direct `BaseException` subclass (4).

Replayed against this suite, GPT 6.2 Astra's cases land on their expected side:
- **Round 5:** P01 passes with 4 skips; P02 and P03 fail; P04, P05, and P06 pass.
- **Round 4:** D01–D05, D07, D09–D11, and D14 pass, and D13 passes with 15 skips. D02 passes by design, since it is deferred. D06, D08, D12, D15, D16, and D17 fail.
- **Round 3:** C01–C09 pass and M01–M14 fail. C01 skips 2 sub-cases, C02 skips 4, and C05 skips the 47 that its unforgeable layout cannot build.

The two surviving wrong mutants are equivalent under the published dependencies:
- a JSON parser that accepts repeated keys and floats, because R6's canonical re-encoding refuses every such body anyway;
- valued days read from the header's `primary_state` instead of `range_summary.valued_dates`, which agree whenever `summarize_range` is the published one (see Residuals).

**Suppressions** (current). Each is line-level and carries its reason; there are no file-wide or rule-wide exemptions, and none in the stub or the governance contract test. The suite has thirteen `ty: ignore` comments and no `noqa`:
- `interpret(given, PROCESSOR, [])`, `invalid-argument-type`: the frozen processor satisfies the protocol's read-only use at run time (added in `12a7cf6`).
- `hashlib.sha256 = stand_in`, `invalid-assignment`: the digest probe replaces the function on purpose.
- `super(cls, self).__init__(...)`, `invalid-super-argument`: the construction probe works for any class.
- `cls.__init__ = raising_init`, `invalid-assignment`: the construction probe replaces the initializer on purpose.
- Six `invalid-argument-type` ignores, each for a deliberately wrong value: the wrong-type `RangeDay` values, the invalid publication conditions, a header passed for a summary, `type(value)(*[None] * n)`, one field left out, and `cls(*names)`.
- `type(value)()`, `missing-argument`: the missing arguments are the case under test.
- `compose_heart_rate_range(*args, **kwargs)`, `too-many-positional-arguments` and `invalid-argument-type`: the positional-call interface probe.
- `first.marker = ...`, `missing-attribute`: a caller's own annotation on a failure.

**How the suite checks results.** The suite has its own short reference model of R4 to R9 in plain tuples and integers. Its expected range result is computed from the fixture's own facts, not from `summarize_range`, and then compared field by field, with exact value types, with what this unit returns. Generated ranges, seeded and fixed, cover every period kind, up to 366 dates, with every primary state, absent dates, publication conditions in every allowed container, Duplicate Groups, and sums above 2^53. Every valid daily summary follows the Ground rules: the published derive unit writes it from synthetic `projection/v1` records the published processor interprets. A record plan per fixture realizes its state, evidence conditions, and figures: one record for the samples, a second for a Duplicate Group across records, a tie pair, an undatable record, two origins without a policy, a conflict selection, and a failed, quarantined, Policy-Pending, or unmodeled record. A fallback policy identity on the sample record gives inferred attribution. Each fixture checks the derived state, conditions, coverage, and body figures against its plan before any test uses it. `summary_contract.build_summary` writes a hand-written body only where a synthetic window cannot hold the figures: more than 30,000 observations, which the totals near 2^53 need. A processor or derivation version the derive unit never writes is set by hand on a derived summary, like R5's other forged headers. `classification-conflict`, which the derive unit never reports for Heart Rate, appears in no fixture.

**How the suite checks bodies.** `test_real_derived_bodies_are_accepted` runs R6's reader on bodies written by the published `derive_heart_rate_summary.derive_heart_rate_summary`, over windows with one and many samples, Duplicate Groups across and inside records, a tie, an origin left out by a policy, two unselected origins, and the 1 and 300 extremes. It pins each window's figures, worked by hand, and requires every one to compose. Hand-written bodies then break one rule each: Astra's one-sample case (60, 80, 70); sums just outside the attainable bounds for two, three, and ten samples, which `count × minimum ≤ sum ≤ count × maximum` would accept; a minimum of 0 and a maximum of 301; `-0`, `1.0`, `1e2`, a sign, and a leading zero; escaped keys, keys out of order, whitespace, a BOM, extra and missing keys, and a repeated key; invalid UTF-8, UTF-16, a truncated document, `NaN`, `Infinity`, deep nesting, and integers past Python's digit limit; values above 2^53 − 1 and JSON booleans in bodies that break no other rule; groups above the count, and one group with one member.

**How the suite checks failures.** It carries the derive units' boundary tests (`tests/unit/test_derive_failure_boundaries.py`) over to this unit's arguments, with the structural walker of `duplicate-observation-contract@1` over the failure's arguments, attributes, and the locals of every frame after the caller's, and its stated limit (itertools iterators):
- caller iterables that raise at `iter` or `next`, with payloads that are dicts, marker strings, dates, or `str` subclasses that look like failure names, and with every exception class this module defines carrying each valid failure name;
- forged public and private refusals, `RangeSummaryFailure`s, and `SummaryContractFailure`s, and subclasses of each whose `args`, `failure`, or `__str__` raise;
- caller-defined `BaseException`s, `BaseExceptionGroup`s, and `ExceptionGroup`s, including groups that wrap `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`;
- `KeyboardInterrupt`, `SystemExit`, `GeneratorExit`, and subclasses of each, raised by the caller's iterable, by `summarize_range`, and inside the unit's own code, which must propagate;
- subclasses of `str`, `int`, `bytes`, `date`, `datetime`, `tuple`, `list`, `set`, `frozenset`, `RangeDay`, `RangePeriod`, `HealthSummary`, and the header's parts, at each of 40 places the arguments reach, whose `__eq__`, `__hash__`, `__len__`, `__bool__`, `__lt__`, or `__getattribute__` (and `__iter__` for containers) record a call and raise. The record must stay empty;
- a value of a wrong exact type at every field of every value the arguments reach: the period's three fields; the summary's `header`, `header_bytes`, `evidence_bytes`, `body_bytes`, and `summary_sha256`; every header field; all six coverage counts; both watermark fields; and all four position fields. The values are `str` for `bytes` and back, `int` for `str`, `bool`, `float`, or `str` for `int`, lists for tuples, tuples or duck-typed namespaces for the classes, and `None` where a field does not allow it. Each case is input-invalid as given; input-invalid again when the same summary names an unsupported derivation version; and refused without calling a `summarize_range` stand-in;
- conditional probes of the unit's own code, including process control:
  - `hashlib.sha256`, which R6 names for the digest, raises only when called directly from the unit's module; every other caller, a dependency included, gets the genuine digest.
  - Constructing `SamplePopulation`, `HeartRateDay`, or `HeartRateRange` raises through the class object itself, by replacing its `__init__` for the call and restoring it afterwards. It fires only when the unit constructs through the class from its own module, including through a constructor bound at import, which is the same class object. The name, its identity, and exact-type checks against it stay unchanged. A conforming construction through `dataclasses.replace`, whose immediate caller is the standard library, does not trigger it.
  - Each probe records whether it injected a fault, and each fault is checked only when its probe actually fires. Where it did, the failure must be exactly invariant-violated and carry no input, and process control must propagate as the very object raised; a normal return fails, even one equal to the expected result. Where it did not (a digest function bound at import, or values built through `dataclasses.replace`), the call must compose normally and equal the model;
- a watermark time whose `tzinfo` is a `tzinfo` subclass, a fixed non-UTC `timezone`, `timezone(timedelta(0), "UTC")`, a `ZoneInfo("UTC")`, or `None`, and a `datetime` subclass;
- each case called normally and inside callers' `except` blocks, and the main cases also inside a generator's `throw`, a context manager's `__exit__`, and nested handlers;
- stand-ins for `range_summary_contract.summarize_range`: ones that raise exactly `RangeSummaryFailure`, whatever it carries (input-invalid); ones that raise a subclass of it, a `ValueError` or other `Exception`, an `ExceptionGroup`, a `BaseExceptionGroup`, a caller-defined `BaseException`, a `HeartRateRangeFailure`, or this module's own private classes; and ones that return a `RangeSummary` subclass, a tuple, a dict, or `None` (each invariant-violated). Each stand-in must be called, so the unit calls it through its module;
- each precedence pair of R11: a phase 1 fault with each later fault, a `summarize_range` refusal with an unsupported version, and an unsupported version with each body or digest fault, in both orders.

The purity test is the published packs' design: a subprocess audit hook; `os.stat`, `lstat`, `fstat`, and `access` wrapped with a reentrancy flag; file-system and environment reads allowed only while the import system's `_find_and_load` or `_load` is on the stack; clock guards that record each read before raising, so a refusal path cannot hide one; `os.environ` and `os.environb` replaced by recording mappings before the unit is imported, so an alias the unit binds at import is guarded too, recording single-key reads and whole-mapping reads (`copy`, `keys`, `values`, `items`, iteration, `len`, `in`, `==`, `dict(...)`, `{**m}`, and any other attribute of the real mapping); the only permitted write a loader `.pyc`; and every scenario, valid and refused, run twice with both runs checked. `range_summary_contract`, `summary_contract`, `derive_heart_rate_summary`, and the processor are preloaded, and the daily summaries are built before the guarded phase. No test asserts a duration; subprocesses have only a 600 s safety timeout.

**Refinements the tests pin beyond the approved text.** None changes the approved semantics. Those marked *settles* decide something the text left open:
- *settles*: `summarize_range` is called exactly once per call, with keyword arguments only, and `range_summary` is the very object it returned. Each day passed to it is a `RangeDay` holding the caller's summary, with its publication conditions as a tuple of the same names.
- *settles*: `days` is refused before it is iterated when it is an instance of `str`, `bytes`, `bytearray`, a `Mapping`, or `RangeDay`, including subclasses of each, even an iterable subclass. A non-iterable `days` is input-invalid. `days` is iterated exactly once and no further after it raises.
- *settles*: R11's phase 1 checks each field's own type: exact `bytes` for `header_bytes` and `evidence_bytes`; exact `bytes` or `None` for `body_bytes` (so a `bytearray` or `memoryview` body is refused); exact `str` for the version, measure, record type, state, and digest fields; exact `int` or `None` for `source_selection_policy`; exact `int`, never `bool`, for all six coverage counts and the sequence; exact `tuple` of exact `str` for the fallback identities and evidence conditions; and an exact `tuple` of `DeliveryPosition`s. A field of the wrong type is therefore input-invalid, even when it is the derivation version, never derivation-unsupported.
- *settles*: an unexpected exception or result from `summarize_range` is reported at the same step as its refusal, so it comes before an unsupported version and before any body fault.
- *settles*: only `summarize_range`'s own call is translated. Anything it raises other than exactly `RangeSummaryFailure`, including this module's private refusal class or a `HeartRateRangeFailure`, is invariant-violated. A `RangeSummaryFailure` or `HeartRateRangeFailure` raised anywhere else in phase 2 is invariant-violated too.
- The suite injects unexpected exceptions into the unit's own code only through probes that fire for calls made directly from the unit's module, so no dependency is ever faulted and no internal structure is required. Each fault is checked when its probe actually fires; otherwise the ordinary result is required.
  - A digest function bound at import is not reached.
  - A value class bound at import is the same class object, and a construction through it from the unit's module is reached.
  - Values built through `dataclasses.replace` are not reached.

  Amended after the implementer's pack review and Gate B rounds 2 to 4.
- *settles*: R6's "never uses `summary_contract`'s private helpers", and the Interface's list of what the module imports, are checked statically, on the unit's own source only. The rule refuses only what is certain and models no scope or control flow (Gate B rounds 4 and 5).
  - **Certain names.** A name certainly denotes a dependency module, an importer, or a builtin only when every binding of it anywhere in the file, in any scope, binds that same thing. The bindings that count are:
    - `import M as N` and `from pkg import mod as N`;
    - `from builtins import getattr` and the like;
    - a simple assignment of a certain name, of `activity_tracker_portal.<module>`, or of `builtins.<name>`;
    - an assignment of a literal absolute `importlib.import_module` or `__import__` call.

    A builtin the file never binds (`__import__`, `getattr`, `hasattr`, `setattr`, `delattr`, `vars`) is certain.
  - **Uncertain names.** Any other binding of the name anywhere makes it uncertain, and the check then says nothing about it. Bindings are collected exactly as Python 3.14 makes them:
    - assignment, augmented-assignment, for, with, and `del` targets bind only the names reached through tuples, lists, and starred targets, and an attribute or subscript target binds nothing;
    - an annotation without a value binds nothing;
    - every other form binds its name: except and walrus targets, comprehension variables, def, async def, and class names, `type` aliases, PEP 695 type parameters, match captures, parameters of every kind, imports of anything else, and `global` and `nonlocal` declarations.

  The check refuses:
  - a `_`-prefixed attribute on a certain dependency module, or fully qualified (`activity_tracker_portal.<module>._x`);
  - `getattr`, `hasattr`, `setattr`, or `delattr`, through a certain builtin alias, with a literal `_`-prefixed name on one, and `vars(...)[...]`, `vars(...).get`, `__dict__[...]`, or `__dict__.get` with a literal `_`-prefixed key;
  - any import of a private project module, of a private name from a project module, or of a project module other than the declared dependencies (`range_summary_contract`, `summary_contract`, `derive_heart_rate_summary`), the unit's own module, and the package itself. This covers static imports, with relative ones always resolving against `activity_tracker_portal`, and literal `importlib.import_module(name, package=None)` or `__import__(name, globals, locals, fromlist, level)` calls through a certain alias. A literal `fromlist` entry naming a module of the package is an import of that module.

  How calls resolve:
  - A call is resolved only when its relevant arguments are fully literal and it unpacks nothing. `name` and `package` must be str constants; `globals` a dict display of literal keys and values with no `**`; `fromlist` a tuple, list, or set display of str constants, `None`, or empty. Any other shape, such as `**options`, `fromlist=False`, or a computed value, defers the call and never raises.
  - A relative name resolves against its literal package anchor: `package` for `import_module`, or the `__package__` of a literal `globals` dictionary for `__import__`.
  - Imports from the unit's own module, relative or absolute, are allowed. Everything else is left to implementation review (Residuals).

  The checker must refuse 58 forbidden sources and allow 50 permitted ones. It must say nothing about 9 deferred sources, reporting each uncertain name. It must treat each of 37 binding forms as making a dependency alias uncertain, and 5 target forms as binding nothing. The suite names, replaces, or depends on no private function of any dependency, on no `__all__` or other undocumented metadata, and on nothing about how their public functions work.
- *settles*: the unit inspects a caller's or a dependency's exception by its exact type only.
  - Exceptions whose `__str__`, `__repr__`, `__getattribute__`, `__eq__`, `__hash__`, `args`, and `__class__` record their use are raised by the caller's iterable and by `summarize_range`, and none may be used.
  - An exactly typed `RangeSummaryFailure` whose `args` hold an object recording its `__str__`, `__repr__`, `__eq__`, `__hash__`, and attribute reads must be classified input-invalid with that record empty. This case always runs. A second case also assigns the recorder to `failure`.
  - An exactly typed `RangeSummaryFailure` with empty `args` (always run), and one whose `failure` attribute has been deleted, are input-invalid like any other exact refusal.
- *settles*: every failure is a fresh exception. Two calls that fail with the same name raise distinct objects, and the second leaves the first caller's exception, traceback, and attributes as they were.
- *settles*: the interface is pinned as written. Every field of the three values is required, with no default, and leaving out any one is a `TypeError`. The fields are in their order. `compose_heart_rate_range` takes exactly two required keyword-only arguments, and a positional, missing, or unknown argument is Python's `TypeError`, never a unit failure.
- How exceptions are built, by what a class is rather than by its ancestry:
  - A class private to the unit's module, or a synthetic subclass of one, is allocated by the first `__new__` in its MRO that is not written in Python. This holds even when it derives from the public `HeartRateRangeFailure`, so a private refusal whose `__init__` or `__new__` takes other arguments, one based on `OSError`, one deriving from the public failure, or one with its own `args` property, still passes.
  - Only the documented published classes (`RangeSummaryFailure`, `SummaryContractFailure`, the public `HeartRateRangeFailure`) and synthetic subclasses of them use the documented constructor, always with a failure name from that module's published `FAILURES`. No recording or hostile object is ever passed to a constructor. Any other payload is installed afterwards with `BaseException.args.__set__`.
  - A recording exception is built and initialized as a plain subclass, and only then switched to its recording subclass, so a constructor that assigns `args` itself still passes.
  - Assigning or deleting a `failure` attribute is attempted directly, wherever the attribute lives: the instance dictionary, a slot, or a property. The change and every follow-up read, such as the `hasattr` check after a deletion, run inside one guard. Direct process control propagates; any other `BaseException`, including a non-control exception group and a getter's `KeyError`, `IndexError`, or `ValueError`, skips that sub-case with its reason. After a deletion the sub-case runs only if the attribute is gone. A refusal that keeps its name only in `args`, exposes it as a read-only property, stores it in a writable slot, or refuses the change with any non-control exception therefore passes, and a slot is really removed.
  - Arguments are read back through `BaseException.args.__get__`, never through the class's own `args`. Each exception is built and type-checked before the call, and every caller iterable and dependency stand-in must raise exactly that prepared object.
  - Building a recording or poisoned subclass of the unit's private class, which its `__init_subclass__` may refuse, happens inside a sub-case that is skipped with its reason if that fails, never counted as passing. The exact private forgeries and the public and synthetic cases always run.
- Process control propagates as the very exception object raised, from either phase and from the unit's own code.
- *settles*: R10's representations are exact. `SamplePopulation(...)`, `HeartRateDay(...)`, and `HeartRateRange(composition_version='compose-heart-rate-range@1', measure='heart-rate-summary', record_type='heart-rate', date_count=<n>, days=<m>)`. A failure's is `HeartRateRangeFailure('<name>')`, and its `str` is the name.
- *settles*: the values do not check their own fields, and every field is required; the operation checks.
- *settles*: R6's integer domain refuses JSON `true` and `false`, which a parser yields as `bool`, and any value above 2^53 − 1. Bodies that are not strict UTF-8, start with a BOM or NUL, hold lone surrogate escapes, nest deeply, or hold integers past Python's digit limit are this unit's input-invalid refusals. A digest matches only as the exact lowercase `hexdigest()`.
- R11's UTC rule is an identity check, so `timezone(timedelta(0))`, which CPython returns as `timezone.utc` itself, composes, while `timezone(timedelta(0), "UTC")` and `ZoneInfo("UTC")` do not.
- Each entry's `evidence_conditions` equals its header's tuple; it need not be the same object.

**Gate B round 1 resolutions** (GPT 6.2 Astra objected at `552899f`; none changes the approved semantics).
1. *High: R6 froze private details of a dependency.* The call-time replacement of `summary_contract`'s private functions, its required inventory, and its allowlist of the range contract's callees are removed. A static check of this unit's own source replaces them (Refinements). A renamed `_digest` and an extracted `_condition_names` now leave the suite passing.
2. *High: R10 required the shared result's repr to show a date.* The assertion is removed. R10's promise covers this unit's classes only, and a date-free `RangeSummary` repr now passes.
3. *Medium: fixtures needed upstream instance dictionaries.* Every duck-typed copy is built from `dataclasses.fields` and `getattr`, including the wrong-result stand-in. The scenario renders the shared result through its public fields, never through its repr. A slotted `RangePeriod` now passes.
4. *Medium: valid fixtures bypassed the published derive unit.* Every valid daily summary is now derived from synthetic processor-interpreted records by a per-fixture record plan, which checks the derived state, conditions, coverage, and figures. Hand-written bodies remain only where a synthetic window cannot hold the figures, as the Ground rules allow. Processor and derivation versions the derive unit never writes are set on a derived summary, and `classification-conflict` is dropped from the fixtures. The executable description now matches the approved Ground rule (How the suite checks results).
5. *Medium: an optional field and positional arguments passed.* Each field of each value is required individually, and the operation's signature, a positional call, and missing or unknown arguments are pinned (Refinements).
6. *Low: external inputs and walker limits.* The processor's Heart Rate schema joins the unbound inputs, and the walker's and collector's depth limits join the Residuals.

The shared fixes for all four compose packs are also applied:
- the static private-access check;
- public-interface-only fixtures;
- private refusals forged without their constructor;
- exceptions that record any use beyond their exact type, raised by the caller and by `summarize_range`;
- environment mappings guarded before the unit is imported;
- the interface pins.

The implementer reviews the pack read-only for tests that a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.

### Gate B round 2 resolutions

GPT 6.2 Astra objected at `1ffeb37`. None of these changes the approved semantics.

Heart Rate findings:
1. *High: a previously raised failure could reach a new caller.* For each failure name, two calls now raise distinct exceptions, and the second leaves the first caller's exception, traceback, and attributes as they were (shared fix S9). The cached-failure variant now fails.
2. *High: the source check missed assignment aliases and rejected legal local names.* The checker now resolves names within Python's lexical scopes (S1). Its controls add every round-2 false rejection and missed violation from the four packs: disjoint local `reader`s, the unit's own private import inside a function, a local `failure`, an `except ... as` target, a parameter, plain assignment aliases at module and function level, and an `import_module` alias. A name bound both ways is reported as ambiguous and left to implementation review. Astra's variants 15 and 82 now pass, and 88 fails.
3. *High: the SHA-256 probe assigned a dependency's fault to the composer.* The replacement digest raises only when called directly from the unit's module; any other caller gets the genuine digest (S4). A range contract that hashes with `hashlib.sha256` (variant 86) now passes, while an own-code digest fault reported as input-invalid still fails.
4. *Medium: the constructor probe changed exact-type dispatch.* Construction faults are injected through the class object itself, replacing `__init__` for the call and restoring it, so the class's identity is kept. The translated outcome is asserted only where a fault was injected (S5). Variant 81 now passes.
5. *Medium: forging a private refusal invoked its allocator.* Exceptions are allocated by the first built-in `__new__` in their MRO, with `args` set through `BaseException.args.__set__`. Each is built and type-checked before the call, and the iterable or stand-in must raise exactly that object. An unforgeable private class skips its sub-case visibly (S2). Private refusals with two-argument `__init__` or `__new__`, or based on `OSError`, pass, and variants 13 and 14 pass.
6. *Low: the suite's introduction was stale.* It now describes the derive-backed fixtures and the one hand-written-body case (S10).

Shared fixes:
- S3: published refusals are built through their documented constructors. A `RangeSummaryFailure` whose `__new__` takes its `failure` argument passes.
- S6: an exactly typed `RangeSummaryFailure` whose `args` and `failure` hold a recording object is classified input-invalid, with that record empty.
- S7: the environment guards record whole-mapping reads; copying `os.environ` or `os.environb`, or reading it through `dict(...)`, fails.
- S8: the suite reads no `__all__` or other undocumented metadata of a dependency.

The runner, the stub, and the governance test are unchanged.

### Gate B round 3 resolutions

GPT 6.2 Astra objected at `f50ea89`. None of these changes the approved semantics.

Heart Rate findings:
1. *High: a forgeable private refusal was skipped, hiding a wrong public failure.* A class is now built by what it is rather than by its ancestry (T3). A class private to the unit, or a synthetic subclass of one, uses its own built-in allocator even when it derives from `HeartRateRangeFailure`. Astra's C09 now runs every sub-case with none skipped, and M08, which trusts that refusal from the range dependency, fails.
2. *High: refusal fixtures required a deletable and writable `failure` attribute.* Published refusals are built with a valid failure name, other payloads go through `BaseException.args.__set__`, and a `failure` attribute is replaced or removed only when the instance stores one (T4). Astra's C01, which keeps its name only in `args`, and C02, which has a read-only property, pass. Exact refusals with empty `args`, and with the stored `failure` removed, are new input-invalid cases; mutants that need either one fail.
3. *Medium: the source checker used a later class-body import at an earlier use.* Class bodies now resolve in statement order (T2). Astra's C06 and Weight's X11 pass.
4. *Medium: literal dynamic imports were resolved wrongly both ways.* `import_module` and `__import__` calls now resolve as real calls would, and a simple assignment of one binds the module it returns (T1). This covers positional and keyword arguments, `builtins.__import__` and its aliases, and relative names against their literal package. Astra's M01 and M02, and Weight's X12 and X18, are refused; C07 and Steps' stdlib-relative import pass.
5. *Low: two passages understated the constructor probe.* The refinements and residuals now say that a value class bound at import is reached, and that only a digest function bound at import escapes the digest probe (T6).

Shared fixes also applied:
- T2b: a `global` or `nonlocal` write binds in the scope its declaration names, and the declaring function sees its own earlier definite writes. Sleep's two refusal forms, `nonlocal` and `global`, are refused, and its two permitted forms pass.
- T3: every caller iterable and dependency stand-in must raise exactly the prepared object. Arguments are read back through `BaseException.args.__get__`, never through the class's own `args`.
- T5: the construction probe, like the digest probe, fires only for calls made directly from the unit's module. Each probe records whether it injected a fault; where it did, a normal return fails. A `RangeDay` that hashes while it is built passes, and a swallowed own digest fault fails.
- The suite introduction already matched the derive-backed fixtures.

The runner, the stub, and the governance test are unchanged.

### Gate B round 4 resolutions

GPT 6.2 Astra objected at `9e7e20b`. None of these changes the approved semantics.

Heart Rate findings:
1. *High: the recording fixture rejected a compatible published constructor.* A recording exception is now built and initialized as a plain subclass, then switched to its recording subclass, so no constructor meets a hook (U2). Astra's D09, whose constructor assigns `args` itself, passes.
2. *High: the missing-name case missed a writable slot and accepted a wrong failure.* The `failure` attribute is deleted directly, wherever it lives. Any refusal of the attempt skips the sub-case with its reason, and the case runs only once `hasattr(value, "failure")` is false (U2). Astra's D07 passes and D08 fails; C01 and C02 skip only their optional `failure` sub-cases.
3. *Medium: nonlocal and global writes were resolved across intervening calls and to the wrong scope.* Superseded by the certainty-only rule (U1): a name with a global or nonlocal declaration, or any other non-module binding, is uncertain and left to review. Astra's D01, D03 and D04 pass, and D02 moves to deferred.
4. *Medium: the class-body fallback rejected the unit's own helper.* Superseded the same way (U1). Astra's D05 passes.
5. *Medium: a literal private submodule in the built-in importer's `fromlist` was missed.* A literal `fromlist` entry naming a private submodule or attribute of a project module is refused (U1). Astra's D06 fails, and a literal module assignment such as her D17 is refused.
6. *Low: the specification overstated constructor coverage.* The construction probe fires only when the unit constructs through the class from its own module, so a conforming `dataclasses.replace` path does not trigger it. Each fault is checked only when its probe fires, and otherwise the ordinary result is required (U3). Astra's D10 passes.

Shared fixes:
- U1, the static private-name check: the scope and flow model of rounds 2 and 3 is replaced by the certainty-only rule (Refinements). At round 4 the checker had to refuse 46 forbidden sources and allow 42 permitted ones, and must say nothing about 7 deferred sources while reporting each uncertain name.
- U1, moved to deferred: these sources reached a private dependency name at run time and were refused in earlier rounds by flow analysis; they are now left to implementation review (Residuals).
  - Round 2: a name declared `global` in a function and assigned the dependency there and at module level.
  - Round 2: `__import__` of a private module anchored by `globals()`.
  - Round 3, Sleep: an inner function's `nonlocal` import of the dependency, its `nonlocal` assignment of the dependency, its `global` import of the dependency, and its `global` assignment of the dependency.
  - Round 4: Heart Rate D02, a `nonlocal` reader switched by a call to the dependency, which was never refused.
- U2: published refusals are constructed only through their documented constructor, with a name from their module's published `FAILURES`. No recording or hostile object is passed to any constructor. The unconditional cases, an exact refusal with empty `args` and one with a recording payload in `args`, always run.
- U3: the probe expectation, the refinement, and the residual now say that each fault is checked only when its probe fires.
- U4, lint and types: the suite, the stub, and the governance contract test pass `ruff format --check`, `ruff check`, and `ty check --error-on-warning` under the repository configuration.
  - The stub changed only in formatting; its AST is identical.
  - The suite's changes are typing casts, annotations, `strict=` on each `zip`, default-argument binding of loop variables that are used in the same iteration, combined `with` statements, a stand-in behaviour turned into a small class, and the base `args` descriptor bound once. None changes what a test checks.
  - At round 4, twelve line-level `ty: ignore` comments and one `noqa: B010` marked deliberately ill-typed probes, each with its reason. Round 5 lists the current set.

The runner is unchanged.

### Gate B round 5 resolutions

GPT 6.2 Astra objected at `12a7cf6`. None of these changes the approved semantics, and the certainty-only check gains no scope or flow analysis.

Heart Rate findings:
1. *High: the refusal fixture rejected a compatible range dependency (P01).* Each optional `failure` change and its follow-up read now run inside one guard. Direct process control propagates, and every other `BaseException` becomes a visible skip (V1). P01 passes with 4 skips; getter, exception-group, and `KeyError` refusals pass too; the need-args, need-name, and slot-retaining mutants still fail.
2. *Medium: an unpacked argument made the checker reject the unit's own reader (P05, P06).* A call that unpacks any argument, or whose relevant arguments are not fully literal, is deferred as a whole (V4). P05 and P06 pass.
3. *Medium: two direct private reads with known builtins were accepted (P02, P03).* `__import__`, `getattr`, `hasattr`, `setattr`, `delattr`, and `vars` are certain when never bound, when imported from `builtins`, when read as `builtins.<name>`, or when assigned from another certain builtin (V3). P02 and P03 fail.
4. *Low: the governance test required the range module's `__all__` (P04).* It now checks the five documented names directly (V5). P04 passes.

Shared fixes:
- V2: bindings are collected exactly as Python 3.14 makes them. Targets bind only names reached through tuples, lists, and starred targets, and `type` aliases, PEP 695 type parameters, and every other binding form count. A self-test runs one source for each of 37 binding forms and 5 non-binding target forms.
- V4: a literal `fromlist` entry naming a package module is an import of that module. Every import, static or literal dynamic, is limited to the declared dependencies, the unit's own module, and the package (Refinements). An undeclared module through a `fromlist`, as in Weight's V01, or statically, fails.
- V6: the counts in the round 4 section are that round's baseline; Passability and the Suppressions list are current. Since round 4, the processor-call suppression of `12a7cf6` was added, and the inert `noqa: B010` was removed.
- No case from an earlier round moves to deferred in this round. Astra's round 2 evidence is no longer available; its cases are covered by this suite's mutants and controls.

The runner and the stub are unchanged; the governance contract test changed only for V5.

### Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read cannot be intercepted;
- the module never opens a store; that it imports only the three dependencies beyond the standard library and uses none of their private names is checked statically where certain, and otherwise left to review as below;
- summary headers and manifests are trusted as `build_summary` or `decode_summary` returned them. A matching body digest shows only that the body belongs to the header. A hand-built body that passes R6 but differs from what the derive unit would count is not caught;
- adding daily populations never counts one sample twice only because `derive-heart-rate-summary@1` counts each sample on one date at most;
- `range_summary`'s own `repr`, which is `range-summary-contract@1`'s and shows dates; R10's promise covers this unit's classes only;
- no failure's traceback keeps input inside an object the suite's walker cannot open, such as an itertools iterator.
- the own-code fault boundary on paths the probes cannot reach: a digest function bound at import, and values constructed other than through the class from the unit's own module, such as through `dataclasses.replace`. Each fault is checked only when its probe fires, and otherwise the ordinary result is required;
- everything the static private-name check leaves to implementation review:
  - uncertain names, bound to a dependency module somewhere and to anything else elsewhere in the file, whatever their scope or execution order;
  - calls of `import_module` and `__import__` whose relevant arguments are not fully literal or that unpack any argument, including `__import__` anchored by `globals()`;
  - star imports, and `exec` or `eval`;
  - names computed at run time, such as `getattr(module, prefix + "encode")`, and lookups through `sys.modules`; and a name bound to a dependency module on one path and to something else on another, which it leaves unresolved rather than refuse;
- a sub-case skipped because the unit's own private refusal cannot be forged by the suite's allocator (none is skipped with the reference implementation);
- an environment read in the unit's module-level code, at import, which the loader allowance permits;
- the traceback walker opens at most 16 levels of nesting, and the input-object collector descends at most 8; input held deeper than that is not seen.
- the content of a `RangeSummary` of the exact type that `summarize_range` returns is trusted. A valued day is a date in its `valued_dates`, which the published unit derives from the header's primary state; the suite does not pin behaviour under a forged but well-typed result, so reading the header's primary state instead cannot be told apart.

Upgrades:
- a `derive-heart-rate-summary@2` summary makes every Heart Rate range that contains it refuse with `heart-rate-range-derivation-unsupported` until a `compose-heart-rate-range@2` that reads it is published;
- `compose-heart-rate-range@2` must keep reading `derive-heart-rate-summary@1` days, because a prior result kept with `conflicted` may come from version 1.

Left to other units:
- reading daily summaries for a range, building `RangeDay`s, and attaching publication conditions: `operational-store@9` and `portal-state-presentation`;
- rounding and showing the mean, marking days by state and condition, and the Overview's recent Heart Rate range: `render-portal-view` and `portal-state-presentation`;
- periods, the state and condition counts, and `complete`: `range-summary-contract@1`;
- a body reader shared with the derive unit: a later `derive-heart-rate-summary` version (Decision 2).
