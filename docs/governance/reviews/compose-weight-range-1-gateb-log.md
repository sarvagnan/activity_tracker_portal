# `compose-weight-range@1`: Gate B review log

This log is unbound. It keeps the Gate B history of the `compose-weight-range@1` pack: what each round found, how each finding was resolved, the replay ledgers, and the counts at each round. The bound spec, `packs/compose-weight-range-1.spec.md`, states only the current pack.

On 2026-12-02 the Operator narrowed Gate B after six rounds on the four compose-range packs. Weight is the pilot. The rule is the Blocking standard in `docs/governance/delivery-flow.md`, Gate B step 5, at 373b4a4; the decision is also recorded on Beads `pqy`. Under it:
- source hygiene moved out of the bound suite into the unbound `tests/governance/test_compose_source_hygiene.py`;
- the scaffolding for hypothetical rewrites of published dependencies was deleted;
- a fixture the suite cannot build now fails;
- the unit's exception classes must be plain.

## Round 6 findings under the blocking standard

Astra's round-6 verdict is `/tmp/portal-reviews/compose-weight-range_gateb6.OUT.md`, at cde4523.

| Finding | What it was | Classification | Resolution |
|---|---|---|---|
| 1 (P2), Q09 | An exact dependency refusal with a falsey first argument let a unit that tests the argument's truth value pick `weight-range-invariant-violated` | Blocking: a wrong implementation passed against the real dependencies. **Fixed** in the bound pack | The recording payload records `__bool__`. Exact refusals of both dependencies carry `(None,)`, `(0,)`, `("",)`, `(False,)`, and `((),)`, each of which must be `weight-range-input-invalid` |
| 2 (P2), Q03, Q05, Q07 | The bound literal-import checker missed an empty-name relative `__import__` that loads a fourth module, and read repeated `__package__` keys wrongly | **Moved to governance.** The bound checker is deleted. `test_compose_source_hygiene.py` rule (b) bans `__import__`, `importlib`, `exec`, `eval`, and `compile` in every compose module, so Q03 and Q07 are refused with no emulation. Q05, a standard-library relative `__import__`, is also refused, which is the intended restriction | The sweep below confirms Q03 and Q07 are refused |
| 3 (P2), Q01, Q02, Q06 | Package metadata and a star `fromlist` were counted as dependencies | **Moved to governance.** The bound checker is deleted. The governance test allows `__name__` and other dunder metadata (Q01, Q06), and bans `__import__`, so Q02 is refused there by rule (b) | — |
| 4 (P2), Q04 | A private refusal that declines subclassing produced setup errors | **Non-blocking:** an unusual private class design. The spec now requires the unit's exception classes to be plain, so Q04 fails the bound suite on purpose, with a message naming the class | — |
| 5 (P3), Q08 | A hypothetical range refusal whose setter keeps its constructed name let an optional placement case count as a pass | **Non-blocking:** a hypothetical rewrite of a published dependency. The optional scaffolding is deleted. The failure-attribute case now runs unconditionally against the real dependency and verifies the placement; against Q08's dependency it fails | — |

## Pilot changes, 2026-12-02

**Deleted from the bound suite:**
- the static private-name and import checker: its source parse of the unit, binding collector, resolvers, literal-import emulation, and its self-test corpora (50 refused, 46 allowed, 5 deferred, 3 module, and 33 binding-form sources);
- the guarded, optional assignment, deletion, and read-back of a dependency refusal's `failure`;
- the skip of a sub-case whose fixture could not be built.

**Kept in the bound suite:**
- the constant pins, including object identity for `MEASURE` and `RECORD_TYPE` and the supported-version tuple by value and source;
- the keyword-only call and required fields;
- every behavioural assertion;
- first-C-level-allocator forging of the unit's private refusals, with identity checks on every injected exception;
- documented-constructor building of published refusals, with payloads through `BaseException.args.__set__`.

**Added:**
- the plain-class requirement;
- unconditional failure-attribute placement and deletion against the real dependencies;
- `__bool__` recording on the payload, and falsey exact refusals;
- `UnbuildableFixture`, which fails a test with a message where the suite used to skip.

**Shared governance test.** `tests/governance/test_compose_source_hygiene.py` covers `compose_{steps,heart_rate,sleep,weight}_range.py`. Each module's declared dependencies are read from its scope contract; the unit's own module is always allowed. Its rules:
- (a) static imports into the package name only the root, a declared dependency, or the unit's own module, and no private module or name;
- (b) no `__import__`, `importlib`, `exec`, `eval`, or `compile`, in any spelling;
- (c) no private attribute of a name bound by a package import, by an assignment from one, or by the fully qualified chain. No `getattr`, `hasattr`, `setattr`, `delattr`, or `vars` with a literal private name on such a name, through those builtins, aliases of them, or `builtins.X`.

Its self-test has 37 refused and 17 permitted sources.

## Battery at the pilot, 2026-12-02

All runs used `PYTHONDONTWRITEBYTECODE=1`, against the worktree at 373b4a4 with the pilot changes.

| Check | Result |
|---|---|
| Weight RED against the stub | 9 pass and 49 fail, with 1,654 entries: 1,581 failures and 73 errors, and no skips. Every one is `NotImplementedError("compose-weight-range@1")`. By cause: 1,532 refusal-check mismatches, 73 direct errors, 48 process-control mismatches, and 1 unread generator |
| Reference implementation | 58/58, with no skips |
| The approver's round-3 to round-6 cases (232 runs) | Of 172 faults, 155 fail the bound suite and 17 are refused by the governance test. None passes both |
| | 40 of 60 controls pass both the bound suite and the governance test. The other 20 are listed below |
| The drafter's 120 mutants | 105 fail the bound suite. 12 source-hygiene mutants are refused by the governance test. 3 survive as stated residuals |
| The drafter's 14 controls | All pass the bound suite. One, an alias rebound to the unit's own helper, is a governance false positive |
| `tests/unit` | 231 pass |
| `tests/governance` | 152 pass, including `test_compose_source_hygiene.py` on all four stubs |
| `uv run --frozen codecheck check` | passes |

**Hygiene faults refused by the governance test, not the bound suite:** round 3's N19, R38, R39, X12, X14, and X18; round 4's M01 and M06; round 5's M01, M06, R39, V01, X12, and X18; and round 6's F17, Q03, and Q07. R37, a private `getattr`, also fails the bound suite.

**Controls that now fail, as expected under the new standard:**
- **Unusual private class designs** fail the plain-class requirement: X09 (32 failures), X16 (78), and Q04 (32 errors).
- **Hypothetical rewrites of a published dependency's refusal** fail too: V03 (81 errors), V04 (1), and Q08 (79 failures). So do the drafter's validating-setter, read-only-property, and `IndexError`-getter variants (75, 81, and 81 errors). The slotted variant and the `args`-reassigning one still pass.
- **Governance false positives:** a name bound both to a dependency module and to the unit's own helper or object. These are N02, X11, X17, and C01–C04, in rounds 4 and 5, and V02's local type alias. Rule (c) counts any binding, by design; a reviewer can adjust it in a pull request.
- **Governance's deliberate restriction** on `__import__`: Q02 and Q05.

