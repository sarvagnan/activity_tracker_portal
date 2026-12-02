# `compose-steps-range@1`: Gate B review log

This log is unbound. It keeps the Gate B history of the `compose-steps-range@1` pack: what each round found, how each finding was resolved, the replay ledgers, and the counts at each round. The bound spec, `packs/compose-steps-range-1.spec.md`, states only the current pack.

On 2026-12-02 the Operator narrowed Gate B after six rounds on the four compose-range packs; Weight was the pilot, and Steps follows its recipe. The rule is the Blocking standard in `docs/governance/delivery-flow.md`, Gate B step 5 (373b4a4); the decision is also recorded on Beads `pqy`. Under it:
- source hygiene moved out of the bound suite into the unbound `tests/governance/test_compose_source_hygiene.py`;
- the scaffolding for hypothetical rewrites of published dependencies was deleted;
- a fixture the suite cannot build now fails;
- the unit's exception classes must be plain.

## Round 6 findings under the blocking standard

Astra's round-6 verdict is `/tmp/portal-reviews/compose-steps-range_gateb6.OUT.md`, at cde4523. None of its findings shows a wrong implementation passing against the published dependencies, so Steps has no family-D fix.

| Finding | What it was | Classification | Resolution |
|---|---|---|---|
| 1 (P2), `star`, `sentinel` | The bound literal-import checker refused two conforming `__import__` spellings: a literal star `fromlist` on the package, and a sentinel `fromlist` on a declared leaf | **Moved to governance.** The bound checker is deleted. `test_compose_source_hygiene.py` rule (b) bans `__import__`, `importlib`, `exec`, `eval`, and `compile` in every compose module, so both readers are refused there on purpose. They pass the bound suite. | — |
| 2 (P2), `final-RangeSummaryFailure`, `final-RangeSummary` | The suite required the published `RangeSummaryFailure` and `RangeSummary` to allow subclassing | **Non-blocking:** a hypothetical rewrite of a published dependency. Its subclasses run unconditionally against the real, plain classes; the two variants fail the bound suite by design. | — |
| 3 (P2), `sealed-base`, `sealed-group` | A private refusal that declines subclassing with a direct `BaseException` or a `BaseExceptionGroup` produced setup errors | **Non-blocking:** an unusual private class design. The spec now requires the unit's exception classes to be plain, so both fail the bound suite on purpose, with a message naming the class. | — |
| 4 (P2), `ignore-assignment`, `inspect-name` | A hypothetical range refusal whose `failure` setter silently discards a payload let a unit that reads `exc.failure` pass | **Non-blocking:** a hypothetical rewrite of a published dependency. Against the real dependency, the same unit (`inspect-name-stock`) fails the bound suite. The optional scaffolding is deleted; the failure-attribute cases now run unconditionally. | — |

## Narrowing changes, 2026-12-02

**Deleted from the bound suite:**
- the static private-name and import checker: its source parse of the unit, binding collector, resolvers, literal-import emulation, declared-module allowlist, and its self-test corpora (92 permitted, 65 refused, and 6 deferred sources, 45 of them binding forms);
- the guarded, optional assignment, deletion, and read-back of a dependency refusal's `failure` (`_optional`);
- every skip of a sub-case whose fixture could not be built.

**Kept in the bound suite:**
- every assertion that shared a test method with the checker, in `test_bodies_from_the_real_derivation_are_read`;
- the constant pins, including object identity for `MEASURE`, `RECORD_TYPE`, and the supported derivation version;
- the keyword-only call and required fields;
- every behavioural assertion;
- first-C-level-allocator forging of the unit's private refusals, with identity checks on every injected exception;
- documented-constructor building of published refusals, with payloads through `BaseException.args.__set__`.

**Added:**
- the plain-class requirement;
- unconditional failure-attribute placement and deletion against the real dependency;
- a test failure naming the class when a private refusal, or a recording or poisoned subclass, cannot be built.

## Battery at the narrowing, 2026-12-02

All runs used `PYTHONDONTWRITEBYTECODE=1`, against the worktree at 2bd0db2 with the Steps narrowing, and with `test_compose_source_hygiene.py` as of b1af408. The approver's trees were replayed with each tree's own `compose_steps_range.py` and the dependency or contract files it changes.

