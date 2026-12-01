# Draft acceptance pack — `compose-steps-range@1`

**Status:** Draft approved by the Operator on 2026-12-01, including every decision below as recommended; the executable pack adds the refinements its tests pin down. Amended at Gate A on 2026-12-01 after the recommendation reviewers' takes (GPT 6.2 Astra, Claude Fable, Gemini Neon): one entry for every given day with its state and conditions, stricter body readers, one input rule across the four compose units, and corrected failure wording. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6.2 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `compose-steps-range` Governed Scope contract, version 1, in `governance/scopes/compose-steps-range.1.json`. It is a leaf. It depends on the published `range-summary-contract@1` and `derive-daily-steps@1`, and directly on `summary-contract@1` (Decision 11). `portal-state-presentation` depends on it.

## What this unit does

`derive-daily-steps@1` writes one daily Steps summary per local date. When the day has a value, its body is `{"steps":n}`: the exact sum of the step counts it could place safely. `range-summary-contract@1` checks the daily summaries given for a period and counts their dates, states, conditions, and coverage, but never reads a body (its Decision 1). It leaves the Steps sum to this unit.

This unit is that sum. Given a period and the daily Steps summaries the caller read for it, it:
1. checks that every input has exactly the expected type, before it compares, hashes, or orders anything (R4);
2. calls `range_summary_contract.summarize_range` with them, which checks the period, the order, the measure, and the publication conditions, and returns the `RangeSummary` (R5);
3. refuses any summary built by a derivation version it cannot read (R6);
4. reads the body of each date that has a value, strictly (R7);
5. adds those daily totals exactly (R8), and returns one entry per given day, with its state, conditions, and total, beside the `RangeSummary` unchanged (R10–R12).

ADR 0041 sets the rule: "ranges sum only explicitly safe known-Steps contributions and expose coverage counts without averaging or projection". A date without a value adds nothing, and is never read as zero (ADR 0030).

## What it does not do

- It builds no period and reads no clock. The caller builds the period with a `range-summary-contract@1` builder.
- It does not re-check what `range-summary-contract@1` checks, or count anything that unit counts. It does not decide which dates have a value.
- It does not derive, re-derive, or correct a day. A partial day's body already holds only the steps `derive-daily-steps@1` could place safely.
- It computes no average, rate, trend, projection, or estimate for uncovered dates (ADR 0041).
- It reads no store, decides no publication condition, and stores nothing. A range result is computed when asked for and then discarded (ADR 0023).
- It does not decide how a total, a gap, or a condition is shown. The presentation units do.
- It does not check processor versions. Only the derivation version decides how a body is read (R6).

## Interface

The module `activity_tracker_portal.compose_steps_range` provides two frozen dataclasses, one function, one exception, and constants. It reads no clock, store, file, or network. It imports `range_summary_contract`, `derive_daily_steps`, and `summary_contract`, and opens no store.

**Constants.**
- `COMPOSITION_VERSION = "compose-steps-range@1"`.
- `MEASURE = "daily-steps"` and `RECORD_TYPE = "steps"`: `derive_daily_steps.MEASURE` and `derive_daily_steps.RECORD_TYPE`, the very same objects.
- `SUPPORTED_DERIVATION_VERSIONS = ("derive-daily-steps@1",)`: its one item is `derive_daily_steps.DERIVATION_VERSION`.
- `DAILY_STEPS_MAX = 9007199254740991`: 2^53 − 1, the largest daily total `derive-daily-steps@1` writes (its R13).
- `FAILURES = ("steps-range-input-invalid", "steps-range-derivation-unsupported", "steps-range-invariant-violated")`.

**Values.**
- `StepsDay(local_date, primary_state, evidence_conditions, publication_conditions, steps)`: one given day.
  - `local_date`: the summary's local date, a `date`;
  - `primary_state`: the header's primary state, a `str`;
  - `evidence_conditions`: the header's tuple of evidence conditions, unchanged;
  - `publication_conditions`: the day's publication conditions as a tuple, each name once, in `summary_contract.PUBLICATION_CONDITIONS` order;
  - `steps`: the body total, an `int`, when the day has a value (`measured` or `partial`), and `None` otherwise. Steps withholds no valued day, so a valued day always has a total.
- `StepsRange`, with exactly these fields, in this order:
  - `composition_version`: `COMPOSITION_VERSION`;
  - `range_summary`: the `range_summary_contract.RangeSummary` that `summarize_range` returned, the very same object;
  - `days`: a tuple of `StepsDay`, one for each `RangeDay` given, in ascending date order. Absent dates have no entry; they stay in `range_summary.absent_dates`;
  - `total_steps`: an `int`, the sum of `steps` over the entries that have one, or `None` when none has.

The `repr` of each class this unit defines shows no date, instant, step total, record identity, or condition text (Decision 12). `StepsRange`'s shows only its class name, the composition version, the measure, the record type, and four counts: the dates in the period, the given days, the days with a value, and the absent dates. `StepsDay`'s shows only its class name. A `StepsRangeFailure` shows only its class and its name (R14).

**Operations.**
- `compose_steps_range(*, period, days) -> StepsRange`. `period` is a `range_summary_contract.RangePeriod`. `days` is any iterable of `range_summary_contract.RangeDay` other than a `str`, `bytes`, `bytearray`, mapping, `None`, or bare `RangeDay` (R4). Each day carries its publication conditions, as `range-summary-contract@1` defines.
- `StepsRangeFailure(failure)`: its `args` are exactly `(failure,)`, and it keeps its name in a `failure` attribute.

**How it uses `range-summary-contract@1`.** One call, through the module: `range_summary_contract.summarize_range(measure=MEASURE, record_type=RECORD_TYPE, period=period, days=checked_days)`, where `checked_days` is the tuple of days R4 built. It never builds or changes a `RangeSummary` itself.

**How it reads `derive-daily-steps@1`'s body.** Body version 1 is the RFC 8785 canonical bytes of `{"steps":n}` (`derive-daily-steps@1` Interface). `derive_daily_steps` publishes no decoder, and `summary_contract` publishes no canonical-JSON function, so this unit reads the body itself (Decision 1). It parses the bytes strictly into one object with the one key `steps` holding a JSON integer token, re-encodes that value with its own canonical encoder, and requires the result to equal the given bytes. It never uses `summary_contract`'s private helpers, such as `_load_object` or `_encode`. For this body the only bytes that pass are `{"steps":` then `n` in at most 16 decimal digits with no sign or leading zero, then `}`.

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `leaf`, and version 1. It depends on `range-summary-contract`, `derive-daily-steps`, and `summary-contract`, each at version 1, and nothing else (Decision 11). Its named failures, in the order the four compose units share, are `steps-range-input-invalid`, an invariant refusal meaning the input could not be composed, including any refusal a dependency gave; `steps-range-derivation-unsupported`, a refusal; and `steps-range-invariant-violated`, an invariant refusal meaning an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency (Decision 10). Its inputs are `range_period`, `daily_steps_summaries`, and `publication_conditions`. It has no observable effects, and its effects declaration is empty. It does not contradict the scope-map row.

