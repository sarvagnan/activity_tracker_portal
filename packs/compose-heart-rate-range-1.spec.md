# Draft acceptance pack — `compose-heart-rate-range@1`

**Status:** Draft approved by the Operator on 2026-12-01, including every decision below as recommended (Decision 7: the exact mean as a reduced fraction); the executable pack adds the refinements its tests pin down. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6.2 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `compose-heart-rate-range` Governed Scope contract, version 1, in `governance/scopes/compose-heart-rate-range.1.json`. It is a leaf. It depends on the published `range-summary-contract@1` and `derive-heart-rate-summary@1`, and, as Decision 3 recommends, directly on the published `summary-contract@1`. `portal-state-presentation` depends on it.

## What this unit does

`derive-heart-rate-summary@1` writes one daily Heart Rate Health Summary per local date. A `measured` or `partial` day has a body of six exact integers: the sample count, the sum, the minimum and the maximum beats per minute of the samples it counted, and its Duplicate Group counts. It writes no mean (its Decision 11). `range-summary-contract@1` turns a period and its daily summaries into the shared range result, and leaves each measure's aggregate to its compose unit (its Decision 1).

For one period this unit:
- calls `range_summary_contract.summarize_range` with the Heart Rate measure and record type, the period, and the given days, and keeps its result unchanged;
- refuses the range if any given day was built by a derivation version whose body it cannot read;
- reads the body of every date in the result's `valued_dates` strictly;
- adds the daily counts and sums exactly, takes the smallest minimum and the largest maximum, and adds the Duplicate Group counts;
- gives the exact sample-weighted mean as a reduced fraction of the exact sum and the exact count;
- returns one frozen value with the range result, the daily sample populations, and the range sample population.

It is a pure calculation, like `range-summary-contract@1`. Ranges are composed at query time and never stored (ADR 0023).

## What it does not do

- It never averages daily means, and never weights by time, interpolates, resamples, or rounds (ADR 0041). The range mean is the range sum divided by the range count.
- It does not decide periods, check order or membership of days, count states or conditions, or decide `complete`. `range-summary-contract@1` does, and this unit passes its result through unchanged.
- It does not decide which samples a day counts, how ties and Duplicate Groups are resolved, or where a sample belongs. `derive-heart-rate-summary@1` does; this unit reads only the totals its body holds.
- It reads no clock, store, file, or network. It does not choose which days to read or attach publication conditions; its caller does.
- It does not decide how a mean is rounded or shown, or how gaps and states are drawn. The presentation units do.

## Interface

The module `activity_tracker_portal.compose_heart_rate_range` provides frozen dataclasses, one function, one exception, and constants. It imports `range_summary_contract`, `summary_contract`, and `derive_heart_rate_summary`'s `MEASURE`, `RECORD_TYPE`, and `DERIVATION_VERSION`. It reads no clock, store, file, or network.

**Constants.**
- `COMPOSITION_VERSION = "compose-heart-rate-range@1"`.
- `MEASURE` and `RECORD_TYPE`: `derive_heart_rate_summary`'s, the very same objects (`"heart-rate-summary"` and `"heart-rate"`).
- `DERIVATION_VERSIONS = ("derive-heart-rate-summary@1",)`: the derivation versions whose bodies this unit reads (Decision 11).
- `FAILURES = ("heart-rate-range-input-invalid", "heart-rate-range-derivation-unsupported", "heart-rate-range-invariant-violated")`.

**Values.**
- `SamplePopulation(sample_count, sum_beats_per_minute, mean_beats_per_minute, minimum_beats_per_minute, maximum_beats_per_minute, duplicate_groups, duplicate_group_members)`:
  - every field except the mean is an `int`; `sample_count` is at least 1;
  - `mean_beats_per_minute` is a `fractions.Fraction` equal to `sum_beats_per_minute / sample_count`, in lowest terms (Decision 7).
