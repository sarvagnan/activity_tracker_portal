# Draft acceptance pack — `compose-sleep-range@1`

**Status:** Draft approved by the Operator on 2026-12-01, including every decision below as recommended (Decision 2: colliding dates are all withheld); the executable pack adds the refinements its tests pin down. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6.2 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `compose-sleep-range` Governed Scope contract, version 1, in `governance/scopes/compose-sleep-range.1.json`. It is a leaf. It depends on the published `range-summary-contract@1`, `derive-sleep-summary@1`, and `summary-contract@1` (Decision 12). `portal-state-presentation` depends on it.

## What this unit does

A Sleep range view shows several wake dates together: a week, a month, the last 30 dates. ADR 0041 says "Sleep ranges retain known asleep, awake or out-of-bed, and unclassified durations plus session and coverage counts without a sleep score". The scope-map row adds "without double-counting session time".

`range-summary-contract@1` already does the shared part: it checks the period and the daily summaries, lists the dates with a usable value and the dates with no summary, and counts states, conditions, and coverage. It never reads a body, and leaves each measure's figures to its compose unit (its Decision 1). `derive-sleep-summary@1` already writes each wake date's figures into the summary body, as exact nanoseconds, and makes a session that overlaps a session of another wake date unresolved on both dates, so a range never counts that time twice (its Decision 9).

This unit is one pure function. It:
1. checks the caller's input in two phases (R14) and hands the days to `summarize_range`, whose `RangeSummary` it carries unchanged (R5);
2. refuses the whole range if any day was built by a derivation version it does not read, before it reads any body (R6);
3. reads the body of every date with a usable value, strictly (R7);
4. withholds from the sums every date whose sessions overlap or repeat a session of another date in the range (R9);
5. keeps each remaining date's figures, sums them exactly (R10), and sets `complete` (R11).

Worked example. A `last-7-dates` period ends 2026-11-28. Three days are given:
- 2026-11-24, `measured`: one session of 8 hours, 7 hours asleep, 30 minutes awake, and 30 minutes with no stage;
- 2026-11-25, `partial`: one contributing session of 6 hours, all asleep, and one quarantined session;
- 2026-11-26, `missing`.

The four other dates are absent. The result carries the `RangeSummary` (2 valued dates, 4 absent, one `missing`, not complete), keeps the figures of the two valued dates, one entry each, and withholds none. Its total is 2 sessions, 13 hours asleep, 30 minutes awake, 30 minutes unclassified, and 14 hours covered, each as exact nanoseconds. `complete` is false. The quarantined session adds nothing to the sums. It is counted in the `RangeSummary`'s coverage.

## What it does not do

- It does not define periods, check them, or count states, conditions, or coverage. `range-summary-contract@1` does, and this unit calls it.
- It does not attribute sessions to dates, classify stages, union overlaps, or decide standings. `derive-sleep-summary@1` did that when it built each day.
- It does not average, score, or judge. No mean per night, no sleep score, no target (ADR 0041; Decision 4).
- It does not round. Durations stay whole nanoseconds; turning them into hours and minutes is presentation (Decision 3).
- It reads no clock, store, or file, stores nothing, and has no encoder or decoder of its own result (`range-summary-contract@1` Decision 12).
- It does not decide when a publication condition applies, or refresh anything.

## Interface

The module `activity_tracker_portal.compose_sleep_range` provides three frozen dataclasses, one function, one exception, and constants. It reads no clock, store, file, or network. It imports only the standard library, `range_summary_contract`, `derive_sleep_summary`, and `summary_contract`.

**Constants.**
- `COMPOSITION_VERSION = "compose-sleep-range@1"`.
- `MEASURE = "sleep-summary"` and `RECORD_TYPE = "sleep-session"`, the pair `derive_sleep_summary` publishes.
- `SUPPORTED_DERIVATION_VERSIONS = ("derive-sleep-summary@1",)` (Decision 9).
- `STAGE_CODES = (0, 1, 2, 3, 4, 5, 6, 7)`.
- `ASLEEP_CODES`, `AWAKE_CODES`, and `UNCLASSIFIED_CODES`: re-exported from `derive_sleep_summary`, the very same objects.
- `FAILURES = ("sleep-range-input-invalid", "sleep-range-derivation-unsupported", "sleep-range-invariant-violated")`.

**Values.** Each has exactly these fields, in this order.
- `SleepFigures`, the figures of one day's body `totals` or of a range total:
  - `session_count` and `overlapping_session_count`: `int`s;
  - `covered_ns`, `asleep_ns`, `awake_ns`, `unclassified_ns`, `unstaged_ns`, `mixed_stage_ns`, and `overlap_ns`: `int` nanoseconds;
  - `stage_ns`: a tuple of `(code, nanoseconds)` pairs of `int`s, one per code of `STAGE_CODES`, in that order, 0 where the body lists no time.