Proposed tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_is_empty`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Pure and deterministic

- `compose_steps_range` reads only its arguments. It reads no clock, store, file, network, environment, or host timezone database, writes nothing, and logs nothing.
- The same arguments give equal results, whatever the process, `TZ`, locale, or hash seed.
- It does not change its input. `StepsRange` and `StepsDay` are frozen.

Proposed tests: `test_same_input_gives_equal_results`, `test_result_ignores_host_timezone_locale_and_hash_seed`, `test_compose_reads_no_clock_or_io`, `test_input_is_not_mutated`, `test_values_are_frozen`.

### R3 — Constants

- The constants hold exactly the values in the Interface, in that order.
- `MEASURE` and `RECORD_TYPE` are the objects `derive_daily_steps` publishes, and the pair is listed in `summary_contract.MEASURES`. `SUPPORTED_DERIVATION_VERSIONS` holds `derive_daily_steps.DERIVATION_VERSION`. `DAILY_STEPS_MAX` equals 2^53 − 1.
- This unit adds no state, condition, or period name.

Proposed tests: `test_constants_are_exact`, `test_shared_names_are_the_dependencies_objects`.

### R4 — Inputs and their exact types

Before it compares, hashes, or orders any caller value, the unit:
- refuses, before iterating it, a `days` that is a `str`, `bytes`, `bytearray`, any mapping (even an empty one), `None`, or a bare `RangeDay`. So `days=""` or `days={}` is refused, never read as an empty range. Any other iterable, such as a list, tuple, set, frozenset, iterator, or generator, is read once into a tuple. A value that is not iterable, such as a number, is refused when it is read;
- requires each day's `publication_conditions` to be exactly a `list`, `tuple`, `set`, or `frozenset` of exact `str`, as `range-summary-contract@1`'s checks accept, and copies it into a tuple before `summarize_range` sees it. Any other collection, such as a generator or a subclass of one of those four, is refused without being iterated;
- checks every object reachable from `period` and the days through these fields, and requires each to be exactly the type named, never a subclass:
  - `RangePeriod`: `kind` a `str`, `first_date` and `last_date` each a `date`;
  - `RangeDay`: `summary` a `HealthSummary`, and each publication condition a `str`;
  - `HealthSummary`: `header` a `SummaryHeader`, `header_bytes` and `evidence_bytes` `bytes`, `body_bytes` `bytes` or `None`, `summary_sha256` a `str`;
  - `SummaryHeader`: `contract_version`, `derivation_version`, `measure`, `record_type`, `processor_version`, and `primary_state` each a `str`; `local_date` a `date`; `source_selection_policy` an `int` or `None`; `fallback_timezone_identities` and `evidence_conditions` tuples of `str`; `coverage` a `Coverage` of six `int`s; `watermark` a `DataWatermark`; `body_sha256` a `str` or `None`;
  - `DataWatermark`: `positions` a tuple of `DeliveryPosition`, `evidence_set_sha256` a `str`;
  - `DeliveryPosition`: `installation_id` a `str`, `sequence` an `int`, and `receipt_time` and `processed_at` each a `datetime` whose `tzinfo` is `datetime.timezone.utc` itself, checked by identity. `summary-contract@1` always writes UTC there.

A `bool` is not an `int`, and a `datetime` is not a `date`. So a `period` that is not exactly a `RangePeriod` is refused here. Any failure here, of whatever kind, is `steps-range-input-invalid` (R13). After these checks, `summarize_range` receives a tuple of new `RangeDay`s holding the same summaries and the tuples of conditions.

Proposed tests: `test_days_may_be_any_iterable_read_once`, `test_bare_values_and_mappings_are_refused`, `test_inputs_must_have_exact_types`.

### R5 — Range checks come from `range-summary-contract@1`

- The unit calls `range_summary_contract.summarize_range` once, through the module, as the Interface says. The period, the order of the days, their measure, record type, and summary-contract version, their dates, and their publication conditions are checked there, by `range-summary-contract@1` R8 and R9, and nowhere else.
- An exception it raises whose type is exactly `RangeSummaryFailure` (`type(exc) is RangeSummaryFailure`) becomes `steps-range-input-invalid`, whatever its name, without being inspected (R13). That includes `range-input-invalid` and `range-period-invalid`. For the period: a period reaches this unit only after a builder accepted it, so a period refused here is a caller defect (Decision 10). No `RangeSummaryFailure` reaches the caller.
- So a period whose dates disagree with its kind is `steps-range-input-invalid`, as are a day of another measure, such as a Heart Rate summary, and days out of order, repeated, or outside the period.

Proposed tests: `test_range_summary_is_summarize_ranges`, `test_invalid_period_is_input_invalid`, `test_range_input_faults_are_input_invalid`, `test_range_summary_failures_are_translated`.

### R6 — Supported derivation version

- Every given day's header must carry a `derivation_version` in `SUPPORTED_DERIVATION_VERSIONS`, whatever its primary state. Any other is `steps-range-derivation-unsupported`, and no body is read (Decision 2).
- This check runs only on days that `summarize_range` accepted, and before any body is read. A day that is also out of order, or of another measure, is `steps-range-input-invalid` (R13's precedence).
- Processor versions are not checked. A header's `processor_version` decides nothing here; `range-summary-contract@1` reports the versions seen.

Proposed tests: `test_only_derive_daily_steps_1_is_read`, `test_unsupported_derivation_is_refused_on_any_day`, `test_processor_versions_are_not_checked`.

### R7 — Reading a day's body

For each given day whose state has a value (`measured` or `partial`), the unit reads its `body_bytes`:
- it is `bytes`, and `hashlib.sha256(body_bytes).hexdigest()` equals the header's `body_sha256`;
- parsed strictly, it is one JSON object with exactly the one key `steps`, holding a JSON integer token, with no duplicate key, fraction, or exponent (Decision 1);
- re-encoded with this unit's own canonical encoder, it gives exactly the same bytes, so no space, sign, leading zero, or other spelling passes;
- the integer is from 1 to `DAILY_STEPS_MAX` (Decision 5). More than 16 digits is refused before any conversion to an `int`.

Every given day whose state has no value must have `body_bytes` and `body_sha256` both `None`. Any mismatch is `steps-range-input-invalid`, and the whole range is refused (Decision 3). Every body fault is raised as this module's own private refusal, never left to a `ValueError` or similar error from `int()` or a JSON parser, since an unexpected exception after R4 is `steps-range-invariant-violated` (R13). These checks run after the derivation-version check of every day.

Proposed tests: `test_bodies_from_the_real_derivation_are_read`, `test_body_must_match_its_header_digest`, `test_body_must_be_the_canonical_steps_object`, `test_body_total_bounds_are_exact`, `test_day_without_value_must_have_no_body`.

### R8 — The range total

- `total_steps` is the exact integer sum of the body totals of every date in `valued_dates`: the `measured` and `partial` dates (`range-summary-contract@1` Decision 2). It equals the sum of `steps` over the entries in `days` that have one.
- A `partial` date adds its whole body. That body already holds only the steps `derive-daily-steps@1` could place safely; the unresolved records are in no body (Decision 4).
- A date with a publication condition adds its body like any other. The condition is counted in the `RangeSummary`, kept on that date's entry, and the range is not `complete` (Decision 4).
- A date whose state has no value, and an absent date, add nothing.
- The sum is a Python `int`, with no cap, rounding, or conversion to a float (Decision 6). A 366-date range of daily totals of 2^53 − 1 gives exactly 366 × (2^53 − 1).
- There is no mean, rate, or estimate for uncovered dates (ADR 0041).

Proposed tests: `test_total_is_the_exact_sum_of_valued_dates`, `test_partial_dates_add_their_whole_body`, `test_dates_with_publication_conditions_add`, `test_dates_without_value_add_nothing`, `test_largest_range_total_is_exact`.

### R9 — No value is not zero

- When `valued_dates` is empty, `total_steps` is `None`, whatever the states of the given days, and every entry in `days` has `steps` `None` (Decision 5).
- A body of `{"steps":0}` is `steps-range-input-invalid`. `derive-daily-steps@1` never writes it: a day with a value always has at least 1 step (its R12).
- So `total_steps` is never 0.

Proposed tests: `test_range_without_value_has_no_total`, `test_zero_steps_body_is_refused`.

### R10 — One entry per given day

- `days` has one `StepsDay` for each given `RangeDay`, in ascending date order, so its dates are the period's dates less `absent_dates` (Decision 7).
- Each entry's `primary_state` and `evidence_conditions` are the header's, unchanged. Its `publication_conditions` are the day's, as a tuple with each name once, in `summary_contract.PUBLICATION_CONDITIONS` order.
- Its `steps` is the body total for a `measured` or `partial` day, and `None` for every other state. Entries with a total are exactly the dates in `valued_dates`, and their totals add up to `total_steps`.
- So a view can draw daily points and mark a `partial` or publication-conditioned day without reading a Steps body or joining back to the given days.

Proposed tests: `test_one_entry_per_given_day`, `test_entries_carry_state_conditions_and_steps`.

### R11 — Counts and completeness

- `range_summary` is the object `summarize_range` returned, unchanged. The absent dates, the counts of dates by primary state, evidence condition, and publication condition, the summed coverage, the versions, and `complete` are all read from it (Decision 8).
- The unit adds no count, state, or flag. Having a total does not make a range complete, and `complete` is never true for a range with an absent, `partial`, or publication-conditioned date. Evidence conditions do not affect it.

Proposed tests: `test_counts_and_complete_are_range_summarys`, `test_total_does_not_change_completeness`.

### R12 — The result value

- `StepsRange` and `StepsDay` have exactly the Interface's fields, in that order. `StepsRange` has no bytes, digest, primary state, or watermark of its own. This unit has no public encoder or decoder.
- The `repr` of every class this unit defines shows no date, instant, step total, record identity, or condition text (Decision 12). `StepsRange`'s shows only its class name, the composition version, the measure, the record type, and the counts of dates in the period, given days, days with a value, and absent dates. It does not include the `RangeSummary`'s own `repr`. `StepsDay`'s shows only its class name.
- The promise covers this unit's own classes only. `RangeSummary`'s `repr` belongs to `range-summary-contract@1` and shows dates (Residuals).

Proposed tests: `test_steps_range_fields_are_exact`, `test_reprs_carry_no_dates_or_health_values`.

### R13 — Failure boundary

This follows the two-phase boundary the four derive units settled in implementation review, with one deliberate change: after the input checks, an unexpected exception is `steps-range-invariant-violated` here, where the derive units call it input-invalid. All four compose units share this mapping.
- **Phase 1** is R4: reading the caller's iterables and checking exact types. Caller code can run only here, through iteration and through the class checks themselves. Any exception raised in this phase is `steps-range-input-invalid`, and it is never inspected: not its type name, `args`, attributes, or `str`.
- **Phase 2** starts when R4 has passed. No caller code can run in it. The unit trusts a failure name only from an exception whose type is exactly this module's own private refusal, raised by this module's code: its derivation check (R6) and its body checks (R7) raise it.
- `steps-range-input-invalid` means the input could not be composed. It includes any refusal a dependency gave, which may itself hide a defect in that dependency, since `range-summary-contract@1` turns its own unexpected errors into `range-input-invalid`. `steps-range-invariant-violated` means an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency. Neither claims more.
- An exception whose type is exactly `RangeSummaryFailure`, from `summarize_range`, is `steps-range-input-invalid`. Its name is never read (R5).
- Anything else in phase 2 is `steps-range-invariant-violated` (Decision 10): another exception from `summarize_range`, including a subclass of `RangeSummaryFailure`; a result from it that is not exactly a `RangeSummary`; and any other exception, including direct subclasses of `BaseException`, `ExceptionGroup`, and `BaseExceptionGroup`.
- In phase 1, those same exceptions, and exception groups, are `steps-range-input-invalid`, including a `BaseExceptionGroup` that holds a `KeyboardInterrupt`.
- `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`, and their subclasses, propagate unchanged from either phase.
- **Precedence**, shared by the four compose units: a phase-1 fault, then `summarize_range`'s refusal, then an unsupported derivation version on any day, then the body checks. So a type fault beside an out-of-order day is input-invalid from phase 1; an out-of-order day beside an unsupported version is input-invalid; an unsupported version beside a malformed body is derivation-unsupported.
- A `StepsRangeFailure` or private refusal raised by caller code, with any name, is `steps-range-input-invalid`. So is one whose class is a subclass with a poisoned `args`, `failure`, or `__str__`.

Proposed tests: `test_caller_raised_failures_are_input_invalid_and_never_inspected`, `test_forged_and_poisoned_refusals_are_input_invalid`, `test_other_base_exceptions_and_groups_follow_their_phase`, `test_process_control_propagates`, `test_subclasses_are_refused_before_their_hooks_run`, `test_internal_refusals_keep_their_module_constants`, `test_upstream_misbehaviour_is_invariant_violated`, `test_failures_follow_the_shared_precedence`.

### R14 — Health-data-free failures

- Every failure of this unit is a fresh `StepsRangeFailure`. Its `failure` is the very object in `FAILURES`, its `args` are exactly `(failure,)`, and `vars` of it is exactly `{"failure": failure}`.
- Its `__cause__` and `__context__` are `None`, also when the caller makes the call while handling an exception, inside a generator's `throw`, or inside a context manager's `__exit__`.
- The boundary frame that raises it holds no caller data in its locals: no argument, bound argument, day, summary, body, daily total, sum, or caught exception. No later frame in its traceback does either.

Proposed tests: `test_failures_carry_only_their_name`, `test_failure_traceback_holds_no_input`, `test_caller_exceptions_are_never_chained`.

## Decisions for the Operator

Each item is the drafter's recommendation for the Operator to approve or change.

1. **How this unit reads a day's Steps body.** `derive-daily-steps@1` writes the body but publishes no function to read it.
   - **Recommended (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes):** read it here, strictly, with this unit's own code. Its SHA-256 must match the header. It is parsed strictly, must be one object with the one key `steps` holding an integer, and must re-encode with this unit's own canonical encoder to exactly the same bytes. `summary_contract`'s private helpers are never used, just as Decision 11 refuses unpublished names for classes. The bytes that pass are exactly those `derive-daily-steps@1` writes.
   - The earlier recommendation, kept as history: match the exact bytes `{"steps":n}` directly, with the digest check. It accepts the same bodies; the amendment states the canonical check as a rule all four compose units share.
   - Alternative: ask for a `derive-daily-steps@2` that adds a body reader, and wait for it. One reader beside the writer, but this unit waits for another version of a published unit.
   - Alternative: use `summary_contract`'s private `_load_object` and `_encode`, as the derive units do. Less code, but it relies on names `summary-contract@1` does not publish.
   - Consequence: if `derive-daily-steps` ever changes its body, it gets a new derivation version, and Decision 2 stops this unit from misreading it.

2. **A day built by a derivation version this unit does not read.** Today only `derive-daily-steps@1` exists. A later `derive-daily-steps@2` might change what the body means.
   - **Recommended:** refuse the whole range with `steps-range-derivation-unsupported` when any given day, with or without a value, has a derivation version other than `derive-daily-steps@1`. A new derivation version then needs a new version of this unit before its ranges can be shown, and the Portal can say so.
   - Alternative: refuse only when a day with a value has an unknown version. Days without a value carry only header facts that `range-summary-contract@1` already counts. Slightly fewer refusals, but this unit would still be counting a day it does not understand as part of a Steps range.
   - Alternative: skip such a day, as if it had no value, and count it separately. The range stays visible, but its total silently covers fewer days than `range-summary-contract@1` says have a value, and a new count would be needed.
   - Alternative: read any version's body if it has a `steps` key. A changed meaning would pass unnoticed.

3. **A day with a value whose body is malformed.** `summary-contract@1`'s `build_summary` and `decode_summary` both check the body, so only a defective caller or a hand-built summary can give one.
   - **Recommended:** refuse the whole range with `steps-range-input-invalid`. It is a defect, not a health state, and a total that quietly leaves a day out would look trustworthy.
   - Alternative: skip the day and count it as unusable. The range stays visible, but it needs a count that `range-summary-contract@1` does not have, for a case that only a defect produces.
   - Alternative: a separate failure name, such as `steps-range-body-invalid`. Clearer in a log, but the caller's response is the same as for any other input defect.

4. **Which days add to the total.** `range-summary-contract@1` says a date has a value when its summary is `measured` or `partial`, whatever its publication conditions (its Decision 2).
   - **Recommended:** add every such date's whole body. A `partial` day's body holds only the steps `derive-daily-steps@1` could place safely; crossing, overlapping, and unselected intervals are in no body. These are ADR 0041's "explicitly safe known-Steps contributions". A day kept visible with a publication condition, such as `refresh-failed` or `conflicted`, is the prior trusted result ADR 0030 allows when qualified; its condition is counted, and the range is not `complete`.
   - Alternative: `measured` days only. Each partial day's safe steps would be dropped, which ADR 0041 rules out ("discarding valid days").
   - Alternative: leave out days with a publication condition. During an ordinary refresh, a range would lose days whose results are still the published ones, and the total would no longer match `valued_dates`.
   - Alternative: two totals, one with and one without conditioned days. More to explain; each day's entry carries its publication conditions (Decision 7), so a view can mark the days that carry one.
   - Wording amended at Gate A on 2026-12-01 after the recommendation reviewers' takes: this alternative used to say the per-date totals let a view mark conditioned days, which a date and a number could not do. The recommendation is unchanged; the per-day entries of Decision 7 now carry the conditions.

5. **No value is not zero.** A range can have no date with a value, for example when every day is `missing` or absent.
   - **Recommended:** `total_steps` is `None` then, never 0. A body of `{"steps":0}` is refused, because `derive-daily-steps@1` never writes one: a day with no Steps records is `missing`, not a measured 0 (its R12). So a total of 0 can never appear, and nothing can mistake "no evidence" for "no steps".
   - Alternative: return 0 with an empty list of valued dates. Every reader must remember to check the list first; ADR 0030 forbids presenting absence as a zero.
   - Alternative: accept a `{"steps":0}` body as a contribution of 0. Harmless arithmetically, but it accepts a body the writer cannot produce, so a forged or corrupt summary would pass.
   - Consequence: a measured day with a total of 0 cannot exist under `derive-daily-steps@1`, so no rule is needed for one. If a later derivation version writes one, it is a new version, and Decision 2 applies until this unit reads it.

6. **How large the total can get.** A daily total is at most 2^53 − 1 and a range has at most 366 dates, so a range total can pass 2^53, beyond which a binary64 number is no longer exact.
   - **Recommended:** a Python `int`, with no cap. It is exact at any size. The result is a value in memory, never stored or encoded (`range-summary-contract@1` Decision 12), so nothing here needs a JSON number. A real range is far below 2^53 anyway: 366 days of 100,000 steps is about 37 million.
   - Alternative: refuse a total above 2^53 − 1 with a new failure, so any later JSON or JavaScript consumer gets an exact number. One more failure name for a case no real range reaches.
   - Alternative: decimal text. Always exact, but every reader parses text for no benefit in memory.
   - Consequence: if a later unit exports or sends the total as JSON, that unit must write it as an integer token or as text. That is a residual for it.

7. **Per-day entries in the result.** Summary views "initially render daily points" (scope map, Operator surfaces), and must mark `partial` and qualified days (ADR 0030).
   - **Recommended (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes; the Operator's choice, shared by the four compose units):** `days`, one `StepsDay(local_date, primary_state, evidence_conditions, publication_conditions, steps)` for every given day, in date order, with `steps` `None` when the day has no value. Absent dates get no entry. The Steps body is read in one place only, and a view can draw daily points and mark each day's state and conditions from the result alone.
   - The earlier recommendation, kept as history: `daily_steps`, one `DailySteps(local_date, steps)` for each date with a value. The reviewers found that a date and a number alone cannot show that a point is `partial` or kept with `refresh-failed`, which Decision 4 had claimed it could.
   - Alternative: entries for valued days only, with their state and conditions. Days without a value would have to be read from the counts, with no per-date state.
   - Alternative: the total only, as the scope-map row lists. A view drawing daily points must then read Steps bodies itself, a second reader of the derive unit's layout.
   - Alternative: one entry for every date in the period, absent dates included, with `None` for their state. That repeats `absent_dates`.

8. **The result's counts.** The scope-map row asks for "complete, partial, unresolved, missing, and other coverage and condition counts".
   - **Recommended:** carry `range-summary-contract@1`'s `RangeSummary` unchanged, and add no count. Its `primary_state_counts` count `measured`, `partial`, `unresolved`, `missing`, and every other state by date; `absent_dates` lists dates with no summary; it counts evidence conditions, including `selection-unresolved` and `unallocatable-interval`, and publication conditions; its `coverage` sums record standings; and its `complete` flag is the only completeness claim. The number of dates that added to the total is the length of `valued_dates`. The row's word "complete" maps to the `measured` count and the `complete` flag, and the proposed row wording below says so.
   - Alternative: copy the counts into this unit's own fields. Two copies of the same facts that could drift.
   - Alternative: add Steps-specific counts, such as unresolved records by cause. The daily body does not hold causes (`derive-daily-steps@1` Decision 10), so this unit cannot compute them.
   - Gaps, flagged rather than filled: coverage counts record-to-date attributions, so a crossing interval counts once per date it touches (`range-summary-contract@1` Decision 10; `derive-daily-steps@1` Decision 1). And the conditions alone do not say whether a day's unresolved records cross midnight or overlap; record detail does.

9. **What the caller passes.**
   - **Recommended:** a `RangePeriod` from a `range-summary-contract@1` builder and the days as `RangeDay`s, exactly what `summarize_range` takes. This unit passes them on, so the period, order, gap, and condition rules are written once. The caller is expected to be `portal-state-presentation`, through `operational-store@9`'s presentation reads.
   - Alternative: the caller passes a `RangeSummary` it already computed, plus the days. Saves one call, but a caller could pair a summary with days it was not built from.
   - Alternative: the caller passes today and a period request, and this unit builds the period. That repeats the builder choice the presentation units already make.

10. **Failure names.**
    - **Recommended:** three names, the same three in all four compose units (aligned across the four units). `steps-range-input-invalid`, an invariant refusal: the input could not be composed. That covers a type fault, anything `range-summary-contract@1` refuses, including a period, and a malformed body. Because `range-summary-contract@1` turns its own unexpected errors into `range-input-invalid`, this name can also hide a defect in that dependency. `steps-range-derivation-unsupported`, a refusal, for Decision 2. `steps-range-invariant-violated`, an invariant refusal: an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency. None carries a date, a total, or an identity. The `<prefix>-input-invalid` and `<prefix>-invariant-violated` names match the derive units, but the mapping deliberately differs: there an unexpected exception after the checks is input-invalid. The meanings were narrowed in wording, not behaviour, amended at Gate A on 2026-12-01 after the recommendation reviewers' takes.
    - The draft's first recommendation, replaced in that alignment: a fourth name, `steps-range-period-invalid`, a refusal, for a period `range-summary-contract@1` refuses. A period reaches this unit only after a `range-summary-contract@1` builder accepted it, and the builder already gives the Portal `range-period-invalid` for the Operator's bad request. A period refused here can only come from a defective caller, so it is an input fault.
    - Alternative: pass `range-summary-contract@1`'s failures through unchanged. Its failures carry only their names too, but the caller would handle two exception types from one call, as `derive-daily-steps@1` Decision 13 avoided.
    - Alternative: drop `steps-range-invariant-violated` and call every unexpected failure input-invalid. A defect in this unit or its dependency would look like a caller fault.

11. **A direct dependency on `summary-contract@1`.**
    - **Recommended:** declare it. R4's exact-type checks need `summary_contract`'s classes: `HealthSummary`, `SummaryHeader`, `Coverage`, `DataWatermark`, and `DeliveryPosition`, and R10 needs `PUBLICATION_CONDITIONS`. `range_summary_contract` publishes none of the classes. Every derive unit that imports `summary_contract` declares it, and the scope-map row lists it.
    - Alternative: reach those classes through `range_summary_contract`'s or `derive_daily_steps`'s internal names. No new dependency line, but this unit would rely on names neither unit publishes.
    - Alternative: check only `RangeDay` and `RangePeriod` exactly, and leave the summary's insides to `summarize_range`. A caller's subclass inside a header could then run code, or raise a `BaseException`, after the boundary's first phase.

12. **The result's printed form.** A logged or printed `StepsRange` would otherwise show step totals, dates, and condition names, including the dates inside its `RangeSummary`.
    - **Recommended (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes):** the `repr` of every class this unit defines shows only its class name, the composition version, the measure, the record type, and counts; never a date, instant, step total, record identity, or condition text. `StepsRange`'s shows the counts of dates in the period, given days, days with a value, and absent dates. `StepsDay`'s shows only its class name. The promise covers this unit's own classes; `RangeSummary`'s own `repr` is a residual. This goes further than `summary-contract@1`, which hides only body bytes. The fields themselves are unchanged.
    - The earlier recommendations, kept as history: first, hide only `total_steps` and `daily_steps`; then, in the pre-Gate A alignment, hide dates and totals but say nothing of condition text, which the new per-day entries carry.
    - Alternative: the default `repr`. Easier to debug, but a log line could carry health values and dates.
    - Consequence: the `RangeSummary` object itself, printed on its own, still shows its dates; its `repr` belongs to `range-summary-contract@1` (Residuals).

## Proposed scope-map change

Applied with the Operator's approval on 2026-12-01.

The dependencies cell lists `summary-contract` (Decision 11). In the `compose-steps-range` row, the outputs cell reads: "Exact integer sum of the safe known Steps in the bodies of the measured and partial dates, with no total when no date has a value, and one entry per given day with its primary state, evidence and publication conditions, and step total when it has a value, beside the unchanged range-summary-contract result: absent dates, counts of dates by every primary state, evidence condition, and publication condition, summed coverage, and its complete flag; no mean, projection, or rounding."

The inputs cell is unchanged. The contract test requires the row's dependencies to equal the contract's.

## Ground rules

- **Data.** Python only, standard library plus the published `range_summary_contract`, `derive_daily_steps`, and `summary_contract`. All identities, dates, times, and step counts are synthetic. No store is opened.
- **Summaries.** Ordinary days are built through the published `derive_daily_steps.derive_daily_steps` from synthetic Steps revisions, which `interpret_steps.PROCESSOR` builds. Edge bodies, such as daily totals of 2^53 − 1, another derivation version, and malformed bodies, are built through `summary_contract.build_summary`. Some days pass through `summary_contract.decode_summary`, as a store read would.
- **Model.** The suite computes each expected `StepsRange` from the fixture's own facts, never from the unit's output, and compares it field by field, including value types.
- **Markers.** Distinctive step totals, dates, identities, and condition names show that no failure or `repr` carries them.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - the published code, contracts, and packs of `range-summary-contract@1`, `derive-daily-steps@1`, `summary-contract@1`, and `interpret-steps@1`, which their own bindings freeze;
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_compose_steps_range_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_compose_steps_range_1.py`: 49 tests, one per proposed name in R1–R14, grouped by requirement, in this spec's order;
- the runner `tests/acceptance/run_compose_steps_range_1.sh`, which runs only this suite;
- no fixture files. The suite builds every input itself. It reads the `UTC` zone of the packaged `tzdata` for one refused watermark time. It also parses the unit's own source file, `src/activity_tracker_portal/compose_steps_range.py`, for the static check below. That file is the implementation, so it stays unbound;
- the Interface stub `src/activity_tracker_portal/compose_steps_range.py`:
  - the real constants, with `MEASURE`, `RECORD_TYPE`, and the supported derivation version read from `derive_daily_steps`;
  - the real frozen dataclasses `StepsRange` and `StepsDay`, with the Interface's fields in its order and the R12 representations: `StepsDay()`, and `StepsRange(composition_version=..., measure=..., record_type=..., date_count=..., given_days=..., valued_days=..., absent_dates=...)` with the four counts;
  - the real `StepsRangeFailure`, which keeps its name as `failure`, as `SummaryContractFailure` does;
  - the private refusal `_Refusal`, a plain `Exception` subclass;
  - `compose_steps_range(*, period, days)`, raising `NotImplementedError("compose-steps-range@1")`.