**Sweep of every compose source in the approver's evidence and in `/tmp/csr-mutants`.** The governance test read 755 distinct compose-module sources and flagged 131. In Weight's evidence, every private-access and undeclared-import fault is refused:
- the dynamic ones, by rule (b): every `__import__`, `importlib`, or `fromlist` case, among them M01, V01, F17, Q03, and Q07;
- the static ones, by rules (a) and (c): R38, R39, X14, M06, and the drafter's alias, `vars()`, fully qualified, private-module, and `from builtins import getattr as _get` mutants.

The only miss is a private name built at run time, which is an accepted residual.

## Earlier rounds, as recorded in the spec at 373b4a4

The following sections are moved verbatim from the bound spec's Freeze prerequisites and Residuals at 373b4a4.

### Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_compose_weight_range_1.py`: 58 tests, one per proposed name in R1–R14, grouped by requirement;
- the runner `tests/acceptance/run_compose_weight_range_1.sh`, which runs only this suite;
- no fixture files;
- the Interface stub `src/activity_tracker_portal/compose_weight_range.py`:
  - the real constants, with `MEASURE` and `RECORD_TYPE` taken from `derive_weight_series`, and `SUPPORTED_DERIVATION_VERSIONS` from its `DERIVATION_VERSION`;
  - the real frozen dataclasses `WeightDay` and `WeightRange`, with the Interface's fields in its order and the R13 representations;
  - the real `WeightRangeFailure`;
  - `compose_weight_range`, raising `NotImplementedError("compose-weight-range@1")`;
  - imports of `range_summary_contract`, `derive_weight_series`, and `summary_contract`, and nothing else from the package.

**How the suite checks the failure boundary.** It reuses the derive units' final design and its walker, unchanged in method:
- **Hostile iterables** for `days` and for one day's `publication_conditions`, raising at `iter` and at `next`:
  - a marker in a `dict`, in text, and in a `str` subclass that looks like a failure name;
  - forged public and private refusals of this unit and of both dependencies, under every valid name;
  - exception subclasses whose `args`, `failure`, or `__str__` raise;
  - a non-control `BaseException`, an `ExceptionGroup`, and a `BaseExceptionGroup`, which are `weight-range-input-invalid` here;
  - `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit` and their subclasses, which must propagate.
- **Hostile subclasses** of `RangePeriod`, `RangeDay`, `HealthSummary`, `SummaryHeader`, `Coverage`, `DataWatermark`, `DeliveryPosition`, `str`, `int`, `date`, `datetime`, `tuple`, and `tzinfo`, placed in every field R4 lists. Their `__eq__`, `__hash__`, `__lt__`, `__len__`, `__bool__`, `__iter__`, or `__getattribute__` record a call and raise. No call may be recorded.
- **Dependency stand-ins** for `range_summary_contract.summarize_range` and `derive_weight_series.decode_weight_series_body`. Each carries a marker as argument and context:
  - their exact failure must become `weight-range-input-invalid`;
  - a subclass of it, a `ValueError`, a non-control `BaseException`, an exception group, and a result of the wrong type (a `RangeSummary` subclass, `None`, or a `WeightSeriesBody` holding a non-`WeightPoint` latest) must become `weight-range-invariant-violated`;
  - a stand-in that raises `KeyboardInterrupt` must propagate.
- **Call contexts.** Each refusal is made normally, while the caller handles a `ValueError` and a `json.JSONDecodeError` holding a marker, inside a generator's `throw`, and inside a context manager's `__exit__`.
- **Failure order.** R6's order is pinned with inputs that break two rules at once, for each adjacent pair.

**The purity test** is `derive-weight-series@1`'s, unchanged in method. It runs in a subprocess with an audit hook and has:
- metadata calls wrapped directly;
- file-system activity and environment reads allowed only while the import system is loading a module;
- clock guards that record each read before raising;
- `os.environ` and `os.environb` guarded;
- no log record and no stderr output.

The daily summaries are built before the guarded phase.

**RED, against the stub.**
- 9 of the 58 tests pass, because they read only the contract, the effects declaration, the scope map, and the constants, or build the dataclasses directly:
  - the three R1 tests;
  - both R3 tests;
  - `test_values_are_frozen`, `test_result_fields_are_exact`, `test_no_aggregate_or_judgement_names`, and `test_reprs_carry_no_dates_or_health_values`.
- The other 49 fail, with 1,639 failing entries, counting subtests: 1,566 failures and 73 errors. Every one comes from the stub's `NotImplementedError`:
  - the 73 errors are the `NotImplementedError` itself;
  - 1,517 failures come from the suite's refusal check, which catches any exception and then finds a `NotImplementedError` where it expects a `WeightRangeFailure`;
  - 48 failures are `test_process_control_propagates`, which catches a `NotImplementedError` where it expects the very `KeyboardInterrupt`, `SystemExit`, or `GeneratorExit` it raised, because the stub reads neither the hostile iterable nor a dependency;
  - 1 failure is the check in `test_days_may_be_any_other_iterable_read_once` that a generator was read to its end, which the stub never reads.

  The two subprocess tests run their scenarios in the test process first, so they fail there with the stub's error.
- At 12a7cf6 with this round's changes, `tests/unit` (205 tests), `tests/governance` (147), and the runners of `summary-contract@1` (60), `range-summary-contract@1` (58), and `derive-weight-series@1` (66) still pass. (The draft's first count, at e797376, was 177 and 144.)

**How the suite checks results.**
- **Derived days.** Every ordinary day is a real weight-series summary. Synthetic Weight projections are turned into Canonical Revisions by `interpret_source_projection.interpret` with `interpret_weight.PROCESSOR`, and the day is derived by `derive_weight_series.derive_weight_series`. Twelve day recipes reach every primary state:
  - a measured day, a Duplicate Group, a withheld latest point (a tie at the last instant after a resolved weighing), and an earlier tie;
  - a quarantined record beside a resolved one, and local times written at +05:30 and at −05:00 on the next UTC date;
  - missing, failed, quarantined, policy-pending, Unmodeled, and Source Conflict days.

  Before any test uses a derived day, the suite checks its state and evidence conditions against its own one-day model, which also gives the day's latest point from its weighings.
- **Built days.** These are supplemental decoder-domain examples, not stand-ins for realizable days; every rule they exercise is also exercised with real derived days. `summary_contract.build_summary`, with bodies the suite encodes with its own RFC 8785 writer, gives the cases the derive unit cannot reach easily:
  - other derivation versions and other measures;
  - instants in 0001, in 9999, and before 1970, with nine fraction digits;
  - masses of 5e-324, the largest binary64, and 0.1;
  - record identities above 2^63;
  - measured days with a withheld latest point, which are refusal fixtures;
  - processor versions other than `interpret-weight@1`, and a partial day carrying every reported condition at once.

  Two dates that share an instant, and a week whose instants step backwards, are real derived days, written at offsets from −12:00 to +14:00. A built header may pair a 2026 date with an instant in 0001: that exercises the decoder's pass-through of its own domain, not a day the derive unit could give.

  Damaged bodies, digests, and headers are `dataclasses.replace` copies of real summaries.
- **Model.** Entries and `latest` come from each fixture's own facts, never from the decoder. The expected `range_summary` is the published `summarize_range` on the same days, which R5 says it is.
- **Generated ranges.** There are 18 seeded ranges over all eight period kinds, from 1 to 366 dates, including a rolling year and calendar year 2028, each with 29 February. Each date is absent or one of the twelve recipes, at densities of 0.75 and 0.3. Each day's publication conditions are a `list`, `tuple`, `set`, or `frozenset`, some with repeats. The suite derives about 1,100 distinct days in all.

