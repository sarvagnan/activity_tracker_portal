# Draft acceptance pack — `compose-heart-rate-range@1`

**Status:** Draft approved by the Operator on 2026-12-01, including every decision below as recommended (Decision 7: the exact mean as a reduced fraction); the executable pack adds the refinements its tests pin down. Amended at Gate A on 2026-12-01 after the recommendation reviewers' takes (GPT 6.2 Astra, Claude Fable, Gemini Neon): one entry for every given day with its state and conditions, stricter body readers, one input rule across the four compose units, and corrected failure wording. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6.2 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `compose-heart-rate-range` Governed Scope contract, version 1, in `governance/scopes/compose-heart-rate-range.1.json`. It is a leaf. It depends on the published `range-summary-contract@1`, `derive-heart-rate-summary@1`, and `summary-contract@1` (Decision 3). `portal-state-presentation` depends on it and calls it.

## What this unit does

`derive-heart-rate-summary@1` writes one daily Heart Rate Health Summary per local date. A `measured` or `partial` day has a body of six exact integers: the sample count, the sum, the minimum and the maximum beats per minute of the samples it counted, and its Duplicate Group counts. It writes no mean (its Decision 11). `range-summary-contract@1` turns a period and its daily summaries into the shared range result, and leaves each measure's aggregate to its compose unit (its Decision 1).

For one period this unit:
- calls `range_summary_contract.summarize_range` with the Heart Rate measure and record type, the period, and the given days, and keeps its result unchanged;
- refuses the range if any given day was built by a derivation version whose body it cannot read;
- checks every given day's body and body digest, and reads the body of every valued day strictly;
- adds the daily counts and sums exactly, takes the smallest minimum and the largest maximum, and adds the Duplicate Group counts;
- gives the exact sample-weighted mean as a reduced fraction of the exact sum and the exact count;
- returns one frozen value with the range result, one entry per given day with its state, conditions, and sample population, and the range sample population.

It is a pure calculation, like `range-summary-contract@1`. Ranges are composed at query time and never stored (ADR 0023).

## What it does not do

- It never averages daily means, and never weights by time, interpolates, resamples, or rounds (ADR 0041). The range mean is the range sum divided by the range count.
- It does not decide periods, check order or membership of days, count states or conditions, or decide `complete`. `range-summary-contract@1` does, and this unit passes its result through unchanged.
- It does not decide which samples a day counts, how ties and Duplicate Groups are resolved, or where a sample belongs. `derive-heart-rate-summary@1` does; this unit reads only the totals its body holds.
- It reads no clock, store, file, or network. It does not choose which days to read or attach publication conditions; `portal-state-presentation` does, through `operational-store@9`'s reads. `refresh-summary-state` never calls this unit.
- It does not check processor versions, only derivation versions (R5).
- It does not decide how a mean is rounded or shown, or how gaps and states are drawn. The presentation units do.

## Interface

The module `activity_tracker_portal.compose_heart_rate_range` provides frozen dataclasses, one function, one exception, and constants. It imports `range_summary_contract`, `summary_contract`, and `derive_heart_rate_summary`'s `MEASURE`, `RECORD_TYPE`, and `DERIVATION_VERSION`. It uses no private name of any dependency. It reads no clock, store, file, or network.

**Constants.**
- `COMPOSITION_VERSION = "compose-heart-rate-range@1"`.
- `MEASURE` and `RECORD_TYPE`: `derive_heart_rate_summary`'s, the very same objects (`"heart-rate-summary"` and `"heart-rate"`).
- `SUPPORTED_DERIVATION_VERSIONS = ("derive-heart-rate-summary@1",)`: the derivation versions whose bodies this unit reads (Decision 11).
- `FAILURES = ("heart-rate-range-input-invalid", "heart-rate-range-derivation-unsupported", "heart-rate-range-invariant-violated")`.

**Values.**
- `SamplePopulation(sample_count, sum_beats_per_minute, mean_beats_per_minute, minimum_beats_per_minute, maximum_beats_per_minute, duplicate_groups, duplicate_group_members)`:
  - every field except the mean is an `int`; `sample_count` is at least 1;
  - `mean_beats_per_minute` is a `fractions.Fraction` equal to `sum_beats_per_minute / sample_count`, in lowest terms (Decision 7).