**RED, against the stub.**
- 8 tests pass, because they read only the contract, the effects declaration, the scope map, and the constants, or build `StepsRange` and `StepsDay` directly: the three R1 tests, the two R3 tests, `test_values_are_frozen`, `test_steps_range_fields_are_exact`, and `test_reprs_carry_no_dates_or_health_values`.
- The other 41 fail, with 1,027 failing entries, counting subtests. Every one is an error whose cause is the stub's `NotImplementedError("compose-steps-range@1")`; none is an assertion failure. That includes the refusal tests, which expect a `StepsRangeFailure`, `test_process_control_propagates`, which catches only the control exception it expects, and the cross-process tests, which run the scenario in the test process first.
- `tests/unit`, `tests/governance`, and the bound runners of `range-summary-contract@1`, `derive-daily-steps@1`, and `summary-contract@1` still pass.

**How the suite checks results.** Every composed result is compared field by field with a model written in the suite, including value types. The model works from each fixture's own facts: its date, the state, evidence conditions, coverage, processor and derivation versions, and step total it asked for, and the publication conditions the test attaches. It computes the `RangeSummary` of `range-summary-contract@1` R10–R13, one entry per given day, and the total, and never reads the unit's output. Seeded generated ranges of 7 to 90 dates mix every primary state, condition, publication condition, three processor versions, absent dates, decoded days, derived days, and daily totals up to 2^53 − 1.