**Refinements the tests pin beyond the approved text.** These are the drafter's choices, for the approver to confirm or escalate. No test needed a change to approved semantics.
- **Phase 1 comes first** (*settles*): a phase-1 fault never reaches `summarize_range`, whose stand-in records no call. That holds also when the input breaks a range, derivation, or body rule as well.
- **Range faults are `summarize_range`'s** (*settles*): for every range fault, `summarize_range` is called exactly once. The unit does not check order, membership, measure, contract version, or publication-condition names itself, before or after the call.
- **The `summarize_range` call** (*settles*):
  - keyword arguments only;
  - `measure` and `record_type` are the very constant objects, and `period` equals the caller's;
  - each day passed is an exact `RangeDay` holding the caller's own `HealthSummary` object, with its publication conditions as a `tuple` of the same names. Repeats may be kept or dropped.
- **Pass-through** (*settles*): a stand-in `RangeSummary` with its own coverage, counts, valued and absent dates, processor versions, and `complete` flag is returned unchanged, even where it disagrees with the entries. Nothing is recounted or cross-checked.
- **Every derivation version before any body** (*settles*): when any given day is unsupported, the decoder is never called, whatever the dates of the unsupported day and of a body fault.
- **A dependency's unexpected failure comes in its own step** (*settles*): `summarize_range` raising a `ValueError` over a range that also holds an unsupported day is `weight-range-invariant-violated`.
- **Decoder calls** (*settles*):
  - once for each valued day, with the summary as its only argument, in any order. Each call is read through the decoder's published signature, so `decode_weight_series_body(summary)` and `decode_weight_series_body(summary=summary)` are the same call;
  - never for a day without a value, or for a valued day whose digest check fails;
  - no further call after the first refusal.

  Each entry's `point` is the very `latest` object the decoder returned. A decoder stand-in that returns another valid latest point decides the entry, so the unit parses no body itself.
- **Digests** (*settles*): `hashlib.sha256(body_bytes).hexdigest()` is compared as exact text, so an upper-case or truncated digest is refused. An empty body on a day without a value is a body and is refused.
- **Unexpected exceptions in the unit's own code** (*settles*): `test_base_exceptions_and_groups_are_classified_by_phase` replaces `hashlib.sha256`, which R7 names, with a function that raises a `ValueError`, a non-control `BaseException`, a `BaseExceptionGroup`, or an `ExceptionGroup`, for the length of one composing call. For that call, `summarize_range` and `decode_weight_series_body` are stand-ins that return genuine results computed beforehand. The stand-in digest raises only for a call whose immediate caller frame is in the unit's own module; every other caller, such as a dependency constructing a `RangeDay`, gets the genuine function. So the injected fault can arise only in the unit's own code, never inside a dependency that would rightly turn it into its own refusal. The probe is conditional, so it forces no internal structure:
  - a unit whose own call reaches the stand-in must refuse with exactly `weight-range-invariant-violated`, and the failure must hold neither the input nor the raised exception. A normal return after the stand-in raised fails, even if it equals the expected range;
  - a unit that bound the function before the call never sees the stand-in, and must compose the range the model gives.
- **This module's own refusal** (*settles*): "raised by this module's own code" excludes one a dependency raises. `WeightRangeFailure`, or any private exception class the module defines, raised by either dependency under any name, is `weight-range-invariant-violated`. So is the other dependency's exact failure, such as a `RangeSummaryFailure` from the decoder, and a `SummaryContractFailure`.
- **`days` refusals** (*settles*):
  - a subclass of `str`, `bytes`, or `bytearray` counts as one;
  - any `Mapping` includes `dict` and its subclasses, `OrderedDict`, `Counter`, `MappingProxyType`, and a registered `collections.abc.Mapping`;
  - a `RangeDay` subclass counts as a bare `RangeDay`, even when it is iterable.

  Each is refused before it is iterated or any of its hooks runs. A value that is not iterable is `weight-range-input-invalid`. The suite puts no `__getattribute__` hook on `days` itself, because `isinstance` reads `__class__` through it (Residuals).
- **`publication_conditions`** (*settles*): exactly a `list`, `tuple`, `set`, or `frozenset`. Subclasses of them, generators, iterators, a `dict` or its views, a `deque`, a `UserList`, a `range`, `str`, and `bytes` are refused without being iterated. So the approved list's hostile iterable for one day's `publication_conditions` is refused unread: it can raise nothing, and process control can come only from `days` and the two dependency calls. Each name must be an exact `str`. Names outside the vocabulary are `summarize_range`'s to refuse, and it is called once.
- **UTC by identity** (*settles*): `timezone(timedelta(0))` is the very object `timezone.utc` in CPython and is accepted. These are refused:
  - `timezone(timedelta(0), "UTC")`, `ZoneInfo("UTC")`, and `ZoneInfo("Etc/UTC")`;
  - other offsets, a naive time, and a caller `tzinfo` at offset zero.

  A summary decoded by `summary_contract.decode_summary` is accepted.
- **Hostile subclasses:** 43 placements, which are every field R4 lists, all six `Coverage` counts among them, each byte field, and the `tzinfo` of each watermark time. Each placement gets seven hooks, eleven for a `tzinfo` (`utcoffset`, `dst`, `tzname`, and `fromutc` as well). Each hook raises a `ValueError` and, separately, a non-control `BaseException`. Hooks record calls only while the operation runs, never while the suite inspects the failure.
- **Process control** propagates as the very object raised.
- **Representations** (*settles*):
  - each starts with its class name and shows `COMPOSITION_VERSION`, `MEASURE`, and `RECORD_TYPE` as distinct values: the record type must appear as a token of its own once the version and the measure are removed, with no letter or digit beside it, so the `weight` inside either cannot stand in for it. Labels, punctuation, any separator that is not a letter or digit (a hyphen or an underscore among them), and order are free;
  - the only integers shown are counts: for `WeightRange`, the date count, the entry count, and the number of entries with a point, and each of the three must be shown, checked on a range where they differ (7, 3, and 2); for `WeightDay`, 0, 1, or one of its condition counts;
  - no state, condition, type name of a nested value, `date(`, or byte literal appears, in `repr`, `str`, `format`, or inside a container's `repr`.
