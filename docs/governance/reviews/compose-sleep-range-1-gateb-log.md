# `compose-sleep-range@1`: Gate B review log

This log is unbound. It keeps the Gate B history of the `compose-sleep-range@1` pack: what each round found, how each finding was resolved, the replay ledgers, and the counts at each round. The bound spec, `packs/compose-sleep-range-1.spec.md`, states only the current pack.

On 2026-12-02 the Operator narrowed Gate B after six rounds on the four compose-range packs. Weight was the pilot, and Sleep follows its recipe. The rule is the Blocking standard in `docs/governance/delivery-flow.md`, Gate B step 5, at 373b4a4. Under it:
- source hygiene moved out of the bound suite into the unbound `tests/governance/test_compose_source_hygiene.py`;
- the scaffolding for hypothetical rewrites of published dependencies was deleted;
- a fixture the suite cannot build now fails;
- the unit's exception classes must be plain.

## Round 6 findings under the blocking standard

Astra's round-6 verdict is `/tmp/portal-reviews/compose-sleep-range_gateb6.OUT.md`, at cde4523. Its evidence is under `/private/tmp/astra6-compose-sleep-range/evidence/`.

| Finding | What it was | Classification | Resolution |
|---|---|---|---|
| 1 (P2) | The R5 fixture told a skip-reason string from a prepared exception with `isinstance(exception, str)`, which can read the exception's `__class__`. A Range refusal whose `__class__` property raises `LookupError` once its arguments are empty (`empty-class-*`) errored in two sub-cases before the composer ran | **Fixed.** The fixture's dependency is a hypothetical rewrite of the published `RangeSummaryFailure`, so the finding is non-blocking under the standard. The family-D fix still applies: no `isinstance` remains on a prepared exception | The optional placement scaffolding and its skip-reason strings are deleted. Every case is built unconditionally, a fixture error fails the test, and the loop checks `type(exception) is RangeSummaryFailure`, which never reads `__class__` through the instance. The suite has no `isinstance(…, str)` left on an injected exception |
| 2 (P2) | The bound declared-dependency checker treated package metadata as a submodule: `from . import __name__ as _package_name` (`package-metadata`), a literal package `fromlist` holding `"__name__"` (`metadata-fromlist`), and a `"*"` entry (`literal-star`) | **Moved to governance.** The bound checker is deleted | `test_compose_source_hygiene.py` permits dunder metadata in a static import, so `package-metadata` is clean there. `metadata-fromlist` and `literal-star` call `__import__`, which rule (b) bans in every compose module: that is the governance test's deliberate restriction, not a misreading of metadata |
| 3 (P3) | The suite's module docstring still promised scope and statement-order analysis | **Fixed** | The docstring now describes the current suite: its model, the three functions it replaces, how injected exceptions are built, that an unbuildable fixture fails, and that source hygiene is the governance test's |

## Narrowing changes, 2026-12-02

**Deleted from the bound suite:**
- the static private-name and import checker: its source parse of the unit (`import ast`), the package, own-module, dependency, and builtin tables, `private_name`, `module_value`, `project_import_fault`, the `_PrivateAccess` binding collector and literal-import resolver, `private_access`, `deferred_access`, and its self-test corpora of refused, permitted, deferred, and binding-form sources;
- the guarded, optional assignment, deletion, and read-back of a dependency refusal's `failure`, with its line-level `# noqa: B010`;
- the skip-reason strings, and the `isinstance(exception, str)` check that told them apart (finding 1);
- every `skipTest` for an injected exception the suite could not build: forged private refusals, poisoned subclasses, recording exceptions, and dependency-defect private forgeries.

**Kept in the bound suite:**
- every behavioural assertion, including all of R7's reader, R8–R11's figures and collisions, R14's boundary, the walker, and the purity subprocess;
- the constant pins, the code tuples' identity with `derive_sleep_summary`'s, `__all__`, the keyword-only call, and required fields;
- the own-code digest probe through `hashlib.sha256`;
- first-C-level-allocator forging of the unit's private refusals, with exact-type and identity checks on every injected exception;
- documented-constructor building of published refusals, with payloads through `BaseException.args.__set__`;
- the proposed test name `test_body_reader_uses_no_summary_contract_helpers`. It shared its method only with the checker, so its assertion is now behavioural: every documented `summary_contract` function raises during a composing call over the scenario, the large day, and a derived history, while `summarize_range` returns its genuine result, and the unit must compose the same result. None of the known conforming implementations calls those functions.

**Added:**
- the plain-class requirement;
- `UnbuildableFixture`, which fails a test with a message naming the class where the suite used to skip;
- unconditional deletion and replacement of an exact `RangeSummaryFailure`'s `failure` against the published dependency, each read back;
- `__bool__` recording on the payload, and exact refusals with a falsey first argument: `None`, `0`, `""`, `False`, and `()`.

**Spec.** R7's last sentence and the Residuals' import bullet are restated as enforced by the governance test and implementation review, as ratified on 2026-12-02; every other Gate A sentence is unchanged from e797376. Freeze prerequisites is rewritten as the current pack. The earlier text is archived below.

**Shared governance test.** `tests/governance/test_compose_source_hygiene.py` covers `compose_{steps,heart_rate,sleep,weight}_range.py`. Each module's declared dependencies come from its scope contract; the unit's own module is always allowed. Its rules:
- (a) static imports into the package name only the root, a declared dependency, or the unit's own module, and no private module or name;
- (b) no `__import__`, `importlib`, `exec`, `eval`, or `compile`, in any spelling;
- (c) no private attribute of a name bound by a package import, by an assignment from one, or by the fully qualified chain, and no `getattr`, `hasattr`, `setattr`, `delattr`, or `vars` with a literal private name on such a name.

It was not changed for Sleep.

## Battery at the narrowing, 2026-12-02

All runs used `PYTHONDONTWRITEBYTECODE=1` and `UV_CACHE_DIR=/tmp/uv-cache-compose-sleep-range-pack`, against the worktree at 65f95d9 with the narrowing changes. Mutants and controls were run by the drafter's harness, `/tmp/csr-mutants/mutants.py`, which overlays one composer (and any changed dependency module) on the reference tree and runs the bound suite fail-fast. The governance sweep, `/tmp/csr-mutants/gov_sweep.py`, runs the shared hygiene checker's `violations` on each overlay's composer. Results are in `/tmp/csr-mutants/results-narrow.txt` and `/tmp/csr-mutants/gov-narrow.txt`.