**Fixtures.**
- Derived days come from the published `derive_daily_steps.derive_daily_steps`, from Steps revisions that the published `interpret` writes with `interpret_steps.PROCESSOR`. Ten kinds cover measured, partial with a failed record, a crossing interval, or an overlap, missing, unresolved by two unselected origins, quarantined, Policy-Pending, failed, and a Source Conflict. Each checks that the derivation gave it the planned state, conditions, coverage, and body `{"steps":n}`.
- Other days come from `summary_contract.build_summary`, with bodies the suite encodes. Each checks its state and conditions against the published unit. Some days pass through `decode_summary`.
- Bodies `build_summary` refuses, other digests, and header changes are put in place with `dataclasses.replace`. A body change also updates `body_sha256`, unless the test is about the digest, so each case has exactly one fault.

**Refinements the tests pin beyond the approved text.** These are the drafter's choices, for the approver to confirm or escalate. No test needed a change to approved semantics.
- **The private refusal** (*settles*): it is `_Refusal`, as in the derive units. R13's forged and poisoned cases raise it by that name. They build it, or a subclass of it, without running any of the implementation's Python code:
  - how an object is built depends on what it is, not on its ancestry. The implementation's private classes, and synthetic subclasses of them, come from the first C-level `__new__` in their own MRO, even when they also derive from a documented exception such as `StepsRangeFailure`. So no Python-level `__new__` or `__init__` of the implementation is called. Only documented published classes are built with their documented constructors;
  - `args` is written, and read back for the type check, through the base descriptor (`BaseException.args.__set__` and `__get__`), never through the class's own `args`;
  - creating a recording or poisoned subclass of the private refusal, and poisoning it, happens inside the same guarded per-sub-case skip. So a private refusal that refuses subclassing skips only those sub-cases, with a reason;
  - `args` is set through `BaseException.args`;
  - each forged or recording exception is built and type-checked before it is handed to the iterable or stand-in. Every `summarize_range` stand-in that raises prepares its one object in advance, and records each object it raises. After the call the suite requires that very object, and nothing else, to have been raised, so an error while building it cannot count as the refusal under test;
  - if a forged object still cannot be built, that sub-case is skipped with a visible reason; it is never counted as a pass. None is skipped with the reference or the controls.

  These private refusals all pass with no skips: a two-argument `__init__`, a two-argument `__new__`, an `OSError` base, a `StepsRangeFailure` base with a two-argument constructor, and an `args` property of its own. Refusals that refuse subclassing, or that are exception groups, pass with visible skips of exactly the sub-cases they cannot support.