- **Interface and private names** (*settles*): `test_constants_match_published_units` parses only this unit's own source, `src/activity_tracker_portal/compose_weight_range.py`. It names, replaces, and depends on no private function of any dependency.
  - Its package imports must be exactly `range_summary_contract`, `derive_weight_series`, and `summary_contract`. A relative and an absolute spelling of the same import name the same module.
  - The check uses one certainty-only rule, with no model of scope or execution order. A name is a certain alias of a module only if every binding of that name anywhere in the file, in any scope, binds that same module. The binding forms are:
    - `import pkg.mod as N` and `from pkg import mod as N`;
    - a simple assignment `N = <certain alias>` or `N = activity_tracker_portal.mod`;
    - `N = importlib.import_module(<literal>)`, or an equivalent literal `__import__`.

    Any other binding of the name anywhere makes it uncertain, and the check then says nothing about it. The bindings it collects are exactly Python 3.14's:
    - a parameter of any kind;
    - an assignment, augmented assignment, annotated assignment, or `del`, whose targets bind only the names reached through tuples, lists, and starred targets. An attribute or subscript target binds no name, so `d[summary_contract.HealthSummary] = ...` leaves `summary_contract` certain;
    - a for, async for, with, async with, except, walrus, or comprehension target;
    - a def, async def, or class name;
    - a `type` alias name, and PEP 695 type parameters (TypeVar, ParamSpec, and TypeVarTuple names);
    - a match capture, star, or mapping rest;
    - a `global` or `nonlocal` declaration;
    - an import of anything else.
  - It refuses:
    - `N._x` on a certain alias, and the fully qualified `activity_tracker_portal.mod._x`;
    - `getattr`, `hasattr`, `setattr`, or `delattr` of a certain alias with a literal private name;
    - `vars(N)[...]`, `vars(N).get(...)`, and `N.__dict__` with a literal private key.

    `__import__`, `getattr`, `hasattr`, `setattr`, `delattr`, and `vars` are certain builtins when the file never binds them. They are also certain when every binding is `from builtins import X [as Y]`, `builtins.X` after `import builtins`, or a simple assignment from another certain builtin, such as `imp = __import__`. Every refused form uses them through such certain spellings;
    - a static import of a private name or of a private package module, absolute or relative. Relative imports always resolve against `activity_tracker_portal`;
    - a literal dynamic import that resolves to a private package module, or whose literal `fromlist` names a private entry of a package module. This covers `importlib.import_module(name, package=None)` and `__import__(name, globals, locals, fromlist, level)`, positional or keyword, through a certain alias of `importlib`, `import_module`, `builtins`, or `__import__`.

    A dynamic import is resolved only when the call has no `*` or `**` unpack and every relevant argument has a fully literal shape:
    - `name` and `package` are string constants;
    - `globals` is a dict display of literal keys and values with no `**` unpack;
    - `fromlist` is a tuple, list, or set display of string constants, or None, or empty;
    - `level` is a non-negative integer constant.

    Any other shape is left to review and never raises; `fromlist=False` and `level=True` are examples. A relative dynamic name is resolved only against such a literal anchor, and one that cannot be resolved is left to review. One that resolves outside the package, such as `import_module("._parser", "re")`, is allowed.

    A literal `fromlist` entry of the package itself, other than a dunder name, is an import of that package module. It falls under the same rule as every other import: only the three declared dependencies and the unit's own module may be imported. Imports of the unit's own module are always allowed.
  - Everything else is left to review (Residuals): uncertain names, non-literal arguments, non-literal anchors such as `globals()`, star imports, and `exec` or `eval`.
  - The checker is itself checked against 50 sources it must refuse, 46 it must allow, 5 it must leave to review, and 3 whose imported package modules must be exactly those named. Its binding collector is checked with one source for each of the 33 binding forms: each must make a module alias uncertain. The allowed sources include every conforming source the approver supplied through round 4.
- **Constants by value** (*settles*): `MEASURE` and `RECORD_TYPE` must be the very objects `derive_weight_series` publishes, as R3 says. `SUPPORTED_DERIVATION_VERSIONS` must be an exact tuple of exact strings equal to `(derive_weight_series.DERIVATION_VERSION,)`, not the same string object. So the Interface's literal tuple passes.
- **The call and the fields** (*settles*): `compose_weight_range` takes exactly `period` and `days`, both keyword-only and required. A positional argument, a missing one, or an extra keyword is refused by Python with a `TypeError` before the operation runs, so it is never a unit failure. Every field of `WeightDay` and `WeightRange` is required, in the Interface's order, with no default.
- **Exceptions are never inspected** (*settles*): a caller's exception in phase 1 and a dependency's exception in phase 2 are classified by exact type alone. `test_poisoned_exception_subclasses_are_never_inspected` raises subclasses of this unit's failures, both dependencies' failures, `SummaryContractFailure`, `ValueError`, and a non-control `BaseException`. Each has one hook that records any use while the operation runs and then raises: `__str__`, `__repr__`, `__getattribute__`, `__eq__`, `__hash__`, or the `args`, `__class__`, or `failure` property. No use may be recorded, and the failure name must still be the one the phase gives. An exact `RangeSummaryFailure` and an exact `WeightSeriesFailure` are built through their documented constructors with a name from their own vocabulary. Each is then given a payload, through `BaseException.args.__set__`, that records any use of `__str__`, `__repr__`, `__eq__`, `__hash__`, or any attribute. Each must be translated to `weight-range-input-invalid` with the payload unused.
- **Injected exceptions are the ones under test** (*settles*): every exception the suite injects is built and type-checked before the operation runs. A caller's iterable or a dependency stand-in raises that very object, and the suite asserts by identity that it was raised exactly once, so an error while building it can never count as the refusal under test.
- **Forged private refusals** (*settles*): how the suite builds an exception depends on what the class is, not on its ancestry.
  - This module's private exception classes, and the suite's subclasses of them, are allocated through the first C-level `__new__` in their own MRO. That holds even when they subclass `WeightRangeFailure`. Their `args` are then set with `BaseException.args.__set__`.
  - It never runs a Python-level `__new__` or `__init__` the unit defines. So a private refusal whose `__init__` or `__new__` needs other arguments, one based on `OSError`, one with its own read-only `args` property, or one subclassing the public failure still passes.
  - Arguments are read back only through `BaseException.args.__get__`, never through the class's own `args`.
  - Creating a recording subclass of a private class, including a `__init_subclass__` that declines it, is inside the guarded per-sub-case skip. A forgery or subclass that cannot be built skips only that sub-case, with a visible reason, and is never counted as a pass. The exact private forgery and every public and synthetic control stay unconditional.
- **Published refusals** (*settles*): `WeightRangeFailure`, `RangeSummaryFailure`, `WeightSeriesFailure`, and `SummaryContractFailure`, and the suite's subclasses of them, are built only through their documented constructors. Each gets a failure name from its own published vocabulary, never a made-up name, a payload, or a recording object.
  - Any other payload, whether a mapping, a marker, another vocabulary's name, a name lookalike, or a recording object, is then installed with `BaseException.args.__set__`.
  - Assigning or deleting the `failure` attribute is optional. It is attempted directly, wherever the attribute lives: `__dict__`, a slot, or a property.
  - Each optional operation and every follow-up read or `hasattr` check share one guard. Direct process control (`KeyboardInterrupt`, `SystemExit`, `GeneratorExit`) propagates. Any other exception skips that sub-case with its reason; examples are a validating setter's `ValueError`, a non-control `BaseExceptionGroup`, and a getter that raises `KeyError`, `IndexError`, or `ValueError` after a deletion.
  - After a deletion, the suite relies on the attribute's absence only when `hasattr(obj, "failure")` is false.
  - These cases run unconditionally for both dependencies: an exact refusal with empty arguments, and one with a recording payload in its arguments. Each must be `weight-range-input-invalid` with nothing inspected.
  - With the failure attribute removed, or holding the recording payload, the case runs where the class supports it.