| Check | Result |
|---|---|
| RED against the stub | 9 pass and 51 fail, with 1,099 entries: 1,063 errors and 36 failures, and no skips. Every one is `NotImplementedError("compose-sleep-range@1")`: the errors are the stub's error itself, and the 36 failures are `test_process_control_propagates` finding it where it expects the control exception it raised. Against the previous RED (10 pass, 1,055 errors), `test_body_reader_uses_no_summary_contract_helpers` now fails on the stub (3 sub-cases), and the five falsey-argument cases add 5 errors |
| Reference implementation | 60/60, with no skips |
| The approver's behavioural faults, rounds 3 to 6 | All 113 fail the bound suite: round 3's 7, round 4's 2, round 5's 25 (23 single faults, `need-args`, `need-name`), and round 6's 79 (26 `new-*`, `arc-m01`–`arc-m48`, `arc-id39`, `arc-id54`, `arc-silent-digest`, `arc-need-args`, `arc-need-name`). `arc-m48` drops `summary-contract` from the scope contract; the harness overlays only source, so it was replayed separately with its scope file and fails `test_contract_shape_and_dependencies` |
| The approver's hygiene faults, rounds 2 to 6 | 17 cases. 16 are refused by the governance test; two of them, round 3's `nonlocal-reverse` and round 6's `arc-nonlocal-reverse`, also fail the bound suite. `arc-prior54` builds its private name at run time (`getattr(sc, '_condition' + '_names')`), which is an accepted residual |
| The drafter's 101 faults | 77 fail the bound suite. 24 are source-hygiene faults that now pass it: the governance test refuses 23, and misses one (below) |
| Conforming controls | All pass the bound suite with no skips, among them the reference; the approver's independent implementations from rounds 3, 4, 5, and 6; round 2's two-function reader and `OSError` refusal; `hashlib.sha256` bound at import; slotted values; private refusals with two-argument `__init__` or `__new__`; a compatible `RangeSummaryFailure` whose `__new__` takes its documented argument, whose constructor requires a string, or which keeps `failure` in a slot; a `RangeDay` that hashes during construction; a Summary module without `__all__`; and `arc-prior50` |
| Finding 1's controls | `empty-class-compose_sleep_range` and `empty-class-range_summary_contract` now pass 60/60. So do the stronger `opaque-class` controls, which the round-6 verdict excluded as compatibility evidence |
| `tests/unit` | 231 pass |
| `tests/governance` | 152 pass, including the Sleep contract test and `test_compose_source_hygiene.py` on all four stubs |
| `uv run --frozen codecheck check-fast` and `codecheck check` | both pass. The Sleep suite has no `noqa` or `ty: ignore` |

**Hygiene faults refused by the governance test, not the bound suite.** The drafter's direct, fully qualified, `getattr`, `getattr` through a builtins alias, `vars(N).get`, `N.__dict__.get`, assignment-alias, class-body, subscript-target, private-module, `import_module` (alias, keyword, relative with an anchor, assigned), `builtins.__import__` alias, assigned `__import__`, literal private `fromlist` (submodule and name), undeclared static and `fromlist` imports, the round-2 private-helper mutant, and the `nonlocal` and `global` private imports. The approver's archived 53, round 3's `module-alias`, `literal-alias`, `nonlocal-helper`, and `nonlocal-reverse`, round 4's `fromlist-private` and `call-private`, round 5's `focused/fromlist-private`, and round 6's `arc-fromlist-private`, `arc-nonlocal-helper`, `arc-nonlocal-reverse`, `arc-call-private`, `arc-prior55`, and `undeclared-static`, `undeclared-dynamic`, and `undeclared-fromlist`.

**A governance gap, reported and not changed here.** The drafter's `vars through an assigned alias` mutant passes both the bound suite and the governance test:

```python
from . import summary_contract as _contract_module
_namespace = vars
...
_namespace(_contract_module)["_canonical"]
```

Rule (c) refuses `vars(s)["_x"]` and `from builtins import vars as v; v(s)["_x"]`, but a probe of `violations` shows it misses a plain assignment alias of the builtin: both `v = vars; v(s)["_x"]` and `g = getattr; g(s, "_x")` report nothing. It is source hygiene, so implementation review catches it. Whether to extend the shared governance test is for its owner; this unit did not change it.

**Controls that now fail, as expected under the new standard:**
- **Unusual private class designs** fail the plain-class requirement, each with a message naming the class: round 3's `sealed` and the drafter's private refusal that refuses subclassing (`test_poisoned_exception_subclasses_are_never_inspected`), and round 3's and round 6's `skip-forge`, a private signal derived from `ExceptionGroup` (`test_dependency_defects_are_invariant_violated` and the poisoned-subclass test).
- **Hypothetical rewrites of the published `RangeSummaryFailure`** fail `test_range_summary_failures_are_input_invalid` or the poisoned-subclass test: round 3's read-only `property` and `no-failure`; round 4's and round 6's validating setter; round 5's `descriptor` and `both`; round 6's `descriptor`, `range-descriptor`, `getter-key`, `getter-value`, `group-set-delete`, and the sibling witnesses `heart-p01`, `weight-v03`, `weight-v04`, and `steps-name-property`; and the drafter's sticky-deletion, `KeyError` and `ValueError` getters, and group-raising deleter.
- **Dynamic imports** pass the bound suite and are refused by governance rule (b), the deliberate restriction: round 4's `relative-self`; round 5's `anchor` and `anchor-self`; round 6's `anchor`, `anchor-self`, `arc-relative-self`, `metadata-fromlist`, `literal-star`, `package-metadata` (which loads Range through `from importlib import import_module`), and `repair-combined`; and the drafter's own module through a literal relative anchor, scalar `fromlist`, and unpacked import options.
- **Governance false positives:** a name bound both to a dependency module and to the unit's own helper, whose `_read` or `_condition_names` access rule (c) counts by design. These are round 2's case 56, round 3's `nonlocal`, round 4's `call-local`, round 6's `arc-call-local`, and the drafter's local bindings that shadow a module name. Each passes the bound suite. A reviewer can adjust rule (c) in a pull request.

## Earlier rounds, as recorded in the spec at 65f95d9

The sections below are the spec text this narrowing replaced, kept verbatim for the record. They describe the bound static checker, optional placement probes, and visible skips that no longer exist; the counts in them are the counts at each round.

### Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_compose_sleep_range_1.py`: 60 tests, one per proposed name in R1–R14, grouped by requirement;
- the runner `tests/acceptance/run_compose_sleep_range_1.sh`, which runs only this suite;
- no fixture files. The suite builds every revision and daily summary as it runs. For realistic days it imports the generators of the published `derive-sleep-summary@1` suite, `tests/acceptance/test_derive_sleep_summary_1.py` (its synthetic nights, generated histories, large day, and the published processor calls behind them), which that unit's own binding freezes. It runs none of that suite's tests. It uses that suite's model only to learn which sessions of a derived day contribute; every compose figure, collision, and entry is computed separately here;
- the Interface stub `src/activity_tracker_portal/compose_sleep_range.py`:
  - the real constants, with the three code tuples imported from `derive_sleep_summary`, so they are the same objects, and `__all__` listing exactly the Interface's names;
  - the real frozen dataclasses `SleepFigures`, `SleepDay`, and `SleepRange`, with the Interface's fields in its order and the Interface's representations: `SleepFigures()` and `SleepDay()`, and for `SleepRange` its composition version, measure, record type, date count, number of entries, and number of withheld days;
  - the real `SleepRangeFailure`, which also keeps its name as `failure`;
  - `compose_sleep_range`, with the Interface's keyword-only signature, raising `NotImplementedError("compose-sleep-range@1")`.