- **Phase 1 is finished before `summarize_range`** (*settles*): for every phase-1 fault, `summarize_range` is never called. That makes R13's first precedence step observable, although both steps give `steps-range-input-invalid`.
- **What `summarize_range` receives** (*settles*): one call, through the module, with exactly the keywords `measure`, `record_type`, `period`, and `days`. `period` is the caller's object. `days` is a tuple of new `RangeDay`s, each holding the very summary given. A list or tuple of conditions is copied as it is, without removing repeats or sorting; a set or frozenset is copied in its iteration order. The suite compares each received tuple with `tuple(original)`, in the same process, for a list with repeats, a tuple, and a set and a frozenset of three names each.
- **`RangeSummary` unchanged** (*settles*): `range_summary` is the very object `summarize_range` returned, also when a stand-in returns an equal copy.
- **Exceptions are not inspected** (*settles*, at Gate B):
  - beyond an exact type check, the unit uses nothing of a caller's exception, raised while `days` is read, or of an exception `summarize_range` raises;
  - the suite raises subclasses of `ValueError`, `StepsRangeFailure`, `_Refusal`, `RangeSummaryFailure`, and a direct `BaseException` subclass. Each records any call of one of `__str__`, `__repr__`, `__getattribute__`, `__eq__`, `__hash__`, an `args` property, and a `__class__` property while the unit runs: 70 cases, in both phases;
  - none may be called, and each failure keeps R14's hygiene. An `isinstance` test against another class counts as use, because it reads `__class__`;
  - the exact type is covered too. In R5, an exactly typed `RangeSummaryFailure` carries a payload whose `__str__`, `__repr__`, `__eq__`, `__hash__`, and `__getattribute__` record any call. The payload is given once as the failure name and once in `args`. The record must stay empty, and the result is `steps-range-input-invalid`. Rendering or comparing the refusal inside the exact-type branch fails.