- **A fresh failure each call** (*settles*): for each failure case, the suite keeps the failures from two separate calls and requires distinct objects, so a unit cannot reuse one failure per name.
- **Probes keep classes intact:** the only names the suite replaces are the functions `range_summary_contract.summarize_range`, `derive_weight_series.decode_weight_series_body`, and `hashlib.sha256`, each restored afterwards. It never replaces a class, so a unit's exact-type dispatch on a dependency class is never disturbed. It depends on no dependency's `__all__` or other undocumented metadata.
- **Failures:** the suite checks 18 refusals among marker inputs: each phase-1 kind, range, period, derivation, each body fault, and the two stand-ins' exact failures, `ValueError`s, and wrong results. The markers are in record identities, instants, masses, dates in 2031, a delivery position's installation and sequence, a derivation version, and condition text. Each refusal is checked in the five call contexts with the derive units' walker, unchanged, and with `TracebackException(capture_locals=True)`. The forbidden objects are every input object, each dependency exception a stand-in raised, and each caller payload.
- **The purity test** installs the `os.environ` and `os.environb` guards before the unit is first imported, recording reads only during the calls, so a mapping the unit binds at import, such as `from os import environb`, is the guarded one. Whole-mapping reads are recorded too: `copy`, `keys`, `values`, `items`, iteration, `len`, `in`, `==`, `get`, `repr`, `dict(...)`, and `{**m}`. It preloads `summary_contract`, `range_summary_contract`, `derive_weight_series`, `duplicate_observation_contract`, `interpret_weight`, `interpret_source_projection`, and `tzdata`. It runs 12 scenarios twice: 4 valid ranges and 8 refusals, one of each kind. Both runs must give exactly 8 refusals and equal text.
- **Published Interfaces only:** the suite reads dependency values through their public dataclass fields and published signatures, never their `repr` text, `vars()`, `__dict__`, slots, private constructors, or call order inside them. Scenario output and the not-mutated check render values field by field. Hostile and forged values are built with `dataclasses.replace`, `object.__new__` with `object.__setattr__` over `dataclasses.fields`, or direct construction.
- **Timing:** no test has a time limit. The subprocesses' 600 s timeout only guards against a hang.

**Passability.** A throwaway reference implementation, kept outside the repository, passes all 58 tests: the runner takes about 2 s to 5 s on the drafting machine. Of 120 incorrect implementations, 117 fail at least one test. Three pass:
- one keeps the input in an `itertools.chain` in the raising frame. The walker cannot open it (Residuals);
- one keeps a lambda that closes over the inputs, which `del` then empties. It holds nothing, so it is not a leak;
- one reaches `summary_contract._encode` through `getattr` with a name built at run time. The static check does not see a computed name (Residuals).

Twenty-one correct variants must pass and do:
- a public dependency class imported by an absolute spelling, and the same class by a relative one;
- `hashlib.sha256` bound at import;
- the decoder called as `decode_weight_series_body(summary=summary)`;
- private refusals of five kinds: one whose `__init__` takes two arguments; one whose `__new__` and `__init__` take two arguments; one based on `OSError`; one with its own read-only `args` property; and one subclassing `WeightRangeFailure`;
- `except _Refusal as state` in one function while `state` names `summary_contract` in another;
- three with changed dependencies: a `RangeSummaryFailure` whose `__new__` takes the documented `failure` argument, and a decoder that prefilters bodies with `hashlib.sha256`, with the unit's digest looked up at call time or bound at import;
- two more with changed dependencies:
  - a `RangeSummaryFailure` whose `failure` property has a validating setter. Its 75 sub-cases that assign another name are skipped with their reason;
  - a `WeightSeriesFailure` that keeps `failure` in a slot;
- three more changed range refusals, for the shared guard of round 5:
  - `failure` as a read-only property, with 81 sub-cases skipped with their reason;
  - a property whose getter raises `IndexError` after its deletion, with 81 skipped;
  - a constructor that reassigns `self.args`, with none skipped;
- a module alias rebound to the unit's own helper, then used for that helper's private name;
- underscore separators in the representations;
- `SUPPORTED_DERIVATION_VERSIONS` built from an equal literal.

The approver's 95 round-three cases were also replayed, unchanged, against this suite, and every one lands on its expected side. All 66 faults fail, among them X12, X18, N11, and R44. All 29 controls pass, among them:
- X09, whose private refusal declines subclassing, with its 32 recording sub-cases skipped with their reason;
- X10, X11, X13, X20, and X21;
- X16, whose private group refusal needs a message and children to allocate, with its 78 sub-cases skipped with their reason.

The approver's 16 round-four variants were replayed too:
- C01–C08, D01, and D02 pass;
- M01–M05 fail;
- M06 passes because its name is uncertain, and is listed under the Gate B round 4 resolutions as moved to review.

The 95 round-three cases were replayed again against the round-four suite, and all still land on their expected side.

The approver's 88 round-five cases were replayed against the round-five suite, and every one lands on its expected side:
- All 72 faults fail. They include A01–A17, the replayed R, N, and X faults, M01–M05, V01, and V03 combined with the M04 and X04 mutants.
- All 16 controls pass: C01–C08, D01, D02, and V02–V06, with M06 passing as left to review.
- V03, whose range refusal answers optional attribute edits with a non-control `BaseExceptionGroup`, skips 81 sub-cases with their reason. V04, whose property raises on read after a deletion, skips 1. Both pass.

The 95 round-three cases were replayed once more against the round-five suite, and all still land on their expected side.

One gap was found and closed while drafting: an implementation without the bare-`RangeDay` refusal passed, because an iterable `RangeDay` subclass was still refused later by its item type. The suite now records any iteration of it.

The 117 are:
- **Settled decisions:**
  - Decision 1: a day without a value, or a withheld day, given no entry; evidence conditions dropped; publication conditions in the caller's order or repeated;
  - Decision 2: a withheld day plotted with its last resolved weighing;
  - Decision 3: `latest` chosen by the greatest instant, or withheld when the last valued day is withheld;
  - Decision 4: `partial` days, or days with a publication condition, given no point;
  - Decision 5: another derivation version accepted, refused as `weight-range-input-invalid`, or checked only on valued days;
  - Decision 6: a damaged body skipped; the digest not checked, or checked after decoding; a body or a digest on a day without a value accepted; a valued day without a body skipped; a `measured` withheld day accepted.
- **Shared conventions:**
  - failure order: body checks before the derivation check, the derivation check before `summarize_range`, `summarize_range` called before the phase-1 checks, or the caller's order checked by the unit;
  - `RangeSummary` passed through: valued dates recounted;
  - the decoder called on days without a value, a point rebuilt instead of the decoder's, a mass rounded or returned as `int`;
  - `days`: text, a mapping, or a bare `RangeDay` accepted, `str` checked by exact type, `days` read twice or sorted;
  - UTC: a naive or `ZoneInfo` time accepted, or UTC compared by equality;
  - exact types: a `RangeDay`, `HealthSummary`, or text-field subclass accepted, a `bool` sequence accepted, the `unresolved`, `policy_pending`, and `failed` counts left unchecked, publication conditions taken from any iterable, or their names compared before their types;
  - the unit's own code: a `hashlib.sha256` failure raised as `weight-range-input-invalid`, or turned into a day without a point;
  - private names: a body parsed with `summary_contract._load_object`, `_load_object` bound at import, a fully qualified `activity_tracker_portal.derive_weight_series._failure_boundary` read, a read through `vars(summary_contract)`, or a private module imported;
  - the Interface: a positional call accepted, `days` given a default, or `WeightDay.point` given a default.