- `DailyPopulation(local_date, population)`: a `date` and its `SamplePopulation`.
- `HeartRateRange(composition_version, range_summary, daily, population)`:
  - `composition_version`: `COMPOSITION_VERSION`;
  - `range_summary`: the `range_summary_contract.RangeSummary` that `summarize_range` returns for the same period and days;
  - `daily`: one `DailyPopulation` per date of `range_summary.valued_dates`, ascending (Decision 10);
  - `population`: the range `SamplePopulation`, or `None` when `valued_dates` is empty (Decision 9).

**Operation.**
- `compose_heart_rate_range(*, period, days) -> HeartRateRange`.
  - `period` is a `range_summary_contract.RangePeriod`, as a period builder returned it.
  - `days` is any iterable of `range_summary_contract.RangeDay` other than a `str`, `bytes`, `bytearray`, or mapping. It is read once.
- `HeartRateRangeFailure(failure)`: its `args` are exactly `(failure,)`. It keeps its name as `failure`, as `SummaryContractFailure` does.

The call to `summarize_range` passes `measure=MEASURE`, `record_type=RECORD_TYPE`, `period`, and the days read from `days`, and is made through the `range_summary_contract` module.

## Terms

- A **valued day** is a given day whose date is in the range result's `valued_dates`: its summary is `measured` or `partial` (`range-summary-contract@1` Decision 2).
- A day's **body** is its summary's `body_bytes`, in the `derive-heart-rate-summary@1` R11 layout.
- A **sample** is one counted contribution in that unit's sense: one sample alone, or one Duplicate Group, which counts once. A sample counted on one date is never counted on another (`derive-heart-rate-summary@1` R8, R9, and Decision 8).

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `leaf`, and version 1. It depends on `range-summary-contract`, `derive-heart-rate-summary`, and `summary-contract`, each at version 1, and nothing else (Decision 3). Its named failures are `heart-rate-range-input-invalid`, an invariant refusal for faults in the caller's input; `heart-rate-range-derivation-unsupported`, a refusal; and `heart-rate-range-invariant-violated`, an invariant refusal for a defect in this unit (Decision 13). Its inputs are `range_period`, `daily_heart_rate_summaries`, and `publication_conditions`, as in `range-summary-contract@1`; the last two arrive together as `RangeDay`s. It has no observable effects, and its effects declaration is empty. It does not contradict the scope-map row.