- `SleepDayFigures(local_date, figures)`: one summed date and its `SleepFigures`, decoded from its body, so presentation never parses a body.
- `SleepRange`:
  - `composition_version`: `COMPOSITION_VERSION`;
  - `range_summary`: the `RangeSummary` that `range_summary_contract.summarize_range` returned for the same period and days, unchanged;
  - `summed_days`: one `SleepDayFigures` per valued date whose body is summed, ascending by date;
  - `withheld_dates`: the valued dates withheld under R9, ascending;
  - `total`: the `SleepFigures` summed over `summed_days`, or `None` when `summed_days` is empty;
  - `complete`: a `bool`.

**Representations.** No value of this unit, or part of one, shows a date, instant, or health figure in its `repr`. `SleepRange`'s `repr` shows only its composition version, measure, record type, date count, and the numbers of summed and withheld days; it does not render `range_summary`. `SleepFigures` and `SleepDayFigures` show only their class name.

**Operations.**
- `compose_sleep_range(*, period, days) -> SleepRange`. `period` is a `range_summary_contract.RangePeriod`. `days` is any iterable of `range_summary_contract.RangeDay` other than a string or bytes.
- `SleepRangeFailure(failure)`: its `args` are exactly `(failure,)`, and it keeps the name as `failure`.

**How it uses its dependencies.**
- It calls `range_summary_contract.summarize_range(measure=MEASURE, record_type=RECORD_TYPE, period=..., days=...)` once, through its module, with the checked days of R14. The measure and record type are fixed; the caller does not pass them.
- It reads each valued date's `summary.body_bytes` as the `derive-sleep-summary@1` body layout. That unit publishes no decoder, so this unit reads the layout itself (Decision 7). The layout is:

```json
{
  "sessions": [
    {
      "record_id": "41",
      "start_time": "2026-11-27T22:41:05.250Z",
      "end_time": "2026-11-28T06:30:00Z",
      "duration_ns": "28134750000000",
      "asleep_ns": "25200000000000",
      "awake_ns": "1800000000000",
      "unclassified_ns": "1134750000000",
      "unstaged_ns": "1134750000000",
      "mixed_stage_ns": "0",
      "stage_ns": {"1": "1800000000000", "4": "16200000000000", "5": "5400000000000", "6": "3600000000000"}
    }
  ],
  "totals": {
    "session_count": 1,
    "overlapping_session_count": 0,
    "covered_ns": "28134750000000",
    "overlap_ns": "0",
    "asleep_ns": "25200000000000",
    "awake_ns": "1800000000000",
    "unclassified_ns": "1134750000000",
    "unstaged_ns": "1134750000000",
    "mixed_stage_ns": "0",
    "stage_ns": {"1": "1800000000000", "4": "16200000000000", "5": "5400000000000", "6": "3600000000000"}
  }
}
```

- It uses `summary_contract`'s types to check each summary's exact shape (R14) and its canonical JSON rules to read the body (R7).

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `leaf`, and version 1. It depends on `range-summary-contract`, `derive-sleep-summary`, and `summary-contract`, each at version 1, and nothing else (Decision 12). Its named failures are `sleep-range-input-invalid`, an invariant refusal; `sleep-range-derivation-unsupported`, a refusal; and `sleep-range-invariant-violated`, an invariant refusal (Decision 13). It has no observable effects, and its effects declaration is empty. It does not contradict the scope-map row.