- **Upstream misbehaviour** (*settles*): R13's "another exception from `summarize_range`" includes a `StepsRangeFailure` or `_Refusal` it raises, with any name, and a `SummaryContractFailure`, `KeyError`, `TypeError`, or `ValueError`. Each is `steps-range-invariant-violated`, as are the results `None`, a `dict`, a tuple, a namespace, and a `RangeSummary` subclass. An exactly typed `RangeSummaryFailure` is `steps-range-input-invalid`, whatever it contains. That covers both of its names, another name, a marker, a failure name of this unit, `args` and `failure` replaced, empty `args`, no `failure` attribute, and both together.
- **Published refusals** (*settles*, at Gate B, round 3, tightened in rounds 4 and 5):
  - every `RangeSummaryFailure` the suite builds, and every synthetic subclass of it, is built only through its documented constructor, with a documented name from `range_summary_contract.FAILURES`. No other object, recording or hostile, ever reaches a constructor. Any other content, including a payload, goes in afterwards through the base `args` descriptor;
  - assigning or deleting `failure` is optional and attempted directly, whether the attribute lives in `__dict__`, a slot, or a property. Each optional step and its follow-up check run under one guard. After a deletion, that check requires `hasattr(refusal, "failure")` to be false;
  - inside the guard, `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`, and their subclasses, propagate. Any other `BaseException` skips only that sub-case, with a visible reason. That includes a validating setter's `ValueError`, a direct `BaseException` subclass, a non-control `BaseExceptionGroup`, and a getter that raises `KeyError`, `IndexError`, or `ValueError` after deletion;
  - the cases that use only `args` run unconditionally for every compatible dependency: other names, empty `args`, disguised `args`, and the recording payload in `args`;
  - a recording subclass gets its `args` hook only after it is built, so a constructor that assigns `args` still works.