Proposed tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_is_empty`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Pure and deterministic

- `compose_heart_rate_range` reads only its arguments. It reads no clock, store, file, network, environment, or timezone database, writes nothing, and logs nothing.
- The same arguments give equal results, whatever the process, `TZ`, locale, or hash seed.
- It does not change its input. All dataclasses are frozen.

Proposed tests: `test_same_input_gives_equal_results`, `test_result_ignores_host_timezone_locale_and_hash_seed`, `test_compose_reads_no_clock_or_io`, `test_input_is_not_mutated`, `test_values_are_frozen`.

### R3 — Constants

- The constants hold exactly the values in the Interface, in that order.
- `MEASURE` and `RECORD_TYPE` are `derive_heart_rate_summary`'s objects, and a pair in `summary_contract.MEASURES`. `DERIVATION_VERSIONS` is exactly `(derive_heart_rate_summary.DERIVATION_VERSION,)`.

Proposed tests: `test_constants_are_exact`, `test_measure_and_versions_are_the_derive_units`.

### R4 — The shared range result

- `range_summary` equals what `range_summary_contract.summarize_range(measure=MEASURE, record_type=RECORD_TYPE, period=period, days=...)` returns for the same days, field by field, including value types. This unit adds no state, condition, or completeness of its own (Decision 1).
- `days` may be a list, tuple, set, generator, or other one-shot iterator, and is read once. A `str`, `bytes`, `bytearray`, or mapping is refused, even when empty.
- Anything `summarize_range` refuses, for the period or for the days, is `heart-rate-range-input-invalid`. That includes a day of another measure or record type, a date outside the period, out-of-order or repeated dates, and invalid publication conditions. No `RangeSummaryFailure` reaches the caller.

Proposed tests: `test_range_summary_is_the_shared_result_unchanged`, `test_days_may_be_any_iterable_read_once`, `test_days_the_range_contract_refuses_are_input_invalid`, `test_text_and_bytes_days_are_refused`.

### R5 — Derivation versions

- Every given day's header `derivation_version` must be in `DERIVATION_VERSIONS`, whether or not the day has a value. Otherwise the call is `heart-rate-range-derivation-unsupported` and returns nothing (Decision 11).
- No body is read until every given day's version is checked. So a range with one unsupported day and one malformed body is `heart-rate-range-derivation-unsupported`.
- The processor version in the header is not checked: `derive-heart-rate-summary@1` builds only from `interpret-heart-rate@1` (its Decision 12).

Proposed tests: `test_unsupported_derivation_version_is_refused`, `test_unsupported_version_without_a_value_is_refused`, `test_versions_are_checked_before_any_body_is_read`.

### R6 — Reading the body

For each valued day, the unit reads the body as `derive-heart-rate-summary@1` R11 writes it (Decision 2):
- the bytes are the RFC 8785 canonical JSON of one object with exactly the keys `"duplicate_group_members"`, `"duplicate_groups"`, `"maximum_beats_per_minute"`, `"minimum_beats_per_minute"`, `"sample_count"`, and `"sum_beats_per_minute"`;
- each value is an integer token with no fraction or exponent, from 0 to 2^53 − 1;
- the values agree with each other: `sample_count` is at least 1; the minimum is at most the maximum; `sample_count × minimum ≤ sum ≤ sample_count × maximum`; `duplicate_groups ≤ sample_count`; `duplicate_group_members` is 0 when `duplicate_groups` is 0, and otherwise at least twice `duplicate_groups`.

A valued day whose body is missing, or breaks any of these rules, makes the call `heart-rate-range-input-invalid`, and nothing is returned (Decision 12). The bodies of days without a value are not read. The summary's digests are not checked again (Decision 2).

Proposed tests: `test_body_is_read_exactly`, `test_noncanonical_bodies_are_refused`, `test_inconsistent_body_values_are_refused`, `test_valued_day_without_a_body_is_refused`, `test_bodies_of_days_without_a_value_are_not_read`.

### R7 — Which days contribute

- Exactly the valued days contribute, each with its whole body: `measured` and `partial` days alike (Decision 4).
- A valued day contributes whatever publication conditions it carries (Decision 5).
- A day that is `missing`, `failed`, `quarantined`, `policy-pending`, or `unresolved`, and an absent date, contribute nothing, and are never read as zero.
- Ties, unplaceable samples, withheld records, and excluded origins change nothing here. A day's body already leaves them out, and the range result already counts the day's state and conditions (Decision 6).

Proposed tests: `test_measured_and_partial_days_contribute`, `test_days_with_publication_conditions_contribute`, `test_days_without_a_value_contribute_nothing`, `test_ties_and_withheld_records_change_nothing_at_range_level`.

### R8 — The range sample population

When at least one date is valued, `population` is:
- `sample_count`, `sum_beats_per_minute`, `duplicate_groups`, and `duplicate_group_members`: the exact integer sums of the daily values;
- `minimum_beats_per_minute` and `maximum_beats_per_minute`: the smallest daily minimum and the largest daily maximum (Decision 8);
- `mean_beats_per_minute`: `Fraction(sum_beats_per_minute, sample_count)`, in lowest terms (Decision 7).

Example: day 1 has 2 samples summing to 120 (mean 60); day 2 has 1 sample of 90. The range mean is 210/3 = 70, not the average of daily means, 75.

The sums are Python integers, so a range sum above 2^53 stays exact. With no valued date, `population` is `None`, and no count or value is given as zero (Decision 9).

Proposed tests: `test_population_is_exact_sum_count_min_max`, `test_mean_is_the_exact_fraction_of_sum_and_count`, `test_daily_means_are_never_averaged`, `test_duplicate_counts_are_summed`, `test_sums_beyond_2_53_stay_exact`, `test_no_population_without_a_valued_date`.

### R9 — Daily sample populations

- `daily` has one `DailyPopulation` per date of `range_summary.valued_dates`, in that order, and nothing else (Decision 10).
- Each holds exactly its body's six values, and its mean as `Fraction(sum, sample_count)`.
- The range population is exactly the combination of R8 over `daily`.

Proposed tests: `test_daily_populations_follow_valued_dates`, `test_daily_populations_equal_their_bodies`.

### R10 — A plain value

- `HeartRateRange`, `SamplePopulation`, and `DailyPopulation` have exactly the Interface's fields, in that order. There is no primary state, completeness flag, watermark, bytes, or digest: completeness is `range_summary.complete` alone.
- Field types are exact: `int` counts and values (not `bool`), a `Fraction` mean, a `date`, tuples for `daily`, and `None` only where R8 says.
- The suite compares the whole result with its own reference model on generated ranges up to 366 dates.
- Representations carry no date, instant, or health value (aligned across the four compose units). `HeartRateRange`'s `repr` shows only its class, `composition_version`, `MEASURE`, `RECORD_TYPE`, `range_summary.date_count`, and the number of entries in `daily`; it does not show `range_summary`'s fields. `SamplePopulation`'s and `DailyPopulation`'s reprs show only their class name.

Proposed tests: `test_result_fields_are_exact`, `test_result_value_types_are_exact`, `test_result_matches_reference_model_on_generated_ranges`, `test_reprs_carry_no_dates_or_health_values`.

### R11 — Failure boundary and health-data-free failures

The boundary has two phases, as in the four published derive units.

**Phase 1: reading the arguments.** Before any comparison, hash, ordering, length, or truth test of caller values:
- `days` is refused if it is a `str`, `bytes`, `bytearray`, or mapping, then read once into a tuple;
- every value reachable from `period` and the days has its exact type checked, recursively. The allowed types are exactly `RangePeriod`, `RangeDay`, `HealthSummary`, `SummaryHeader`, `Coverage`, `DataWatermark`, and `DeliveryPosition`; `str`, `int`, `bytes`, `date`, and `None` where their fields allow them; `datetime` whose `tzinfo` is exactly a `datetime.timezone`; `tuple`; and, for `publication_conditions` only, an exact `tuple`, `list`, `set`, or `frozenset` of exact `str`. Subclasses are refused, including subclasses of `str`, `int`, `date`, `tuple`, and of these dataclasses, and a `bool` where an `int` is required.

Any exception raised in this phase is `heart-rate-range-input-invalid`, whatever its class or content. It is never inspected.

**Phase 2: trusted calculation.** After phase 1 no caller code can run.
- Only an exception whose type is exactly this module's private refusal class, raised by this module's code, names a failure. That covers R5's `heart-rate-range-derivation-unsupported` and R6's body refusals, which are `heart-rate-range-input-invalid`.
- Any `RangeSummaryFailure` from `summarize_range`, for the period or the days, is `heart-rate-range-input-invalid`, without reading it. A period that is not an exact `RangePeriod` is already refused in phase 1.
- Any other exception, from this module or from a dependency called on checked input, is `heart-rate-range-invariant-violated`. That includes `BaseExceptionGroup`, `ExceptionGroup`, and other `BaseException`s that are not process control.

**In both phases**, `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`, and their subclasses, propagate unchanged. In phase 1, every other `BaseException`, exception groups included, is `heart-rate-range-input-invalid`.

**The failure raised.**
- It is a fresh `HeartRateRangeFailure`. Its `failure` is the very string object in `FAILURES`, its `args` are exactly `(failure,)`, and `vars(failure)` is exactly `{"failure": failure}`.
- Its `__cause__` and `__context__` are `None`, also when the call is made inside a caller's `except` block, a generator's `throw`, or a context manager's `__exit__`.
- The boundary frame's locals hold no caller data. No local of any frame after the caller's, the failure's `args` and attributes, and its traceback formatted with `capture_locals=True` hold or show any input.
- A failure carries no date, value, identity, version, or bytes.

Proposed tests: `test_failures_carry_only_their_name`, `test_caller_iterable_failures_are_input_invalid`, `test_forged_and_poisoned_refusals_are_input_invalid`, `test_non_control_base_exceptions_and_groups_are_input_invalid`, `test_process_control_propagates`, `test_subclasses_are_refused_before_their_hooks_run`, `test_range_contract_refusal_is_input_invalid`, `test_unexpected_error_after_checks_is_invariant_violated`, `test_active_handler_throw_and_exit_contexts_are_discarded`.

## Decisions for the Operator

1. **What the caller passes, and how this unit uses `range-summary-contract@1`.**
   - **Recommended:** the period and the `RangeDay`s, the same inputs `summarize_range` takes. The measure and record type are fixed to Heart Rate. This unit calls `summarize_range` itself and passes its result through unchanged, so order, membership, and condition checks are written once, in the shared unit.
   - Alternative: the caller passes a `RangeSummary` it already built, plus the bodies. Two inputs could then disagree, and this unit would have to check that they match.
   - Alternative: the caller passes stored bytes, which this unit decodes. Every range would decode up to 366 headers and manifests; `range-summary-contract@1` Decision 8 already rejected that for the shared result.
   - Consequence: whoever reads the daily summaries, a presentation unit through `operational-store@9`, wraps them in `RangeDay`s once and calls this unit.

2. **How this unit reads a day's body.** `derive-heart-rate-summary@1` publishes no body reader.
   - **Recommended:** a strict reader in this unit, for the `derive-heart-rate-summary@1` layout only: canonical bytes, exactly the six keys, integer values below 2^53, and values that agree with each other (R6). The summary's digests are not checked again: the summary is trusted as `build_summary` or `decode_summary` returned it, as in `range-summary-contract@1` Decision 8.
   - Alternative: wait for a `derive-heart-rate-summary@2` that publishes a body reader. One reader would serve both units, but this unit waits behind a new derive version.
   - Alternative: also decode each whole summary again with `decode_summary`. Tampered stored bytes would be caught here too, but the store and presentation reads already decode them, and every range would repeat it.
   - Consequence: the body layout is read in two places, the derive unit that writes it and this unit. R5 ties the reader to the derivation version, so a changed layout cannot be read silently.

3. **A direct dependency on `summary-contract@1`.**
   - **Recommended:** declare it. R11 checks the exact types `HealthSummary`, `SummaryHeader`, `Coverage`, `DataWatermark`, and `DeliveryPosition`, and R5 and R6 read header fields and the body. `range_summary_contract` does not publish those classes in its Interface, so this unit must import `summary_contract`. The scope-map row then lists it (Proposed scope-map change).
   - Alternative: reach the classes through `range_summary_contract`'s module namespace, which imports them but does not publish them. That relies on a name outside a published Interface.
   - Alternative: drop the exact-type checks for the summary and its parts. The boundary would then run caller code during checks, which the derive units' boundary rules out.

4. **Which days contribute, and how much of a `partial` day.**
   - **Recommended:** every valued day (`measured` or `partial`), with its whole body. A `partial` Heart Rate body counts only samples of `contributing` records: tied, unplaceable, selection-unresolved, failed, quarantined, Policy-Pending, and in-conflict records are already left out (`derive-heart-rate-summary@1` R9 and R10). So the whole body is the safe part. ADR 0041 keeps usable contributions "rather than ... discarding valid days". `range-summary-contract@1` Decision 2 already calls these dates usable.
   - Alternative: `measured` days only. The range keeps only complete days, and a day with one tied sample drops its whole population from the range.
   - Alternative: both, but with the population also split into samples from `measured` days and samples from `partial` days. The view could say how many samples came from incomplete days, at the cost of a second population in the result. The range result already counts `partial` dates.
   - Consequence: under the recommendation, a range mean can include days whose populations are incomplete. The range result's state counts and `complete` show that.

5. **Days with a publication condition.**
   - **Recommended:** they contribute like any valued day. A result kept with `refresh-failed`, `newer-evidence-pending`, `conflicted`, `superseded`, `reconciliation-pending`, or `reconciliation-failed` is the prior trusted result that ADR 0030 allows to stay visible when qualified. The range result counts those conditions and is never `complete` with one (`range-summary-contract@1` Decisions 2 and 11).
   - Alternative: leave out every day with a publication condition. An ordinary refresh would empty a Heart Rate range while its daily cards still show those same results.
   - Alternative: leave out only `conflicted` and `superseded` days. The rule would then differ from the shared range result's `valued_dates`, and two places would decide which days are usable.

6. **Ties, unplaceable samples, and excluded origins at range level.**
   - **Recommended:** nothing extra. A day's body never includes them, and its state and evidence conditions (`equal-time-conflict`, `unallocatable-interval`, `selection-unresolved`) are counted by date in the range result.
   - Alternative: give no range mean when any day reports `equal-time-conflict`. One tie anywhere would blank a 90-date view.
   - Alternative: add range-level counts of withheld samples. The daily body does not record them (`derive-heart-rate-summary@1` Decision 2), so they would need a new derive version.

7. **How the exact mean is represented.** Heart Rate values are whole beats per minute, so the sum and count are exact integers and no binary64 sum arises. Their ratio may not end in decimal: 200/3 is 66.666...
   - **Recommended:** carry the exact integer sum and count, and the mean as a `fractions.Fraction` of them in lowest terms (`Fraction(200, 3)`). It is exact, standard-library, and a presentation unit rounds it only when it shows it. It satisfies the row's "exact sample-weighted mean" as written.
   - Alternative: sum and count only, with the mean left to readers, as `derive-heart-rate-summary@1` Decision 11 did for a day. The scope-map row would then change to "from which the sample-weighted mean follows exactly".
   - Alternative: the nearest binary64 `float`. It is rounded, so it is not the exact mean the row asks for.
   - Alternative: a decimal string to a fixed number of places. It is also rounded, and the number of places is a presentation choice.

8. **Minimum, maximum, and Duplicate Group counts.**
   - **Recommended:** the range minimum is the smallest daily minimum and the maximum the largest daily maximum, over valued days only. The Duplicate Group and member counts are summed, so the view can say how many samples were collapsed. A group is counted on one date at most, so the sum never counts one twice.
   - Alternative: leave out the Duplicate Group counts. The result is smaller, but a reader must open every day to see how many samples were collapsed.

9. **A range with no valued day.**
   - **Recommended:** `population` is `None`. No count, sum, mean, minimum, or maximum is given, so nothing reads as zero (ADR 0030). The range result still lists absent dates and counts states.
   - Alternative: a population of zeros with `None` for the mean, minimum, and maximum. A sample count of 0 is true, but a sum of 0 beats per minute looks like a measurement.
   - Alternative: refuse such a range. A view of seven missing days could not be shown.

10. **Daily values in the result.**
    - **Recommended:** include one `DailyPopulation` per valued date. Summary views "initially render daily points" (scope map, Operator surfaces), and this unit already reads every valued body. The presentation units then never parse a Heart Rate body.
    - Alternative: the range population only, as the row lists. A presentation unit would need its own body reader, a third copy of the layout.
    - Consequence: the scope-map row's outputs gain "and the daily sample populations it combines" (Proposed scope-map change).

11. **A day built by a derivation version this unit cannot read.**
    - **Recommended:** refuse the whole range with `heart-rate-range-derivation-unsupported`, a refusal, when any given day names a derivation version outside `DERIVATION_VERSIONS`, valued or not. A new derive version then needs a matching compose version before its ranges show, as `derive-heart-rate-summary@1` Decision 12 does for processors. Days are checked before any body is read.
    - Alternative: check only valued days. A day without a value has no body to read, so its version does not matter to the population. But the range would then silently mix days from a derivation this unit does not know.
    - Alternative: skip such a day, leave it out of the population, and list it in a new field. The range still shows, but a Heart Rate view would quietly cover fewer days after every derive upgrade.
    - Reading such a body as if it were version 1 is ruled out.

12. **A valued day whose body is missing or malformed.**
    - **Recommended:** refuse the whole range with `heart-rate-range-input-invalid`. Under a supported derivation version this can only come from a defect or a forged summary: `build_summary` and `decode_summary` give a valued day a body, and the derive unit writes only valid ones.
    - Alternative: skip the day and list it. A defect would be hidden behind a smaller range.
    - Alternative: treat the day as `unresolved`. That invents a state the shared range result does not have.

13. **Failure names.**
    - **Recommended:** three, the same three names in the same order in all four compose units (aligned across the four compose units), following the derive units' convention: `heart-rate-range-input-invalid` for faults in the caller's input, including anything `summarize_range` refuses; `heart-rate-range-derivation-unsupported` (Decision 11); and `heart-rate-range-invariant-violated` for an unexpected error after the arguments are checked, which can only be a defect in this unit or a dependency (R11). Each carries only its name.
    - Alternative: let `RangeSummaryFailure` pass through. The caller would handle two exception types from one call.
    - Alternative: a separate `heart-rate-range-period-invalid`, mirroring `range-period-invalid`. The Operator's bad custom range is already refused by `range_summary_contract.custom_period` before this unit is called, so here an invalid period is a caller defect.
    - Alternative: two names, with unexpected errors reported as input-invalid. That is what the derive units do for an error outside their own refusals, but it blames the caller for a defect here.

## Proposed scope-map change

Applied with the Operator's approval on 2026-12-01.

For the Operator to apply with this approval, if Decisions 3 and 10 are approved as recommended:
- **Depends on:** `summary-contract` is already in the row, as in all four compose rows, giving `range-summary-contract`, `derive-heart-rate-summary`, `summary-contract`. It comes out again if the Operator declines Decision 3.
- **Inputs:** "Ordered daily Heart Rate Health Summaries carrying exact sums, counts, minima, and maxima, and range-summary-contract inputs." The other three compose rows already name the range-summary-contract inputs.
- **Outputs:** "Exact sample-weighted mean, sample count, global minimum and maximum, and the daily sample populations they combine, with coverage and condition counts; no averaging of daily means, time weighting, or interpolation." (Decision 10.)

If the Operator picks sum and count only under Decision 7, the outputs instead read "Exact sample count and sum, from which the sample-weighted mean follows exactly, ..." as for `derive-heart-rate-summary`.

## Flags for other units

- **`portal-state-presentation` and `render-portal-view`:** they call this unit with `RangeDay`s read through `operational-store@9` and attach the publication conditions. They round `mean_beats_per_minute` for display. Overview's "recent Heart Rate sample range" can use the population's minimum and maximum.
- **`refresh-summary-state`** does not call this unit; ranges are composed at query time (ADR 0023). Its row does not depend on the compose units.
- **A later `derive-heart-rate-summary` version** that changes the body needs a matching `compose-heart-rate-range` version (Decision 11). Publishing a body reader in the derive unit would let both share it (Decision 2).

## Ground rules

- **Data.** Python only, standard library plus the published `range_summary_contract`, `summary_contract`, and `derive_heart_rate_summary`. Every daily summary is built by `derive_heart_rate_summary.derive_heart_rate_summary` from synthetic evidence, or by `summary_contract.build_summary` with a hand-written body where a test needs a body the derive unit would not write. All identities, dates, values, and versions are synthetic. No store is opened.
- **Markers.** Synthetic marker values, dates, versions, and conditions show that no failure carries them.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - the published code, contracts, and packs of the three dependencies, which their own bindings freeze;
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_compose_heart_rate_range_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_compose_heart_rate_range_1.py`: 47 tests, one per proposed name in R1–R11, grouped by requirement;
- the runner `tests/acceptance/run_compose_heart_rate_range_1.sh`, which runs only this suite;
- no fixture files. The suite builds every daily summary while it runs;
- the Interface stub `src/activity_tracker_portal/compose_heart_rate_range.py`:
  - the real constants, with `MEASURE` and `RECORD_TYPE` imported from `derive_heart_rate_summary`;
  - the real frozen dataclasses `SamplePopulation`, `DailyPopulation`, and `HeartRateRange`, with the Interface's fields in its order and R10's representations, and the real `HeartRateRangeFailure`, which keeps its name as `failure`;
  - the imports of the Interface: `range_summary_contract`, `summary_contract`, and `derive_heart_rate_summary`;
  - `compose_heart_rate_range` with keyword-only arguments, raising `NotImplementedError("compose-heart-rate-range@1")`.