Proposed tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_is_empty`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Pure and deterministic

- The operation reads only its arguments. It reads no clock, store, file, network, environment, or host timezone database, writes nothing, and logs nothing.
- The same arguments give equal results, whatever the process, `TZ`, locale, or hash seed.
- It does not change its input, and reads `days` once.
- All three dataclasses are frozen.

Proposed tests: `test_same_input_gives_equal_results`, `test_result_ignores_host_timezone_locale_and_hash_seed`, `test_composition_reads_no_clock_or_io`, `test_input_is_not_mutated`, `test_days_are_read_once`, `test_values_are_frozen`.

### R3 — Constants

- The constants hold exactly the values in the Interface, in that order.
- `MEASURE`, `RECORD_TYPE`, and the first of `SUPPORTED_DERIVATION_VERSIONS` equal `derive_sleep_summary`'s `MEASURE`, `RECORD_TYPE`, and `DERIVATION_VERSION`. The three code tuples are `derive_sleep_summary`'s objects, and together they are exactly `STAGE_CODES`.

Proposed tests: `test_constants_are_exact`, `test_constants_agree_with_derive_sleep_summary`.

### R4 — The result value

- `SleepFigures`, `SleepDayFigures`, and `SleepRange` have exactly the Interface's fields, in that order. `summed_days` is a tuple of `SleepDayFigures`, `withheld_dates` a tuple of `date`s, figures are `int`s (never `bool` or `float`), `stage_ns` has eight `(int, int)` pairs, `total` is a `SleepFigures` or `None`, and `complete` is exactly a `bool`.
- Their `repr`s follow the Interface's representation rule. The test builds each value with marker dates, instants, and figures, including a real `RangeSummary`, and finds no marker in any `repr`.

Proposed tests: `test_sleep_range_fields_are_exact`, `test_reprs_carry_no_dates_or_health_values`.

### R5 — The shared range result

- `range_summary` equals what `summarize_range` returns for the same period and days, with this unit's `MEASURE` and `RECORD_TYPE`.
- Every check `summarize_range` makes applies here. Whatever it refuses is `sleep-range-input-invalid`: a period no builder could give, and days of another measure, outside the period, out of order or repeated, or with an unknown publication condition.
- No `RangeSummaryFailure` reaches the caller, and none is inspected: whichever name it carries, `range-period-invalid` or `range-input-invalid`, it becomes `sleep-range-input-invalid`. The suite checks this by replacing `range_summary_contract.summarize_range` with a stand-in that raises each of its two names, so the unit calls it through its module.

Proposed tests: `test_range_summary_is_summarize_ranges_result`, `test_refused_period_is_input_invalid`, `test_invalid_days_are_input_invalid`, `test_range_summary_failures_are_input_invalid`.

### R6 — Derivation versions

- Every given day's header `derivation_version` must be in `SUPPORTED_DERIVATION_VERSIONS`. Otherwise the whole range is `sleep-range-derivation-unsupported`, and nothing is returned (Decision 9).
- This holds for every given day, including a day with no value, which has no body.
- No body is read until every day's version has been checked. So a day of an unsupported version is `sleep-range-derivation-unsupported` even when its body, or another day's body, is malformed.
- The version check comes after the R5 checks: a range that `summarize_range` refuses is refused with R5's name, even when a day's version is unsupported.

Proposed tests: `test_unsupported_derivation_version_is_refused`, `test_no_body_is_read_before_every_version_is_checked`, `test_range_checks_precede_the_version_check`.

### R7 — Reading a body

Each valued date's body is read strictly as the Interface's layout (Decision 7). Any fault is `sleep-range-input-invalid` for the whole range (Decision 8). A body is valid exactly when all of these hold:

- **Bytes.** `body_bytes` is present, and the header's `body_sha256` is its SHA-256. It is the RFC 8785 canonical bytes of one JSON object, with number tokens as `summary-contract@1` R11 allows.
- **Layout.** The object has exactly the keys `sessions` and `totals`. `sessions` is a non-empty array of objects with exactly the ten keys of the Interface's session. `totals` has exactly its ten keys.
- **Forms.**
  - `record_id` is a positive decimal string with no leading zero. No two sessions share one.
  - `start_time` and `end_time` are `projection/v1` UTC instant texts: `YYYY-MM-DDTHH:MM:SS`, then nothing or a fraction of 3, 6, or 9 digits, then `Z`, a real calendar date in years 0001 to 9999. They are read as exact integer nanoseconds, never through `datetime` or a float. The start is before the end.
  - Every `..._ns` value is a decimal string: `0`, or digits with no leading zero.
  - Each `stage_ns` is an object whose keys are codes of `STAGE_CODES` written as decimal strings and whose values are positive. A code with no time is omitted.
  - `session_count` and `overlapping_session_count` are non-negative JSON integers.
- **Agreement**, for each session (where "covered" is `duration_ns`) and for `totals` (where it is `covered_ns`):
  - a session's `duration_ns` is its end minus its start;
  - `asleep_ns + awake_ns + unclassified_ns` equals the covered time;
  - `unstaged_ns + mixed_stage_ns +` the sum of `stage_ns` equals the covered time;
  - `unclassified_ns` equals `unstaged_ns` plus the time of code 0, because under `derive-sleep-summary@1` R13 time is unclassified only when no stage, or only the unknown stage, covers it.
- **Sessions and totals.**
  - Sessions are ordered by start, then end, then record identity as numbers.
  - `totals.session_count` is the number of sessions, and equals the header's `coverage.contributing`.
  - `totals.covered_ns` is the length of the union of the sessions. `totals.overlap_ns` is the sum of their durations minus `covered_ns`. `totals.overlapping_session_count` is the number of sessions that overlap another listed session. Intervals are half-open, so sessions that only touch do not overlap.
  - When no two sessions overlap, every figure of `totals`, including each stage code's, is the sum of the sessions' figures.

A day without a value is never read, whatever its body.

Proposed tests: `test_body_bytes_must_be_strict_canonical_json`, `test_body_layout_is_exact`, `test_body_figures_must_agree`, `test_body_must_agree_with_its_header`, `test_real_derived_bodies_are_read`.

### R8 — Which days contribute

- The candidates are the `RangeSummary`'s `valued_dates`: the dates whose summary is `measured` or `partial` (`range-summary-contract@1` Decision 2).
- A candidate contributes its whole body. A `partial` day's body lists only its contributing sessions and their figures; its unresolved, failed, quarantined, Policy-Pending, and in-conflict records are in the manifest, not the body. So the whole body is safe to sum (Decision 1).
- A day with publication conditions, such as `refresh-failed`, `conflicted`, or `newer-evidence-pending`, contributes like any other. Its conditions are counted in the `RangeSummary`, and the range is not complete.
- `missing`, `failed`, `quarantined`, `policy-pending`, and `unresolved` days add nothing. Neither do absent dates. No absent or no-value date becomes zero.

Proposed tests: `test_measured_and_partial_days_contribute_whole_bodies`, `test_days_with_publication_conditions_contribute`, `test_days_without_a_value_add_nothing`, `test_absent_dates_add_nothing`.

### R9 — No session time counted twice across dates

`derive-sleep-summary@1` makes a session that overlaps a session of another wake date unresolved on both dates. So two current daily summaries never list colliding sessions. Two can collide when one date keeps a prior result, for example with `refresh-failed`, after a session moved to a neighbouring date, or when a neighbour's refresh was missed. This unit checks it anyway (Decision 2).
- Two sessions listed in the bodies of two different valued dates **collide** when they have the same `record_id`, or when their half-open intervals overlap.
- Every valued date that lists a colliding session is **withheld**: it is in `withheld_dates`, it has no entry in `summed_days`, and nothing of its body is summed. All the dates involved are withheld; none is preferred.
- Collisions are found once, over the bodies of all valued dates. Withholding one date does not release another.
- The dates of `summed_days` and `withheld_dates` are disjoint, ascending, and together are exactly `valued_dates`.
- Withholding does not change the `RangeSummary`.

Proposed tests: `test_cross_date_overlap_withholds_both_dates`, `test_repeated_session_withholds_both_dates`, `test_touching_sessions_do_not_collide`, `test_current_derivations_never_collide`, `test_summed_and_withheld_dates_partition_valued_dates`.

### R10 — Range figures

- Each entry of `summed_days` carries its date and its body's `totals`, decoded exactly: each duration as an `int`, and `stage_ns` with all eight codes, 0 where the body omits a code.
- `total` is the exact sum, figure by figure, of the entries' figures, including each stage code's. It is `None` when no date is summed: no zero stands in for nothing.

So, exactly, for each entry and for `total`:
- `asleep_ns + awake_ns + unclassified_ns == covered_ns`, and `unstaged_ns + mixed_stage_ns +` the sum of `stage_ns` `== covered_ns`;
- `covered_ns` is the length of the union of every summed session, because no two summed sessions of different dates overlap (R9);
- `overlap_ns` is same-date overlap only, counted once in `covered_ns`.

Figures are Python `int`s with no cap. Nothing is rounded, scaled, or converted (Decision 3).

Proposed tests: `test_figures_are_exact_sums`, `test_stage_breakdown_lists_every_code`, `test_figures_partition_covered_time`, `test_long_ranges_stay_exact`, `test_range_without_summed_days_has_no_total`, `test_generated_ranges_match_the_model`.

### R11 — Completeness

`complete` is `True` exactly when `range_summary.complete` is `True` and `withheld_dates` is empty (Decision 10). It never claims more than `range_summary.complete`.

Proposed tests: `test_complete_requires_a_complete_range_and_nothing_withheld`.

### R12 — A plain value

`SleepRange` carries no bytes, digest, watermark, mean, ratio, score, or per-session list (Decisions 4 and 5). Its per-day entries carry each date's totals only. This unit has no encoder or decoder of its own result.

Proposed tests: `test_no_public_name_offers_bytes_mean_or_score`.

### R13 — Scale

A range has at most 366 dates (`range-summary-contract@1`), and a day has no session limit. The collision check sorts the sessions once. The suite composes a 366-date range of 40 sessions a day within a generous limit that the executable pack sets.

Proposed tests: `test_full_year_is_composed`.

### R14 — Failure boundary

This is the design the four derive units settled on over four implementation-review rounds, carried here from the start.

**Phase one: take and check the input.** Before anything compares, hashes, orders, or reads a value, the boundary:
- consumes `days` into a tuple, once. A `str`, `bytes`, or `bytearray` is refused without being iterated;
- consumes each day's `publication_conditions` into a tuple. It must be exactly a `list`, `tuple`, `set`, or `frozenset`;
- checks exact types, recursively. `type(x) is T`, never `isinstance`, so a subclass is refused:
  - `period` is exactly a `RangePeriod`, with a `str` kind and two `date`s;
  - each day is exactly a `RangeDay`; each condition exactly a `str`;
  - each summary is exactly a `HealthSummary`, with `bytes` header and manifest, `bytes` or `None` body, and a `str` digest;
  - its header is exactly a `SummaryHeader`: `str` text fields, a `date` local date, an `int` or `None` policy identity, tuples of `str`, a `str` or `None` body digest, a `Coverage` of `int`s, and a `DataWatermark` whose positions are a tuple of `DeliveryPosition`s with a `str` installation, an `int` sequence, and `datetime`s whose `tzinfo` is `datetime.timezone.utc`, as every summary `build_summary` and `decode_summary` return. `bool` is never an `int`, and `datetime` is never a `date`;
- builds fresh `RangeDay`s from the checked summaries and condition tuples. Only these reach `summarize_range`.

Any exception in phase one, whatever its type, name, or content, is `sleep-range-input-invalid`. The boundary never inspects it: not its type beyond the control classes below, its `args`, its attributes, or its `str`.

**Phase two: compose.** After phase one no caller code can run. Exceptions are classed by where they arise, never by their content:
- an exception whose type is exactly this module's private refusal class, raised by module code, carries its own name, one of `FAILURES`;
- any `RangeSummaryFailure` from `summarize_range`, and any fault found while reading a valued day's body, is `sleep-range-input-invalid`;
- any other exception from a dependency call made on checked input, including an exception group or another `BaseException`, is `sleep-range-invariant-violated`.

**Process control.** `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`, and their subclasses, propagate unchanged. Every other `BaseException`, including `ExceptionGroup` and `BaseExceptionGroup`, even one that wraps a `KeyboardInterrupt`, is `sleep-range-input-invalid` in phase one and `sleep-range-invariant-violated` in phase two.

**The outward failure** is a fresh `SleepRangeFailure`:
- `failure` is the module's own constant, the very object in `FAILURES`;
- `args == (failure,)` and `vars(failure) == {"failure": failure}`;
- `__cause__` and `__context__` are `None`, also when the call is made inside a caller's `except` block, a generator's `throw`, or a context manager's `__exit__`;
- no traceback frame after the caller's own holds an input object, including the boundary's own frame, and its locals, formatted with `TracebackException(capture_locals=True)`, carry no marker.

Proposed tests: `test_failures_carry_only_their_name`, `test_caller_raised_exceptions_are_input_invalid`, `test_forged_refusals_are_input_invalid`, `test_poisoned_exception_subclasses_are_never_inspected`, `test_non_control_base_exceptions_and_groups_are_input_invalid`, `test_process_control_propagates`, `test_subclassed_values_are_refused_before_their_hooks_run`, `test_active_handler_throw_and_exit_contexts_are_discarded`, `test_dependency_defects_are_invariant_violated`, `test_named_failures_are_the_module_constants`.

What the R14 tests cover:
- **Caller-raised exceptions.** `days` raises from `__iter__` or `__next__`, with a payload that is a marker string, a dictionary holding one, or a `str` subclass equal to a failure name and carrying a marker.
- **Forged refusals.** `days` raises a `SleepRangeFailure`, this module's private refusal, a `RangeSummaryFailure`, or a `SummaryContractFailure`, each carrying a valid name such as `sleep-range-derivation-unsupported` or `range-period-invalid`. Each is `sleep-range-input-invalid`.
- **Poisoned subclasses.** Subclasses of the public failure and the private refusal whose `args`, `failure`, or `__str__` raise.
- **Exotic exceptions.** A plain `BaseException` subclass, a `BaseExceptionGroup`, an `ExceptionGroup`, and a group wrapping a `KeyboardInterrupt`.
- **Process control.** Each of the three control classes and a subclass of each propagate as that exact type, in a normal call and inside a caller's handler.
- **Subclassed values.** Subclasses of `str`, `int`, `date`, `datetime`, `tuple`, `list`, and `frozenset` whose `__eq__`, `__hash__`, `__len__`, `__bool__`, `__lt__`, or `__iter__` record the call and raise, placed in every field above; subclasses of `RangePeriod`, `RangeDay`, `HealthSummary`, and `SummaryHeader` whose `__getattribute__` records and raises; a `tzinfo` of another class. Each is `sleep-range-input-invalid`, and no hook is called.
- **Dependency defects.** With checked input, `range_summary_contract.summarize_range` is replaced by a stand-in that raises a `ValueError`, an `ExceptionGroup`, or a plain `BaseException` subclass, each carrying a marker. Each is `sleep-range-invariant-violated`, with no marker reachable.
- **Module constants.** A real refusal of each name: `sleep-range-input-invalid` for a period no builder could give, a day of another measure, and a malformed body; `sleep-range-derivation-unsupported` for an unsupported version; `sleep-range-invariant-violated` through the stand-in above. Each failure's `failure` is the module's constant object.

## Decisions for the Operator

Each item is a recommendation for the Operator to approve or change.

1. **Which days the Sleep sums use, and how much of each.**
   - **Recommended:** every date with a usable value under `range-summary-contract@1` (`measured` or `partial`), whatever its publication conditions, contributes its whole body, unless R9 withholds it. A `partial` day's body already lists only its contributing sessions, so all of it is safe. A day kept with `refresh-failed` or `conflicted` is the prior trusted result that ADR 0030 allows when qualified; its condition is counted and the range is not complete.
   - Alternative: `measured` days only. Every partial night would vanish from the sums, though its contributing sessions are sound.
   - Alternative: give `partial` days' figures separately from `measured` days'. Twice as many numbers; the `RangeSummary` already says how many valued days were partial.
   - Alternative: leave out days with publication conditions. An ordinary refresh would empty the range, and this would contradict `range-summary-contract@1` Decision 2.

2. **Sessions that collide across dates.**
   - **Recommended:** withhold every date that lists a colliding session (same record, or overlapping time), and list it in `withheld_dates`. Current derivations never collide, so this only fires for a kept stale result or a missed refresh, and then it stops the same night being counted twice without choosing which date is right.
   - Alternative: withhold only the date that carries a publication condition, and keep the other. It usually picks the fresher result, but needs a further rule when both or neither carry one.
   - Alternative: refuse the whole range. Loud, but one stale night blanks a year.
   - Alternative: trust `derive-sleep-summary@1` and check nothing. A stale kept result could count a session twice, which the scope-map row forbids.
   - Consequence: a withheld date's sessions add nothing, so the sums are lower than the valued dates would give. `complete` is false (Decision 10), and the view can show why from `withheld_dates`.

3. **How durations are represented.**
   - **Recommended:** exact whole nanoseconds as Python `int`s, summed with no cap, as the derive body writes them. Hours and minutes are for the presentation to show, and never feed back.
   - Alternative: decimal strings, as in the body. Exact too, but the value is only ever in memory (`range-summary-contract@1` Decision 12), where an `int` is already exact.
   - Alternative: seconds or minutes. That rounds, which ADR 0025 rules out.

4. **No average per night.**
   - **Recommended:** no mean, ratio, or score. A mean needs a denominator (summed dates, valued dates, or all dates), and each choice says something different about nights with no evidence. ADR 0041 asks for durations and counts "without a sleep score".
   - Alternative: an exact mean per summed date, as a fraction (numerator and denominator in nanoseconds and dates). Easy to add, but the view would then show an average that silently ignores absent, missing, failed, and withheld nights.
   - Consequence: a later version can add a mean once the Operator chooses its denominator.

5. **Per-day figures, but no per-session list.**
   - **Recommended:** the result carries one entry per summed date with that date's decoded totals, and a range `total` that is `None` when no date is summed. It carries no list of sessions: each night's sessions stay inspectable in its daily summary, which the view already has. The per-day entries and the `None` total were aligned across the four compose units before Gate A, so presentation never parses a body and never shows a zero for nothing. Leaving out the session list is this unit's own recommendation.
   - Alternative: carry every summed session (record, start, end, and figures). Up to 366 days of sessions repeated from the inputs, for a list no range view needs yet.
   - Alternative: totals only, with no per-day entries. Smaller, but presentation would have to parse each body to draw daily points, which ADR 0019 says range views show first.
   - Alternative: a zero `total` when no date is summed. A chart could not tell "no sleep recorded" from "nothing to sum".

6. **Awake and out-of-bed time.**
   - **Recommended:** keep `awake_ns` as the one awake or out-of-bed class that ADR 0041 and `derive-sleep-summary@1` Decision 7 define, and also carry `stage_ns` for each of the eight stage codes, as the body does. Awake (1), out of bed (3), and awake in bed (7) then stay visible separately, and so do light, deep, and REM, without this unit choosing anything where codes overlap (`mixed_stage_ns`).
   - Alternative: class totals only. Simpler, but out-of-bed and deep or REM time are lost from the range.
   - Alternative: split the awake class into awake and out of bed. This reverses the derive unit's class rule for ranges only.

7. **How this unit reads a body.**
   - **Recommended:** a strict reader in this unit, as R7 sets out: exact layout, exact number forms, and the figures checked against each other and the header. `derive-sleep-summary@1` publishes no decoder, and its R13 already pins the layout.
   - Alternative: ask for `derive-sleep-summary@2` with a public body decoder first, and use it here. The layout would be known in one place, but this unit would wait for a new derive version.
   - Alternative: a lenient reader of the `totals` only. Less code, but a wrong or tampered body could be summed.
   - Consequence: the layout is known in two places. A change to it needs a new derivation version, which R6 refuses until this unit is updated.

8. **A malformed body.**
   - **Recommended:** refuse the whole range with `sleep-range-input-invalid`. A summary built or decoded by `summary-contract@1` has its body digest bound to its header, so a bad body is a defect upstream, not a state of the evidence. Hiding it as one "unusable" night would make the defect easy to miss.
   - Alternative: count the day as unusable, list it, and sum the rest. The view stays up, but a defect looks like data.
   - Alternative: a separate failure name, such as `sleep-range-body-invalid`. Clearer in diagnostics, at the cost of one more name; the defect is the same kind as other bad input.

9. **A day from a derivation version this unit does not read.**
   - **Recommended:** refuse the whole range with `sleep-range-derivation-unsupported`, checking every given day before any body is read. Only `derive-sleep-summary@1` is supported. A new derivation version needs a new version of this unit, which must publish before the new summaries do.
   - Alternative: check only valued days, whose bodies are read. A no-value day of an unknown version would still be counted by state, but its states might mean something new.
   - Alternative: count the day as unusable and sum the rest. The range stays up during a mixed-version period, but its sums quietly leave out nights.
   - Alternative: read any version whose body looks the same. A derivation whose rules changed but whose layout did not would be summed as if nothing had changed.

10. **The `complete` flag.**
    - **Recommended:** `complete` is true exactly when the `RangeSummary` is complete and no date is withheld. It never claims more than `range-summary-contract@1`'s flag, and it does not stay true when the sums leave out a night.
    - Alternative: no flag of its own; the view reads `range_summary.complete` and `withheld_dates`. A view that reads only the first could call a range complete while a night is left out.

11. **What the caller gives this unit.**
    - **Recommended:** a `RangePeriod` from a `range-summary-contract@1` builder and an iterable of `RangeDay`s, as `summarize_range` takes them. The measure and record type are fixed here. All the range checks are `summarize_range`'s, called once, not repeated.
    - Alternative: decoded stored bytes, decoded here. Every range would decode up to 366 headers and manifests; whether presentation reads decode stored summaries is for `operational-store@9` and the presentation units.
    - Alternative: the caller passes a `RangeSummary` it already computed, with the days. It could pass one that does not match the days.

12. **A direct dependency on `summary-contract@1`.**
    - **Recommended:** depend on `summary-contract` at version 1, as well as `range-summary-contract` and `derive-sleep-summary`. R14 checks the exact types `HealthSummary`, `SummaryHeader`, `Coverage`, `DataWatermark`, and `DeliveryPosition`, and R7 reads the body under `summary-contract@1`'s canonical JSON rules, so the module imports `summary_contract`. Every published unit declares the units it imports.
    - Alternative: the two dependencies the scope-map row lists, reaching `summary_contract` through the other two modules. The import would be real but undeclared.
    - Consequence: the scope-map row's "Depends on" cell lists `summary-contract`. It was added ahead of Gate A for all four compose units; the Operator approves it here.

13. **Three failure names.**
    - **Recommended:** the three names all four compose units share, aligned across them before Gate A: `sleep-range-input-invalid`, an invariant refusal, for any fault in the caller's input, including a period `range-summary-contract@1` refuses and a malformed body (Decision 8); `sleep-range-derivation-unsupported`, a refusal, because a version upgrade is not a caller defect (Decision 9); and `sleep-range-invariant-violated`, an invariant refusal, for any other exception from a dependency called on checked input (R14). None carries a date or value.
    - The draft first recommended `sleep-range-period-invalid`, a refusal, for a refused period, and no invariant name. That was replaced to match the other three units. A bad custom range is still refused, as `range-period-invalid`, by the `range-summary-contract@1` builder before this unit is called; reaching this unit with such a period is a caller defect.
    - Alternative: keep `sleep-range-period-invalid` as well. A view could tell a refused period from other bad input at this unit, at the cost of a name the other compose units do not have.
    - Alternative: pass `range-summary-contract@1`'s two names through. The caller would need to catch two exception classes, and the names would not say which unit refused.
    - Alternative: no invariant name; any unexpected dependency exception is `sleep-range-input-invalid`. A defect in a published dependency would then look like a caller fault.

## Ground rules

- **Data.** Python only. Tests build daily summaries with the published `derive_sleep_summary.derive_sleep_summary`, from Canonical Revisions built by the published `interpret_source_projection.interpret` and `interpret_sleep_session.PROCESSOR` from synthetic `projection/v1` Sleep Session projections. Malformed bodies and unsupported versions are built with `summary_contract.build_summary`, which accepts any canonical body. All identities, origins, instants, and dates are synthetic. No store is opened.
- **Model.** The suite has its own model. For each fixture day it computes the day's figures from the session and stage instants with an integer sweep, checks that the derive unit's body agrees, and computes the range from those figures, never from the bodies. It runs on generated histories with sessions across midnight, same-date overlaps, collisions across dates, and every primary state.
- **Dates.** Fixed `today` values, never the clock.
- **Markers.** Synthetic markers in record identities, instants, origins, and dates show that no failure carries them.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - the published code, contracts, and packs of `range-summary-contract@1`, `derive-sleep-summary@1`, `summary-contract@1`, `interpret-sleep-session@1`, and `interpret-source-projection@1`, which their own bindings freeze;
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_compose_sleep_range_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_compose_sleep_range_1.py`: 53 tests, one per proposed name in R1–R14, grouped by requirement;
- the runner `tests/acceptance/run_compose_sleep_range_1.sh`, which runs only this suite;
- no fixture files. The suite builds every revision and daily summary as it runs;
- the Interface stub `src/activity_tracker_portal/compose_sleep_range.py`:
  - the real constants, with the three code tuples imported from `derive_sleep_summary`;
  - the real frozen dataclasses `SleepFigures`, `SleepDayFigures`, and `SleepRange`, with the Interface's fields in its order and the Interface's representations;
  - the real `SleepRangeFailure`, which also keeps its name as `failure`;
  - `compose_sleep_range`, with the Interface's keyword-only signature, raising `NotImplementedError("compose-sleep-range@1")`.

