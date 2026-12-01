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
  - a failure whose type is exactly `RangeSummaryFailure` or `WeightSeriesFailure` is `weight-range-input-invalid`, and is never inspected;
  - anything else is `weight-range-invariant-violated`. That includes an unexpected exception in this unit's own code, a subclass of either dependency failure, any other `Exception`, a non-control `BaseException` or exception group raised from a dependency call, and a dependency result of an unexpected type (R5, R7).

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
- The other 49 fail. Every failure comes from the stub's `NotImplementedError`:
  - either the error itself;
  - or the suite's refusal check, which finds a `NotImplementedError` where it expects a `WeightRangeFailure`;
  - `test_process_control_propagates` fails because the stub never reads the hostile iterable, so nothing propagates.

  The counts of failing entries, counting subtests, are recorded with the executable pack.
- `tests/unit`, `tests/governance`, and the bound runners of `summary-contract@1`, `range-summary-contract@1`, and `derive-weight-series@1` still pass.

**Passability.** Before freeze, a throwaway reference implementation kept outside the repository must pass every test, and a set of incorrect implementations must each fail at least one. They include at least:
- **Withheld and missing days:**
  - a withheld day plotted with its last resolved weighing;
  - a withheld day or a day without a value given no entry;
  - partial or qualified days given no point.
- **Range latest:** chosen by instant, or withheld after a withheld last day.
- **Derivation versions:** another version accepted, refused as input-invalid, or checked only on valued days.
- **Bodies:**
  - a damaged body skipped;
  - a digest not checked, or checked after decoding;
  - a body on a day without a value accepted;
  - a `measured` withheld day accepted.
- **Values:** a mass rounded or returned as `int`; a count recomputed rather than taken from `summarize_range`.
- **Inputs:**
  - `days=""`, `days={}`, or a bare `RangeDay` accepted;
  - a `ZoneInfo` or naive watermark time accepted;
  - a subclass accepted.
- **Failures:**
  - a caller's forged refusal trusted;
  - a dependency's failure passed through or chained;
  - a dependency's `ValueError` or wrong result type reported as input-invalid;
  - its exact `RangeSummaryFailure` reported as invariant-violated;
  - process control swallowed;
  - input kept in the raising frame.
- **Representations:** a `repr` that shows a date, a record identity, or a state.

The implementer then reviews the pack read-only for tests a correct implementation could not pass, and those findings are resolved before freeze. The approver confirms at Gate B that:
- the pack carries this draft;
- RED is genuine;
- the effects declaration is empty, as the contract says;
- the residuals below are complete.

## Scope-map change

The row's dependencies list `summary-contract` (Decision 9), and its outputs name the daily latest-point series, as applied on 2026-12-01. Decision 1's per-day entries replace the separate list of withheld dates, so the outputs cell needs this wording to match: "One entry per given day with its date, state, conditions, and latest point or none, none also when a tied last instant withholds it; the last plotted day's entry as the latest observation in range; and range-summary-contract coverage and condition counts; no average, interpolation, trend, BMI, or change judgment."

## Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read cannot be intercepted;
- the module never opens a store and uses no private name of its dependencies;
- bodies are read only through `decode_weight_series_body`. The suite checks that the decoder is called once per valued day and that its refusals are translated. An implementation that also parses bodies itself and gives the same answer is caught only in review;
- summaries are trusted as `build_summary` or `decode_summary` returned them (`range-summary-contract@1` Decision 8). R7's body checks catch the body cases above, but a hand-built `HealthSummary` whose header disagrees with its own header bytes or manifest is not caught;
- `RangeSummary` and the decoder's `WeightPoint` keep their own representations. Printed directly, they show dates and record identities. R13 covers only this unit's classes;
- no failure's traceback keeps input inside an object the walker cannot open, such as an itertools iterator.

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