- **Unexpected exceptions in this unit's own code** (*settles*, after the implementer's review):
  - while the unit composes a valid range, `hashlib.sha256`, which R7 names, is replaced on the `hashlib` module by a function that raises, but only for calls whose immediate caller is a frame of this unit's module. Every other caller gets the real digest, including the dependencies, for example a `RangeDay` that computes one while it is built. The summaries are built first. A stand-in runs the real `summarize_range` with the real `hashlib.sha256` restored and returns its genuine result;
  - the suite tracks whether the fault actually fired. If it fired, the call must give the clean failure below; a normal result fails the test, even one equal to the expected result. That catches a unit that swallows the fault and trusts the header. If it never fired, because the unit bound the digest at import, the call must give the ordinary result;
  - the suite replaces no dependency class or constructor anywhere. Its only replacements are the `summarize_range` function and `hashlib.sha256`;
  - the probe is conditional, so it fixes no internal layout. A unit that never calls the replaced function, for example because it bound the digest at import, must compose the range normally;
  - a unit that does call it must give `steps-range-invariant-violated`, with R14's hygiene, for a `ValueError`, a `TypeError`, a forged `StepsRangeFailure`, a direct `BaseException` subclass, a `BaseExceptionGroup`, an `ExceptionGroup`, and groups holding `KeyboardInterrupt` or `SystemExit`. `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`, and a subclass of each, must propagate as the very object raised;
  - each case is checked normally, inside handlers, inside a generator's `throw`, and inside a context manager's `__exit__`;
  - not pinned: a `_Refusal` raised from inside a standard-library call. Requiring it to be invariant-violated would force the unit to wrap every such call.
- **Process control** (*settles*): `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`, and a subclass of each, propagate as the very object raised, from the caller's `iter` and `next` and from `summarize_range`, normally and inside a handler. A `BaseExceptionGroup` holding `KeyboardInterrupt` or `SystemExit` is not process control.
- **`days`** (*settles*):
  - accepted: a list, tuple, iterator, generator, `dict` values view, deque, a set or frozenset of one day, and a caller iterable, which is opened exactly once. Empty ones give an all-absent range with no total;
  - refused without iterating: `""`, a `str`, `b""`, `bytes`, empty and non-empty `bytearray`, `{}`, a non-empty `dict`, an `OrderedDict`, a `MappingProxyType`, a `collections.abc.Mapping` that is not a `dict`, subclasses of `dict`, `str`, and `bytes` whose `__iter__` records its call, `None`, a bare `RangeDay`, `5`, `5.0`, and `object()`;
  - a `StopIteration` from the caller's `__next__` ends the iteration, by the iterator protocol. From `__iter__` it is `steps-range-input-invalid`.
- **Exact types** (*settles*): 140 single faults, each `steps-range-input-invalid` before `summarize_range` is called. Beyond R4's text, they include:
  - publication conditions given as an iterator, a `dict`, a keys view, or a deque;
  - `bool`, `float`, text, and `int` subclasses for every `int` field;
  - `bytearray`, `memoryview`, text, and `bytes` subclasses for the byte fields;
  - lists, frozensets, and `tuple` subclasses for the tuple fields, and `bytes` or `str` subclass elements;
  - duck-typed and subclassed records.
- **Watermark times** (*settles*): refused are a naive time, a `date`, text, a `datetime` subclass, `timezone(timedelta(0), "UTC")`, another offset, `ZoneInfo("UTC")`, and a caller's `tzinfo`. `timezone(timedelta(0))` is accepted, because CPython returns `timezone.utc` itself for it. This corrects an example in the draft of this section, which listed it as refused. The identity rule of R4 is unchanged.
- **Caller hooks** (*settles*): subclasses of `str`, `int`, `bytes`, `date`, `datetime`, and `tuple` are placed in 34 fields: the period's three, a publication condition and the condition collection, every header field, the coverage counts, the watermark, and a position. Each has one of `__eq__`, `__hash__`, `__len__`, `__bool__`, and `__lt__` raising a `ValueError` or a direct `BaseException` subclass, which gives 340 cases. The seven record classes are each subclassed with a raising `__getattribute__` and built without `__init__`. In every case no hook runs, and `summarize_range` is not called.
- **Reading a body** (*settles*): exactly `{"steps":`, 1 to 16 ASCII digits with no leading zero, and `}` pass, up to `DAILY_STEPS_MAX`.
  - 67 other spellings are refused: spaces, a BOM, UTF-16, trailing newline or NUL, leading zeros, signs, `-0`, fractions, exponents, text, `true`, `null`, arrays, nested objects, duplicate and extra keys, an escaped key, `{}`, non-objects, invalid UTF-8, truncation, `0x5`, `5_000`, `NaN`, `Infinity`, fullwidth, Arabic-Indic, and superscript digits, comments, a trailing comma, and numbers of 5,000 and 100,000 digits;
  - these bodies pass `build_summary` and `decode_summary` but are refused here: `{"steps":1.5}`, `{"steps":1e+21}`, `{"steps":"5"}`, `{"steps":true}`, `{"steps":-5}`, `{"count":5}`, `{"steps":5,"x":1}`, `{"steps":[5]}`, `{}`, `{"steps":null}`, `{"steps":0}`, and `{"steps":9007199254740992}`;
  - a fault a JSON parser or `int()` would raise on is `steps-range-input-invalid`, never `steps-range-invariant-violated`.
- **Bounds:** 1, 2, 9, 10, 99, 100,000, 10^15, 10^15 + 1, 2^53 − 2, and 2^53 − 1 are read. 0, 2^53, 2^53 + 1, 10^16 − 1, 10^16, a 20-digit number, and a 4,301-digit number are refused.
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
- **Digest** (*settles*): compared as exact lower-case hex text. Upper case, a trailing space, a short or empty digest, `None`, a SHA-1 digest, and another body's digest are refused, as are a missing or empty body under a valued state.
- **A day without a value** (*settles*): for each of the five states without a value, refused are a body with its digest, a body alone, a digest alone, an empty body, the digest of an empty body, and an empty digest.
- **Entries:** `local_date`, `primary_state`, and `evidence_conditions` equal the header's (*settles*: equal, not necessarily the same objects). Publication conditions are given with repeats, in reverse order, and as sets, and come back once each, in `PUBLICATION_CONDITIONS` order.
- **The largest total:** a calendar-year 2028 range of 366 days of 2^53 − 1 gives 3,296,634,927,235,202,706 as an `int`. A range of 2^53 − 1 followed by 365 ones gives 2^53 + 364, where binary64 addition in date order stays at 2^53.
- **The call and the fields** (*settles*, at Gate B):
  - a positional argument, a missing `period` or `days`, no arguments, and an extra keyword are each a `TypeError`, not a `StepsRangeFailure`;
  - every field of `StepsRange` and `StepsDay` is required: no default and no default factory. The fields are in the Interface's order.
- **Representations** (*settles*):
  - `StepsDay`'s `repr` and `str` are its class name and punctuation only;
  - `StepsRange`'s starts with `StepsRange`, shows the composition version, `daily-steps`, and `steps`, and with those removed its only digit runs are the four counts, in R12's order. It shows no state, condition, `datetime`, `RangeSummary`, or `RangePeriod`. The suite does not pin its field labels;
  - for each of the three names, a `StepsRangeFailure`'s `str` is exactly the name, and its `repr` starts with `StepsRangeFailure`, then shows the name, with only punctuation around it.