- `HeartRateDay(local_date, primary_state, evidence_conditions, publication_conditions, population)`: one given day.
  - `local_date`, `primary_state`, and `evidence_conditions` are the summary header's, the last as its tuple;
  - `publication_conditions` is a tuple of the day's publication conditions, each once, in `summary_contract.PUBLICATION_CONDITIONS` order;
  - `population` is the day's `SamplePopulation` when the day is valued, and otherwise `None`.
- `HeartRateRange(composition_version, range_summary, days, population)`:
  - `composition_version`: `COMPOSITION_VERSION`;
  - `range_summary`: the `range_summary_contract.RangeSummary` that `summarize_range` returns for the same period and days;
  - `days`: one `HeartRateDay` per given day, in ascending date order. An absent date has no entry; it stays in `range_summary.absent_dates` (Decision 10);
  - `population`: the range `SamplePopulation`, or `None` when no day is valued (Decision 9).

**Operation.**
- `compose_heart_rate_range(*, period, days) -> HeartRateRange`.
  - `period` is a `range_summary_contract.RangePeriod`, as a period builder returned it.
  - `days` is any iterable of `range_summary_contract.RangeDay` except a `str`, `bytes`, `bytearray`, any `Mapping` (even empty), `None`, or a bare `RangeDay`. It is copied to a tuple, so it is read once.
- `HeartRateRangeFailure(failure)`: its `args` are exactly `(failure,)`. It keeps its name as `failure`, as `SummaryContractFailure` does.

The call to `summarize_range` passes `measure=MEASURE`, `record_type=RECORD_TYPE`, `period`, and the checked days, each with its publication conditions copied to a tuple. It is made through the `range_summary_contract` module.

## Terms

- A **valued day** is a given day whose date is in the range result's `valued_dates`: its summary is `measured` or `partial` (`range-summary-contract@1` Decision 2).
- A day's **body** is its summary's `body_bytes`, in the `derive-heart-rate-summary@1` R11 layout, and its **body digest** is its header's `body_sha256`.
- A **sample** is one counted contribution in that unit's sense: one sample alone, or one Duplicate Group, which counts once. A sample counted on one date is never counted on another (`derive-heart-rate-summary@1` R8, R9, and Decision 8).

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `leaf`, and version 1. It depends on `range-summary-contract`, `derive-heart-rate-summary`, and `summary-contract`, each at version 1, and nothing else (Decision 3). Its named failures are `heart-rate-range-input-invalid`, an invariant refusal meaning the input could not be composed; `heart-rate-range-derivation-unsupported`, a refusal; and `heart-rate-range-invariant-violated`, an invariant refusal meaning an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency (Decision 13). Its inputs are `range_period`, `daily_heart_rate_summaries`, and `publication_conditions`, as in `range-summary-contract@1`; the last two arrive together as `RangeDay`s. It has no observable effects, and its effects declaration is empty. It does not contradict the scope-map row.