**RED, against the stub.**
- 9 tests pass, because they read only the contract, the effects declaration, the scope map, the constants, or the dataclasses, which they build directly: the three R1 tests, the two R3 tests, `test_values_are_frozen`, `test_sleep_range_fields_are_exact`, `test_reprs_carry_no_dates_or_health_values`, and `test_no_public_name_offers_bytes_mean_or_score`.
- The other 44 fail, and every failure is the stub's `NotImplementedError`. Tests that expect a `SleepRangeFailure`, or process control to propagate, find the `NotImplementedError` instead. The executable pack states the exact count of failing entries, counting subtests.
- `tests/unit`, `tests/governance`, and the bound runners of `range-summary-contract@1`, `derive-sleep-summary@1`, and `summary-contract@1` still pass.

**Purity and failure tests.** As in `range-summary-contract@1` and `derive-sleep-summary@1`, and copied from them: a subprocess with an audit hook, `os.stat`, `os.lstat`, `os.fstat`, and `os.access` wrapped directly, file-system activity and environment reads allowed only during module loading, clock guards that record each read before they raise, and no log record or stderr output. The traceback walker is the one in `duplicate-observation-contract@1`. It checks every frame after the caller's, walks the failure's `args` and `vars`, and cannot open itertools iterators.

The implementer reviews the pack read-only for tests that a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.

## Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read cannot be intercepted;
- the module imports only the standard library, `range_summary_contract`, `derive_sleep_summary`, and `summary_contract`, and never opens a store;
- summaries are trusted as `build_summary` or `decode_summary` returned them, except for what R7 checks: the body, its digest, and the contributing count. A hand-built header with a forged state is not caught (`range-summary-contract@1` Decision 8);
- `range-summary-contract@1`'s own failure boundary is the earlier single-phase design: it catches `Exception` but lets other `BaseException`s through. This unit never hands it a caller iterable or a caller-typed object, so that gap cannot reach this unit's callers;
- the collision check sees only dates in the range. It cannot tell a stale kept result from a missed refresh; it only stops the double count;
- no failure's traceback keeps input inside an object the walker cannot open, such as an itertools iterator;
- `SleepRange`'s `repr` does not render `range_summary`, but the published `RangeSummary` and `RangePeriod` keep their own dataclass `repr`s, which show dates. A caller that prints `result.range_summary` directly sees them; changing that is for a later `range-summary-contract` version.

Left to other units:
- reading daily summaries for a range and attaching their publication conditions: `operational-store@9` and the units that use its presentation reads;
- refreshing the wake dates of every session a changed session overlaps, which keeps current results from colliding: `refresh-summary-state` (`derive-sleep-summary@1` Residuals);
- turning nanoseconds into hours and minutes, and showing withheld dates, absent dates, states, and conditions: `render-portal-view` and `portal-state-presentation`;
- any average or score: a later version, once the Operator chooses its denominator (Decision 4);
- nothing further for the scope map: its row lists `summary-contract` since the pre-Gate A alignment (Decision 12).