**RED, against the stub.**
- 10 tests pass, because they read only the contract, the effects declaration, the scope map, the constants, the dataclasses, which they build directly, the Interface's call signature, or the unit's source text: the three R1 tests, the two R3 tests, `test_values_are_frozen`, `test_sleep_range_fields_are_exact`, `test_reprs_carry_no_dates_or_health_values`, `test_body_reader_uses_no_summary_contract_helpers` (a static check of the stub's source), and `test_no_public_name_offers_bytes_mean_or_score`.
- The other 50 fail, with 1,091 failing entries, counting subtests: 1,055 errors and 36 failures. No sub-case is skipped. Every one is the stub's `NotImplementedError`. The 36 failures are the subtests of `test_process_control_propagates`, which catches any exception and finds a `NotImplementedError` where it expects the control exception to propagate.
- `tests/unit` (205 tests at round 5), `tests/governance` (147), and the bound runners of `range-summary-contract@1` (58), `derive-sleep-summary@1` (69), and `summary-contract@1` (60) still pass.

**Passability.** Before freeze, a throwaway reference implementation, kept outside the repository, passes all 60 tests with no skips, in 15 to 50 s on the drafting machine depending on load (48 s at round 5), including R7's reader over every real derived body. At round 5, 139 incorrect implementations were each run against the suite, and each fails at least one test; none survives. Four more, which earlier rounds refused, now pass because their private access is deferred to implementation review (Gate B round 4 resolutions). Forty-seven legitimate variants pass. Twelve of them show visible sub-case skips, each with its reason, and only where a dependency or private class cannot support an optional probe: three range refusals that cannot change or delete `failure`, Astra's validating setter, five round-5 getter and deleter variants (including Astra's `descriptor` control alone and combined with her anchor control), the sealed private refusal (in Astra's form and mine), and the private signal that cannot be allocated. For example, Astra's `descriptor` control skips four sub-cases of `test_range_summary_failures_are_input_invalid`: two deletions whose verifying read raises `IndexError`, and two assignments refused with `AttributeError`. They include:
- the reference itself, which looks up `hashlib.sha256` at call time;
- the reference with `slots=True` on all three dataclasses, or with `hashlib.sha256` bound at import;
- the reference with a private refusal whose constructor requires its name, whose `__init__` or `__new__` requires two arguments, or which derives from `OSError`;
- the reference with exact-type dispatch through a table and prebound constructors;
- the reference with local bindings that shadow a module name;
- GPT 6.2 Astra's round-2 controls: a two-function reader, an `OSError` private refusal, and a published `RangeSummaryFailure` whose `__new__` takes its documented `failure` argument;
- from round 3:
  - a private refusal that refuses subclassing, or that defines its own `args` property;
  - a published `RangeSummaryFailure` whose constructor requires a string;
  - a `RangeDay` that takes a digest during its own construction, with this unit's digest looked up at call time or bound at import;
  - Astra's round-3 controls: a `nonlocal` reader rebound to the unit's own reader; a range refusal whose `failure` is a read-only property, or which has none; a Range dependency that hashes on every call; slotted range values; a Summary module without `__all__`; a sealed private refusal; a private signal that cannot be allocated (visible skips); and private refusals with a two-argument `__init__` or `__new__`;
- from round 4:
  - a range refusal that keeps `failure` in a slot, or whose `failure` survives deletion;
  - this unit imported through a literal relative anchor;
  - Astra's round-4 controls: a `nonlocal` reader switched by a call to the unit's own reader; a relative `__import__` of the unit itself through `globals()`; a range refusal with a validating `failure` setter; a private refusal deriving the public failure with its own `args` property; and a `RangeDay` that hashes during construction, with this unit's digest looked up at call time or bound at import;
  - Astra's round-3 and round-4 independent implementations;
- from round 5:
  - range refusals whose `failure` getter raises `KeyError` or `ValueError` after deletion, or whose setter and deleter raise a non-control `BaseExceptionGroup`;
  - a scalar `fromlist`, and unpacked `**options` import arguments, both deferred;
  - Astra's round-5 controls: an unpacked globals anchor resolving to the standard library, one resolving to the composer itself, a range refusal whose getter raises `IndexError` after deletion, and the last two together. They include every case the draft listed:
- a reader without identity (d), or with (c) or the disjoint-sum check dropped;
- a reader that uses `summary_contract`'s private helpers;
- a stray body or digest on a no-value day accepted;
- withholding only one of two colliding dates, or releasing a date when another is withheld;
- `total` as zeros with nothing summed;
- entries for absent dates, or no entry for a no-value day;
- publication conditions left in the caller's order;
- a `RangeSummaryFailure` subclass, or a non-`RangeSummary` result, treated as input-invalid;
- `days` given as `{}` or `""` accepted as an empty range;
- an equal-to-UTC `timezone` that is not `datetime.timezone.utc` accepted;
- a processor-version check.

They also include, from round 5: GPT 6.2 Astra's 23 single-fault mutants of her round-5 independent implementation, and her focused `need-args`, `need-name`, and `fromlist-private` variants; a private read hidden behind a subscript-target assignment; `getattr` through a `builtins` alias and `vars` through an assigned alias; and an undeclared project module imported statically or through a package `fromlist`. From round 4: a literal `fromlist` naming a private submodule or a private name of a module; `vars(N).get` and `N.__dict__.get` of a private helper; a relative `import_module` of a private module with a literal anchor; an assigned `__import__` with a `fromlist` followed by a private read; and Astra's round-4 `fromlist-private`, `need-args`, and `need-name` variants. From round 3: an own digest fault swallowed and the header trusted; private helpers reached through a `nonlocal` or `global` import, or through a class-body import; a keyword `import_module`, a `builtins.__import__` alias, or an assigned `import_module` result followed by a private read; an exact dependency refusal classified as input-invalid only with non-empty `args`, or only with a `failure` attribute; and each of GPT 6.2 Astra's round-3 single-fault variants. Earlier rounds add: an own private refusal raised by the dependency trusted; an exact dependency refusal's payload read; `os.environ` or `os.environb` copied, or read through `dict()`, during the call; one cached failure per name; a module-level assignment alias to a private helper; an `import_module` alias of a private module; GPT 6.2 Astra's archived direct use of a private normalizer; record identities ordered, or collisions keyed, through `float()`; a direct call to, a fully qualified reference to, or a `getattr` of a private `summary_contract` helper, and an import from a private module; caller or dependency exceptions inspected through `repr` or `args`; `os.environ` or `os.environb` bound at import and read during the call; a positional call accepted; a field with a default; record identities capped in length, ordered through `int()`, ordered as text, or compared through `int()`; `bool` coverage counts accepted; an exception in the unit's own digest call mapped to input-invalid; only same-record or only overlapping collisions withheld; touching sessions treated as colliding; an unexpected exception after the checks treated as input-invalid; a forged phase-one refusal honoured; `days` given as a mapping iterated; derivation versions checked only on valued days, after the bodies, or before `summarize_range`; a malformed body withheld instead of refused; days with publication conditions, or `partial` days, left out of the sum; the digest or the canonical re-encoding unchecked; `complete` true while a day is withheld, or recomputed from the states; sums through `float`; `stage_ns` listing only the codes present; the failure's context kept; the inputs left in the boundary frame's locals; a clock read on a refusal path; an `os.environb` read; Unicode digits accepted; `true` accepted as a count; identities ordered as text; impossible calendar dates read by field arithmetic; a 5000-digit decimal or a deeply nested body escaping as an unexpected exception; process control swallowed; `summarize_range` bound at import instead of called through its module; the caller's `RangeDay`s passed on instead of fresh ones; `isinstance` instead of exact types; a `datetime` accepted as a date; a value-bearing `repr`; `range_summary` rendered in `SleepRange`'s `repr`; the contributing count unchecked; a zero-length session or a zero stage time accepted; and the evidence conditions dropped from the entries.

**How the suite checks figures.** The suite writes its own model. An integer sweep over each fixture's session and stage instants gives every figure: covered, asleep, awake, unclassified, unstaged, mixed-stage, each stage code's time, and the same-date overlap. It writes the body layout from that sweep for the summaries it builds, and for every derived day it first checks that `derive-sleep-summary@1`'s body is exactly the body the sweep writes. Collisions come from a separate pairwise check over the dates whose session spans meet, and the entries, total, and `complete` follow from these, never from a body or the unit's output. `range_summary` is compared with the published `summarize_range`'s result for the same period and days. Ranges cover:
- the worked example above, exactly;
- real derived days: 120 of the derive pack's generated histories, each derived on its seven dates and composed as one range, which read 203 bodies holding 329 sessions, 57 of them with mixed-stage time, and the large day of 200 overlapping sessions of 500 stages, where both classes take part of the mixed time; instant texts of 0, 3, 6, and 9 fraction digits; and a derived day whose record identity has 5000 digits;
- 80 seeded generated ranges of 1 to 31 dates with every primary state, publication conditions, absences, partial days, and injected collisions (the same session on two dates, an overlapping session, a repeated identity at another time) and touching sessions; together they withhold 67 dates in 24 ranges;
- a full calendar year of 366 dates and 40 sessions a day, with same-date overlaps, mixed stages, and two cross-date collisions;
- 366 dates of one 27-year session each, end to end, whose total passes 2**64 nanoseconds.

**Refinements the tests pin beyond the approved text.** These are the drafter's choices, for the approver to confirm or escalate. None changes approved semantics, and no test needed a change to them.
- The call to `summarize_range`:
  - *settles*: it is called exactly once, by keyword, with exactly `measure`, `record_type`, `period`, and `days`. Each day passed is a new `RangeDay` holding the caller's very summary object and its publication conditions as a `tuple` in the caller's order.
  - *settles*: `range_summary` is the very object `summarize_range` returned, and `complete` follows its flag: when it returns a `complete` of false, the Sleep range is not complete either.
- Failure classes:
  - *settles*: an exception of this module's own failure class or private refusal class, raised by the range dependency, is `sleep-range-invariant-violated`, because it was not raised by module code. The suite finds the private refusal class as any private `BaseException` subclass the module itself defines, and forges instances without calling its constructor. So are a `SummaryContractFailure`, a `StopIteration`, and an `ExceptionGroup` wrapping a `RangeSummaryFailure`, which follow from the exact-type rule.
  - *settles*: an unexpected exception in the unit's own reading is provoked through `hashlib.sha256`, which R7 names for the body digest. The suite replaces it during the call so that it raises only when its immediate caller is this unit's own module; any other caller, including a dependency that takes a digest internally, gets the real digest. `summarize_range` returns its genuine result, computed beforehand. The suite records whether the injected digest ran. If it ran, the failure must be `sleep-range-invariant-violated` and carry nothing, and a normal return fails the test even when it equals the expected result. If a digest bound at import bypassed it, the ordinary result is required. Other unexpected exceptions in the unit's own code stay a residual.
  - *settles*: process control raised by the range dependency also propagates, and in both phases it is the same exception object the caller or dependency raised.
  - A `RangeSummaryFailure` of exactly that type is `sleep-range-input-invalid`, and none of its payload's hooks runs (approved: never inspected). Every such refusal is built only through the documented constructor with a documented name, `RangeSummaryFailure("range-input-invalid")`; the suite never passes another value to it, nor calls a dependency's `__new__`. Its payload is installed through `BaseException`'s own `args` descriptor. These cases are unconditional: other names, a hostile string, a recording object whose `__str__`, `__repr__`, `__eq__`, `__hash__`, and `__getattribute__` each record a call, a name-like `str` subclass, and empty `args`. Removing `failure`, or replacing it with a hostile string or a recording object, is attempted directly, whether the attribute lives in the instance dictionary, a slot, or a property. The change and every read that verifies it run inside one guard.
    - `KeyboardInterrupt`, `SystemExit`, `GeneratorExit`, and their subclasses propagate.
    - Any other exception skips that sub-case with a visible reason. That includes a non-control `BaseExceptionGroup`, a validating setter's `ValueError`, and a getter that raises `IndexError`, `KeyError`, or `ValueError` after the deletion.
    - So does a deletion after which `hasattr(obj, "failure")` is still true.
    - The unconditional cases, empty `args` and a recording payload in `args`, always run.
- What phase one refuses:
  - *settles*: `days` given as a subclass of `str` or `bytes`, an `OrderedDict`, `Counter`, `ChainMap`, `MappingProxyType`, or any other `collections.abc.Mapping` is refused without being iterated, as is a number or another non-iterable. A mapping's views and every other iterable, including empty ones, are read.
  - *settles*: the exact-type rule also refuses subclasses of `bytes`, a `bytearray` or `memoryview` where `bytes` is expected, and subclasses of `Coverage`, `DataWatermark`, and `DeliveryPosition`, without running their hooks; a `float` where an `int` is expected; a `list` where the header has a tuple; and a `date` where a position has a `datetime`. Every field of `RangePeriod`, `HealthSummary`, `SummaryHeader`, `Coverage` (all six counts, each also as a `bool` and a `float`), `DataWatermark`, and `DeliveryPosition` has a refusal case: a hostile subclass, `None`, or another built-in type.
  - A `tzinfo` of another class, `timezone(timedelta(0), "UTC")`, a fixed offset, and a naive time are each refused, and no `tzinfo` method runs (approved).
- The reader:
  - *settles*: a body fault that Python's own parsing would raise on is `sleep-range-input-invalid`, never `sleep-range-invariant-violated`: bytes that are not UTF-8, including overlong forms, a byte-order mark, an escaped lone surrogate, nesting deeper than the parser's recursion limit, and a session count, duration, or stage time of 5000 digits, which no body that keeps the identities and the count rules can hold.
  - A record identity has no size limit (R7: positive decimal text; `summary-contract@1` writes identities of any size). A 5000-digit identity is read, ordered as a number before or after short ones, and compared exactly when it repeats on one date or across dates. The suite proves the case is real: the published `derive-sleep-summary@1` derives a measured day for a record with a 5000-digit identity, `decode_summary` round-trips it, and this unit composes it. So a reader must not convert identities with `int()` under Python's integer-string limit, or cap their length.
  - *settles*: decimal strings and instant fields use ASCII digits only. Arabic-Indic, fullwidth, and superscript digits are refused even where `int()` would read them.
  - *settles*: JSON `true` and `false` are never counts, though Python equates them with 1 and 0.
  - *settles*: an instant with hour 24, minute 60, or second 60, or in year 0000 or 10000, is refused, as are 29 February of a common year and other impossible dates. The suite gives each such start an end ten seconds later under naive field arithmetic, so only the calendar check can refuse it.
  - *settles*: an upper-case body digest is refused: the digest must equal `hexdigest()` exactly.
  - *settles*: an empty body (`b""`) or an empty object on a day without a value is a stray body.
  - Escaped characters such as `\u0031` or `\/` in a string are refused because re-encoding differs (approved).
  - The suite isolates each check: each identity (a)–(d) on a session and on totals, the disjoint-sum rule per class and per stage code, the union, the overlap, the overlapping count, the duration, start-before-end on a zero-length session whose figures are all zero, each ordering key, and the contributing count are each the only rule a refused body breaks. Bodies where mixed-stage time falls in both classes, unknown-stage time overlaps an awake code, sessions touch, or two of three sessions overlap are read.
  - *settles*: `test_body_reader_uses_no_summary_contract_helpers` checks this unit's own source statically, with `ast`, by one certainty-only rule. It needs no model of scope or control flow. It depends on nothing inside the published dependencies: not the names, number, or layout of their private helpers, nor how their public functions work.
    - A name is a certain alias of a project module only if every binding of it in the file, in any scope, binds that same module. The binding forms are:
      - `import activity_tracker_portal.<module> as N`;
      - `from activity_tracker_portal import <module> as N`, or its relative form;
      - a simple assignment `N = <certain alias>` or `N = activity_tracker_portal.<module>`;
      - `N = importlib.import_module(...)` or `N = __import__(...)` with fully literal arguments.
    - `__import__`, `getattr`, `hasattr`, `setattr`, `delattr`, and `vars` are certain builtins in either case:
      - when the file never binds the name;
      - when every binding of it is `from builtins import X [as Y]`, or a simple assignment of a certain builtin, such as `load = __import__`. `builtins.X`, through a certain `import builtins`, is the builtin too.
      Every refused form below uses certain builtins and their aliases.
    - Bindings are collected as Python makes them, and any binding of N other than those above makes N uncertain, so that nothing is said about it. These are:
      - an assignment or `del` target reached through tuples, lists, and starred targets (an attribute or subscript target binds no name);
      - an augmented assignment;
      - a `for`, `async for`, `with`, `async with`, `except`, walrus, or comprehension target;
      - a `def`, `async def`, or `class` name;
      - a function or lambda parameter of any kind: positional-only, ordinary, `*args`, keyword-only, or `**kwargs`;
      - a `match` capture, star, mapping rest, or `as` name;
      - a `type` alias;
      - a PEP 695 type parameter (`TypeVar`, `ParamSpec`, or `TypeVarTuple`);
      - a `global` or `nonlocal` declaration;
      - an import of anything else.

      Once every binding agrees, no scope or execution order can change what N refers to.
    - Refused:
      - `N._x` for a certain N, and the fully qualified `activity_tracker_portal.<module>._x`;
      - `getattr`, `hasattr`, `setattr`, or `delattr` of a certain N with a literal private name;
      - `vars(N)[...]`, `vars(N).get(...)`, and `N.__dict__[...]` or `N.__dict__.get(...)` with a literal private key;
      - static imports of private names;
      - any static import of a project module other than this unit and its declared dependencies `range_summary_contract`, `derive_sleep_summary`, and `summary_contract`, absolute or relative. Relative forms always resolve against the package `activity_tracker_portal`. This applies the Interface's import rule to every project module: private modules are refused, and so are undeclared public ones.
    - Dynamic imports are read only when every relevant argument is a fully literal shape. Otherwise the call is deferred, and reading it never raises.
      - A literal shape is: `name` and `package` as string constants; `globals` as a dict display of literal keys and values with no `**` unpacking; `fromlist` as a tuple, list, or set display of string constants, or `None`, or empty; `level` as a non-negative integer constant; and no `*args` or `**kwargs` unpacking in the call.
      - So an unpacked globals dictionary, a computed value, or a scalar such as `fromlist=False` defers the call.
      - `importlib.import_module(name, package)` is read through a certain alias of `importlib` or `import_module`, and `__import__(name, globals, locals, fromlist, level)` through a certain alias of `__import__` or `builtins`, with positional or keyword arguments. A positive-level `__import__` is resolved against the literal `__package__` of its globals display.
      - The check refuses a literal module that resolves to any project module but this unit and its declared dependencies. On the package, it also refuses each literal `fromlist` entry that names such a submodule, since that entry is an import of the submodule. On a project module, it refuses a `fromlist` entry naming a private name.
    - Imports from this unit's own module, including a relative import that resolves to it, are permitted.
    - Everything else is deferred to implementation review: uncertain names, non-literal or unpacked arguments, star imports, and `exec` or `eval`. A call of a rebound attribute builtin with a private literal name is deferred too. The check records each deferral and never reports it.
    - The test first runs the checker on synthetic sources with invented private names. Each prohibited form is found, and every conforming source from rounds 2–5 is permitted. Each source the rule cannot be certain of is deferred, recorded, and not reported, including one source for each binding form above (Gate B round 4 and round 5 resolutions).
  - *settles*: the record identities of R7 and R9 are compared exactly, never as floating-point numbers. Two distinct, numerically adjacent 5000-digit identities (`10**4999` and `10**4999 + 1`) are read in ascending order and refused in reverse order. The published unit derives a measured day listing both with identical endpoints, and it is composed. Two dates that each list one of them, with no overlapping time, are neither withheld nor made incomplete.
- The result:
  - *settles*: an entry's publication conditions are each listed once in vocabulary order whether the caller gives a list, tuple, set, or frozenset, and its evidence conditions equal the header's tuple.
  - *settles*: the `repr` of `SleepFigures` and of `SleepDay` is the same whatever their values, and `SleepRange`'s shows its three counts as decimal numbers. The three classes define no public attribute or method beyond their fields, and `__all__` is exactly the Interface's names. Slotted dataclasses, whose fields' descriptors sit in the class dictionary, are allowed.
  - A result holds none of the caller's lists: changing them after the call changes nothing (approved: the input is not changed, and the result is a plain value).
- The Interface:
  - *settles*: `compose_sleep_range` takes exactly the keywords `period` and `days`. A positional argument, a missing keyword, or an extra keyword is the caller's `TypeError`, raised before the unit runs, never a `SleepRangeFailure`.
  - *settles*: every field of the three dataclasses is required: none has a default or a default factory.
- Failure hygiene:
  - *settles*: exceptions raised by the caller's `days` or by the range dependency whose `__str__`, `__repr__`, `__getattribute__`, `__eq__`, `__hash__`, `args` property, and `__class__` property each record a call are classified, and none of those hooks runs. This holds for subclasses of `ValueError`, `KeyError`, `OSError`, a plain `BaseException` subclass, `RangeSummaryFailure`, `SleepRangeFailure`, and this module's private refusal.
  - *settles*: the suite builds every forged or recording exception before it hands it to an iterable or a stand-in, checks its exact type and `args`, and afterwards checks that the iterable raised that very object, so an error made while building it can never pass for the refusal under test.
    - How an object is built depends on what its class is, not on its ancestry. A documented published failure class, or a subclass the suite defines of one, is built through its documented constructor with a documented name.
    - Any other class is allocated through the first C-level `__new__` in its MRO, without any constructor. This covers this module's private refusal, a subclass the suite defines of it, and a built-in base, and holds even when the private class derives from a public exception. So a private refusal may take any constructor arguments, define its own `args` property, or derive from `ValueError`, `OSError`, or `BaseException`.
    - Every object's `args` are installed through `BaseException`'s own descriptor and read back through it, never through a property the class may define.
    - Creating a recording or poisoned subclass of a private class happens inside the same guard, so a private class that refuses subclassing, for example through `__init_subclass__`, skips those sub-cases with a visible reason.
    - Where an object still cannot be built, that sub-case is skipped with a visible reason, never counted as a pass. The exact private forgery and the public and synthetic exception coverage are unconditional.
    - Every dependency stand-in records the object it raised, and the test checks that it is the prepared object.
  - *settles*: each call raises a fresh failure. For every name, the failures of two calls are distinct objects.
  - *settles*: an exception of this module's own private refusal class, raised by the range dependency, is `sleep-range-invariant-violated`: the unit trusts only refusals its own code raises.
- Representation independence: the suite renders published values through their public dataclass fields only. It relies on no dependency's `repr`, `vars()`, `__all__`, slots, private constructor signature, `__new__`, or internal call order; it checks the published vocabulary by its documented constant names. The suite replaces no dependency class: its only replacements are the function `range_summary_contract.summarize_range` and the function `hashlib.sha256`, each restored after the call.
- Not pinned: whether `days` with a hostile `__getattribute__` is touched before it is refused, since phase one may run caller code; any duration (R13).

**Purity and failure tests.** As in `range-summary-contract@1` and `derive-sleep-summary@1`, and copied from them: a subprocess with an audit hook, `os.stat`, `os.lstat`, `os.fstat`, and `os.access` wrapped directly, file-system activity and environment reads (`os.environ` and `os.environb`, both guarded before the unit is imported, so a mapping the unit binds at import is guarded too, with whole-mapping reads such as `copy()`, `keys()`, `values()`, `items()`, iteration, `len`, `in`, `==`, `dict(...)`, and `{**m}` recorded as well) allowed only during module loading, a loader's bytecode cache the only permitted write, clock guards that record each read before they raise, the scenario run twice with both runs checked, and no log record or stderr output. The scenario covers results, withheld days, and a refusal of each name, including one through a dependency stand-in. The traceback walker is the one in `duplicate-observation-contract@1`. It checks every frame after the caller's, walks the failure's `args` and `vars`, and cannot open itertools iterators.

The implementer reviews the pack read-only for tests that a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.

### Residuals: the import bullet

- the module imports only the standard library, `range_summary_contract`, `derive_sleep_summary`, and `summary_contract`, uses none of their private names, and never opens a store. The suite checks the imports and private names statically in this module's source by the certainty-only rule (Refinements). Not checked, and left to implementation review:
  - uncertain names: any name bound in the file to anything but one project module or one builtin;
  - dynamic-import arguments that are not a fully literal shape, including a `globals()` anchor, an unpacked globals dictionary, a scalar `fromlist`, and `*args` or `**kwargs` unpacking;
  - star imports, `exec`, and `eval`;
  - a rebound attribute builtin;
  - private names computed at run time, and modules reached through `sys.modules`;

### Gate B round 1 resolutions

GPT 6.2 Astra objected at Gate B round 1 (head `552899f`). Each finding and its resolution:

1. **P1: distinct, very large record identities.** Ordering identities, or keying collisions, through `float()` passed the pack. The suite now has two distinct, numerically adjacent 5000-digit identities. They are read in ascending order and refused in reverse order in a built body. A measured day that the published unit derives with both, at identical endpoints, is composed. Two dates listing one each, without overlap, are neither withheld nor incomplete. Both `float()` variants now fail.
2. **P2: the forged-refusal fixture called a private constructor.** The suite now forges every exception through `BaseException.__new__` and `BaseException.args`, never through the class's own `__new__` or `__init__`. A private refusal whose `__new__` requires a name passes the whole suite.
3. **P2: the private-helper guard pinned dependency internals and exempted a direct call.** The runtime replacement of dependency helpers, its exemptions, and its counts are removed. A static check of this unit's own source replaces them (Refinements, The reader). A dependency-only rename cannot affect it, and a direct call to any private helper of a published module fails it.
4. **P3: lexicographic floors.** The three coverage floors of the real-body test are asserted separately.

Shared fixes applied in all four compose packs at the same round:
- the static private-name check above, replacing the runtime helper probe;
- no reliance on a dependency's internal representation: the scenario renders published values through their public fields, and the suite uses no dependency `repr` or `vars()`;
- forged private refusals built without their constructor (item 2);
- recording hooks on caller and dependency exceptions, none of which may run (Refinements, Failure hygiene);
- environment guards installed before the unit is imported, so mappings bound at import are guarded;
- Interface pins: keyword-only call, required fields, exact field order.

The residuals now record the conditional digest probe and the static private-name check. No finding needed a change to approved semantics.

### Gate B round 2 resolutions

GPT 6.2 Astra objected at Gate B round 2 (head `1ffeb37`). No resolution changes approved semantics. Each finding and its resolution:

1. **P2: R5 required an unpublished, zero-argument dependency allocator.** Every published refusal is now built through its documented constructor, `RangeSummaryFailure("range-input-invalid")`, and then emptied (no `args`, no `failure`) for the malformed cases. The suite never calls a dependency's `__new__`. With Astra's control, a `RangeSummaryFailure` whose `__new__` takes its documented `failure` argument, all 60 tests pass.
2. **P2: private-refusal probes required a particular exception layout.** Private refusals and recording exceptions are allocated through the first C-level `__new__` in their MRO. Each object is built and type-checked before it reaches an iterable or stand-in, and the test checks that the object raised is that very one. A sub-case whose object cannot be built is skipped visibly. A private refusal derived from `OSError`, or whose `__init__` or `__new__` requires two arguments, passes all 60 tests; so does Astra's `OSError` control.
3. **P2: the source checker merged scopes.** The checker resolves bindings per lexical scope, as set out in the Refinements (The reader). Astra's two-function control is a permitted self-test source, and her conforming implementation passes all 60 tests. The prohibited direct calls stay refused.
4. **P3: R7 described the removed runtime replacement.** R7's sentence now describes the static, scope-aware check, with computed names and `sys.modules` left to implementation review.

Shared fixes applied across the four compose packs:
- S1, scope-aware static check: as in item 3. It also refuses module-level and function-level assignment aliases (`sc = summary_contract`, `_SC = summary_contract`) and `import_module` through `from importlib import import_module as _load` or `import importlib as il`. It permits the false rejections found in the sibling packs. Ambiguous bindings are deferred to implementation review (Residuals).
- S2, forging without the implementation's allocator: as in item 2. The mutant that trusts its own private refusal when the dependency raises it fails.
- S3, published refusals through documented constructors: as in item 1.
- S4, own-code digest probe confined to the unit: `summarize_range` returns its genuine, precomputed result while `hashlib.sha256` raises. A digest bound at import passes, a digest looked up at call time passes, and misclassifying the own-code fault fails.
- S5, class identity: the suite replaces no dependency class, only the functions `summarize_range` and `hashlib.sha256`, each restored. Exact-type dispatch through a table with prebound constructors passes.
- S6, exact dependency refusal payload: an exact `RangeSummaryFailure` whose `args` and `failure` hold a recording object is input-invalid, with nothing recorded. The mutant that calls `str(exc)` inside the exact-type branch fails.
- S7, whole-mapping environment reads: the guards record `copy()`, `keys()`, `values()`, `items()`, `==`, `dict(...)`, and `{**m}`, beside iteration, `len`, and `in`. Copying either mapping during the call, or reading it through `dict()`, fails.
- S8, no undocumented dependency metadata: the suite reads no dependency's `__all__`; it checks documented constants by name.
- S9, fresh failures: for each name, two calls raise distinct objects. A cached failure per name fails.
- S10, text accuracy: R7, the Refinements, the Residuals, and the suite's docstrings describe the checks the suite makes.

### Gate B round 3 resolutions

GPT 6.2 Astra objected at Gate B round 3 (head `f50ea89`). No resolution changes approved semantics. Each finding and its resolution:

1. **P2: the source checker assigned a `nonlocal` write to the wrong scope.** A write to a name declared `nonlocal` or `global` now binds in the scope the declaration names, and is evaluated where it appears. A function's uses of a name it declares that way read its body in order. Both directions are self-test sources, each in a `nonlocal` and a `global` form: a reader rebound to the unit's own reader is permitted, and Summary imported into the declared name and used for a private helper is refused. Astra's conforming source passes all 60 tests, and her two private-helper variants fail the source test.
2. **P2: the own-digest test accepted success after the injected digest raised.** The injected `hashlib.sha256` records whether it ran. If it ran, only the clean invariant failure passes; a normal return fails even when equal to the expected result. If a digest bound at import bypassed it, the ordinary result is required. Astra's silent-digest mutant now fails, and the import-bound control passes.
3. **P2: the malformed-refusal fixture required a writable and deletable dependency attribute.** Exact refusals are built only through `RangeSummaryFailure("range-input-invalid")`, and payloads, including empty `args`, are installed through `BaseException.args`. Changing or removing `failure` happens only where the class supports it, and is otherwise skipped with a visible reason. All 60 tests pass with Astra's read-only-property control, and with her control whose refusal has no `failure` attribute.
4. **P2: the private-refusal probe required subclassability.** Creating recording and poisoned subclasses of a private class now happens inside the guarded, reason-bearing skip, while the exact private forgery stays unconditional. Every dependency stand-in records the object it raised, and the test checks that it is the prepared object. Astra's sealed control, and a private refusal whose `__init_subclass__` refuses, each pass with visible skips.

Shared fixes applied across the four compose packs:
- T1, literal dynamic imports: arguments are read as the call reads them, positional or keyword, for `importlib.import_module` and `__import__`. Aliases through `importlib`, `builtins`, and `from … import … as` are followed. Relative names resolve against a literal `package`, or against `globals()` with a positive `level`.
  - Standard-library relative imports are permitted. Unreadable ones are deferred. Literal private package modules are refused however they are passed.
  - An assignment of such a call binds its target to the module the call returns, so a later private read is refused.
- T2 and T2b: class bodies, and functions' uses of names they declare `global` or `nonlocal`, read their statements in order (finding 1). A class body that reads an outer helper before a later class-body import of the same name is permitted. A class body that imports Summary and then reads a private name is refused.
- T3: objects are built according to what their class is, as in the Refinements, and their `args` are read back only through the base descriptor. A private refusal with its own `args` property passes all 60 tests (finding 4).
- T4: published refusals are built with a documented name only and changed only through base descriptors (finding 3). The empty-`args` and removed-`failure` cases both classify as input-invalid. Mutants that need non-empty `args`, or a present `failure`, fail. A published constructor that requires a string passes.
- T5: the digest injection fires only when the unit's own module is the immediate caller (finding 2). A `RangeDay` that takes a digest during its own construction passes, whether this unit looks the digest up at call time or binds it at import. A Range dependency that hashes on every call passes too.
- T6: R7, the Refinements, the Residuals, and the suite's docstrings describe T1–T5 as the suite runs them.

### Gate B round 4 resolutions

GPT 6.2 Astra objected at Gate B round 4 (head `9e7e20b`). No resolution changes approved semantics. The worktree head is now `91eef74`, which adds the repository's ruff, ty, and codecheck gate.

Each finding and its resolution:

1. **P2: an intervening call could invalidate the last write to a declared name.** The checker no longer models scope or execution order (U1). `reader`, bound to Summary and to the unit's own class, is uncertain. Astra's conforming `call-local` source therefore passes all 60 tests, and her `call-private` source is deferred to implementation review.
2. **P2: a relative built-in import could return the composer itself.** A positive-level `__import__` is resolved only when its package is literal. A `globals()` anchor is deferred, and a relative import that resolves to this unit is permitted. Astra's `relative-self` source passes all 60 tests.
3. **P2: a literal package fromlist could load a private submodule.** A literal `fromlist` naming a private submodule of the package, or a private name of a project module, is refused. Astra's `fromlist-private` source now fails the source test. The self-test covers both forms, and so do two mutants of mine.
4. **P2: the malformed-refusal fixture assumed an unsupported assignment raises one of two types.** Each optional change to `failure` is attempted on its own. Any non-control exception from it skips only that sub-case with its reason, and so does a deletion that leaves the attribute in place. The unconditional `args` cases always run. All 60 tests pass with:
   - Astra's validating-setter `RangeSummaryFailure`, with visible sub-case skips;
   - a refusal that keeps `failure` in a slot;
   - a refusal whose `failure` survives deletion.

Shared fixes:
- U1, certainty-only checker: as in the Refinements. The scope, class-body-order, and `global` or `nonlocal` machinery is removed.
- U2, published refusal fixtures: published refusals are built only through their documented constructors with documented names, and no recording or hostile object is passed to any constructor. Payloads are installed through `BaseException`'s own `args` descriptor. Optional attribute changes are handled as in item 4.
- U3: Weight and Heart Rate only. Nothing applies to Sleep.
- U4, lint and type cleanliness: covered in the lint note below.

**Moved to deferred by U1.** These cases were refused in earlier rounds, needed flow analysis, and are now uncertain. The checker records each as deferred and does not report it; each is left to implementation review:
- self-test source: a relative `__import__` anchored by `globals()`;
- self-test sources: an inner function that imports Summary into a `nonlocal` name, and one that imports it into a `global` name, each then calling a private helper. The outer name is also bound to `None`;
- my round-3 mutants of the same two shapes, which compute the publication conditions through Summary's private normalizer;
- Astra's round-3 `nonlocal-helper` and `nonlocal-reverse` sources. `nonlocal-reverse` still fails an unrelated behavioural test;
- Astra's round-4 `call-private` source.

**Lint note (U4).** `ruff format`, `ruff check`, and `ty check --error-on-warning` pass on the suite, the governance contract test, and the stub.
- Before the pass: 3 files to reformat, 41 ruff findings (40 in the suite and 1 in the governance test), and 101 ty diagnostics.
- Formatting left the syntax tree of all three files unchanged. The stub is unchanged apart from formatting.
- Lint fixes preserve each test's meaning:
  - `zip(..., strict=False)`, the existing behaviour;
  - `functools.cache` for `lru_cache(maxsize=None)`;
  - explicit default and constructor arguments for the three loop closures;
  - collapsed conditions;
  - an f-string in place of `%` formatting;
  - removal of one unused variable.
- Type fixes are annotations and `typing.cast`, which do nothing at run time:
  - `known()` for fixture fields the fixture guarantees;
  - `BaseException.__dict__["args"]` cast to `Any`, for the base descriptor;
  - `cast(Any, ...)` at each deliberately ill-typed probe, so the probe still runs.
- One line-level suppression remains: `# noqa: B010` on the `setattr` that probes how a dependency stores `failure`.

### Gate B round 5 resolutions

GPT 6.2 Astra objected at Gate B round 5 (head `12a7cf6`). She did not challenge the certainty-only policy, and no resolution adds scope or flow analysis or changes approved semantics.

Each finding and its resolution:

1. **P2: a successful optional deletion could abort every exact-refusal case.** The optional change to `failure` and every read that verifies it now run inside one guard (V1). Process control propagates; any other exception skips only that sub-case with its reason. Astra's `descriptor` dependency passes all 60 tests, skipping four sub-cases: two deletions whose verifying read raises `IndexError`, and two assignments refused with `AttributeError`. The mutants that need non-empty `args` or a present `failure` still fail with the published dependency.
2. **P2: a non-literal relative-import anchor could be reported as certain.** A `globals` argument counts only as a dict display of literal keys and values with no unpacking (V4). Any other shape defers the call. Both of Astra's anchor controls pass all 60 tests: one resolves to the standard library, the other to the composer itself. The literal private `fromlist` mutant still fails.

Shared fixes:
- V1, optional fixture operations: as in item 1. Also passing:
  - range refusals whose getter raises `KeyError` or `ValueError` after deletion;
  - a range refusal whose setter and deleter raise a non-control `BaseExceptionGroup`.

  The unconditional cases, empty `args` and a recording payload in `args`, run for every dependency.
- V2, bindings as Python makes them: assignment and `del` targets bind only the names reached through tuples, lists, and starred targets. Attribute and subscript targets bind nothing. PEP 695 type parameters and `type` aliases are bindings. The self-test runs one source per binding form, 33 in all, and each defers the private access it would otherwise refuse. A private read hidden behind `table[summary_contract.HealthSummary] = ...` is refused.
- V3, certain builtins: as in the Refinements. `getattr` through `from builtins import getattr as …`, `vars` through `namespace = vars` or `builtins.vars`, and `__import__` through `load = __import__` are all refused when used for private access. A rebound builtin is deferred.
- V4, literal dynamic-import shapes: as in the Refinements. An unpacked globals dictionary, `fromlist=False`, a computed globals value, and `**options` each defer the call without raising. A literal `fromlist` entry on the package is an import of that submodule.
  - The Interface's import rule is now enforced statically for static and literal dynamic imports: only `range_summary_contract`, `derive_sleep_summary`, `summary_contract`, and this unit itself may be imported from the package.
  - An undeclared module is refused, whether imported statically, through `import_module`, or as a package `fromlist` entry (the Sleep equivalent of Weight's V01).
- V5, governance contract test: `tests/governance/test_compose_sleep_range_contract.py` reads no dependency's `__all__`; it checks documented names directly. No change was needed.
- V6, text:
  - Validation counts now carry their round, or are updated to the current numbers.
  - Passability names the controls that skip optional sub-cases.
  - Suppressions: one line-level `# noqa: B010`, on the `setattr` that probes how a dependency stores `failure`. No `# ty: ignore` appears in the Sleep suite, governance test, or stub. The processor-call ty suppressions added in `12a7cf6` are in the other three compose suites, not in Sleep's files.

Lint: `codecheck check-fast` passes, and the Sleep suite, governance test, and stub are clean under `ruff format`, `ruff check`, and `ty check --error-on-warning`.