Proposed tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_is_empty`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Pure and deterministic

- `compose_heart_rate_range` reads only its arguments. It reads no clock, store, file, network, environment, or timezone database, writes nothing, and logs nothing.
- The same arguments give equal results, whatever the process, `TZ`, locale, or hash seed.
- It does not change its input. All dataclasses are frozen.

Proposed tests: `test_same_input_gives_equal_results`, `test_result_ignores_host_timezone_locale_and_hash_seed`, `test_compose_reads_no_clock_or_io`, `test_input_is_not_mutated`, `test_values_are_frozen`.

### R3 — Constants

- The constants hold exactly the values in the Interface, in that order.
- `MEASURE` and `RECORD_TYPE` are `derive_heart_rate_summary`'s objects, and a pair in `summary_contract.MEASURES`. `SUPPORTED_DERIVATION_VERSIONS` is exactly `(derive_heart_rate_summary.DERIVATION_VERSION,)`.

Proposed tests: `test_constants_are_exact`, `test_measure_and_versions_are_the_derive_units`.

### R4 — The shared range result and the arguments

- `range_summary` equals what `range_summary_contract.summarize_range(measure=MEASURE, record_type=RECORD_TYPE, period=period, days=...)` returns for the same days, field by field, including value types. This unit adds no state, condition, or completeness of its own (Decision 1).
- `days` may be a list, tuple, set, generator, or other one-shot iterator, and is read once. Before it is iterated, a `str`, `bytes`, `bytearray`, any `Mapping` (even empty), `None`, and a bare `RangeDay` are refused as `heart-rate-range-input-invalid`.
- Each day's `publication_conditions` must be an exact `list`, `tuple`, `set`, or `frozenset` of exact `str`. It is copied to a tuple before `summarize_range` sees it. Anything else is `heart-rate-range-input-invalid`.
- Anything `summarize_range` refuses, for the period or for the days, is `heart-rate-range-input-invalid`. That includes a day of another measure or record type, a date outside the period, out-of-order or repeated dates, and unknown publication conditions. No `RangeSummaryFailure` reaches the caller.

Proposed tests: `test_range_summary_is_the_shared_result_unchanged`, `test_days_may_be_any_iterable_read_once`, `test_disallowed_days_containers_are_refused`, `test_publication_condition_containers_are_checked`, `test_days_the_range_contract_refuses_are_input_invalid`.

### R5 — Derivation versions

- Every given day's header `derivation_version` must be in `SUPPORTED_DERIVATION_VERSIONS`, whether or not the day has a value. Otherwise the call is `heart-rate-range-derivation-unsupported` and returns nothing (Decision 11).
- No body or body digest is checked until every given day's version is checked. So a range with one unsupported day and one malformed body is `heart-rate-range-derivation-unsupported`.
- Processor versions are not checked. Only derivation versions are: `derive-heart-rate-summary@1` builds only from `interpret-heart-rate@1` (its Decision 12).

Proposed tests: `test_unsupported_derivation_version_is_refused`, `test_unsupported_version_without_a_value_is_refused`, `test_versions_are_checked_before_any_body_is_read`.

### R6 — Bodies and body digests

Every given day's body is checked (Decision 2):
- a day without a value has `body_bytes` and `body_sha256` both `None`;
- a valued day has `body_bytes`, and `hashlib.sha256(body_bytes).hexdigest()` equals its `body_sha256`.

For each valued day, the unit reads the body as `derive-heart-rate-summary@1` R11 writes it:
- **Canonical JSON, checked by this unit.** It parses the bytes strictly as UTF-8 JSON, re-encodes the parsed value with its own RFC 8785 encoder, and requires the same bytes. It never uses `summary_contract`'s private helpers. The value is one object with exactly the keys `"duplicate_group_members"`, `"duplicate_groups"`, `"maximum_beats_per_minute"`, `"minimum_beats_per_minute"`, `"sample_count"`, and `"sum_beats_per_minute"`.
- **Integers.** Each value is an integer token with no sign, fraction, or exponent, from 0 to 2^53 − 1.
- **Beats per minute.** The minimum and maximum lie from 1 to 300 inclusive, `interpret-heart-rate@1`'s domain, stated here as literals.
- **Attainable extrema.** With `count`, `minimum`, `maximum`, and `sum` the body's values:
  - `count` is at least 1;
  - when `count` is 1, `minimum == maximum == sum`;
  - when `count` is 2 or more, `minimum ≤ maximum` and `minimum + maximum + (count − 2) × minimum ≤ sum ≤ minimum + maximum + (count − 2) × maximum`.

  One sample sits at each reported extreme, and the other `count − 2` lie between them. A one-sample body with minimum 60, maximum 80, and sum 70 is refused.
- **Duplicate Groups.** `duplicate_groups ≤ count`, and `duplicate_group_members` is 0 when `duplicate_groups` is 0, and otherwise at least twice `duplicate_groups`.

A day that breaks any rule of R6 makes the call `heart-rate-range-input-invalid`, and nothing is returned (Decision 12). Every body fault, including bytes that are not UTF-8, a document that is not JSON, a repeated key, and `NaN`, is raised as this module's own refusal. The unit never relies on a `ValueError` or similar raised by `json` or `int()`, which R11 would report as `heart-rate-range-invariant-violated`.

Proposed tests: `test_body_is_read_exactly`, `test_real_derived_bodies_are_accepted`, `test_noncanonical_bodies_are_refused`, `test_body_faults_are_this_units_refusals`, `test_body_digest_must_match_the_header`, `test_days_without_a_value_carry_no_body_or_digest`, `test_valued_day_without_a_body_is_refused`, `test_values_outside_1_to_300_are_refused`, `test_unattainable_extrema_and_sums_are_refused`, `test_inconsistent_group_counts_are_refused`.

### R7 — Which days contribute

- Exactly the valued days contribute, each with its whole body: `measured` and `partial` days alike (Decision 4).
- A valued day contributes whatever publication conditions it carries (Decision 5).
- A day that is `missing`, `failed`, `quarantined`, `policy-pending`, or `unresolved`, and an absent date, contribute nothing, and are never read as zero.
- Ties, unplaceable samples, withheld records, and excluded origins change nothing here. A day's body already leaves them out, and the range result and the day's entry already carry the day's state and conditions (Decision 6).

Proposed tests: `test_measured_and_partial_days_contribute`, `test_days_with_publication_conditions_contribute`, `test_days_without_a_value_contribute_nothing`, `test_ties_and_withheld_records_change_nothing_at_range_level`.

### R8 — The range sample population

When at least one day is valued, `population` is:
- `sample_count`, `sum_beats_per_minute`, `duplicate_groups`, and `duplicate_group_members`: the exact integer sums of the daily values;
- `minimum_beats_per_minute` and `maximum_beats_per_minute`: the smallest daily minimum and the largest daily maximum (Decision 8);
- `mean_beats_per_minute`: `Fraction(sum_beats_per_minute, sample_count)`, in lowest terms (Decision 7).

Example: day 1 has 2 samples summing to 120 (mean 60); day 2 has 1 sample of 90. The range mean is 210/3 = 70, not the average of daily means, 75.

The sums are Python integers, so a range sum above 2^53 stays exact. With no valued day, `population` is `None`, and no count or value is given as zero (Decision 9).

Proposed tests: `test_population_is_exact_sum_count_min_max`, `test_mean_is_the_exact_fraction_of_sum_and_count`, `test_daily_means_are_never_averaged`, `test_duplicate_counts_are_summed`, `test_sums_beyond_2_53_stay_exact`, `test_no_population_without_a_valued_date`.

### R9 — One entry per given day

- `days` has one `HeartRateDay` per given `RangeDay`, in ascending date order, and nothing else. Absent dates have no entry (Decision 10).
- Each entry's `local_date`, `primary_state`, and `evidence_conditions` are its header's. Its `publication_conditions` are the day's, each once, in `PUBLICATION_CONDITIONS` order.
- A valued day's `population` holds exactly its body's six values and its mean as `Fraction(sum, sample_count)`. Every other day's `population` is `None`. Heart Rate has no valued day whose figures are withheld.
- The range population is exactly the combination of R8 over the entries' populations.

Proposed tests: `test_one_entry_per_given_day_in_date_order`, `test_entries_carry_state_and_conditions`, `test_entry_populations_equal_their_bodies`.

### R10 — A plain value

- `HeartRateRange`, `HeartRateDay`, and `SamplePopulation` have exactly the Interface's fields, in that order. There is no completeness flag, watermark, bytes, or digest: completeness is `range_summary.complete` alone.
- Field types are exact: `int` counts and values (not `bool`), a `Fraction` mean, a `date`, `str` states and conditions, tuples for `days` and the condition fields, and `None` only where R8 and R9 say.
- The suite compares the whole result with its own reference model on generated ranges up to 366 dates.
- Representations (aligned across the four compose units). Every class this unit defines shows only its class name, composition version, measure, record type, and counts, and never a date, instant, health value, record identity, or condition text:
  - `HeartRateRange`: its class, `composition_version`, `MEASURE`, `RECORD_TYPE`, `range_summary.date_count`, and the number of entries in `days`;
  - `HeartRateDay` and `SamplePopulation`: their class name only;
  - `HeartRateRangeFailure`: its class and its failure name.

  The promise covers only this unit's own classes. `range_summary`'s own `repr`, and the `repr` of a `date` or `Fraction` field read directly, are `range-summary-contract@1`'s and Python's (Residuals).

Proposed tests: `test_result_fields_are_exact`, `test_result_value_types_are_exact`, `test_result_matches_reference_model_on_generated_ranges`, `test_reprs_carry_no_dates_or_health_values`.

### R11 — Failure boundary and health-data-free failures

The boundary has two phases, as in the four published derive units.

**Phase 1: reading the arguments.** Before any comparison, hash, ordering, length, or truth test of caller values:
- `days` is refused if it is a `str`, `bytes`, `bytearray`, `Mapping`, `None`, or bare `RangeDay`, and otherwise copied to a tuple;
- every value reachable from `period` and the days has its exact type checked, recursively. The allowed types are exactly `RangePeriod`, `RangeDay`, `HealthSummary`, `SummaryHeader`, `Coverage`, `DataWatermark`, and `DeliveryPosition`; `str`, `int`, `bytes`, `date`, and `None` where their fields allow them; `datetime` whose `tzinfo` is `datetime.timezone.utc` itself (an identity check), since `summary_contract` always emits UTC; `tuple`; and, for `publication_conditions` only, an exact `list`, `tuple`, `set`, or `frozenset` of exact `str`, copied to a tuple. Subclasses are refused, including subclasses of `str`, `int`, `date`, `tuple`, and of these dataclasses, and a `bool` where an `int` is required.

Any exception raised in this phase is `heart-rate-range-input-invalid`, whatever its class or content, exception groups included. It is never inspected.

**Phase 2: trusted calculation.** After phase 1 no caller code can run.
- Only an exception whose type is exactly this module's private refusal class, raised by this module's code, names a failure. That covers R5's `heart-rate-range-derivation-unsupported` and R6's body refusals, which are `heart-rate-range-input-invalid`.
- An exception whose type is exactly `RangeSummaryFailure` (`type(exc) is RangeSummaryFailure`), from `summarize_range`, is `heart-rate-range-input-invalid`, without reading it.
- A subclass of `RangeSummaryFailure`, any other exception, and a `summarize_range` result whose type is not exactly `RangeSummary` are `heart-rate-range-invariant-violated`. That includes `BaseExceptionGroup`, `ExceptionGroup`, and other `BaseException`s that are not process control.

**In both phases**, `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`, and their subclasses, propagate unchanged.

**Precedence.** When a call has several faults, the first in this order wins: a phase 1 fault; then `summarize_range`'s refusal; then an unsupported derivation version; then a body or body-digest fault.

**What the names mean** (Decision 13). `heart-rate-range-input-invalid` means the input could not be composed. That includes any refusal a dependency gave, which may itself hide a defect in that dependency, because the published dependencies translate their own defects into their refusal. `heart-rate-range-invariant-violated` means an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency. Neither claims more. This differs on purpose from the derive units, where an unexpected exception after the checks is input-invalid.

**The failure raised.**
- It is a fresh `HeartRateRangeFailure`. Its `failure` is the very string object in `FAILURES`, its `args` are exactly `(failure,)`, and `vars(failure)` is exactly `{"failure": failure}`.
- Its `__cause__` and `__context__` are `None`, also when the call is made inside a caller's `except` block, a generator's `throw`, or a context manager's `__exit__`.
- The boundary frame's locals hold no caller data. No local of any frame after the caller's, the failure's `args` and attributes, and its traceback formatted with `capture_locals=True` hold or show any input.
- A failure carries no date, value, identity, version, or bytes.

Proposed tests: `test_failures_carry_only_their_name`, `test_caller_iterable_failures_are_input_invalid`, `test_forged_and_poisoned_refusals_are_input_invalid`, `test_non_control_base_exceptions_and_groups_are_input_invalid`, `test_process_control_propagates`, `test_subclasses_are_refused_before_their_hooks_run`, `test_watermark_times_must_be_utc`, `test_range_contract_refusal_is_input_invalid`, `test_dependency_refusal_subclass_or_wrong_result_is_invariant_violated`, `test_unexpected_error_after_checks_is_invariant_violated`, `test_failure_precedence_is_fixed`, `test_active_handler_throw_and_exit_contexts_are_discarded`.

## Decisions for the Operator

1. **What the caller passes, and how this unit uses `range-summary-contract@1`.**
   - **Recommended:** the period and the `RangeDay`s, the same inputs `summarize_range` takes. The measure and record type are fixed to Heart Rate. This unit calls `summarize_range` itself and passes its result through unchanged, so order, membership, and condition checks are written once, in the shared unit.
   - Alternative: the caller passes a `RangeSummary` it already built, plus the bodies. Two inputs could then disagree, and this unit would have to check that they match.
   - Alternative: the caller passes stored bytes, which this unit decodes. Every range would decode up to 366 headers and manifests; `range-summary-contract@1` Decision 8 already rejected that for the shared result.
   - Consequence: `portal-state-presentation` reads the daily summaries through `operational-store@9`, wraps them in `RangeDay`s once, and calls this unit. `refresh-summary-state` never calls it.
   - Amended at Gate A on 2026-12-01 after the recommendation reviewers' takes: the containers refused as `days` are one rule across the four compose units: `str`, `bytes`, `bytearray`, any `Mapping` (even empty), `None`, and a bare `RangeDay`, refused before iterating (R4).

2. **How this unit reads a day's body.** `derive-heart-rate-summary@1` publishes no body reader.
   - **Recommended:** a strict reader in this unit, for the `derive-heart-rate-summary@1` layout only (R6). It checks every given day's body digest: a valued day's `body_sha256` must match its body, and a day without a value has neither body nor digest. It checks canonical JSON itself, by re-encoding, and never uses `summary_contract`'s private helpers. It requires values from 1 to 300 beats per minute, extrema a real population can reach, and consistent Duplicate Group counts. Each rule refuses only a summary the published derive unit can never produce.
   - Amended at Gate A on 2026-12-01 after the recommendation reviewers' takes. The earlier recommendation, replaced: a reader that did not check digests, trusted the summary as `build_summary` or `decode_summary` returned it, did not check the 1 to 300 domain, and bounded the sum only by `count × minimum ≤ sum ≤ count × maximum`. That accepted a one-sample body with minimum 60, maximum 80, and sum 70 (Astra's case).
   - Alternative: wait for a `derive-heart-rate-summary@2` that publishes a body reader. One reader would serve both units, but this unit waits behind a new derive version.
   - Alternative: also decode each whole summary again with `decode_summary`. Tampered header and manifest bytes would be caught here too, but the store and presentation reads already decode them, and every range would repeat it.
   - Consequence: the body layout is read in two places, the derive unit that writes it and this unit. R5 ties the reader to the derivation version, so a changed layout cannot be read silently.

3. **A direct dependency on `summary-contract@1`.**
   - **Recommended:** declare it. R11 checks the exact types `HealthSummary`, `SummaryHeader`, `Coverage`, `DataWatermark`, and `DeliveryPosition`, and R5, R6, and R9 read header fields and the body. `range_summary_contract` does not publish those classes in its Interface, so this unit must import `summary_contract`. The scope-map row lists it.
   - Alternative: reach the classes through `range_summary_contract`'s module namespace, which imports them but does not publish them. That relies on a name outside a published Interface.
   - Alternative: drop the exact-type checks for the summary and its parts. The boundary would then run caller code during checks, which the derive units' boundary rules out.

4. **Which days contribute, and how much of a `partial` day.**
   - **Recommended:** every valued day (`measured` or `partial`), with its whole body. A `partial` Heart Rate body counts only samples of `contributing` records: tied, unplaceable, selection-unresolved, failed, quarantined, Policy-Pending, and in-conflict records are already left out (`derive-heart-rate-summary@1` R9 and R10). So the whole body is the safe part. ADR 0041 keeps usable contributions "rather than ... discarding valid days". `range-summary-contract@1` Decision 2 already calls these dates usable.
   - Alternative: `measured` days only. The range keeps only complete days, and a day with one tied sample drops its whole population from the range.
   - Alternative: both, but with the population also split into samples from `measured` days and samples from `partial` days. The view could say how many samples came from incomplete days, at the cost of a second population in the result. The range result already counts `partial` dates, and each day's entry carries its state.
   - Consequence: a range mean can include days whose populations are incomplete. The range result's state counts, each day's entry, and `complete` show that.

5. **Days with a publication condition.**
   - **Recommended:** they contribute like any valued day. A result kept with `refresh-failed`, `newer-evidence-pending`, `conflicted`, `superseded`, `reconciliation-pending`, or `reconciliation-failed` is the prior trusted result that ADR 0030 allows to stay visible when qualified. The range result counts those conditions and is never `complete` with one (`range-summary-contract@1` Decisions 2 and 11), and the day's entry names them.
   - Alternative: leave out every day with a publication condition. An ordinary refresh would empty a Heart Rate range while its daily cards still show those same results.
   - Alternative: leave out only `conflicted` and `superseded` days. The rule would then differ from the shared range result's `valued_dates`, and two places would decide which days are usable.

6. **Ties, unplaceable samples, and excluded origins at range level.**
   - **Recommended:** nothing extra. A day's body never includes them, and its state and evidence conditions (`equal-time-conflict`, `unallocatable-interval`, `selection-unresolved`) are counted by date in the range result and shown on the day's entry.
   - Alternative: give no range mean when any day reports `equal-time-conflict`. One tie anywhere would blank a 90-date view.
   - Alternative: add range-level counts of withheld samples. The daily body does not record them (`derive-heart-rate-summary@1` Decision 2), so they would need a new derive version.

7. **How the exact mean is represented.** Heart Rate values are whole beats per minute, so the sum and count are exact integers and no binary64 sum arises. Their ratio may not end in decimal: 200/3 is 66.666...
   - **Recommended:** carry the exact integer sum and count, and the mean as a `fractions.Fraction` of them in lowest terms (`Fraction(200, 3)`). It is exact, standard-library, and a presentation unit rounds it only when it shows it. It satisfies the row's "exact sample-weighted mean" as written.
   - Alternative: sum and count only, with the mean left to readers, as `derive-heart-rate-summary@1` Decision 11 did for a day. The scope-map row would then say "from which the sample-weighted mean follows exactly".
   - Alternative: the nearest binary64 `float`. It is rounded, so it is not the exact mean the row asks for.
   - Alternative: a decimal string to a fixed number of places. It is also rounded, and the number of places is a presentation choice.

8. **Minimum, maximum, and Duplicate Group counts.**
   - **Recommended:** the range minimum is the smallest daily minimum and the maximum the largest daily maximum, over valued days only. The Duplicate Group and member counts are summed, so the view can say how many samples were collapsed: members minus groups were removed by collapsing. A group is counted on one date at most, so the sum never counts one twice.
   - Alternative: leave out the Duplicate Group counts. The result is smaller, but a reader must open every day to see how many samples were collapsed.

9. **A range with no valued day.**
   - **Recommended:** `population` is `None`. No count, sum, mean, minimum, or maximum is given, so nothing reads as zero (ADR 0030). The range result still lists absent dates and counts states, and each given day still has its entry.
   - Alternative: a population of zeros with `None` for the mean, minimum, and maximum. A sample count of 0 is true, but a sum of 0 beats per minute looks like a measurement.
   - Alternative: refuse such a range. A view of seven missing days could not be shown.

10. **Per-day entries in the result.**
    - **Recommended:** one `HeartRateDay` for every given day, in date order: its date, primary state, evidence conditions, publication conditions, and sample population, or `None` when the day has no value. Absent dates get no entry and stay in `range_summary.absent_dates`. A chart can then mark a `partial` or `refresh-failed` day from this result alone, and the presentation units never parse a Heart Rate body. The field is `days`, as in all four compose units.
    - Amended at Gate A on 2026-12-01 after the recommendation reviewers' takes; the Operator chose an entry for every given day. The earlier recommendation, replaced: a field `daily` with one `DailyPopulation(local_date, population)` per valued day only, carrying no state or conditions, so a view had to join each point back to its day.
    - Alternative: one entry per valued day only, with its state and conditions. Days without a value would be visible only as counts.
    - Alternative: the range population only, as the row first listed. A presentation unit would need its own body reader, a third copy of the layout.

11. **A day built by a derivation version this unit cannot read.**
    - **Recommended:** refuse the whole range with `heart-rate-range-derivation-unsupported`, a refusal, when any given day names a derivation version outside `SUPPORTED_DERIVATION_VERSIONS`, valued or not. A new derive version then needs a matching compose version before its ranges show, as `derive-heart-rate-summary@1` Decision 12 does for processors. Days are checked after `summarize_range` and before any body or digest is checked (R11's precedence, the same in all four compose units).
    - Alternative: check only valued days. A day without a value has no body to read, so its version does not matter to the population. But the range would then silently mix days from a derivation this unit does not know.
    - Alternative: skip such a day, leave it out of the population, and list it in a new field. The range still shows, but a Heart Rate view would quietly cover fewer days after every derive upgrade.
    - Reading such a body as if it were version 1 is ruled out.

12. **A day whose body or body digest is wrong.**
    - **Recommended:** refuse the whole range with `heart-rate-range-input-invalid`: a valued day with no body, a malformed body, or a digest that does not match, and a day without a value that has a body or digest. Under a supported derivation version this can only come from a defect or a forged summary: `build_summary` and `decode_summary` give exactly the valued days a body and its digest, and the derive unit writes only valid ones.
    - Alternative: skip the day and list it. A defect would be hidden behind a smaller range.
    - Alternative: treat the day as `unresolved`. That invents a state the shared range result does not have.

13. **Failure names and what they mean.**
    - **Recommended:** three, the same three names in the same order in all four compose units. `heart-rate-range-input-invalid` means the input could not be composed, including anything `summarize_range` refuses, which may itself hide a defect in that dependency. `heart-rate-range-derivation-unsupported` is Decision 11. `heart-rate-range-invariant-violated` means an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency: a `RangeSummaryFailure` subclass, any other exception, or a result that is not exactly a `RangeSummary` (R11). Each carries only its name. This deliberately differs from the derive units, where an unexpected exception after the checks is input-invalid.
    - Amended at Gate A on 2026-12-01 after the recommendation reviewers' takes. The earlier recommendation said invariant-violated "can only be a defect in this unit or a dependency" and did not say how a dependency refusal is recognized. It now recognizes `RangeSummaryFailure` by exact type only, and claims no more than the names can show.
    - Alternative: let `RangeSummaryFailure` pass through. The caller would handle two exception types from one call.
    - Alternative: a separate `heart-rate-range-period-invalid`, mirroring `range-period-invalid`. The Operator's bad custom range is already refused by `range_summary_contract.custom_period` before this unit is called, so here an invalid period is a caller defect.
    - Alternative: two names, with unexpected errors reported as input-invalid, as in the derive units. It blames the input for what may be a defect.

## Scope-map wording

Applied with the Operator's approval on 2026-12-01:
- **Depends on:** `range-summary-contract`, `derive-heart-rate-summary`, `summary-contract` (Decision 3).
- **Inputs:** "Ordered daily Heart Rate Health Summaries carrying exact sums, counts, minima, and maxima, and range-summary-contract inputs."
- **Outputs:** "Exact sample-weighted mean, sample count, global minimum and maximum, and one entry per given day with its state, conditions, and sample population, with coverage and condition counts; no averaging of daily means, time weighting, or interpolation." This follows Decision 10 as amended at Gate A; the row applied before the amendment said "the daily sample populations they combine".

## Flags for other units

- **`portal-state-presentation`** calls this unit with `RangeDay`s read through `operational-store@9` and attaches the publication conditions. It rounds `mean_beats_per_minute` for display, and can mark each day from its entry. Overview's "recent Heart Rate sample range" can use the population's minimum and maximum.
- **`refresh-summary-state`** never calls this unit; ranges are composed at query time (ADR 0023). Its row does not depend on the compose units.
- **A later `derive-heart-rate-summary` version** that changes the body needs a matching `compose-heart-rate-range` version (Decision 11, Residuals). Publishing a body reader in the derive unit would let both share it (Decision 2).

## Ground rules

- **Data.** Python only, standard library plus the published `range_summary_contract`, `summary_contract`, and `derive_heart_rate_summary`. Every daily summary is built by `derive_heart_rate_summary.derive_heart_rate_summary` from synthetic evidence, or by `summary_contract.build_summary` with a hand-written body where a test needs a body the derive unit would not write. A summary with a wrong digest, or a stray body on a day without a value, is a `HealthSummary` built by hand from such a summary. All identities, dates, values, and versions are synthetic. No store is opened.
- **Markers.** Synthetic marker values, dates, versions, and conditions show that no failure or `repr` carries them.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - `projection/v1/vectors/positive.json`, whose `heart-rate-maximal` vector the suite reads, whole, to build the synthetic Heart Rate projections the published processor interprets, and `projection/v1/schemas/heart-rate.schema.json`, which that processor reads to check them. `project-source-record@1`'s binding freezes both;
  - the published code, contracts, and packs of the three dependencies, which their own bindings freeze;
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_compose_heart_rate_range_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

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

## Gate B round 2 resolutions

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

## Gate B round 3 resolutions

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

## Gate B round 4 resolutions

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

## Gate B round 5 resolutions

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

## Residuals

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