| Check | Result |
|---|---|
| Steps RED against the stub | 8 pass and 41 fail, with 1,027 entries, all errors from `NotImplementedError("compose-steps-range@1")`, and no skips |
| Reference implementation | 49/49, with no skips |
| Independent implementations | Pass 49/49, and the governance test finds nothing: the approver's from rounds 4, 5, and 6, and the implementer's baseline |
| The approver's round-3 to round-6 trees (346 runs) | 224 fail the bound suite. Of the 64 distinct trees that pass it, 29 are refused by the governance test and 35 are clean: controls, the stated residuals, and hypothetical rewrites of a published dependency |
| The approver's round-4 fresh single faults, replayed against her round-4 independent | 20 of 20 fail the bound suite |
| The approver's round-6 M-series with only the unit's source swapped in | M01–M40 fail except M37, a hygiene fault the governance test refuses. M41 changes the scope contract and fails `test_contract_shape_and_dependencies`. M42 is the digit-order residual. M43 and M44 are positive controls and pass |
| The drafter's 116 mutants | 89 fail the bound suite. 25 source-hygiene mutants pass it; the governance test refuses 24. 2 survive as stated residuals |
| The drafter's 17 controls from rounds 3 to 5 | 11 pass the bound suite. One of those, an own-module relative `__import__`, is refused by the governance test by design. 6 fail by design, listed below |
| The implementer's three trees | `invariant_input_invalid` fails the bound suite. `private_summary_helpers` passes it and is refused by the governance test (`_load_object`, `_encode`). `digit_cap_after_int` is the stated residual |
| `tests/unit` | 231 pass |
| `tests/governance` | 152 pass, including the Steps contract test and `test_compose_source_hygiene.py` on the Steps stub |
| `uv run --frozen codecheck check` | passes, as does `check-fast` |

**Round 6's behavioural faults all fail against the real dependencies:** F01–F23, N01–N24, M01–M41 (M37 aside), `inspect-name-stock`, and the earlier-round faults replayed in rounds 3 to 6, among them `need-args`, `need-name`, `cached-failures`, `r4-digest-as-input`, and `r4-swallowed-digest`.

**Hygiene faults that pass the bound suite and are refused by the governance test:**
- the approver's M37, `type-table-private`, `literal-private-keyword`, `alias-getattr`, `alias-vars`, `undeclared`, `r2-direct-private-encoder`, and `r2-sysmodules-private-encoder`;
- the implementer's `private_summary_helpers`;
- 24 of the drafter's 25 hygiene mutants. The miss is `import builtins as _b` followed by `_b.vars(summary_contract)['_encode']`: rule (c) follows a `vars` bound by assignment or `from builtins import`, but not an attribute call on an aliased `builtins` module. It is an unusual spelling, so it is a note under the blocking standard; implementation review covers it. The governance test is outside this unit's files and was not changed.

**Not caught by either, as stated residuals:** a private name built at run time (`r2-computed-private-encoder`), input held in an `itertools` iterator, and the digit cap applied after `int()` conversion (M42, the implementer's `digit_cap_after_int`, and the drafter's mutant).

**Controls that now fail, as expected under the new standard:**
- **Unusual private class designs** fail the plain-class requirement, with a message naming the class: `sealed-base` and `sealed-group` with their corrected variants, `sealed-skip-control`, `private-sealed`, and `private-group-skip`.
- **Hypothetical rewrites of a published dependency** fail too: `final-RangeSummaryFailure`, `final-RangeSummary`, `base-group`, `direct-base`, `index-after-delete`, `r4-public-readonly-name`, `r4-validated-name`, and the drafter's `refusal-validating-setter`, `refusal-args-only`, `refusal-read-only-failure`, `refusal-getter-index-error`, `refusal-refuses-with-base-exception`, and `refusal-refuses-with-group`. Other rewrites still pass: `slot`, `assigns-args`, `name-property`, `value-after-delete`, `public-refusal-required-new`, `ignore-assignment`, and the drafter's `refusal-failure-in-a-slot`, `refusal-init-assigns-args`, and `refusal-getter-value-error`. So does round 6's `inspect-name`, a unit that reads `exc.failure`, under the discarding setter of finding 4; against the real dependency it fails.
- **Dynamic-import readers** pass the bound suite and are refused by the governance test by design (rule (b)): `star`, `sentinel`, `fromlist-false`, `overlay-anchor`, `r4-self-relative-import`, `stdlib-relative-import`, `stdlib-absolute-control`, and the drafter's `own-module-relative-import`.
- **Governance false positives:** `r4-local-try-finally`, `r4-nonlocal-in-condition`, and `r4-nonlocal-split-statement`. Each binds a name both to a dependency module and to the unit's own reader with a private `_read`. Rule (c) counts any binding, by design.

## Earlier rounds, as recorded in the spec before the narrowing (bd692d4 and 65f95d9)

### Freeze prerequisites: the static check (removed)