- **Failures:**
  - a caller's forged public or private refusal trusted;
  - a dependency refusal passed through, raised inside the handler, or the caller's context not cleared;
  - a dependency's `ValueError` raised as `weight-range-input-invalid`, or its exact failure as `weight-range-invariant-violated`;
  - a subclass of either dependency failure taken as its refusal, or the decoder's refusal inspected by name;
  - a wrong result type from either dependency, raised as `weight-range-input-invalid` or not checked;
  - process control swallowed at the boundary, in phase 1, or around a dependency call;
  - the input kept in the raising frame's locals, or inside a lambda default, a generator, a `functools.partial`, a tuple iterator, or a `map`;
  - a caller's exception read in phase 1 through `args` or `repr`, or a dependency's exception read through `str`, `getattr`, `==`, `hash`, or `isinstance`, each with the inspection's own failure suppressed.
- **Representations:** a date, a state, or record identities shown, or the three `WeightRange` counts left out.
- **Purity:** a clock read on a refusal path behind a boundary that swallows every exception, an `os.environb` read, `os.environ` or `os.environb` read through an alias bound at import, and `os.environ.copy()`, `os.environb.copy()`, or `dict(os.environ)` while composing.
- **Gate B round 2:**
  - this module's own private refusal trusted when a dependency raises it, with an ordinary or a custom allocator (N17, N16);
  - an exact dependency refusal turned to text in its own branch, by `str` or `repr`;
  - one failure object cached per name;
  - reprs without the measure and record type, or without the record type alone;
  - a private helper reached through an assignment alias `_SC = summary_contract`;
  - a private module imported through `from importlib import import_module as _load_module`.
- **Gate B round 3:** an exact `RangeSummaryFailure` or `WeightSeriesFailure` taken as a refusal only when it has arguments, or only when it has a failure attribute.
- **Gate B round 4:**
  - a private package module imported through a literal `__import__` `fromlist` entry;
  - a private name read on a certain module alias;
  - a representation that omits the record type, with underscore separators.
- **Gate B round 5:**
  - an undeclared package module imported through a literal `builtins.__import__` `fromlist`;
  - a private `getattr` through `from builtins import getattr as _get`;
  - a private `fromlist` name through `_imp = __import__`;
  - a private read beside a table whose subscript target uses the module.

**Implementer review resolutions.** Sol's read-only review of the pack at a6571a7 found no blocking finding and no test that a correct implementation could not pass. It made two should-fix findings and one note, and each is resolved:
1. **Three `Coverage` counts untyped (should-fix).** The scalar cases and the hostile placements covered only `contributing`, `in_conflict`, and `quarantined`. So an implementation that left `unresolved`, `policy_pending`, and `failed` unchecked passed, and let a caller `int` subclass run inside `summarize_range`. Both now cover all six counts, written out in the suite, each with `True`, `3.0`, `"3"`, and `None` and each hook, and `summarize_range` must still never be reached. Sol's mutant now fails.
2. **Import spelling (should-fix).** The import check recorded the module for a relative `from` import but the imported names for an absolute one, so `from activity_tracker_portal.summary_contract import HealthSummary` failed where `from .summary_contract import HealthSummary` passed. Both spellings now name the module. Both variants pass.
3. **R14 wording (note).** R14 said an exact `RangeSummaryFailure` or `WeightSeriesFailure` after phase 1 is input-invalid, whichever dependency raised it, while R5, R7, and the refinement above make the other dependency's exact failure invariant-violated. R14 now says that only the exact failure of the dependency being called is input-invalid. The tests are unchanged.

Two rules were also applied identically across the four compose packs, though the review did not raise them here: the conditional `hashlib.sha256` probe for unexpected exceptions in the unit's own code, and the ban on private `summary_contract` helpers while composing. At Gate B round 1 the run-time helper probe was replaced by the static check of this unit's own source, under the refinements above, so the suite no longer depends on any dependency's private functions.

**Gate B round 1 resolutions.** The approver objected at 552899f with five P2 and two P3 findings. Each is resolved:
1. **Private helper names frozen (P2).** The run-time probe required `_load_object` and `_encode` by name, so a consistent rename inside `summary_contract` failed the pack. The probe and every helper replacement, count, and name are gone. A static check of this unit's own source takes their place (*Interface and private names*). It names no dependency's private function, so a consistent rename passes.
2. **Exceptions inspectable (P2).** A composer that called `str(exc)` on a dependency's exception, or read a caller's exception in phase 1 and suppressed the failure, passed. Each poison hook now records any use while the operation runs before it raises, and no use may be recorded, in both phases (*Exceptions are never inspected*). The hooks are `__str__`, `__repr__`, `__getattribute__`, `__eq__`, `__hash__`, and the `args`, `__class__`, and `failure` properties. Seven inspection mutants, Astra's three among them, now fail.
3. **`os.environb` alias (P2).** The purity subprocess installed its environment guards after importing the unit, so `from os import environb as _host_env` escaped them. The guards are now installed before the unit's first import and record only during the calls. Alias mutants for both mappings fail.
4. **Decoder call spelling (P2).** The stand-ins read `args[0]`, so a keyword call `decode_weight_series_body(summary=summary)` failed although the published decoder accepts it. Every stand-in call is now read through the dependency's published signature. The keyword variant passes.
5. **Fully qualified private read (P2).** The static check resolves aliases and dotted chains, so `activity_tracker_portal.derive_weight_series._failure_boundary` is refused, as are reads through `getattr`, `vars()`, and `__dict__` with constant names, and private-module imports.
6. **R13 counts (P3).** A `WeightRange` repr with none of its counts passed. The suite now requires each of the three counts on a range where they differ (7, 3, and 2). Punctuation and order stay free.
7. **Fixture provenance (P3).** The same-instant pair and the backwards week are now real derived days, written at real offsets. The remaining built days are named above as supplemental decoder-domain examples. The approved fixture rule is unchanged, and every rule they exercise is also exercised with real derived days.

The coordinator's shared fixes, applied identically in the four compose packs, are also in:
- the static private-name check (finding 1);
- dependency values read only through published fields and signatures, with scenario output and the not-mutated check rendered field by field instead of through a dependency's `repr`;
- private refusals forged through `cls.__new__`;
- the inspection hooks (finding 2);
- environment guards before import (finding 3);
- the keyword-only call and required fields (*The call and the fields*).

No change to approved semantics was needed.

The implementer then reviews the pack read-only for tests a correct implementation could not pass, and those findings are resolved before freeze. The approver confirms at Gate B that:
- the pack carries this draft;
- RED is genuine;
- the effects declaration is empty, as the contract says;
- the residuals below are complete.

### Gate B round 2 resolutions

The approver objected at 1ffeb37 with three P2 findings, one P3, and one note, all in the executable pack. None changes Gate A's semantics. The coordinator's shared fixes S1–S10 were applied as well.

