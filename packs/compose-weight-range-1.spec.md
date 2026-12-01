# Draft acceptance pack — `compose-weight-range@1`

**Status:** Draft approved by the Operator on 2026-12-01, including every decision below as recommended (Decisions 2 and 3: a withheld latest is a day with no point, and the range's latest is the last daily point by date); the executable pack adds the refinements its tests pin down. Amended at Gate A on 2026-12-01 after the recommendation reviewers' takes (GPT 6.2 Astra, Claude Fable, Gemini Neon): one entry for every given day with its state and conditions, stricter body readers, one input rule across the four compose units, and corrected failure wording. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6.2 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `compose-weight-range` Governed Scope contract, version 1, in `governance/scopes/compose-weight-range.1.json`. It is a leaf. It depends on the published `range-summary-contract@1`, `derive-weight-series@1`, and `summary-contract@1` (Decision 9). Its caller is `portal-state-presentation`, through the presentation reads of `operational-store@9`. `refresh-summary-state` never calls it.

## What this unit does

A weight-series Health Summary describes one local date. When the day has a value, its body holds every resolved weighing of the day and the day's latest point, which is `null` when the day's last instant is an unresolved tie (`derive-weight-series@1` R10 and its Decision 2). ADR 0041 says "compact ranges plot the latest resolved measurement for each local day and expose the latest resolved point without averaging, interpolation, trend, BMI, or change judgment". The scope map asks for a "daily point series, latest observation in range, and coverage and condition counts".

This unit is that composition, as one pure function. The caller hands it a period and the day summaries it read for that period. It:
1. checks that every input has exactly the published type, before it compares, hashes, or orders any of it (R4);
2. calls `range_summary_contract.summarize_range` on the same days, which checks order, membership, and measure and counts every state and condition (R5);
3. refuses the range if any day was derived by a derivation version it does not read (R6);
4. checks every day's body against its header and decodes each valued day's body with `derive_weight_series.decode_weight_series_body` (R7);
5. gives every given day one entry with its date, state, conditions, and its latest point or none (R8, R9);
6. returns the `RangeSummary` unchanged, the entries, and the last entry that has a point (R10).

## What it does not do

- It computes no average, median, minimum, maximum, interpolation, trend, rate of change, BMI, or change judgment. It converts no unit and rounds nothing.
- It does not count states, conditions, absent dates, or coverage. `range-summary-contract@1` does, and this unit returns its result unchanged.
- It does not decide a day's latest point, its standings, its groups, or its ties. `derive-weight-series@1` did, and this unit reads its body only through that unit's decoder.
- It does not check processor versions. It checks only derivation versions (R6).
- It does not decide when a publication condition applies, which zone makes a date "today", which range a view opens with, or how an entry, gap, or withheld day is drawn.
- It reads no clock, store, file, or network, and stores nothing. A range result is computed when asked for and then discarded (ADR 0023).

## Interface

The module `activity_tracker_portal.compose_weight_range` provides two frozen dataclasses, one function, one exception, and constants. It imports `range_summary_contract`, `derive_weight_series`, and `summary_contract` (Decision 9), and nothing else from the package. It uses no private name of any of them. It reads no clock, store, file, or network.

**Constants.**
- `COMPOSITION_VERSION = "compose-weight-range@1"`.
- `MEASURE = "weight-series"` and `RECORD_TYPE = "weight"`: the very objects `derive_weight_series` publishes.
- `SUPPORTED_DERIVATION_VERSIONS = ("derive-weight-series@1",)`: the derivation versions this unit reads (Decision 5).
- `FAILURES = ("weight-range-input-invalid", "weight-range-derivation-unsupported", "weight-range-invariant-violated")` (Decision 7).

**Values.**
- `WeightDay(local_date, primary_state, evidence_conditions, publication_conditions, point)`: one entry for one given day.
  - `local_date`: the day's `date`;
  - `primary_state`: the header's primary state, any of `summary_contract.PRIMARY_STATES`;
  - `evidence_conditions`: the header's tuple, unchanged;
  - `publication_conditions`: the names the caller attached to the day, each once, as a tuple in `summary_contract.PUBLICATION_CONDITIONS` order;
  - `point`: the `derive_weight_series.WeightPoint` that `decode_weight_series_body` returned as the day's `latest`, or `None`. It is `None` when the day has no value, and when the day has a value but its latest point is withheld (R9).
- `WeightRange(composition_version, range_summary, days, latest)`:
  - `composition_version`: `COMPOSITION_VERSION`;
  - `range_summary`: the `range_summary_contract.RangeSummary` for the same period and days;
  - `days`: a tuple of `WeightDay`, one per given day, ascending by date. Absent dates have no entry; they stay in `range_summary.absent_dates`;
  - `latest`: the last `WeightDay` in `days` whose `point` is not `None`, or `None` when there is none (Decision 3).
- Representations (R13): each class this unit defines shows only its class name, composition version, measure, record type, and counts.

**Operation.**
- `compose_weight_range(*, period, days) -> WeightRange`. `period` is a `range_summary_contract.RangePeriod`. `days` is an iterable of `range_summary_contract.RangeDay`, read once (R4).
- `WeightRangeFailure(failure)`: its `args` are exactly `(failure,)`, and it keeps its name as `failure`.

**How it uses its dependencies.**
- It calls `range_summary_contract.summarize_range(measure=MEASURE, record_type=RECORD_TYPE, period=period, days=...)` once, passing the caller's days with each `publication_conditions` already copied into a tuple.
- It calls `derive_weight_series.decode_weight_series_body(summary)` once for each valued day, after that day's digest check.
- It calls each through its module, so the suite can stand in for them.
- It orders each day's publication conditions by `summary_contract.PUBLICATION_CONDITIONS` itself, after `summarize_range` has checked their names. It calls no other `summary_contract` operation.

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `leaf`, and version 1. It depends on `range-summary-contract`, `derive-weight-series`, and `summary-contract`, each at version 1, and nothing else (Decision 9). Its named failures, in this order, are `weight-range-input-invalid`, an invariant refusal; `weight-range-derivation-unsupported`, a refusal; and `weight-range-invariant-violated`, an invariant refusal. Its inputs are `range_period`, `daily_weight_summaries`, and `publication_conditions`. It has no observable effects, and its effects declaration is empty. It does not contradict the scope-map row.

Proposed tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_is_empty`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Pure and deterministic

- The operation reads only its arguments. It reads no clock, store, file, network, environment, or timezone database, writes nothing, and logs nothing.
- The same arguments give equal results, whatever the process, `TZ`, locale, or hash seed.
- Inputs are not changed. Both dataclasses are frozen.

Proposed tests: `test_same_input_gives_equal_results`, `test_result_ignores_host_timezone_locale_and_hash_seed`, `test_operation_reads_no_clock_or_io`, `test_input_is_not_mutated`, `test_values_are_frozen`.

### R3 — Constants

- The constants hold exactly the values in the Interface.
- `MEASURE` and `RECORD_TYPE` are the objects `derive_weight_series` publishes, and the pair is listed in `summary_contract.MEASURES`. `SUPPORTED_DERIVATION_VERSIONS` is `(derive_weight_series.DERIVATION_VERSION,)`.

Proposed tests: `test_constants_are_exact`, `test_constants_match_published_units`.

### R4 — Accepted inputs, checked before use

The operation works in two phases (Decision 8).

**Phase 1: copy and check types.**
- Before iterating `days`, it refuses a `str`, `bytes`, `bytearray`, any `Mapping` (even an empty one), `None`, and a bare `RangeDay`. It copies any other iterable into a tuple, reading it once. A generator is accepted.
- It then checks, by exact type and never by `isinstance`, every value it will later read. It checks each object's own type before reading any of its fields:
  - `period` is a `RangePeriod`, its `kind` a `str`, and both dates `date`s;
  - each day is a `RangeDay`, its `summary` a `HealthSummary`, and its `publication_conditions` a `list`, `tuple`, `set`, or `frozenset` of `str`, which it copies into a tuple;
  - the summary's header is a `SummaryHeader`:
    - its text fields are `str`, and `body_sha256` is a `str` or `None`;
    - `local_date` is a `date`;
    - `source_selection_policy` is an `int` or `None`;
    - `fallback_timezone_identities` and `evidence_conditions` are tuples of `str`;
    - `coverage` is a `Coverage` of six `int`s;
    - `watermark` is a `DataWatermark` whose digest is a `str` and whose `positions` are a tuple of `DeliveryPosition`;
  - each `DeliveryPosition` holds a `str`, an `int`, and two `datetime`s whose `tzinfo` is exactly `datetime.timezone.utc`, by identity. `summary_contract` always writes UTC;
  - the three byte fields are `bytes`, the body's may be `None`, and `summary_sha256` is a `str`.
- A subclass of any of these is refused, including of `str`, `int`, `date`, `datetime`, or `tuple`. So is a `bool` where an `int` is expected.
- Phase 1 compares, hashes, and orders nothing, so no caller code runs after it.

**Any failure in phase 1 is `weight-range-input-invalid`.** That includes an exception the caller's iterable raises while it is copied, whatever its class, name, or arguments, and a non-control `BaseException` or exception group. The exception is never inspected.

With no days, every date is absent.

Proposed tests: `test_days_may_be_any_other_iterable_read_once`, `test_days_that_are_not_a_list_of_days_are_refused`, `test_items_must_be_exact_range_days`, `test_nested_values_must_be_exact_types`, `test_watermark_times_must_be_exactly_utc`, `test_subclasses_are_refused_without_running_their_code`, `test_publication_conditions_must_be_a_plain_collection`.

### R5 — Range checks and the range result are `range-summary-contract@1`'s

- After phase 1, the operation calls `summarize_range` once with `MEASURE`, `RECORD_TYPE`, the period, and the days. It does not repeat or relax any of its checks: order, uniqueness, membership in the period, measure and record type, contract version, and publication-condition names.
- A failure whose type is exactly `RangeSummaryFailure`, whatever name it carries (`range-period-invalid` or `range-input-invalid`), becomes `weight-range-input-invalid`. It is never inspected (Decision 7).
- A subclass of `RangeSummaryFailure`, any other exception, or a result whose type is not exactly `RangeSummary` becomes `weight-range-invariant-violated` (R14).
- `range_summary` equals what `summarize_range` returns for the same period and days, field for field. A date with no day is absent, as there.

Proposed tests: `test_range_summary_is_summarize_ranges_result`, `test_range_refusals_are_input_invalid`, `test_other_measure_days_are_refused`, `test_gaps_are_allowed`.

### R6 — Derivation versions and failure order

- Every given day's header must name a derivation version in `SUPPORTED_DERIVATION_VERSIONS`. Otherwise the range is refused with `weight-range-derivation-unsupported`, a refusal (Decision 5). This applies to every given day, whether or not it has a value.
- Processor versions are not checked. A `derive-weight-series@1` summary always names `interpret-weight@1`, and this unit reads no revision.
- Failures are reported in this order:
  1. a phase-1 fault (R4);
  2. a fault `summarize_range` refuses (R5);
  3. an unsupported derivation version;
  4. a body fault (R7).

  All but the third are `weight-range-input-invalid`.

Proposed tests: `test_unknown_derivation_version_is_unsupported`, `test_unsupported_applies_to_days_without_a_value`, `test_processor_versions_are_not_checked`, `test_failure_precedence_is_types_range_derivation_then_body`.

### R7 — Bodies

Every body fault below is raised as this module's own private refusal, `weight-range-input-invalid` (Decision 6). None relies on an exception from `hashlib`, `json`, `int`, or a dependency.
- **A day without a value** (not `measured` or `partial`) must have `body_bytes` and `body_sha256` both `None`. Its body is never decoded.
- **A valued day** must have `body_bytes`, and `hashlib.sha256(body_bytes).hexdigest()` must equal `header.body_sha256`. This is checked before the decoder is called.
- **Decoding.** For each valued day, the operation decodes the summary once with `derive_weight_series.decode_weight_series_body`. It parses no body itself. A failure whose type is exactly `WeightSeriesFailure` is `weight-range-input-invalid` and is never inspected. That covers every body the published decoder refuses, including a non-canonical one: the decoder parses strictly, re-encodes, and compares bytes.
- **The decoder's result.** For a valued day it must be an exact `WeightSeriesBody` whose `latest` is `None` or an exact `WeightPoint`. Anything else, including `None`, is `weight-range-invariant-violated`. So is a subclass of `WeightSeriesFailure`, or any other exception from the decoder (R14).
- **A withheld latest must be `partial`.** A valued day whose decoded `latest` is `None` must be `partial`. A `measured` one is `weight-range-input-invalid`, because `derive-weight-series@1` withholds the latest point only when a tie makes the day `partial`.

Proposed tests: `test_valued_body_must_match_its_digest`, `test_day_without_value_must_have_no_body`, `test_bodies_are_read_through_the_derive_decoder`, `test_malformed_or_noncanonical_body_is_input_invalid`, `test_measured_day_with_withheld_latest_is_input_invalid`.

### R8 — Day entries

- Each given day gives exactly one `WeightDay` (Decision 1). It holds:
  - its date;
  - its header's primary state and evidence conditions;
  - the publication conditions the caller attached, each once, in `summary_contract.PUBLICATION_CONDITIONS` order;
  - its point.
- `days` is ascending by date. An absent date has no entry.
- For a valued day with a decoded `latest`, `point` is that `latest`. A `partial` day keeps its point like a `measured` one, and so does a day with any publication condition (Decision 4).
- For a `missing`, `failed`, `quarantined`, `policy-pending`, or `unresolved` day, `point` is `None`.

Proposed tests: `test_each_given_day_gives_one_entry`, `test_entries_are_ascending_and_absent_dates_have_none`, `test_entries_carry_the_days_state_and_conditions`, `test_valued_day_entry_holds_its_latest_point`, `test_days_without_a_value_have_no_point`, `test_partial_and_qualified_days_keep_their_point`, `test_generated_ranges_match_the_model`.

### R9 — Withheld latest points

- A valued day whose decoded `latest` is `null` gives an entry whose `point` is `None` (Decision 2). No earlier weighing of that day takes its place.
- A valued day with no point is exactly a withheld day. The entry's `primary_state` (`partial`) tells it from a day with no value. Its date is in `range_summary.valued_dates`, not in `absent_dates`.

Proposed tests: `test_withheld_day_has_an_entry_without_a_point`, `test_withheld_day_is_valued_partial_not_absent_or_missing`.

### R10 — The latest point in the range

- `latest` is the last entry of `days` whose `point` is not `None`: the latest plotted local date (Decision 3). With no such entry it is `None`.
- Later days that are withheld, have no value, or are absent do not hide it or replace it.
- Instants are not compared across dates. When an earlier date's point has a later instant than a later date's, `latest` is still the later date's entry.

Proposed tests: `test_latest_is_the_last_entry_with_a_point`, `test_latest_skips_later_withheld_and_unvalued_days`, `test_range_without_points_has_no_latest`, `test_latest_ignores_instant_order_across_dates`.

### R11 — Exact values

- Each point is the decoder's `WeightPoint`, unchanged:
  - `instant_ns` is an `int`;
  - `weight_grams` is a `float`, bit-identical to the body's mass;
  - `record_ids` are the day's records, ascending.
- No mass is rounded, converted, or combined. A mass written `72610` in the body comes back as `72610.0`. Instants stay integers of nanoseconds, so any instant the body can hold is exact.

Proposed tests: `test_masses_and_instants_are_exact`, `test_record_identities_pass_through`.

### R12 — No aggregate and no extra claim

- `WeightRange` and `WeightDay` have exactly the Interface's fields, in that order, and no bytes or digest (Decision 10).
- No public name defined in the module contains `average`, `mean`, `median`, `trend`, `bmi`, `interpolat`, `smooth`, `delta`, `change`, `slope`, `encode`, `decode`, `digest`, or `complete`.
- The only completeness claim is `range_summary.complete`. A withheld day must be `partial` (R7), so a complete range has no withheld day.

Proposed tests: `test_result_fields_are_exact`, `test_no_aggregate_or_judgement_names`, `test_complete_comes_only_from_the_range_summary`.

### R13 — Representations

- `WeightRange` and `WeightDay` each have a custom `repr`. It shows only the class name, the composition version, the measure, the record type, and counts: for `WeightRange`, the number of dates, entries, and entries with a point.
- It never shows a date, an instant, a mass, a record identity, a state, or condition text, not even by delegating to a field's own `repr`.
- The promise covers this unit's own classes. `RangeSummary` and `WeightPoint` keep their own representations when printed directly (Residuals).

Proposed tests: `test_reprs_carry_no_dates_or_health_values`.

### R14 — Health-data-free failures

**Which name a failure gets** (Decision 7):
- **In phase 1**, anything raised is `weight-range-input-invalid` (R4).
- **After phase 1**, an exact private refusal raised by this module's own code carries its own name. Otherwise:
  - the exact failure of the dependency being called is `weight-range-input-invalid`, and is never inspected: an exact `RangeSummaryFailure` from `summarize_range`, or an exact `WeightSeriesFailure` from `decode_weight_series_body`;
  - anything else is `weight-range-invariant-violated`. That includes an unexpected exception in this unit's own code, a subclass of either dependency failure, the other dependency's exact failure (a `WeightSeriesFailure` from `summarize_range`, or a `RangeSummaryFailure` from the decoder), any other `Exception`, a non-control `BaseException` or exception group raised from a dependency call, and a dependency result of an unexpected type (R5, R7). (Wording aligned before freeze with the implementer's pack review; R5 and R7 already said this for each call.)

**What the names mean.** `weight-range-input-invalid` says that the input could not be composed. That includes any refusal a dependency gave. Both published dependencies turn their own unexpected defects into their refusal, so such a refusal may itself hide a defect in the dependency. `weight-range-invariant-violated` says that an unexpected exception arose in this unit's own code, or that a dependency raised an unexpected exception type or returned an unexpected result. Neither name claims more. This deliberately differs from the four derive units, where an unexpected exception after the input checks is input-invalid.

**Process control propagates.** `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`, and their subclasses, raised by the caller's iterable or by a dependency, leave the operation unchanged.

**The outward failure** is a fresh `WeightRangeFailure`:
- its `failure` is the very string object in `FAILURES`, and its `args` are exactly `(failure,)`;
- `vars(failure)` is exactly `{"failure": failure}`;
- its `__cause__` and `__context__` are `None`. That holds also when the call is made while the caller is handling an exception, inside a generator's `throw`, or inside a context manager's `__exit__`;
- no frame of its traceback after the caller's own holds a caller input, a dependency's exception, or a marker value. The suite checks this with its walker and with `TracebackException(capture_locals=True)`.

**Forgeries are not trusted.** A caller's iterable may raise `WeightRangeFailure`, this module's private refusal, `RangeSummaryFailure`, or `WeightSeriesFailure`, with any valid failure name. That is `weight-range-input-invalid`. So is an exception subclass whose `args`, `failure`, or `__str__` raises when read: it is never read.

Proposed tests: `test_failures_carry_only_their_name`, `test_caller_raised_failures_are_input_invalid`, `test_forged_refusals_are_input_invalid`, `test_poisoned_exception_subclasses_are_never_inspected`, `test_base_exceptions_and_groups_are_classified_by_phase`, `test_process_control_propagates`, `test_dependency_failures_are_translated`, `test_unexpected_dependency_results_are_invariant_violated`, `test_active_handler_contexts_are_discarded`.

## Decisions for the Operator

The Operator decided these at Gate A on 2026-12-01. Where a recommendation was amended after the recommendation reviewers' takes, the Decision says so and keeps the earlier recommendation as history.

1. **What a day's entry is.**
   - **Recommended (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes):** one `WeightDay` for every given day, with:
     - the day's date;
     - its primary state, whatever it is;
     - its evidence conditions;
     - its publication conditions;
     - its latest point, or `None`.

     A view can then mark a `partial`, `refresh-failed`, or `missing` day on its own date from the result alone. The four compose units share this entry shape.
   - Earlier recommendation, kept as history: one `WeightDayPoint` only for each valued day with a latest point. Days without a value appeared only in the counts.
   - Alternative: every resolved weighing of every day, so a day with three weighings plots three points. That is the detail view's job; it reads each day's full series through the same decoder.
   - Alternative: the bare point, without the day's state and conditions. A view would have to match each point back to its day to mark it, which ADR 0030 requires. `RangeSummary` alone cannot place a condition on a date.

2. **A day whose latest point is withheld.** Example: on the 14th the scale says 72.5 kg and the phone 72.4 kg at the same 07:15 instant, and a 06:02 weighing is resolved. The day is `partial` and its `latest` is `null` (`derive-weight-series@1` Decision 2, which the Operator settled).
   - **Recommended (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes):** the 14th has an entry whose `point` is `None` and whose state is `partial`. A view draws it as a gap that differs from a date with no summary (no entry) and from a day with no value (an entry in another state).
   - Earlier recommendation, kept as history: no point, and the date listed in a separate `latest_withheld_dates` tuple. The per-day entries now carry that.
   - Alternative: plot the day's last resolved weighing, 06:02. This reverses Decision 2 for ranges: the chart would show a reading older than a disputed later one as that day's value. ADR 0041's "latest resolved measurement for each local day" can be read this way.
   - Alternative: refuse the range. One disputed weighing would blank the whole chart.

3. **The latest observation in the range.**
   - **Recommended:** the last entry with a point, by local date: the last plotted day. Later days that are withheld, have no value, or have no summary do not hide it. Its date is in the entry, so a view can show how old it is. It is now a `WeightDay` (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes, with the entry shape of Decision 1).
   - The Operator accepted these effects, recorded so that presentation labels them:
     - `latest` is the last plotted day by local date, not the latest weighing in real time;
     - a later withheld day does not hide it. If the 14th is withheld, `latest` can be the 13th, although the 14th's 06:02 weighing is resolved;
     - offsets let a later local date hold an earlier real-time weighing than an earlier date.
   - Alternative: no range latest when the last valued day is withheld, mirroring Decision 2 one level up. A single disputed weighing on the last day then hides every earlier resolved day's latest point.
   - Alternative: the point with the greatest instant across all days. It might not be the last point on the chart. Two dates can also share one instant (`derive-weight-series@1` Decision 6), which would need a tie rule.

4. **Which valued days keep their point.**
   - **Recommended:** every `measured` and `partial` day, whatever its publication conditions, as `range-summary-contract@1` Decision 2 says. A `partial` day's latest point is safe as given: `derive-weight-series@1` already withholds it when the last instant is tied. Each entry carries the day's state and conditions, so a view can mark it.
   - Alternative: `measured` days only. Any day with one tied, failed, or quarantined record would drop its resolved point. ADR 0041 calls that "discarding valid days".
   - Alternative: leave out days with a publication condition such as `refresh-failed` or `conflicted`. An ordinary refresh would then empty the chart, though those are still the published results that ADR 0030 allows when qualified.
   - Consequence: some weighings never move a day's `latest` (`derive-weight-series@1` R10): one whose processing failed, one that is quarantined, one that waits for a policy, or one in Source Conflict. So a `partial` day's point may not be that day's last weighing. The `partial` state on the entry is the warning.

5. **Summaries from a derivation version this unit does not read.**
   - **Recommended:** refuse the whole range with `weight-range-derivation-unsupported`, a refusal, if any given day names a derivation version outside `SUPPORTED_DERIVATION_VERSIONS`, with or without a value. A future body layout then needs a new version of this unit, as a new processor needs a new derive unit (`derive-weight-series@1` Decision 11). The constant is named `SUPPORTED_DERIVATION_VERSIONS` in all four compose units (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes; it was `DERIVATION_VERSIONS`).
   - Alternative: skip such days and list them as unreadable. The rest of the range still shows, but a version mix that ADR 0042 forbids in ordinary views would pass as a shorter range.
   - Alternative: check only valued days. A day of another version without a value would be counted under rules this unit was never tested with.
   - Alternative: let the decoder refuse it, as `weight-range-input-invalid`. The caller could then not tell an upgrade gap from damaged data.
   - Consequence: see Residuals for the upgrade order.

6. **A day whose body does not fit its header.**
   - **Recommended (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes):** refuse the whole range with `weight-range-input-invalid` for any of these:
     - a valued day with no body, or whose body does not match the header's `body_sha256`, checked before decoding;
     - a day without a value that has a body or a digest;
     - a body the decoder refuses, including a non-canonical one;
     - a `measured` day whose latest point is withheld.

     Each is a summary the published derive unit can never produce, so it is a defect or damaged bytes, never health data to skip. The four compose units apply the same digest and no-body checks.
   - Earlier recommendation, kept as history: refuse a body the decoder refuses or a missing body on a valued day. Digests, bodies on days without a value, and the state of a withheld day were not checked.
   - Alternative: skip the day and list it as unreadable. The chart still shows, but damage would look like a gap.
   - Consequence: the failure carries no date. To locate the damaged day, presentation can compose single-date ranges.

7. **Failure names.**
   - **Recommended:** three names, in this order, aligned across the four compose units:
     - `weight-range-input-invalid`, an invariant refusal: the input could not be composed. That includes any refusal a dependency gave, recognized by exact type;
     - `weight-range-derivation-unsupported`, a refusal, for Decision 5;
     - `weight-range-invariant-violated`, an invariant refusal: an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency.
   - The wording was amended at Gate A on 2026-12-01 after the recommendation reviewers' takes. The published dependencies turn their own defects into their refusal, so `weight-range-input-invalid` does not prove a caller fault, and `weight-range-invariant-violated` does not detect a dependency's internal defects. This deliberately differs from the derive units, where an unexpected exception after the checks is input-invalid.
   - Alternative: two names, folding the third into `weight-range-input-invalid`. This was the draft's first recommendation. Its argument: every value a dependency sees came from the caller unchanged, so the split is partly a guess. It was changed so that all four compose units share one vocabulary.
   - Alternative: keep a separate `weight-range-period-invalid`. The Operator's bad custom range is already refused by `range_summary_contract.custom_period` before this unit is called, so here an invalid period is always a caller defect.
   - Alternative: let `RangeSummaryFailure` and `WeightSeriesFailure` pass through. Their tracebacks would carry this unit's frames, which hold the input: the leak that earlier units' reviews closed.

8. **Exact types only.**
   - **Recommended:** accept only the exact published classes and built-in types listed in R4, never subclasses, and check them all before any value is compared, hashed, or ordered. A failure in that phase is `weight-range-input-invalid` and is never inspected. This is the design the approver required of all four derive units over four review rounds.
   - Two rules were amended at Gate A on 2026-12-01 after the recommendation reviewers' takes, to match the other three compose units:
     - `days` that is a `str`, `bytes`, `bytearray`, `Mapping` (even an empty one), `None`, or a bare `RangeDay` is refused before it is read, so `days=""` can no longer become an empty range;
     - watermark times must carry exactly `datetime.timezone.utc`, which `summary_contract` always writes.

     Before, the draft accepted any other iterable, and accepted a `tzinfo` that was `None`, any `datetime.timezone`, or a `ZoneInfo`.
   - Alternative: accept subclasses, as `range-summary-contract@1` does. A caller's subclass could then run its own code inside this unit, and its exceptions or data could reach a failure's traceback.
   - Consequence: a caller must pass the values `summary-contract@1` and `range-summary-contract@1` build, which every expected caller does. `publication_conditions` must be a `list`, `tuple`, `set`, or `frozenset`, not a generator.

9. **A third dependency, `summary-contract@1`.**
   - **Recommended:** declare it. R4's exact-type checks must name `HealthSummary`, `SummaryHeader`, `Coverage`, `DataWatermark`, and `DeliveryPosition`, and R8 orders publication conditions by `summary_contract.PUBLICATION_CONDITIONS`. Every unit in this repository declares each package module it imports, and the scope-map row lists `summary-contract`.
   - Alternative: reach those classes through `range_summary_contract` or `derive_weight_series`, which import them. Those names are not in either unit's Interface, so this unit would depend on their internals without saying so.
   - Consequence: none for ordering: `summary-contract@1` is published.

10. **A plain value with the range result inside it.**
    - **Recommended:** `WeightRange` holds the `RangeSummary` unchanged as one field, plus the day entries and the latest entry. It is a frozen value in memory, with no bytes, digest, or decoder, like `RangeSummary` itself (`range-summary-contract@1` Decision 12). Its only completeness claim is `range_summary.complete`. Its custom `repr` shows only constants and counts (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes; the draft's per-point `repr` showed states, conditions, and record identities, which the contract's promise of identity-free representations ruled out).
    - Alternative: copy the `RangeSummary` fields into this value. Four compose units would each restate the shared fields and could drift.
    - Alternative: canonical bytes and a digest, for caching or export. Nothing stores or exports a range result in version 1, and a later version can add them.

## Ground rules

- **Data.** Python only: the standard library plus the published `range_summary_contract`, `derive_weight_series`, and `summary_contract`.
  - Valued days are real weight-series summaries from `derive_weight_series.derive_weight_series`. They are built from synthetic revisions through the published `interpret_source_projection.interpret` with `interpret_weight.PROCESSOR`, as `derive-weight-series@1`'s suite builds them.
  - Days without a value, days of other derivation versions, and damaged bodies come from `summary_contract.build_summary` with synthetic facts, or from `dataclasses.replace` of real summaries.
  - No store is opened.
- **Model.** The suite has its own short model of R8–R10. It works from each fixture day's own facts (its date, state, conditions, and the latest point it was built with), never from the decoder. It compares whole results with the model, including on seeded generated ranges of every period kind up to 366 dates.
- **Markers.** Synthetic marker masses, instants, record identities, dates, and condition text show that no failure or `repr` carries them.
- **Timing.** No test asserts a duration. Subprocesses have only a timeout that guards against a hang.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - the published code, contracts, and packs of the three dependencies and of `interpret-source-projection@1` and `interpret-weight@1`, which their own bindings freeze;
  - `projection/v1/schemas/weight.schema.json`, which the published interpreter loads to build the synthetic revisions, and which `project-source-record@1`'s binding freezes (added at Gate B round 2);
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_compose_weight_range_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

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

## Gate B round 2 resolutions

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

## Gate B round 3 resolutions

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

## Gate B round 4 resolutions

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

## Gate B round 5 resolutions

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

## Scope-map change

The row's dependencies list `summary-contract` (Decision 9), and its outputs name the daily latest-point series, as applied on 2026-12-01. Decision 1's per-day entries replace the separate list of withheld dates, so the outputs cell needs this wording to match: "One entry per given day with its date, state, conditions, and latest point or none, none also when a tied last instant withholds it; the last plotted day's entry as the latest observation in range; and range-summary-contract coverage and condition counts; no average, interpolation, trend, BMI, or change judgment."

## Residuals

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