**RED, against the stub.**
- 8 tests pass, because they read only the contract, the effects declaration, the scope map, the constants, or dataclasses built directly: the three R1 tests, the two R3 tests, `test_values_are_frozen`, `test_result_fields_are_exact`, and `test_reprs_carry_no_dates_or_health_values`.
- The other 39 fail. Every failure is the stub's `NotImplementedError`. That includes `test_unexpected_error_after_checks_is_invariant_violated` and `test_range_contract_refusal_is_input_invalid`, because the stub never reaches its stand-in for `summarize_range`, `test_process_control_propagates`, because the stub never reads the raising iterable, and the subprocess tests, which compute their expected results in the test process first.
- `tests/unit`, `tests/governance`, and the bound runners of the three dependencies still pass.

**How the suite will check results.** The suite has its own short reference model of R4 to R9 in plain tuples and integers. Its expected range result is computed from the fixture's own facts, not from `summarize_range`, and then compared field by field with what this unit returns. Generated ranges, seeded and fixed, cover every period kind, up to 366 dates, with every primary state, absent dates, publication conditions, Duplicate Groups, and sums above 2^53.

**How the suite will check failures.** It carries the derive units' boundary tests (`tests/unit/test_derive_failure_boundaries.py`) over to this unit's arguments, with the walker of `duplicate-observation-contract@1` and its stated limits:
- caller iterables that raise at `iter` or `next`, with payloads that are dicts, marker strings, or `str` subclasses that look like failure names;
- forged public and private refusals, and subclasses of both whose `args`, `failure`, or `__str__` raise;
- caller-defined `BaseException`s, `BaseExceptionGroup`s, and `ExceptionGroup`s, including a group that wraps `KeyboardInterrupt`;
- `KeyboardInterrupt`, `SystemExit`, `GeneratorExit`, and subclasses of each, which must propagate;
- subclasses of `str`, `int`, `date`, `tuple`, `RangeDay`, `RangePeriod`, `HealthSummary`, and the header's parts, at every field, whose `__eq__`, `__hash__`, `__len__`, `__bool__`, `__lt__`, or `__getattribute__` record a call and raise. The record must stay empty;
- a `tzinfo` subclass in a watermark position;
- each case called normally, inside a caller's `except` block, inside a generator's `throw`, and inside a context manager's `__exit__`;
- stand-ins for `range_summary_contract.summarize_range` that raise a `RangeSummaryFailure` (input-invalid), a `ValueError`, an `ExceptionGroup`, a `BaseExceptionGroup`, or a caller-defined `BaseException` (each invariant-violated). Each stand-in must be called, so the unit calls it through its module.