| Item | Change |
|---|---|
| Finding 1 (P2): a forgery could fail inside the test factory and count as the refusal | Forgeries are built and type-checked before the operation, through the first C-level `__new__`, with `BaseException.args.__set__`. The iterable or stand-in must raise that very object, exactly once. N16 now fails. |
| Finding 2 (P2): the digest probe also fired inside the published decoder | While `hashlib.sha256` raises, `summarize_range` and `decode_weight_series_body` return genuine results computed beforehand. N18 passes. A unit that calls the digest at call time or binds it at import passes, and one that misclassifies its own digest fault fails. |
| Finding 3 (P2): one alias map for the whole file | The checker resolves bindings per lexical scope and refuses `import_module` and `__import__` aliases given a literal private module. N02 passes, N19 fails, and both are among the checker's controls. |
| Finding 4 (P3): measure and record type could be omitted | Each repr must show both, as distinct tokens. N11 fails. |
| Note 5: transitive schema input | `projection/v1/schemas/weight.schema.json` is listed among the reviewed inputs under Ground rules. |
| S1 scope-aware checker | See finding 3. The checker has 27 refused and 20 permitted controls, including each false refusal and miss found in the four compose packs. Ambiguous bindings are deferred to review (Residuals). |
| S2 allocator and identity | See finding 1. Private refusals needing two `__init__` or two `__new__` arguments, or based on `OSError`, pass. A forgery that cannot be built skips its sub-case with a reason. |
| S3 published refusals | Built only through documented constructors. A `RangeSummaryFailure` whose `__new__` takes `failure` passes. |
| S4 own-code digest probe | See finding 2. |
| S5 class identity | The suite replaces only the functions `summarize_range`, `decode_weight_series_body`, and `hashlib.sha256`, never a class. The exact-type dispatch control (N04) passes. |
| S6 exact-refusal payload | An exact `RangeSummaryFailure`, and an exact `WeightSeriesFailure` at each decoder call, carry a recording payload that must stay unused. Mutants that turn either refusal to text in its own branch fail. |
| S7 whole-mapping environment reads | The guards record `copy`, `keys`, `values`, `items`, `==`, `get`, and `repr`, as well as iteration, `len`, and `in`. Mutants calling `os.environ.copy()`, `os.environb.copy()`, or `dict(os.environ)` fail. |
| S8 undocumented metadata | The suite reads no dependency's `__all__`. It checks constants by name. |
| S9 fresh failures | Two calls per failure case must give distinct objects. A per-name cache fails. |
| S10 text accuracy | Weight's item is note 5. The refinements above describe what the suite does. |

The RED numbers, passability, refinements, and residuals in Freeze prerequisites are updated to match.

### Gate B round 3 resolutions

The approver objected at f50ea89 with four P2 findings and one P3, all in the executable pack. None changes Gate A's semantics. The coordinator's shared fixes T1–T6, T2b among them, were applied as well.

| Item | Change |
|---|---|
| Finding 1 (P2): the digest probe could still fire inside a dependency | The stand-in digest raises only when its immediate caller frame is in the unit's own module. Every other caller gets the genuine function. The genuine-result stand-ins for both dependencies stay. A normal return after the stand-in raised fails. X20 and X21 pass, and R44 fails. |
| Finding 2 (P2): fixtures passed non-strings to published constructors | Published refusals are built only with a valid failure-name string. Payloads are installed through `BaseException.args.__set__`, and as the failure attribute where supported. X10 passes. |
| Finding 3 (P2): a private class that declines subclassing gave setup errors | Building a recording subclass of a private class is inside the guarded per-sub-case skip. X09 passes with 32 sub-cases skipped with their reason. The exact private forgery and every public and synthetic control stay unconditional. |
| Finding 4 (P2): class-body lookup and keyword dynamic imports | Class bodies are read in order (T2). Dynamic imports read `name` and `package` positionally or by keyword (T1). X11 passes, and X12 and X18 fail. |
| Finding 5 (P3): R13 reserved the hyphen | The record-type token is bounded only by letters, digits, and underscores. X13 passes, and N11 fails. |
| T1 literal dynamic imports | Covers `import_module(name, package)` and `__import__(name, globals, locals, fromlist, level)`, including `builtins.__import__` and aliases. Relative names resolve against their literal anchor. A standard-library anchor is allowed, and an undeterminable anchor is deferred. A simple assignment of such a call binds like an import. |
| T2 class bodies in order | A direct class-body expression sees only earlier class-body bindings, then the enclosing scopes. A binding that cannot be established at that point is deferred. |
| T2b `nonlocal` and `global` writes | Writes are recorded in the declared scope and evaluated where they appear. A use takes the binding in effect from the nearest earlier unconditional write by the same scope's own code, when no other write and no call lies between. Otherwise mixed bindings are deferred. So Sleep's rebinding to the unit's own reader is allowed. The inner import into a `nonlocal` or `global` name followed by a private call is refused, though the outer function first bound it to `None`. |
| T3 forging by what a class is | Private classes are allocated through their own first C-level `__new__`, even when they subclass the public failure. Arguments are read back through `BaseException.args.__get__`. Recording-subclass creation is guarded. Every stand-in's raised object is checked by identity. Controls pass: a read-only `args` property and a subclass of `WeightRangeFailure`. |
| T4 published refusals | Built with a valid name and altered only through base descriptors. Exact refusals with empty arguments, and with the failure attribute removed, are `weight-range-input-invalid`. Four mutants that require arguments or the attribute fail. |
| T5 caller-restricted injection | See finding 1. The suite has no constructor patch. |
| T6 accuracy | The checker's docstring and the refinements above describe T1–T5 as implemented. The 69 checker controls include every round-3 source the approver named: Steps' standard-library relative import and literal private keyword, Heart Rate C06, C07, M01, and M02, Sleep's `nonlocal` and `global` pairs, and Weight X11, X12, and X18. |

RED is unchanged in kind: every failure is the stub's, with no skips. The reference passes with no skips.

### Gate B round 4 resolutions

The approver objected at 9e7e20b with four P2 findings and two P3, all in the executable pack. None changes Gate A's semantics. The coordinator's shared changes U1–U4 were applied as well. The worktree now carries the repository's ruff, ty, and codecheck setup, which this unit does not edit.

| Item | Change |
|---|---|
| Finding 1 (P2): stand-ins fed published constructors names outside their vocabulary | Every arbitrary name now goes through `forge`. The constructor gets a name from the class's own vocabulary, and the name under test goes in through `BaseException.args.__set__`. D01 and D02 pass. |
| Findings 2 and 3 (P2): class-body, conditional, `nonlocal`, and `global` flow cases | The scope and flow analysis is gone (U1). A name bound to anything other than the same module anywhere in the file is uncertain and left to review. C01–C04 pass. M06 is now left to review (below). |
| Finding 4 (P2): a literal private `fromlist` entry | A literal `fromlist` entry that names a private entry of a package module is refused. M01 fails. |
| Finding 5 (P3): the underscore separator | The record type is bounded only by letters and digits. C05 passes, and N11 and an underscore omission mutant fail. |
| Finding 6 (P3): identity of the supported version | `SUPPORTED_DERIVATION_VERSIONS` is checked by exact types and value against `derive_weight_series.DERIVATION_VERSION`. C07 and C08 pass. |
| U1 certainty-only checker | See *Interface and private names*. Its controls are 43 refused, 37 allowed, and 5 left to review. |
| U2 fixtures | Documented constructors get names from their own vocabulary only, and payloads go in through base descriptors. Optional `failure` operations skip on any non-control exception, and a deletion is verified with `hasattr`. The empty-arguments and recording-payload cases stay unconditional. A validating-setter range failure and a slotted Weight failure both pass. |
| U3 unit-specific | Findings 5 and 6. |
| U4 lint and types | See the lint note below. |

**Moved from refused to left for review.** These were refused before only through flow analysis. Their names are now uncertain, or their anchor is not literal:
- the approver's M06: an inner function's `nonlocal` import, read before its enclosing binding appears in the source;
- the suite's round-3 controls of an inner `nonlocal` or `global` import of `summary_contract` after the outer name was first bound to `None`, in both forms;
- the suite's round-3 controls of an inner `nonlocal` or `global` assignment of a `summary_contract` alias after the outer name was first bound to `None`, in both forms;
- `__import__("_interpret_projection_json", globals(), None, (), 1)`, whose anchor is `globals()`.