- **Failures** (*settles*):
  - the shared helper `in_contexts` runs a check in five contexts: a plain call; while the caller handles a `ValueError` carrying markers; while it handles a `JSONDecodeError` whose document carries a marker; inside a generator's `throw`; and inside a context manager's `__exit__`;
  - R14 checks 22 failures among marker days, covering all three names:
    - `test_failure_traceback_holds_no_input` checks each in a plain call and while the caller handles a `ValueError`, a `JSONDecodeError`, or a `RangeSummaryFailure`;
    - `test_caller_exceptions_are_never_chained` checks each through `in_contexts`, and then, while the caller handles an `ExceptionGroup` raised `from` another exception, checks only the cause and context;
    - every other check covers the failure's name, arguments, attributes, cause, context, text, and traceback locals;
  - these R13 cases also run through `in_contexts`, with those full checks:
    - R13's caller-raised, forged, poisoned, and exotic exceptions in both phases;
    - its own-code probes, the upstream stand-ins that return a wrong value, and the hostile records;
    - the internal refusals;
  - these run once, in a plain call, with the full checks:
    - the recording probes, the 340 hostile-value placements, and the upstream stand-ins that raise;
    - R5's translated refusals and R6's unsupported versions;
    - R7's digest, bound, no-value-body, and parser-fault cases, and R9's zero body;
  - these run once with the name, type, and chaining checks only, without the walker:
    - the long case lists: R4's type faults and bare values, R5's range faults, R7's other spellings, and the precedence pairs;
  - R14 still applies to every failure; only the matrix is representative;
  - each failure is a new object on every call, never the object a stand-in raised. For every failure name, the failures of two separate calls are distinct objects; a unit that caches one failure per name fails;
  - markers sit in dates, step totals, record identities, an installation identity, a processor and a derivation version, condition text, and a long body.

  "Holds" means what the walker of `duplicate-observation-contract@1` can reach, which the suite reuses unchanged. The suite does not count shared vocabulary as input: version, measure, state, condition, period-kind, and failure names, and empty or one-character singletons.
- **The purity test** follows `derive-daily-steps@1`'s:
  - a subprocess with an audit hook;
  - direct wrappers for `os.stat`, `os.lstat`, `os.fstat`, and `os.access`, with a reentrancy flag;
  - file-system activity and environment reads allowed only while `_find_and_load` or `_load` in `<frozen importlib._bootstrap>` is on the stack;
  - only a loader `.pyc` may be written;
  - clock guards that record each read before raising;
  - `os.environ` and `os.environb` both guarded. Since Gate B, they are guarded before the unit is imported, so a name the unit binds at import, such as `from os import environb`, is the guarded mapping. A read counts only during the guarded calls, and not while a module is being imported. Whole-mapping reads count too: `copy`, `keys`, `values`, `items`, iteration, `len`, `in`, `==`, `dict(...)`, and `{**m}`;
  - any log record or stderr output flagged.

  These are the derive suite's guards, except that the environment guards are installed earlier. It preloads the three dependencies, `interpret_steps`, `interpret_source_projection`, and `unittest.mock`, and builds every summary before the guarded calls. It runs the 12-call scenario twice and checks both runs: five results, refusals with all three names, and two `summarize_range` stand-ins. The scenario's publication conditions are sets, so the cross-process test also varies their order.
- **Timing:** no test asserts a duration. Subprocesses have a 600 s timeout only so a hung run ends.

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

## Gate B round 1 resolutions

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

## Gate B round 2 resolutions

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

## Gate B round 3 resolutions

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

## Gate B round 4 resolutions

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

## Gate B round 5 resolutions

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

## Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read such as `date.today()` cannot be intercepted;
- no input held in a raising frame through an itertools iterator or another C-level object the suite's walker cannot open;
- the digit cap is applied before `int()` conversion: R7 requires a run of more than 16 digits to be refused before any conversion to an `int`. The suite proves only that such runs are refused, as `steps-range-input-invalid`, at 17, 20, 4,301, 5,000, and 100,000 digits;
- no private name of another package module reached dynamically, through a computed name, `sys.modules`, a module's `__spec__`, or an object that a public function returns. The suite's static check sees only literal names in this unit's own source. The approver accepted this at Gate B, round 2;
- the static check says nothing, and leaves to implementation review:
  - **uncertain names:** any name with a binding anywhere in the file that is not the same certain module, `importlib`, `builtins`, `import_module`, or `__import__`. That includes names rebound in another scope, through `nonlocal` or `global`, conditionally, or in a class body;
  - **non-literal arguments:**
    - a dynamic import whose call has a `*` or `**` unpack, or whose name, `package`, `fromlist`, `level`, or `globals` anchor is not a fully literal shape. That includes `__import__(..., globals(), ..., level)`, an anchor overlaid by `**`, and a scalar `fromlist`;
    - `getattr`-family calls or namespace subscripts whose name or key is not a literal;
  - **star imports;**
  - **`exec` or `eval`;**
- forged private-refusal sub-cases that cannot be built without the implementation's own allocator, or whose recording or poisoned subclass cannot be created, are skipped, visibly, and their coverage is then reviewed by hand. None is skipped with the reference or the passing controls listed without skips;
- an unreached digest hook: a unit that calls no replaceable digest function is not probed for unexpected own-code exceptions, and a `_Refusal` raised from inside a standard-library call is not pinned;
- the module opens no store and reads only the body bytes and header fields R6 and R7 name;
- summaries are trusted as `build_summary` or `decode_summary` returned them, as in `range-summary-contract@1` Decision 8. This unit checks the body against the header's digest and its canonical form, but a hand-built summary whose header and body agree with each other but not with its evidence is not caught. A matching digest proves only that the body and header agree.

Flags for the Operator and other units:
- **Upgrades.** A `derive-daily-steps@2` summary makes every Steps range that contains one refuse with `steps-range-derivation-unsupported` until a `compose-steps-range@2` that reads it is published. That version must keep reading `derive-daily-steps@1` days, because a prior result kept with `conflicted` may come from `@1`.
- **Who calls this unit.** `portal-state-presentation`, through `operational-store@9`'s reads. `refresh-summary-state` never calls a compose unit, and ranges are composed at query time (ADR 0023). Daily summaries for a range reach the caller through `operational-store@9`'s presentation reads.
- **Measured zero.** Steps has no measured zero (`derive-daily-steps@1` R12), so this unit refuses a zero body (R9). Presentation should not expect a zero total.
- **Exporting a total.** A total above 2^53 − 1 cannot be written as an exact JSON number. Any later unit that exports or sends one must write it as an integer token or as text (Decision 6).
- **Shared shape across the compose units.** The result shape (`composition_version`, the `RangeSummary` unchanged, one entry per given day, then the measure's aggregate), the two-phase boundary, the three failure names, their mapping and precedence, the version constant, the contract inputs, the input rules, the body checks, the printed forms, and the direct `summary-contract` dependency are shared by the four compose units, as aligned before Gate A and amended at Gate A on 2026-12-01.
- **`RangeSummary`'s own `repr`.** It shows the period's dates and the valued and absent dates. This unit's `repr`s do not include it (R12), but a caller printing `range_summary` directly still sees them. Hiding them would need a `range-summary-contract` change.

Left to other units:
- periods, input checks, counts, coverage, and `complete`: `range-summary-contract@1`;
- the daily Steps derivation and its body: `derive-daily-steps@1`;
- reading daily summaries for a range and attaching publication conditions: `operational-store@9` and the units that use its presentation reads;
- which zone makes a date "today", the default range, and how totals, gaps, states, and conditions are drawn: `render-portal-view` and `portal-state-presentation`.