The purity test is `range-summary-contract@1`'s, with `range_summary_contract`, `summary_contract`, and `derive_heart_rate_summary` preloaded and the daily summaries built before the guarded phase.

The implementer reviews the pack read-only for tests that a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.

## Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read cannot be intercepted;
- the module imports only the three dependencies beyond the standard library, and never opens a store;
- summaries are trusted as `build_summary` or `decode_summary` returned them (Decision 2). A hand-built `HealthSummary` whose body disagrees with its header in a way R6 cannot see, such as a body whose count does not match the samples the derive unit would count, is not caught;
- the beats-per-minute bounds of `interpret-heart-rate@1` are not checked again. This unit has no dependency on it, and R6's consistency rules hold for any non-negative integers;
- adding daily populations never counts one sample twice only because `derive-heart-rate-summary@1` counts each sample on one date at most;
- no failure's traceback keeps input inside an object the suite's walker cannot open, such as an itertools iterator.

Left to other units:
- reading daily summaries for a range, building `RangeDay`s, and attaching publication conditions: `operational-store@9` and the presentation units;
- rounding and showing the mean, and the Overview's recent Heart Rate range: `render-portal-view` and `portal-state-presentation`;
- periods, the state and condition counts, and `complete`: `range-summary-contract@1`;
- a body reader shared with the derive unit: a later `derive-heart-rate-summary` version (Decision 2);
- the scope-map wording above: the Operator, with this approval.