The five sources from the suite are its `DEFERRED_CONTROLS`, which must produce no finding and must be reported for review. No other approver case from rounds 2–4 changed side.

**Lint note.** The unit's three Python files are its acceptance suite, its governance contract test, and the stub. All three pass `ruff format --check`, `ruff check`, and `ty check --error-on-warning` under the repository's configuration.
- Before: three files needed formatting, with 50 `ruff check` findings and 92 `ty` diagnostics.
- After: zero of each.
- The stub's constants, dataclasses, exception, and operation are unchanged apart from formatting.
- Typing uses `typing.cast`, a small `some()` helper for values an earlier step guarantees, and precise annotations. A deliberately ill-typed probe is cast to `Any` at its call.
- Loop variables are bound as closure defaults; every such closure runs within its own iteration.
- At 199541d, two line-level suppressions remained, each with its reason:
  - `# noqa: F401` on the stub's package import, because the Interface imports `summary_contract` and the implementation uses it;
  - `# noqa: B904` in the suite's raising stand-in, because the injected refusal deliberately carries the call's input as its context.

  A third came at 12a7cf6; the Gate B round 5 resolutions list all three.
- No rule is disabled for a file.

### Gate B round 5 resolutions

The approver objected at 12a7cf6 with three P2 findings and one P3, all in the executable pack. The certainty-only policy stands unchallenged, and no scope or flow analysis was added. Gate A's semantics are unchanged. The coordinator's shared fixes V1–V6 were applied as well.

| Item | Change |
|---|---|
| Finding 1 (P2): optional refusal-fixture operations could turn into test errors | Each optional assignment or deletion of `failure` shares one guard with its verification. Direct process control propagates, and anything else skips the sub-case with its reason. V03 passes with 81 skips, V04 with 1. M04 and X04 still fail, with V03's dependency too. |
| Finding 2 (P2): a literal package `fromlist` imported a fourth module | A literal `fromlist` entry of the package itself is an import of that package module, under the rule that allows only the three dependencies and the unit's own module. V01 fails. |
| Finding 3 (P2): a type alias was missed as a binding | `type` aliases and PEP 695 type parameters bind their names. V02 passes. |
| Finding 4 (P3): validation counts and suppressions | Counts are updated or labelled with their baseline, and every suppression is listed below. |
| V1 one guard | See finding 1. Controls pass: a read-only `failure` property, an `IndexError` getter after deletion, and a constructor that reassigns `args`. |
| V2 bindings exactly as Python binds | Targets bind only names reached through tuples, lists, and starred targets; attribute and subscript targets bind nothing. Type aliases and type parameters are added. 33 binding-form sources each make an alias uncertain. |
| V3 certain builtins | `__import__`, `getattr`, `hasattr`, `setattr`, `delattr`, and `vars` are certain when unbound, or bound only through `builtins` or a simple alias. Heart Rate's P02 and P03 shapes are refused. |
| V4 literal shapes | A dynamic import is resolved only with no unpack and fully literal arguments; any other shape is left to review and never raises. `fromlist` package entries are imports, as in finding 2. |
| V5 governance test | The Weight contract test never read a dependency's `__all__`. It checks documented names directly, so nothing changed. |
| V6 text | The counts and suppressions below, and passability with the observed skips. |

**Suppressions.** All are line-level, each with its reason, and no rule is disabled for a file:
- `src/activity_tracker_portal/compose_weight_range.py`, the package import: `# noqa: F401`. The Interface imports `summary_contract`, and the implementation uses it.
- `tests/acceptance/test_compose_weight_range_1.py`, the raising stand-in: `# noqa: B904`. The injected refusal deliberately carries the call's input as its context.
- `tests/acceptance/test_compose_weight_range_1.py`, the processor argument to `interpret`: `# ty: ignore[invalid-argument-type]`. The frozen processor's attributes satisfy the protocol's read-only use at run time. This one was added in 12a7cf6.

All three files pass `ruff format --check`, `ruff check`, and `ty check --error-on-warning`.


### Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read cannot be intercepted;
- the module never opens a store. The suite checks statically that this unit's own source imports no private module and reaches no private name of a package module through a certain alias or a literal spelling. These are left to review:
  - an uncertain name: one bound anywhere in the file to anything other than the same module, including through a parameter, another assignment, a loop, with, except, or walrus target, a def or class, a comprehension variable, a match capture, `del`, or a `global` or `nonlocal` declaration;
  - a dynamic import with a non-literal argument or a non-literal anchor, such as `globals()`;
  - a star import, and `exec` or `eval`;
  - a name computed at run time, such as `getattr(summary_contract, "_enc" + "ode")`;
  - a module reached through `sys.modules` or another indirect lookup;
- bodies are read only through `decode_weight_series_body`. The suite checks that the decoder is called once per valued day, that its refusals are translated, and that the unit reaches no private `summary_contract` helper statically. An implementation that parses bodies with its own code, the standard library, or a dynamically reached helper, and gives the same answer, is caught only in review;
- summaries are trusted as `build_summary` or `decode_summary` returned them (`range-summary-contract@1` Decision 8). R7's body checks catch the body cases above, but a hand-built `HealthSummary` whose header disagrees with its own header bytes or manifest is not caught;
- `RangeSummary` and the decoder's `WeightPoint` keep their own representations. Printed directly, they show dates and record identities. R13 covers only this unit's classes;
- no failure's traceback keeps input inside an object the walker cannot open, such as an itertools iterator.
- a forged private refusal, or a recording subclass of one, that the suite cannot build without running the unit's own code: that sub-case is skipped with its reason, and review confirms the classification. The reference built all of them. Among the approver's controls, X16's private group refusal, whose C-level base allocator needs a message and children, skips its sub-cases this way.
- a `days` object whose `__getattribute__` runs caller code. An `isinstance` check on `days` reads `__class__` through it, so the suite places hostile hooks only inside `days` and on `days`' iteration hooks, never on its attribute lookup.

Upgrades:
- From the first `derive-weight-series@2` summary a caller passes, every Weight range refuses with `weight-range-derivation-unsupported`. That lasts until a `compose-weight-range@2` that reads it is published. `activate-processor-generation` and `refresh-summary-state` should not activate a new Weight derivation before then.
- `compose-weight-range@2` must keep reading `derive-weight-series@1` days. A prior result kept with `conflicted` may come from the earlier version (`range-summary-contract@1` Decision 9).

Left to other units:
- reading the day summaries for a range and attaching their publication conditions: `portal-state-presentation`, through the presentation reads of `operational-store@9`;
- `render-portal-view` and `portal-state-presentation` own how things are shown:
  - how an entry, a withheld day, a gap, a state, or a condition is drawn;
  - which display unit a mass is shown in;
  - which zone makes a date "today";
  - the labels for Decision 3's accepted effects;
- the Overview card's "latest Weight observation", which may or may not use a range: `portal-state-presentation`;
- reading a later derivation version: a later version of this unit.

Conflicts and notes found while drafting:
- ADR 0041's "plot the latest resolved measurement for each local day" can be read as plotting the last resolved weighing when the day's last instant is tied. The Operator's `derive-weight-series@1` Decision 2 withholds the day's latest point instead, and that unit says `compose-weight-range` "reads `latest` as given". Decision 2 here follows it. Amending ADR 0041's wording is the Operator's call.