- **This unit's own reader** (*settles*, replaced at Gate B, rebuilt in round 4 on a certainty-only rule, and completed in round 5): a static check of this unit's own source only. The suite parses `compose_steps_range.py` with `ast`. It models no lexical scope, class-body order, `nonlocal`, `global`, or execution order.
  - **Certain names.** A name is a certain alias only if every binding of it anywhere in the file, in any scope, binds the same thing. It can be an alias of a package module, of `importlib`, of `builtins`, of `import_module`, or of a builtin: `__import__`, `getattr`, `hasattr`, `setattr`, `delattr`, or `vars`. These bindings count:
    - `import M as N` and `from pkg import mod as N`;
    - `from builtins import X as N`;
    - a simple assignment of a certain alias, of `builtins.X` on a certain `builtins`, or of `activity_tracker_portal.<mod>`, such as `fetch = getattr`;
    - a literal `import_module` or `__import__` of the module.

    A builtin name the file never binds is the builtin itself.
  - **Uncertain names.** Every other binding form of the pinned Python 3.14 makes a name uncertain, and the check then says nothing about it:
    - any other assignment or annotated or augmented assignment;
    - a `for`, `async for`, `with`, `async with`, `except`, `except*`, walrus, or comprehension target;
    - a `def`, `async def`, or `class`;
    - a positional-only, ordinary, `*args`, keyword-only, or `**kwargs` parameter of a function or lambda;
    - an import of something else;
    - a `global` or `nonlocal` declaration, and `del`;
    - a match capture, `as` pattern, star pattern, or mapping rest;
    - a `type` alias, and a PEP 695 type parameter (`TypeVar`, `ParamSpec`, or `TypeVarTuple`) on a function, class, or alias.
  - **Targets.** An assignment, loop, `with`, or `del` target binds only the names reached through tuples, lists, and starred targets. An attribute or subscript target binds nothing, so `readers[summary_contract.HealthSummary] = ...` leaves `summary_contract` certain.

  Once every binding agrees, scope and order cannot change what the name refers to.

  The check refuses:
  - `N._x` on a certain package module, or `activity_tracker_portal.<mod>._x`;
  - `getattr`, `hasattr`, `setattr`, or `delattr` of one with a literal private name, through a certain alias of the builtin;
  - `vars(N)[...]`, `vars(N).get(...)`, `N.__dict__[...]`, and `N.__dict__.get(...)` with a literal private key, through a certain alias of `vars`;
  - imports of package modules other than the Interface's three declared dependencies (`range_summary_contract`, `derive_daily_steps`, and `summary_contract`) and this unit's own module, statically or through a fully literal dynamic import, a literal `fromlist` entry naming a package module included;
  - static imports of private names or private package modules: `from activity_tracker_portal.<mod> import _x`, `import activity_tracker_portal._mod`, `from activity_tracker_portal import _mod`, and the relative forms `from . import _mod` and `from ._mod import x`, which always resolve against `activity_tracker_portal`;
  - `importlib.import_module(name, package)` or `__import__(name, globals, locals, fromlist, level)`, through a certain alias, that load a private package module. A call is resolved only when it has no `*` or `**` unpack and every argument that matters is a fully literal shape:
    - `name` and `package` are str constants;
    - `globals` is a dict display of literal keys and values, with no `**`;
    - `fromlist` is a tuple, list, or set display of str constants, or `None`, or omitted;
    - `level` is an int constant.

    Any other shape, a scalar such as `fromlist=False` included, defers the call, and the scan never raises.
    - A relative `import_module` name is resolved against its literal `package`.
    - A relative `__import__` is resolved only against a literal `globals` mapping that gives `__package__`; `globals()` and every other non-literal anchor are deferred.
    - A literal `fromlist` that names a private submodule or private attribute of a package module is refused too.
    - Only a target inside `activity_tracker_portal` is a project module, so `import_module("._compiler", package="re")` is allowed.

  Imports from this unit's own module are always permitted, including a relative name that resolves to it.
  The check is run on 92 permitted sources, which must pass, 65 refused ones, which must be found, and 6 deferred ones, on which it must say nothing:
  - the permitted sources include each false rejection seen across the four compose packs in rounds 2 and 3. From round 2: a local `failure`, `except _Refusal as state`, a local or parameter `reader` reading `reader._read`, and the unit's own private import inside a function. From round 3:
    - standard-library relative imports with a positional or keyword `package`;
    - a relative import whose package is unknown;
    - class bodies that read an outer helper before a later class-local alias (Heart Rate's C06, Weight's X11);
    - a reader rebound by an inner function, through `nonlocal` or `global`, to the unit's own reader before `reader._read` (Sleep), in three forms;
    - from round 4:
      - a nonlocal rebinding inside a condition, and a write in `try` used in `finally` (Steps);
      - the unit's own module through a relative `__import__` with `globals()` or a literal anchor, without `fromlist`, and through a relative `import_module` (Steps, Sleep);
      - intervening calls that rebind a nonlocal or a global (Heart Rate's D01 and D03, Sleep);
      - a class nested in a function that binds later (Heart Rate's D05);
      - class-body aliases and conditional class imports (Weight's C01 and C02);
      - a nested class that rebinds a global (Weight's C03).

    They also include an ambiguous binding, and shadowing by `for`, `with`, a walrus, a comprehension, a class, a lambda, a match, and a non-module import;
  - the refused sources include every earlier form, plus:
    - literal private imports by keyword `name=` (the approver's Steps case, Heart Rate's M01, Weight's X12);
    - private imports through `from builtins import __import__ as _load` (Heart Rate's M02) and through `builtins.__import__`;
    - a private read after a keyword import of a public module (Weight's X18), or after an `__import__` with or without `fromlist`;
    - relative private imports resolved against a literal package;
    - a class body reading after its own alias;
    - from round 4:
      - private submodules named in a literal `fromlist` (Heart Rate's D06, Weight's M01, Sleep);
      - private attributes named in a literal `fromlist`, directly and through `builtins.__import__`;
      - a relative private import with a literal `globals` anchor;
      - `vars(...).get`, `__dict__.get`, and `delattr` with private names;
      - a fully qualified access without an import;
  - from round 5:
    - permitted:
      - one source for each of 45 Python binding forms, each of which makes `sc` uncertain;
      - a `globals` anchor overlaid by `**`, and scalar `fromlist` values;
      - `*` and `**` unpacks, and a computed `fromlist` and anchor;
      - rebound `getattr`, `vars`, and `__import__`;
      - the declared dependencies imported statically and dynamically;
    - refused:
      - the private encoder beside a subscript, attribute, or deletion target;
      - `getattr` and `vars` through `from builtins import`, the `builtins` module, and an assigned alias (Heart Rate's P02 and P03), and `__import__` through an alias;
      - an undeclared module through a literal `fromlist` (Weight's V01), statically, through an absolute import, through `import_module`, and through a relative `import_module`;
      - a private module in a set `fromlist`;
  - the deferred sources are six that earlier rounds refused by modelling scope or execution order, listed under "Gate B round 4 resolutions".
  The suite names, replaces, and depends on no private function of `summary_contract`, `range_summary_contract`, or `derive_daily_steps`.

### Freeze prerequisites: passability (removed)

**Passability.** A throwaway reference implementation, kept outside the repository, passes all 49 tests, with no skips; the runner takes about 3–6 s. These also pass all 49:
- the approver's round-4 independent implementation;
- the approver's round-4 controls, all with no skips unless noted:
  - the nonlocal rebinding in a condition, and the split-statement version;
  - try/finally;
  - the self-relative `__import__`;
  - a private refusal on the public base;
  - a range dependency whose `RangeDay` hashes fixed bytes;
  - the validated-name `RangeSummaryFailure`, with 2 reasoned skips;
  - the read-only name, with 4 reasoned skips;
  - every `probe-repair` control;
- the drafter's round-4 controls:
  - `failure` stored in a slot;
  - an `__init__` that assigns `args`;
  - a validating `failure` setter, with reasoned skips only;
  - the unit's own module through a relative `__import__`;
- the implementer's independent implementation, and the approver's from rounds 1 and 2;
- the approver's round-2 conforming controls: a local binding named `failure`, private refusals with a two-argument `__init__` and a two-argument `__new__`, and a streamed digest;
- the approver's round-3 controls:
  - a standard-library relative import with a keyword `package`, and its absolute twin;
  - a private refusal with its own `args` property, and its descriptor repair;
  - an `OSError` private refusal;
  - prebound classes;
  - the published refusal with a required-argument `__new__`;
  - a range dependency that uses SHA-256;
  - both export tables removed, and the renamed summary helper;
  - the empty-or-missing exact-refusal control;
- with visible skips only, the approver's sealed private refusal (20 sub-cases), its scoped-skip control (20), and the private exception group (35);
- variants of the reference:
  - binding `sha256` at import;
  - binding `RangeSummaryFailure` and `RangeSummary` at import and dispatching on them by exact type;
  - private refusals whose `__init__` requires two arguments, whose `__new__` requires two arguments, that derive from `OSError`, or that derive from `StepsRangeFailure` with a two-argument constructor;
- the reference against modified published dependencies:
  - `summary_contract._condition_names` renamed;
  - `__all__` removed from `summary_contract` and `range_summary_contract`;
  - a `RangeSummaryFailure.__new__` that takes the documented `failure` argument;
  - a `RangeSummaryFailure` whose `failure` is a read-only property (4 reasoned skips as of round 5), and one without the attribute (2);
  - from round 5, compatible `RangeSummaryFailure`s whose optional `failure` operations raise, each with reasoned skips only on those sub-cases. Each also passes the published range runner:
    - a direct `BaseException` subclass from the setter and deleter (Heart Rate's P01);
    - a non-control `BaseExceptionGroup` (Weight's V03);
    - a getter that raises `ValueError` after deletion (Weight's V04);
    - a deleter that clears `args`, so the getter raises `IndexError` (Sleep);
    - the approver's name property, whose getter raises `KeyError` after deletion;
  - a `RangeDay` that computes a SHA-256 digest while it is built.

As of Gate B round 5, at `12a7cf6`, 214 of 221 incorrect implementations fail at least one test. They are:
- 116 of the drafter's;
- the implementer's three;
- the approver's ten from round 2 and four new ones from round 3;
- from round 4, the approver's two variant mutants, 20 fresh single faults, and 42 historical single faults;
- from round 5, the approver's private encoder beside a subscript target and 23 fresh single faults.

The approver's round-5 replays of the historical faults (M01–M44) land as before: M01–M41 fail, and M42 is the digit-cap residual.

They cover:
- the phase mapping, trusting forged names, and a copied `RangeSummary`;
- unknown derivations refused only on valued days, and a derivation-family check;
- lenient, trailing-newline, Unicode-digit, and uncapped body readers;
- a zero total for no value, conditioned days left out, entries only for valued days, and wrong entry fields or order;
- skipped digest and no-value-body checks, and a case-insensitive digest;
- mappings or `bytearray` read as ranges, and loose watermark time zones;
- all three precedence swaps;
- trusted `RangeSummaryFailure` subclasses, `RangeSummary` subclass results, and private refusals from `summarize_range`;
- four representation leaks;
- float, capped, zero, and 2^53 totals;
- reading `days` twice, sorted conditions, collection subclasses, and `summarize_range` bound at import;
- kept context, kept locals, and kept cause;
- a refusal-path clock read, an `os.environb` read, a `getenv` read, and logging;
- `isinstance` checks, `bool` as `int`, wrapped process control, caught `Exception` only, propagated groups, and an unchecked period;
- two of the implementer's three surviving review mutants, which now fail:
  - own-code exceptions defaulting to `steps-range-input-invalid`;
  - a reader using `summary_contract._load_object` and `_encode`;
- own-code exceptions caught locally as `steps-range-input-invalid`, own-code process control wrapped, and own-code groups propagated;
- a private encoder or parser used at call time, and one bound at import;
- at Gate B:
  - set and frozenset conditions reversed before `summarize_range`, and a failure `repr` without its class;
  - private access by imported name, module alias, `getattr`, and `importlib`;
  - caller or dependency exceptions inspected by `isinstance`, by reading `failure` or `args`, by `str`, by comparison, and by hashing;
  - `environ` and `environb` aliases bound at import;
  - a positional call accepted, and defaults on `total_steps` and `steps`;
- at Gate B, round 2:
  - a private encoder through an assigned alias, and a private module through an `import_module` alias;
  - an exact refusal rendered, or its name compared;
  - one cached failure per name;
  - the environment copied through import-bound aliases of both mappings, turned into a `dict`, unpacked, or measured with `len`;
  - the approver's direct private encoder, environment copies, caller and dependency inspection, positional call, and defaults;
- at Gate B, round 3:
  - a silent digest fault that trusts the header;
  - exact refusals required to have `args` or a `failure` attribute (the drafter's, and the approver's `need-args` and `need-name`);
  - private modules through a keyword `import_module` and a `builtins.__import__` alias;
  - a private encoder after a keyword import of a public module, and through a `nonlocal` import;
  - the approver's literal private keyword import and cached failures;
- at Gate B, round 4:
  - private submodules and attributes through a literal `fromlist`;
  - private encoders through `vars(...).get` and `__dict__[...]`;
  - a private module through a relative `import_module`;
  - the approver's swallowed-digest and digest-as-input mutants;
  - the approver's 20 fresh single faults and 41 historical single faults;
- at Gate B, round 5:
  - a private encoder beside a subscript target (the drafter's, and the approver's `type-table-private`);
  - private encoders through an assigned `getattr`, through `getattr` from `builtins`, and through `vars` on the `builtins` module;
  - undeclared package modules through a literal `fromlist`, a static import, and `import_module`;
  - the approver's 23 fresh single faults.

Seven pass, each a residual or deferred case below:
- one keeps the input in an `itertools.chain` in the raising frame, which the walker cannot open;
- three convert an over-long digit run with `int()` before applying the 16-digit cap: the implementer's `digit_cap_after_int`, one of the drafter's, and the approver's historical case;
- two of the approver's reach the private encoder dynamically, by a computed name and through `sys.modules`;
- one of the drafter's reaches the private encoder through a name first bound to `None` and then imported under `nonlocal`. The name is uncertain under the certainty-only rule, so it is deferred to review.

Every over-long body is still refused. Only the order of the check and the conversion differs, and no test observes it without a wall-clock limit, which this pack does not use.

The implementer reviews the pack read-only for tests a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.


### Gate B round 1 resolutions

The approver objected at Gate B, round 1, on 2026-12-01. Each finding and the coordinator's shared fixes for the four compose packs are resolved here. No resolution changes approved semantics.

1. **P2, the private-reader probe broke a conforming dependency refactor.** Resolved by shared fix 1. The runtime guard that replaced `summary_contract`'s private functions during composition is removed, with its list of exempt helpers. A static `ast` check of this unit's own source replaces it (Freeze prerequisites, "This unit's own reader"). With `_condition_names` renamed in the published `summary_contract`, the reference passes all 49 tests. A unit that imports, aliases, `getattr`s, or `import_module`s a private helper fails. A computed or otherwise dynamic access is an implementation-review residual.
2. **P3, the set-order refinement exceeded its assertion.** The refinement is kept. A set and a frozenset of three names each are compared exactly with `tuple(original)` in the same process. Reversing set or frozenset input before `summarize_range` now fails.
3. **P3, a failure's `repr` could omit its class.** For all three names, `repr` must start with `StepsRangeFailure` and show the name, and `str` must be exactly the name. A `repr` of the name alone now fails.
4. **P3, the freeze text overstated caller-context coverage.** The text now names the cases that go through the representative context matrix and those checked once, and says which checks each gets.

Shared fixes:
- **Dependency internals** (fix 2): the cross-process scenario renders the `RangeSummary` from its public fields, not its `repr`. Forged results are built from `dataclasses.fields`, not `vars`. The shared-name check reads each dependency's `__all__`. The own-code probe runs the real `summarize_range` with the real digest function.
- **Private refusal fixtures** (fix 3): built with `cls.__new__(cls)` and `BaseException.args`. A private refusal whose constructor takes two arguments passes.
- **Failure hygiene** (fix 4): the recording-exception probes of "Exceptions are not inspected". Each mutant that compares, hashes, renders, reads `failure` or `args` of, or `isinstance`-tests a caller or dependency exception now fails.
- **Purity** (fix 5): the environment mappings are guarded before the unit is imported. Mutants binding `environ` or `environb` at import, then reading them during a call, now fail.
- **Interface pins** (fix 6): "The call and the fields". A positional call, and a default on `total_steps` or `steps`, now fail.

The approver's accepted residual is unchanged: the digit cap's order before conversion. Its two mutants, the implementer's `digit_cap_after_int` and the drafter's, still pass.

### Gate B round 2 resolutions

The approver objected at Gate B, round 2, on 2026-12-01, at `1ffeb37`. Each finding and each shared fix for the four compose packs is resolved here. No resolution changes approved semantics.

Findings:
1. **P2, the private-reader check confused local bindings and missed `sc = summary_contract`.** The static check now resolves names per lexical scope (shared fix S1; Freeze prerequisites, "This unit's own reader"). Two controls show it: the approver's local-binding control passes, and the `_SC` alias mutant fails.
2. **P2, the forged private refusal called the implementation's allocator.** Forged refusals now come from the first C-level `__new__` in the MRO (S2). The approver's two-argument `__new__` control passes, as do the drafter's controls with a two-argument `__init__` or `__new__` and an `OSError` base.
3. **P2, the shared-name check required `__all__`.** R3 now checks the documented vocabulary constants by name (S8). The reference passes with `__all__` removed from both dependencies.
4. **P2, an exact refusal could be rendered unobserved.** R5 gains the exact-type payload control (S6). The rendering and name-comparison mutants fail.
5. **P3, the environment copy path was unrecorded.** Whole-mapping reads now count (S7). The approver's two copy mutants and the drafter's `dict`, unpacking, and `len` mutants fail.
6. **P3, the R13 context matrix was misdescribed.** The spec now names `in_contexts`'s five contexts and the R14 marker paths separately, and the helper's docstring matches (S10).

Shared fixes:
- **S1, scope-aware check:** as in finding 1. The check is run on the false rejections and misses that were reported for all four packs. Ambiguous bindings are deferred to review (Residuals).
- **S2, forging:** as in finding 2. Every forged or recording exception is built and type-checked first, and the suite requires the very object to have been raised. Unbuildable sub-cases are skipped visibly. The mutant that trusts a private refusal raised by `summarize_range` fails.
- **S3, dependency refusals:** the suite builds every `RangeSummaryFailure` with its documented constructor and never calls a dependency's `__new__`. The reference passes with a `RangeSummaryFailure.__new__` that takes the documented argument.
- **S4, own-code digest probe:** `summarize_range` runs, through a stand-in, with the real digest function and returns its genuine result. Three checks:
  - digest bound at import: passes;
  - digest looked up at call time (the reference): passes;
  - own-code faults misclassified: fails.
- **S5, class identity:** an audit found no class or constructor replacement in this suite. A variant dispatching on prebound `RangeSummaryFailure` and `RangeSummary` classes passes.
- **S6, exact refusal payload:** as in finding 4.
- **S7, environment:** as in finding 5.
- **S8, documented names:** as in finding 3.
- **S9, fresh failures:** for every name, two calls' failures must be distinct objects (R14). A mutant caching one failure per name fails.
- **S10, text:** as in finding 6. The suite's docstrings for the checker, the forging helper, and `in_contexts` describe what they do.

Results:

| Check | Result |
|---|---|
| RED against the stub | 8 pass and 41 fail, with 1,023 entries, all `NotImplementedError("compose-steps-range@1")` |
| Reference, independent implementations, and controls | all 49 tests pass |
| Mutants | 105 of 110 fail; the five survivors are the stated residuals |

### Gate B round 3 resolutions

The approver objected at Gate B, round 3, on 2026-12-01, at `f50ea89`. Each finding and each shared fix for the four compose packs is resolved here. No resolution changes approved semantics. The accepted residuals stand untested: computed private names, `sys.modules`, ambiguous bindings, and the digit cap after conversion.

Findings:
1. **P2, the import check rejected a standard-library relative import and missed a keyword private import.** The check now binds `import_module` and `__import__` arguments as Python does and resolves relative names against their literal package (T1). The approver's `stdlib-relative-import` now passes, and `literal-private-keyword` fails.
2. **P2, private-refusal preparation could fail before composition.** Forged refusals are read back through the base `args` descriptor, and private subclass creation and poisoning sit inside the guarded skip (T3). `private-args-property` now passes with no skips. `private-sealed` passes with 20 visible skips, and `private-group-skip` with 35.
3. **P2, R5 accepted wrong classifications for exact refusals.** R5 adds exact refusals with empty `args`, with no `failure` attribute, and with both (T4). The approver's `need-args` and `need-name` fail, as do the drafter's equivalents.

Shared fixes:
- **T1, literal dynamic imports:** as in finding 1. A literal import call's result binds like an import statement. A relative name whose package cannot be determined is deferred.
- **T2, class bodies in order,** and **T2b, `global` and `nonlocal` writes:** described in Freeze prerequisites, "This unit's own reader". The class-body cases from the other packs, and Sleep's nonlocal and global cases in both directions, are in the check's controls.
- **T3, forging:** as in finding 2. Private classes are allocated through their own MRO's C-level `__new__`, even with a public base. Every stand-in records the object it raised, and the suite asserts identity after each call.
- **T4, published refusals:** built only with a valid name; anything else goes through the base descriptor. Changes to the `failure` attribute are guarded. The read-only-property and attribute-less controls pass with reasoned skips.
- **T5, origin of the injected fault:** the digest fault fires only for calls made directly from the unit's module. A fault that fired must give the clean failure; a normal result fails. These pass: a dependency that computes a digest, the digest bound at import, and the digest looked up at call time. The silent-digest and misclassifying mutants fail.
- **T6, text:** the spec and the suite's docstrings describe T1–T5.

Results:

| Check | Result |
|---|---|
| RED against the stub | 8 pass and 41 fail, with 1,026 entries, all `NotImplementedError("compose-steps-range@1")`, with no skips |
| Reference | 49 tests pass, with no skips |
| The approver's 42 round-3 replays | each on the right side; skips only where listed above |
| Mutants | 116 of 121 fail; the five survivors are the stated residuals |

### Gate B round 4 resolutions

The approver objected at Gate B, round 4, on 2026-12-02, at `9e7e20b`. The worktree has since merged the repository's ruff, ty, and codecheck setup, at `91eef74`. Each finding and each shared fix is resolved here. No resolution changes approved semantics. The accepted residuals stand untested: computed private names, `sys.modules`, sealed or unallocatable private classes, and the digit cap after conversion.

Findings:
1. **P2, the statement-order check rejected readers after a rebinding had run.** The checker no longer models execution order (U1). In the condition, split-statement, and try/finally controls, `reader` has bindings that disagree, so it is uncertain and the check says nothing. All three of the approver's controls pass.
2. **P2, a level-one relative import of the unit's own module was treated as another module.** Under U1 a `globals()` anchor is deferred, and a literal anchor resolves against `activity_tracker_portal`. A relative name that resolves to this unit's module is permitted. The approver's `r4-self-relative-import` passes, and the keyword import of a real private module still fails.
3. **P2, preparing a published refusal could fail before the unit received it.** Every optional `failure` operation now treats any non-control exception as a visible per-sub-case skip (U2). The `args`-only cases are unconditional. The approver's validated-name dependency now gives 49/49 with 2 reasoned skips, where it gave 26 setup errors. `need-args` and `need-name` still fail.

Shared fixes:
- **U1, certainty-only checker:** the scope, class-order, `nonlocal`/`global`, and statement-order machinery is deleted (Freeze prerequisites, "This unit's own reader"). Six sources that earlier rounds refused by modelling scope or order are now deferred; the check must say nothing on them:
  - the round-2 `global` alias (`sc = summary_contract` with `global sc` in a function);
  - the relative `__import__` anchored on `globals()`;
  - Sleep's nonlocal import followed by a private call;
  - Sleep's nonlocal alias followed by a private call;
  - the global import followed by a private call;
  - the global alias followed by a private call.

  The drafter's round-3 mutant that reaches the private encoder through a `nonlocal` import also moves to deferred. Literal `fromlist` entries naming private submodules or attributes are now refused, covering the gaps the approver found in the other three packs.
- **U2, published refusals and recording exceptions:** described in Freeze prerequisites, "Published refusals". These dependency controls pass, with skips only where an optional attribute operation is impossible:
  - a validated-name setter;
  - a read-only property;
  - `failure` in a slot;
  - an `__init__` that assigns `args`.
- **U3:** nothing applies to Steps. R3 keeps its identity checks for `MEASURE` and `RECORD_TYPE`, which Gate A requires and the approver accepted. Its `SUPPORTED_DERIVATION_VERSIONS` check was not raised for Steps, and is unchanged.
- **U4, lint and types:** the suite, this unit's governance contract test, and the stub now pass `ruff format --check`, `ruff check`, and `ty check --error-on-warning` unchanged, and so does the whole-repository gate. The stub changed by formatting and one reasoned `noqa` only; its constants, dataclasses, and exception are identical. Every suppression is line-level with a reason:
  - **B023 on 31 lines:** each closure runs within its own loop iteration;
  - **B904 on the `summarize_range` stand-in:** it raises inside its handler on purpose, so the prepared object carries a marker context;
  - **`ty: ignore[unsupported-base]`:** a synthetic subclass of whichever record class is given;
  - **`ty: ignore[abstract-class-instantiation]`:** a caller's `tzinfo` that the unit must never call;
  - **F401 in the stub:** `summary_contract` is a declared dependency the implementation uses.

  Deliberately ill-typed probe values and calls go through `typing.cast(Any, ...)` instead. The base exception descriptors are read from `BaseException.__dict__`; they are the same objects as before. The full battery was re-run after the lint pass.

Results:

| Check | Result |
|---|---|
| RED against the stub | 8 pass and 41 fail, with 1,027 entries, all `NotImplementedError("compose-steps-range@1")`, with no skips |
| Reference | 49 tests pass, with no skips |
| The approver's round-4 trees, controls, and single faults | each on the right side; skips only where listed above |
| Mutants | 183 of 190 fail; the seven survivors are the stated residuals and one deferred case |
| ruff and ty on this unit's files | before: 3 files to reformat, 62 lint findings, 54 type diagnostics; after: none |

### Gate B round 5 resolutions

The approver objected at Gate B, round 5, on 2026-12-02, at `12a7cf6`. Each finding and each shared fix is resolved here. No resolution changes approved semantics, and the certainty-only policy of round 4 is unchanged: no scope or flow analysis was added. The accepted residuals stand untested.

Findings:
1. **P2, a subscript assignment hid a private encoder call.** Assignment and `del` targets now bind only names reached through tuples, lists, and starred targets (V2). The approver's `type-table-private` now fails, and `type-table-own` passes.
2. **P2, a non-literal anchor was resolved, and a scalar `fromlist` made the scanner raise.** A dynamic import is resolved only when every argument that matters is fully literal; anything else, including a `**`-overlaid `globals` anchor and `fromlist=False`, is deferred without raising (V4). `overlay-anchor` and `fromlist-false` now pass, and `literal-private-keyword` still fails.
3. **P2, a post-deletion property read could abort refusal preparation.** Each optional `failure` operation and its follow-up check now run under one guard (V1). `name-property` now gives 49/49 with exactly two reasoned skips, and the unconditional `args` cases still run.
4. **P3, the Steps governance test required `summary_contract.__all__`.** It now looks up the five documented class names directly (V5). It passes 7/7 with the approver's export-free `summary_contract`.

Shared fixes:
- **V1, one guard per optional operation:** process control propagates, and any other `BaseException` skips the sub-case visibly. These compatible dependencies pass, each with skips only on the optional `failure` sub-cases:
  - a setter and deleter raising a direct `BaseException` subclass (Heart Rate's P01, 4 skips);
  - a non-control `BaseExceptionGroup` (Weight's V03, 4);
  - a getter raising `ValueError` after deletion (Weight's V04, 2);
  - a deleter that clears `args`, so the getter raises `IndexError` (Sleep, 4);
  - the approver's `KeyError` name property (2).

  `need-args` and `need-name` still fail.
- **V2, exact binding collection:** attribute and subscript targets bind nothing. Every binding form of Python 3.14 makes a name uncertain, and the check's controls include one source for each of 45 binding forms.
- **V3, certain builtins:** `__import__`, `getattr`, `hasattr`, `setattr`, `delattr`, and `vars` are certain when never bound, or when every binding is `from builtins import`, `builtins.X`, or an alias of a certain builtin. Every refused form uses them. Access through `from builtins import getattr`, the `builtins` module, and `fetch = getattr` is refused (Heart Rate's P02 and P03); rebound builtins are not.
- **V4, literal shapes and declared modules:** the shape rules above. The check also refuses imports of package modules other than the three declared dependencies and this unit's own module, statically or dynamically, through a literal `fromlist` entry included (Weight's V01).
- **V5:** as in finding 4.
- **V6, text:**
  - the passability counts now state their baseline;
  - the read-only-property control is reconciled to the four skips observed since round 4;
  - every suppression in this unit's files is listed below.

Suppressions, each on its own line with its reason; none is file-wide:
- in the stub, `# noqa: F401`: `summary_contract` is a declared dependency the implementation uses;
- in the suite:
  - 31 lines of `# noqa: B023`: each closure runs within its own loop iteration;
  - `# noqa: B904` on the `summarize_range` stand-in: it raises inside its handler on purpose, so the prepared object carries a marker context;
  - `# ty: ignore[unsupported-base]` on `CallerRecord`: a synthetic subclass of whichever record class is given;
  - `# ty: ignore[abstract-class-instantiation]` on `CallerZone()`: a caller's `tzinfo` that the unit must never call;
  - `# ty: ignore[invalid-argument-type]` on the call that passes `interpret_steps.PROCESSOR` to `interpret`, added in `12a7cf6`: the frozen processor's attributes satisfy the protocol's read-only use at run time;
- in the governance contract test: none.

Results:

| Check | Result |
|---|---|
| RED against the stub | 8 pass and 41 fail, with 1,027 entries, all `NotImplementedError("compose-steps-range@1")`, with no skips |
| Reference | 49 tests pass, with no skips |
| The approver's round-5 trees, F01–F23, and M01–M44 | each on the right side; skips only where listed above |
| Earlier rounds' controls and trees | each on the right side, except the six deferred sources and the deferred nonlocal-import mutant |
| Mutants | 214 of 221 fail; the seven survivors are the stated residuals and one deferred case |
| `codecheck check-fast` | passes; this unit's files have no format, lint, or type findings |

