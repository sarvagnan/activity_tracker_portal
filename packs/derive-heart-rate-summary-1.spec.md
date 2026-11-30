# Draft acceptance pack — `derive-heart-rate-summary@1`

**Status:** Draft approved by the Operator on 2026-11-28, including the decisions below as recommended except where noted; the executable pack adds the refinements its tests pin down. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `derive-heart-rate-summary` Governed Scope contract, version 1, in `governance/scopes/derive-heart-rate-summary.1.json`. It is a leaf. It depends on the published `summary-contract@1`, `duplicate-observation-contract@1`, and `interpret-heart-rate@1`. `refresh-summary-state` and `compose-heart-rate-range` depend on it.

## What this unit does

`interpret-heart-rate@1` turns each Heart Rate series into a Canonical Revision that keeps every sample: its exact instant, its beats per minute, and its local date where the series' endpoints agree on one. This unit turns those revisions into one daily Health Summary per local date.

For one local date it:
- applies the Source Selection Policy, which for now must name a single origin, or the single-origin rule when no policy applies (ADR 0026);
- passes the eligible samples to `duplicate-observation-contract@1`, so exact duplicates count once and equal-time different values count not at all (ADR 0041);
- places each sample on its local date, and decides what happens to samples that have no single date;
- gives every record it attributes to the date one `summary-contract@1` standing, and reports the evidence conditions;
- computes the exact integer sum, the usable sample count, the minimum, and the maximum of the counted samples;
- returns the summary that `summary_contract.build_summary` builds from these facts.

It is a pure calculation (ADR 0043). `refresh-summary-state` reads the store, calls this unit, and stores what it returns.

## What it does not do

- It reads no store. The caller hands it facts that `operational-store@6`'s summary-evidence read (R67) and processed-position read (R66) return (Decision 1).
- It builds no header, manifest, coverage, primary state, or bytes itself. `summary-contract@1` does, from the facts this unit supplies.
- It does not group duplicates or detect ties itself. It calls `duplicate_observation_contract.resolve`.
- It does not attribute a sample's local date. `interpret-heart-rate@1` R4 does; this unit reads the date from the body.
- It computes no mean, no time-weighted value, no interpolation, no resampling, and no resting rate (ADR 0041). The mean of a day or a range is the sum divided by the count, which readers compute (Decision 11).
- It composes no range. `compose-heart-rate-range` adds daily sums, counts, minima, and maxima.
- It decides nothing about publication, publication conditions, or when to refresh.

## Interface

The module `activity_tracker_portal.derive_heart_rate_summary` provides frozen dataclasses, two functions, one exception, and constants. It reads no clock, store, file, or network. It imports `summary_contract`, `duplicate_observation_contract`, and `interpret_heart_rate`'s `BPM_MIN` and `BPM_MAX`. It does not import `operational_store` directly; `summary_contract` already imports it through `set_source_selection_policy` (`summary-contract@1` Decision 16).

**Constants.**
- `DERIVATION_VERSION = "derive-heart-rate-summary@1"`.
- `MEASURE = "heart-rate-summary"` and `RECORD_TYPE = "heart-rate"`, a pair listed in `summary_contract.MEASURES`.
- `PROCESSOR_VERSIONS = ("interpret-heart-rate@1",)`: the processor versions whose bodies this unit reads (Decision 12).
- `WINDOW_DAYS = 2`: the evidence window reaches this many dates either side of the summary's date (Decision 10).
- `OUTCOME_KINDS = ("revision", "policy-pending", "quarantine", "unmodeled")`: the store's outcome kinds.
- `SELECTION_KINDS = ("projection", "conflict")`.
- `FAILURES = ("heart-rate-summary-input-invalid", "heart-rate-summary-processor-unsupported", "heart-rate-summary-evidence-pending", "heart-rate-summary-invariant-violated")`.

**Values.**
- `Outcome(outcome_id, kind, processor_version, policy_identity, first_date, last_date, body_bytes)`: one processing outcome.
  - `outcome_id` is a positive `int`; `kind` is in `OUTCOME_KINDS`; `processor_version` and `policy_identity` are non-empty strings, as the store returns them.
  - For a `revision`, `first_date` and `last_date` are the revision's start and end local dates, and `body_bytes` is its exact body. For every other kind all three are `None`.
  - `body_bytes` has `repr=False`.
- `RecordEvidence(record_id, selection_id, source_system_kind, origin, selection_kind, outcome, job_failed, last_revision)`: one Source Record.
  - `record_id` and `selection_id` are positive `int`s; `source_system_kind` and `origin` are non-empty strings, with `repr=False`; `selection_kind` is in `SELECTION_KINDS`.
  - `outcome` is the latest outcome under the processor version for the latest selection, or `None`. `job_failed` is a `bool`. `last_revision` is an `Outcome` of kind `revision`: the record's last Canonical Revision under the version, which places it.
- `SelectionPolicy(policy_id, origins, first_date, last_date)`: one live Source Selection Policy. `origins` is a tuple of `(source_system_kind, origin)` string pairs, with `repr=False`. Either date may be `None` for an open end.

These mirror the store field for field. `refresh-summary-state` builds them from `SummaryEvidenceItem`, `ProcessingOutcome` (with its `StoredRevision`'s `start_local_date`, `end_local_date`, and `body_bytes`), and `SourceSelectionPolicyRecord` (Decision 1).

**Operations.** All four derive units share this call shape (reconciled across the four derive units at Gate A).
- `derive_heart_rate_summary(*, local_date, processor_version, evidence, policies, positions) -> summary_contract.HealthSummary`.
  - `local_date` is a `date`, not a `datetime`.
  - `processor_version` is the Processor Generation's version for `heart-rate`.
  - `evidence` is any iterable of `RecordEvidence`: every record the store places in the window (Decision 10).
  - `policies` is any iterable of `SelectionPolicy`: every policy live at the target's horizon that meets the window.
  - `positions` is any iterable of `summary_contract.DeliveryPosition`, passed to `build_summary` unchanged.
- `evidence_window(*, local_date, evidence) -> tuple[date, date]`: the inclusive first and last local dates whose evidence and policies the caller must pass for `local_date`. For Heart Rate it is the window of the Terms, D − `WINDOW_DAYS` to D + `WINDOW_DAYS`, clipped to years 1 to 9999. Its arguments are checked as R4 checks them; the evidence does not change the result.
- `HeartRateSummaryFailure(failure)`: its `args` are exactly `(failure,)`. It keeps its name as `failure`, as `SummaryContractFailure` does.

`derive_heart_rate_summary` builds its result with one call to `summary_contract.build_summary`, with `measure=MEASURE`, `record_type=RECORD_TYPE`, `local_date`, `derivation_version=DERIVATION_VERSION`, `processor_version`, `source_selection_policy` (the identity of the policy that applies to the date, or `None`), the evidence entries and reported conditions of R9 to R12, `positions`, and the body of R11 or `None`.

## Terms

For a summary on date **D**:
- **Window**: the dates from D − 2 to D + 2, clipped to years 1 to 9999.
- **Span** of a record: the dates from `first_date` to `last_date` of its outcome when it is a usable revision record (below), and otherwise of its `last_revision`, as R7 says. A failed record is placed by its `last_revision` even when its older outcome is a revision with another span. A record is **placed** on each date of its span.
- A record has a **usable current revision** when its latest selection is a projection, its latest outcome is a Canonical Revision, and its last Processing Job did not fail. Such a record is a **usable revision record**. Only these records have samples this unit reads.
- A sample's **date** is the `local_date` in its revision body. A sample without one is **undated** (`interpret-heart-rate@1` R4).
- A **resolution** is one contribution or one unresolved tie returned by `resolve`. It is **placed on E** when every member has a date and all are E. Otherwise it is **unplaced**, and its **candidate dates** are its dated members' dates plus every date in the span of each undated member's record.

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `leaf`, and version 1. It depends on `summary-contract`, `duplicate-observation-contract`, and `interpret-heart-rate`, each at version 1, and nothing else. Its named failures are `heart-rate-summary-input-invalid`, an invariant refusal for faults in the caller's input; `heart-rate-summary-processor-unsupported`, a refusal; `heart-rate-summary-evidence-pending`, retryable; and `heart-rate-summary-invariant-violated`, an invariant refusal for a defect in this unit. Its inputs are named, in call order, `local_date`, `processor_version`, `heart_rate_evidence`, `source_selection_policies`, and `watermark_positions`, as in the other three derive units. It has no observable effects, and its effects declaration is empty. It does not contradict the scope-map row.

Proposed tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_is_empty`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Pure, deterministic, order-independent

- `derive_heart_rate_summary` reads only its arguments. It reads no clock, store, file, network, environment, or timezone database, writes nothing, and logs nothing.
- Any order of the same evidence, policies, and positions gives a summary with identical bytes, whatever the process, `TZ`, locale, or hash seed.
- It does not change its input. All dataclasses are frozen.

Proposed tests: `test_result_ignores_input_order`, `test_result_ignores_hash_seed_and_host_timezone`, `test_derive_reads_no_clock_or_io`, `test_input_is_not_mutated`, `test_values_are_frozen`.

### R3 — Constants

The constants hold exactly the values in the Interface, in that order. `MEASURE` and `RECORD_TYPE` are a pair in `summary_contract.MEASURES`.

Proposed tests: `test_constants_are_exact`.

### R4 — Input validation, pending evidence, and the evidence window

`heart-rate-summary-processor-unsupported` when `processor_version` is not in `PROCESSOR_VERSIONS` (Decision 12).

Each of these is `heart-rate-summary-input-invalid`, and nothing is returned:
- a field outside its Interface domain, including a `bool` where an `int` is required, and an element that is not of its dataclass;
- an `Outcome` whose dates and body are not present exactly for a `revision`, a `first_date` after its `last_date`, or a `last_revision` that is not a `revision`;
- a `conflict` selection with an outcome, or a failed job (selection kind `conflict` has neither);
- an outcome or last revision whose `processor_version` differs from the argument;
- two items with the same `record_id`;
- a record whose span, or a policy whose dates, do not meet the window;
- two policies that share a date, or a policy with no origins, a repeated origin, or a first date after its last;
- positions that `summary-contract@1` R9 refuses (R14).

**Pending evidence** (reconciled across the four derive units at Gate A). A record whose latest selection is a projection, with no outcome and no failed job, is still being processed and gets no standing. The derivation raises `heart-rate-summary-evidence-pending`, whose contract outcome is `retryable`, and returns nothing: `refresh-summary-state` retries rather than treating it as a defect (Decision 4). For Heart Rate this applies to every record placed in the window, since any of them can change D's resolution.

**Evidence window** (reconciled across the four derive units at Gate A). `evidence_window(*, local_date, evidence)` returns the window of the Terms. The caller reads that window, then passes every record the store's summary-evidence read returns for it and every live policy that meets it (Decision 10). This unit refuses records and policies that do not meet the window, but cannot tell when one is missing.

Proposed tests: `test_each_field_domain_is_checked`, `test_outcome_shape_must_match_its_kind`, `test_conflict_selection_has_no_outcome`, `test_unsettled_record_is_evidence_pending`, `test_mixed_processor_versions_are_refused`, `test_unsupported_processor_is_refused`, `test_repeated_record_is_refused`, `test_records_and_policies_outside_the_window_are_refused`, `test_overlapping_or_malformed_policies_are_refused`, `test_refused_positions_are_input_invalid`, `test_evidence_window_is_exact`.

### R5 — Reading the Heart Rate body

For each usable revision record, `derive_heart_rate_summary` reads `body_bytes` as the `interpret-heart-rate@1` body, version 1:
- the bytes are RFC 8785 canonical JSON of one object with exactly the key `samples`, a list;
- each sample has exactly `time` and `beats_per_minute`, and optionally `local_date`;
- `time` matches the `projection/v1` instant pattern (`YYYY-MM-DDTHH:MM:SS`, an optional 3-, 6-, or 9-digit fraction, and `Z`). It is read as exact integer nanoseconds since the Unix epoch, so `12:00:00Z` and `12:00:00.000Z` are the same instant;
- `beats_per_minute` is an integer from `interpret_heart_rate.BPM_MIN` to `BPM_MAX`, inclusive;
- `local_date` is `YYYY-MM-DD` and lies within the record's span.

Anything else is `heart-rate-summary-input-invalid`. Bodies of other records are not read.

Proposed tests: `test_body_is_read_exactly`, `test_instant_text_becomes_exact_nanoseconds`, `test_malformed_bodies_are_refused`, `test_sample_date_outside_its_span_is_refused`.

### R6 — Source selection, date by date

For each date E of the window, the records **admitted** on E are:
- when a policy that lists one origin covers E: the records placed on E whose `(source_system_kind, origin)` it lists;
- when a policy that lists two or more origins covers E: none. E is **selection-unresolved**, as if several origins had no policy. This unit accepts only single-origin policies for now (Operator, 2026-11-28; Decision 14);
- when no policy covers E and the usable revision records placed on E all have one origin, or there are none: every record placed on E (ADR 0026, single available origin);
- when no policy covers E and the usable revision records placed on E have two or more origins: none. E is **selection-unresolved** (Decision 5).

Only the origins of usable revision records placed on E count as available (reconciled across the four derive units at Gate A). A quarantined, failed, Policy-Pending, Unmodeled, or in-conflict record from a second origin does not make E selection-unresolved.

On the summary's date D:
- a record placed on D whose origin D's policy does not list is excluded. It has no manifest entry and none of its samples count on D (`summary-contract@1` R5). This holds for a combining policy too;
- when D is selection-unresolved, every usable revision record placed on D and not excluded is `unresolved`, with `selection-unresolved`;
- the header names D's policy identity, or `null` when none covers D. A combining policy is still named, because it applies to D.

Proposed tests: `test_policy_admits_only_its_origins`, `test_excluded_records_have_no_entry`, `test_single_origin_contributes_without_a_policy`, `test_two_origins_without_a_policy_are_selection_unresolved`, `test_combining_policy_is_selection_unresolved`, `test_origin_count_ignores_records_without_a_usable_revision`, `test_neighbouring_dates_use_their_own_selection`.

### R7 — Standings from processing facts

Every record placed on D and not excluded is attributed to D, subject to R9 for usable revision records. Each attributed record gets exactly one standing, by the first rule that applies (reconciled across the four derive units at Gate A):
1. Its latest selection is a Source Conflict: `in-conflict`, with no outcome identity, processor version, or policy identity.
2. Its last Processing Job failed: `failed`, with the processor version only, even when an older outcome exists (Decision 6).
3. Its latest outcome is a Quarantine: `quarantined`; a Policy-Pending: `policy-pending`; an Unmodeled: `unresolved` (Operator, 2026-11-28; Decision 7). Each carries the outcome's identity, processor version, and policy identity.
4. Its latest outcome is a Canonical Revision: `contributing`, or `unresolved` by this unit's rules, with the revision's identity, processor version, and policy identity. Here the rules are R6, R8, and R9.

A record with no outcome and no failed job gets no standing; R4 makes the derivation retryable instead. `selection_id` is the record's latest selection. A record that is not a usable revision record is placed by its `last_revision`'s span (`summary-contract@1` Decision 6).

Proposed tests: `test_standing_follows_processing_facts`, `test_failed_job_overrides_an_earlier_outcome`, `test_unmodeled_outcome_is_unresolved`, `test_other_records_are_placed_by_their_last_revision`.

### R8 — Resolving and placing samples

- The **observations** are the samples of usable revision records, each as a `duplicate_observation_contract.Observation` with its record identity, its index in `samples`, its kind and origin, its instant in nanoseconds, and its beats per minute as an `int`. A sample takes part only when its record is admitted on the sample's own date (Operator, 2026-11-28):
  - a sample dated inside the window is included when its record is admitted on its date (R6);
  - a sample dated outside the window is included when its record is admitted on that date. When a supplied policy covers the date, admission follows that policy as R6 says: a policy that lists one origin admits that origin's records, and a policy that combines origins admits none. When no supplied policy covers the date, the sample is included when its record is admitted on at least one date of the window;
  - an undated sample is included when its record is admitted on at least one window date of its span. R4 makes every span meet the window.

  So an excluded origin never affects a summary, and the result depends only on the evidence and policies passed, which `evidence_window` fixes.
- One call to `resolve` takes the observations of the whole window, so a duplicate across midnight is seen once (`duplicate-observation-contract@1` Decision 10).
- A resolution placed on D belongs to D alone.
- An unplaced resolution belongs to no date. Every record with a member in it is `unresolved`, with `unallocatable-interval`, on each of the resolution's candidate dates that lies in that record's span and on which the record is admitted. If the resolution is a tie, `equal-time-conflict` is reported as well (Decisions 3, 8, and 9).

Proposed tests: `test_dated_sample_belongs_to_its_local_date`, `test_resolution_on_one_date_is_placed_there`, `test_undated_sample_makes_its_record_unallocatable`, `test_cross_date_group_is_unallocatable_on_its_candidate_dates`, `test_cross_date_tie_reports_both_conditions`, `test_window_observations_are_resolved_together`.

### R9 — Revision records on the date

When D is not selection-unresolved, a usable revision record admitted on D is:
- **attributed** when one of its samples is dated D, or is in an unplaced resolution with D among its candidate dates and its span. Otherwise it has no entry: a series placed on D with no sample there, including one with no samples at all, says nothing about D;
- **`unresolved`**, with `equal-time-conflict`, when one of its samples is in a tie placed on D. The whole record is withheld on D, including its other samples (Decision 2);
- **`unresolved`**, with `unallocatable-interval`, as R8 says;
- otherwise **`contributing`**.

A contribution placed on D **counts** when at least one of its members belongs to a record contributing on D. A Duplicate Group counts once. A sample in a tie never counts.

Proposed tests: `test_group_contributes_once`, `test_tied_record_is_unresolved_on_the_tie_date`, `test_tie_withholds_the_whole_record_on_that_date`, `test_tie_on_another_date_leaves_the_record_contributing`, `test_group_counts_while_any_member_record_contributes`, `test_record_without_samples_on_the_date_is_not_attributed`.

### R10 — The value

- The value is the counted contributions of R9: their number, the exact integer sum of their beats per minute, their minimum, and their maximum.
- There is no interpolation, resampling, time weighting, or gap filling. Each counted contribution weighs one, however far it is from its neighbours.
- A value exists exactly when at least one record is `contributing`, which is exactly when at least one contribution counts. This is the "has a value" of `summary-contract@1` R4.

Proposed tests: `test_value_is_exact_sum_count_min_max`, `test_no_interpolation_or_time_weighting`, `test_value_exists_exactly_with_a_contributing_record`.

### R11 — Body

The body is RFC 8785 canonical JSON with exactly these keys, each an integer:

```json
{"duplicate_group_members":5,"duplicate_groups":2,"maximum_beats_per_minute":141,"minimum_beats_per_minute":52,"sample_count":7211,"sum_beats_per_minute":562031}
```

- `sample_count`, `sum_beats_per_minute`, `minimum_beats_per_minute`, and `maximum_beats_per_minute` are the value of R10, in `1/min`.
- `duplicate_groups` is the number of counted contributions with two or more members, and `duplicate_group_members` is the number of members in them. A reader sees how many samples were collapsed without reading every revision.
- Every number is an integer below 2^53, written as RFC 8785 writes it, so it is exact under `summary-contract@1` R11. The sum stays below 2^53 for fewer than 3 × 10^13 samples.
- There is no body when there is no value.

Proposed tests: `test_body_layout_is_exact`, `test_body_numbers_are_exact_integers`, `test_no_body_without_a_value`.

### R12 — The summary

- `derive_heart_rate_summary` returns exactly what `summary_contract.build_summary` returns for the facts of R6 to R11. `decode_summary` of its bytes gives an equal summary.
- The primary state, coverage, and computed conditions are `summary-contract@1`'s, from these standings and whether a value exists.
- Reported conditions: `selection-unresolved`, `equal-time-conflict`, and `unallocatable-interval` exactly when a record is `unresolved` for that reason. An Unmodeled record is `unresolved` with no reported condition; `duplicate-grouped` exactly when a counted group has members from two or more records contributing on D. A group inside one record shows only in the body (`duplicate-observation-contract@1` Decision 4).
- Every contributing record's span includes D, so `operational-store@6` R62 accepts its outcome as a contributor.

Proposed tests: `test_summary_is_built_through_summary_contract`, `test_primary_state_follows_summary_contract`, `test_conditions_are_reported_exactly_with_their_evidence`, `test_duplicate_grouped_needs_two_contributing_records`, `test_header_names_the_applicable_policy`, `test_contributors_span_the_date`, `test_result_matches_reference_model_on_generated_windows`.

### R13 — Scale

A window holds five dates of samples from every admitted origin. The suite derives a window of two origins at one sample per second for five dates, 864,000 samples with groups and ties, within a generous limit that the executable pack sets.

Proposed tests: `test_large_window_is_derived`.

### R14 — Health-data-free failures and representations

- Every failure is a `HeartRateSummaryFailure` whose `args` are exactly `(failure,)`, with no `__cause__` or `__context__`, and whose traceback carries no input value.
- **Upstream failures** (reconciled across the four derive units at Gate A; Decision 13). No `SummaryContractFailure` or `DuplicateObservationFailure` reaches the caller. The derivation checks the caller's positions as `summary-contract@1` R9 requires before it derives anything, for example by building the date's `missing` summary from them, and a refusal of them, like any other fault in the caller's input, is `heart-rate-summary-input-invalid`. A refusal raised by `summary_contract` or `duplicate_observation_contract` after that check comes from values this unit built, so it is a defect in the unit and is `heart-rate-summary-invariant-violated`. Either is raised from a frame that holds no input, with no `__cause__` or `__context__`.
- The suite provokes the second by replacing `summary_contract.build_summary`, and separately `duplicate_observation_contract.resolve`, with a refusing stand-in for one call, so the unit calls them through their modules.
- The `repr` of every value shows identities, kinds, flags, versions, policy identities, and dates only: no body bytes, origin, or kind of source system.

Proposed tests: `test_failures_carry_only_their_name`, `test_upstream_defect_is_invariant_violated`, `test_reprs_carry_no_bodies_or_origins`.

## Decisions for the Operator

1. **What `derive_heart_rate_summary` takes as input.**
   - **Recommended:** this unit's own frozen values, which mirror field for field what `operational-store@6`'s summary-evidence read returns: each record's latest selection, latest outcome, failed-job flag, and last revision, the live policies, and the processed positions. `refresh-summary-state` copies them across and passes the body bytes unparsed.
   - Alternative: the store's own dataclasses. That ties this unit to `operational-store@6`'s Interface, which it has no Vouch dependency on.
   - Alternative: `refresh-summary-state` parses the bodies and passes samples. Then a generic unit must know the Heart Rate body, which belongs to this unit's dependency `interpret-heart-rate@1`.
   - Consequences: the recommendation keeps the store out of this unit and leaves `refresh-summary-state` a mechanical copy. A copying mistake there is tested in its own pack, not here.
   - The call shape, the `evidence_window` helper, and the contract's input names are the same in all four derive units (reconciled across the four derive units at Gate A).

2. **A Heart Rate record with one sample in an unresolved tie (`duplicate-observation-contract@1` Decision 7).**
   - **Recommended:** the whole record is `unresolved` on that date, with `equal-time-conflict`, and none of its samples count there. The day reads `partial` if other records contribute, or `unresolved` if none do.
   - Alternative: the record stays `contributing`; only the tied samples are left out, the body counts the ties, and no condition is reported. The day can read `measured` while a disagreement sits inside it, and ranges, which read only headers, never see it.
   - Alternative: ask for a `summary-contract@2` with a per-sample count of tied observations first. That is exact but delays this unit behind a new version of a shared contract.
   - Consequences: under the recommendation, one tied sample withholds a whole series on that date, perhaps a day's worth. The record still contributes on dates where it has no tie.
   - The Operator kept this recommendation on 2026-11-28. Because this unit now accepts only single-origin policies (Decision 14), no two origins are admitted on one date, so ties on a single date come only from one origin writing two values at one instant. Two origins can still meet in a tie across dates, when neighbouring dates select different single origins and an instant falls on both; Decision 8 governs that case.

3. **Samples without a local date.** `interpret-heart-rate@1` R4 leaves a sample undated when the series' two endpoint offsets put it on different dates, for example near midnight across a daylight-saving change or travel. It says Phase 5 treats that sample's day as unattributable.
   - **Recommended:** the undated sample counts on no date, and its record is `unresolved`, with `unallocatable-interval`, on every date of its span. Its dated samples are withheld on those dates too.
   - Alternative: only on the two dates its endpoint offsets give. That is narrower, but needs the applied offsets from the revision header, which the store's read does not expose as fields.
   - Alternative: the undated sample counts nowhere, the record stays `contributing`, and the body counts undated samples. The days can read `measured` with samples silently left out.
   - Alternative: count it on its start-offset date. That guesses when the offset changed, which `interpret-heart-rate@1` Decision 3 rules out.
   - Consequences: under the recommendation, a series that crosses midnight while its offset changes makes every date it spans `partial` or `unresolved`. This happens around a daylight-saving change or a time-zone change, a few times a year.

4. **A record whose latest selection has not finished processing.** The store's read can return a record whose latest projection has no outcome and no failed job yet. `summary-contract@1` has no standing for "still processing".
   - **Settled (reconciled across the four derive units at Gate A):** raise `heart-rate-summary-evidence-pending`, whose contract outcome is `retryable`, for any such record in the window. `refresh-summary-state` retries the refresh rather than treating it as a defect. The new outcome is itself an evidence change that requests the refresh again. All four derive units name this failure `<prefix>-evidence-pending`.
   - The draft's recommendation, replaced by the settled name and outcome: refuse it as `heart-rate-summary-input-invalid`, so that `refresh-summary-state` must not derive a date until every record placed in its window has settled.
   - Alternative: use the record's last revision as if current. A replaced or retracted reading could then still count.
   - Alternative: leave the record out until it settles. The summary would read complete while evidence is still being processed.
   - Consequences: the watermark already stops before unsettled batches (`operational-store@6` R66), so a summary never claims more than was processed.

5. **Which origins count as available when no policy covers a date.**
   - **Settled (reconciled across the four derive units at Gate A):** only the origins of usable revision records placed on that date. With two or more, every usable revision record placed there is `unresolved`, with `selection-unresolved`, and the date has no value until the Operator chooses (ADR 0026). All four derive units count origins this way.
   - The draft's recommendation, replaced: the origins of every record placed on that date, whatever its standing, so that the question does not change when processing of a second origin finishes.
   - Alternative: only origins with a sample dated that day. A series that only touches the date from outside would not raise the question.
   - Consequences: a day can read `partial` while a second origin's record waits for a timezone policy, then become `unresolved` once that record is processed. A second origin with one broken record does not block the day.

6. **A record whose last Processing Job failed while an earlier outcome exists.** For example, reprocessing after a new Fallback Timezone Policy failed.
   - **Recommended:** the record is `failed`, and its earlier outcome is not used. A failure means the current interpretation is unknown; `summary-contract@1` Decision 4 puts failure first for that reason.
   - Alternative: use the earlier outcome. The day keeps a value from a superseded interpretation, and the failure shows only in Operations.
   - Consequences: under the recommendation, a failed reprocessing makes the day `partial` or `failed` until the job is retried successfully.

7. **A record whose latest outcome is Unmodeled.** `summary-contract@1` has no standing for it. It happens when a newer Sender writes a Heart Rate schema version that `interpret-heart-rate@1` does not support.
   - **Settled (Operator, 2026-11-28):** `unresolved`, with the outcome's identity, processor version, and policy identity, and no reported condition, as in all four derive units. The record is valid, but this derivation cannot use it until a newer processor reads it.
   - The draft's recommendation, not adopted: `quarantined`, with the manifest keeping the outcome identity. It labels the record with a word CONTEXT.md keeps apart from Unmodeled ("_Avoid_: Unsupported record, quarantined record").
   - Alternative: refuse the whole date with a named failure until a newer processor exists. Every date that record touches stops refreshing.
   - Alternative: ask for a `summary-contract@2` with an `unmodeled` standing first.
   - Alternative: leave the record out. The day could read `measured` while evidence is unread.
   - Consequences: `summary-contract@1` R5's wording for `unresolved` ("It has a revision, but ...") does not list this case. That is a residual for a later `summary-contract` version (Residuals).

8. **Duplicate Groups and ties whose members fall on different dates.** Two origins with different offsets can put one instant on two local dates.
   - **Recommended:** such a resolution belongs to no date. Each record with a member in it is `unresolved`, with `unallocatable-interval`, on the candidate dates within its span, and also with `equal-time-conflict` for a tie.
   - Alternative: a group counts once, on the earliest of its dates. It never double counts, but picks a date the evidence does not settle.
   - Alternative: each date counts its own members. A range then counts the same reading twice.
   - Consequences: the recommendation never double counts and never picks a date. It needs two origins writing the identical instant under offsets that disagree on the date, which is rare.

9. **Undated samples take part in duplicate resolution.**
   - **Recommended:** yes. An undated sample is resolved with the rest, so a dated sample at the same instant is not counted as if it were alone. The resolution is then unplaced (Decision 8).
   - Alternative: leave undated samples out of `resolve`. A dated duplicate of an undated sample would count, though its twin is withheld.
   - Consequences: the recommendation follows ADR 0041's "after source selection, equal-time ... samples across any eligible origins" literally.

10. **The evidence window: two dates either side.**
    - **Recommended:** the caller passes every record placed from D − 2 to D + 2, and the policies meeting those dates. Offsets range from −18:00 to +18:00, so one instant can fall on dates up to two apart. Each neighbouring date applies its own policy (R6).
    - Alternative: one date either side. That covers real zones in nearly every case but not every offset the SDK accepts.
    - Alternative: only D. Per-date calls cannot see a duplicate across midnight, which `duplicate-observation-contract@1` Decision 10 rules out.
    - Consequences: each sample is read for five summaries. R13 bounds the cost.
    - The window is published through `WINDOW_DAYS` and `evidence_window`, named alike in all four derive units (reconciled across the four derive units at Gate A).

11. **What the body holds.**
    - **Recommended:** exact integers only: sample count, sum, minimum, maximum, and the Duplicate Group counts. The mean is the sum divided by the count, computed when shown. No sample list and no group membership.
    - Alternative: also a mean, as the nearest binary64. It is a rounded value that a range must never average, and it adds nothing the sum and count do not give.
    - Alternative: also the group and tie membership. Every sample is already in its revision, and the manifest names the contributing records, so the grouping is reproducible from retained evidence (`duplicate-observation-contract@1` Decision 8). A day's body could otherwise hold hundreds of thousands of entries.
    - Consequences: `compose-heart-rate-range` gets exactly what its row names: exact sums, counts, minima, and maxima. The scope-map row lists a "sample-weighted mean"; it follows from the body exactly (see Proposed scope-map change).

12. **Supported processor versions.**
    - **Recommended:** only `interpret-heart-rate@1`. Any other version is the refusal `heart-rate-summary-processor-unsupported`, so a processor upgrade needs a matching derivation version before its summaries can be built.
    - Alternative: accept any version whose body parses as version 1. A changed meaning behind the same layout would go unnoticed.

13. **Failures.**
    - **Settled (reconciled across the four derive units at Gate A):** four names, the convention all four derive units share: `heart-rate-summary-input-invalid` for faults in the caller's input, including positions that `summary-contract@1` R9 refuses; `heart-rate-summary-processor-unsupported` for an unsupported processor; `heart-rate-summary-evidence-pending`, retryable (Decision 4); and `heart-rate-summary-invariant-violated` when `build_summary` or `resolve` refuses values this unit built. Each carries only its name and is raised from a frame that holds no input (R14).
    - The draft's recommendation, replaced: two names, with `heart-rate-summary-input-invalid` covering any refusal from `build_summary` or `resolve` during the call and records still being processed.
    - Alternative: let `SummaryContractFailure` and `DuplicateObservationFailure` pass through. `refresh-summary-state` would then handle three exception types from one call.
    - Alternative: one name for both. A processor upgrade would look like a defect.
    - Consequences: `refresh-summary-state` retries only `heart-rate-summary-evidence-pending`, and fails the job on every other name. Real evidence always derives; groups, ties, and unplaceable samples are standings, not failures.

14. **Policies that combine origins.** `set-source-selection-policy@1` lets a policy list several origins for any measure. For Heart Rate, a combination puts two devices' samples into one population, where equal-time disagreements between them would withhold whole series (Decision 2).
    - **Settled (Operator, 2026-11-28):** this version accepts only single-origin policies. A policy that covers a date with two or more origins makes that date selection-unresolved: every usable revision record placed there whose origin the policy lists is `unresolved`, with `selection-unresolved`, just like several origins without a policy, and records of unlisted origins stay excluded (R6). The Operator wants a device-priority setting later, such as watch first, then phone (bead activity_tracker_portal-5vh).
    - **Recommended:** the draft had no separate decision; it admitted every origin a policy lists, as `derive-daily-steps` and `derive-sleep-summary` still do.
    - Alternative: refuse a combining policy as `heart-rate-summary-input-invalid`. The refresh would fail rather than show the day as unresolved.
    - Consequences: a combining policy that the Operator set for Heart Rate leaves its dates without a value until it is replaced by a single-origin policy, or by device priority once that exists. The policy is still named in the header. The rule applies even on a date where only one of the policy's origins wrote samples, because it is the policy, not the day's evidence, that is not yet supported.

## Proposed scope-map change

Applied after the Operator's approval on 2026-11-28 (Decisions 11 and 14). The row's outputs now read "Candidate daily exact aggregate sum, usable sample count, minimum, and maximum, from which the sample-weighted mean follows exactly, unresolved equal-time conflicts, or other non-measured Health Summary; a policy combining origins leaves the day selection-unresolved for now." The inputs and dependencies are unchanged.

## Flags for other units

- **`refresh-summary-state`** must: retry after `heart-rate-summary-evidence-pending` (Decision 4); read evidence and policies for the window `evidence_window` returns, D − 2 to D + 2 (Decision 10); and, when one record changes, refresh every date within two of its span, since a neighbour's samples can change a date's resolution.
- **The four derive units** share one call shape, `derive_<unit>(*, local_date, processor_version, evidence, policies, positions)`, one `evidence_window(*, local_date, evidence)` helper with a `WINDOW_DAYS` constant, one standings order, and one failure convention (reconciled at Gate A).
- **`summary-contract`**: its R5 wording for `unresolved` does not list an Unmodeled outcome (Decision 7), and it has no per-sample tie count (Decision 2). Both are candidates for a later version.
- **Device priority** (bead activity_tracker_portal-5vh) needs a `set-source-selection-policy` successor and a `derive-heart-rate-summary@2` (Decision 14).

## Ground rules

- **Data.** Python only, standard library plus the published `summary_contract`, `duplicate_observation_contract`, and `interpret_heart_rate`. Inputs are built by hand. Bodies are written as `interpret-heart-rate@1` writes them. All identities, origins, instants, values, and dates are synthetic. No store is opened.
- **Model.** The suite has its own short reference model of R6 to R11. It compares whole summaries with it, including on seeded generated windows with several origins, policies, shared and cross-midnight instants, undated samples, and each processing fact.
- **Markers.** Synthetic marker values, instants, and origins show that no failure or `repr` carries them.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - the published code, contracts, and packs of the three dependencies, which their own bindings freeze;
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_derive_heart_rate_summary_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_derive_heart_rate_summary_1.py`: 64 tests, one per proposed name in R1–R14, grouped by requirement;
- the runner `tests/acceptance/run_derive_heart_rate_summary_1.sh`, which runs only this suite;
- no fixture files. The suite builds every revision body through the published processor while it runs;
- the Interface stub `src/activity_tracker_portal/derive_heart_rate_summary.py`:
  - the real constants;
  - the real frozen dataclasses `Outcome`, `RecordEvidence`, and `SelectionPolicy`, with every field required and the R14 representations: `Outcome.body_bytes`, `RecordEvidence.source_system_kind` and `origin`, and `SelectionPolicy.origins` have `repr=False`. The values do not check their fields; the operations do;
  - the real `HeartRateSummaryFailure`, which also keeps its name as `failure`, as `SummaryContractFailure` does;
  - the imports of the Interface: `summary_contract`, `duplicate_observation_contract`, and `interpret_heart_rate`'s `BPM_MIN` and `BPM_MAX`;
  - `derive_heart_rate_summary` and `evidence_window`, with keyword-only arguments, each raising `NotImplementedError("derive-heart-rate-summary@1")`.

**RED, against the stub.**
- 6 tests pass, because they read only the contract, the effects declaration, the scope map, and the constants, or build the dataclasses directly: the three R1 tests, `test_constants_are_exact`, `test_values_are_frozen`, and `test_reprs_carry_no_bodies_or_origins`.
- The other 58 fail, with 586 failing entries, counting subtests. Every failure is the stub's `NotImplementedError`. That includes `test_upstream_defect_is_invariant_violated`, because the stub never reaches `build_summary` or `resolve`, and the two subprocess tests, which compute their expected text in the test process first.
- `tests/unit`, `tests/governance`, and the bound runners of the three dependencies still pass.

**How the suite builds its inputs.** Every Canonical Revision body comes from the published `interpret_source_projection.interpret` with `interpret_heart_rate.PROCESSOR`. Its inputs are synthetic `projection/v1` Heart Rate records built on the `heart-rate-maximal` positive vector. R5 also derives each of the four Heart Rate positive vectors end to end; `heart-rate-minimal`, which has no offsets, goes through a UTC Fallback Timezone Policy. An `Outcome`'s dates are the revision's endpoint local dates, and its policy identity is the revision's. Outcomes of the other kinds are built by hand, since the store holds no body for them. Every main semantic fixture, the generated windows, R13, and the R8 counterexamples use bodies the processor wrote. Some bodies are written by hand and swapped into a processor-built revision:
- the malformed bodies that R5 refuses;
- the accepted parser-domain bodies of `test_malformed_bodies_are_refused`: an empty list, the beats-per-minute bounds, an undated sample, and 3-, 6-, and 9-digit fractions;
- the wide-span body of `test_sample_date_outside_its_span_is_refused`;
- the bodies of `test_sample_date_outside_its_span_is_refused` that are refused.

These test the reader's domain, so they need not match their revision's header.

**How the suite checks results.** Most tests compare the whole summary with a model of R6–R11 written in the suite, in plain tuples. The suite's own RFC 8785 encoder writes the `summary-contract@1` header and manifest from the model's facts. Each test then compares the header, manifest, and body bytes and the summary digest, and checks that `decode_summary` of the bytes gives an equal summary. Most tests also state their expected standings, conditions, and values directly. The model also runs on 120 seeded windows:
- each window has one to four origins, five offsets from −10:00 to +13:00, endpoint offsets that disagree on a date, intervals across midnight, and instants shared across records and dates;
- some series straddle the window's first or last date, or run from D past D + 3, so samples dated outside the window share instants with samples inside it;
- each window has policies that select one origin, combine two, or are open-ended, and every processing fact;
- across the windows the model sees:
  - records: 42 contributing, 169 unresolved, 29 in conflict, 42 failed, 33 quarantined, and 11 Policy-Pending;
  - resolutions: 14 counted Duplicate Groups, 9 ties on D, 136 resolutions that cannot be placed but touch D, and 12 resolutions across dates;
  - 43 resolutions with a member dated outside the window, 3 of them touching D;
  - 285 undated samples, 37 dates D that are selection-unresolved, and 10 windows with pending evidence.

**Refinements the tests pin beyond the approved text.** These are the drafter's choices, for the approver to confirm or escalate. No test needed a change to approved semantics.
- **Values** (*settles*): every field is required. The dataclasses do not check their fields, so the suite can build invalid values; `derive_heart_rate_summary` and `evidence_window` check them.
- **Types** (*settles*):
  - `local_date`, `first_date`, and `last_date` must be a `date`, not a `datetime`;
  - `body_bytes` must be `bytes`, not `str` or `bytearray`;
  - `policy_id` is a positive `int`, as `build_summary` requires;
  - `origins` is a non-empty `tuple` of 2-tuples of non-empty `str`. A list is refused;
  - a `bool` is refused wherever an `int` is required, and `job_failed` must be a `bool`.
- **Domains reach every value.** The domain checks apply to outcomes and last revisions whose bodies are never read: a last revision whose body is a `str` is refused, although it is never parsed.
- **Arguments** (*settles*):
  - `evidence`, `policies`, and `positions` may be any iterable, including a one-shot iterator, a generator, or a `frozenset`;
  - positions "passed to `build_summary` unchanged" means the same positions, not the same object. A one-shot iterator of positions must work, so a unit that checks the positions first and builds the summary later reads them once;
  - an argument that is not an iterable of its values is `heart-rate-summary-input-invalid`.
- **Processor version** (*settles*, in part): any `str` not in `PROCESSOR_VERSIONS` is `heart-rate-summary-processor-unsupported`, including `"interpret-heart-rate@2"`, upper case, and a trailing space. A processor version that is not a `str` is refused under input-invalid or processor-unsupported; which one is not pinned.
- **Several faults at once:** not pinned. Each refusal test has a single fault, so which name wins when the input holds, for example, both a pending record and a malformed one is open. The one combination pinned: when every processor version in the evidence equals an unsupported argument, the failure is processor-unsupported, not a mix of versions.
- **Pending evidence**, as the text gives it: any pending record passed is `heart-rate-summary-evidence-pending`. That includes one excluded on D, one placed only on D − 2 or D + 2, and one on a date that is selection-unresolved or under a combining policy. A pending record's last revision is not read.
- **Bodies** (*settles*):
  - every usable revision record's body is read and checked, even a record excluded on every date of the window, as R5 says "for each usable revision record";
  - "canonical" means the bytes equal the RFC 8785 encoding of the parsed value. So whitespace, keys out of order, escaped text, a byte order mark, a trailing newline, and a repeated key are refused. A number with a fraction or an exponent is refused, `72.0` included;
  - `time` must be a valid calendar instant: month 13, 30 February, hour 24, minute 60, and second 60 are refused, as are one or four fraction digits;
  - `local_date` must be exactly `YYYY-MM-DD` and a valid date;
  - an empty `samples` list is valid.
- **Instants:** a 3- or 6-digit fraction is padded to nanoseconds, so `12:00:00.500Z`, `12:00:00.500000Z`, and `12:00:00.500000000Z` are one instant.
- **Origins** (*settles*): an origin is the pair of source-system kind and origin. One origin text under two kinds is two origins, both for admission and for the count of available origins.
- **Dates outside the window** (*settles*; Operator, 2026-11-28, after Astra escalated it at Gate B). A sample takes part in duplicate resolution only when its record is admitted on the sample's own date, so an excluded origin never affects a summary:
  - **Outside the window, covered by a policy:** admission follows that policy. A combining policy admits none, as on a window date.
  - **Outside the window, no policy:** the sample takes part when its record is admitted on at least one window date.
  - **Undated samples:** they keep their rule. They take part when the record is admitted on a window date of its span.

  R8 now says this. The fixtures all use D = 2026-01-15. An undated sample of origin A, 72 bpm, meets a sample of origin B dated D + 4, 73 bpm, both at 2026-01-19T22:30:00Z:
  - with no policy, and one origin, they tie, so both records are `unresolved` on D, with `equal-time-conflict` and `unallocatable-interval`. With one value, they form a group across dates, and both stay unallocatable with no tie;
  - with Astra's counterexample, policy 11 selecting only A with open bounds, B is excluded on D + 4. So A is `unresolved` with only `unallocatable-interval`, and B adds nothing;
  - with policy 11 selecting A up to D + 1 and policy 13 selecting B from D + 2, B is admitted on D + 4. They tie, and A is `unresolved` with both conditions;
  - with policy 12 combining A and B from D + 2 instead, B is not admitted on D + 4, and A has only `unallocatable-interval`;
  - with only policy 11 selecting A up to D + 2, no policy covers D + 4, and B is admitted on no window date. So B is left out, and A has only `unallocatable-interval`;
  - with policy 10 selecting B up to D − 1 and policy 11 selecting A from D, B's series spans D − 2 to D + 5, so B is admitted on D − 2. Policy 11 covers D + 4 and excludes B there, so B is left out, and A has only `unallocatable-interval`. The policy covering the sample's own date decides, not admission elsewhere in the window.

  In each case where B is left out, the summary equals the one derived without B.

  The generated windows produce such collisions; the model admits as R8 says.
- **Selection-unresolved D:** every usable revision record placed on D and not excluded is `unresolved`, even one with no sample on D (R6), and not only those R9 would attribute.
- **Resolutions that cannot be placed:** a record admitted on one of the candidate dates in its span is `unresolved` there, even with no sample on that date (R8, R9). The suite shows this with one origin whose offset changes between two series.
- **Upstream stand-ins** (R14):
  - the `build_summary` stand-in passes through a call that builds an empty summary with no body, as a check of the positions through the date's `missing` summary would, and refuses the first other call. So the unit may check positions that way or another;
  - the `resolve` stand-in refuses its first call;
  - each stand-in must be called, so the unit calls both through their modules;
  - the refusals tried are `summary-input-invalid`, `summary-state-inconsistent`, and `summary-bytes-invalid` from `build_summary`, and `duplicate-observation-input-invalid` from `resolve`.
- **`build_summary`:** the summary returned is the very object the last call to `summary_contract.build_summary` returned. That call names `MEASURE`, `RECORD_TYPE`, the date, `DERIVATION_VERSION`, the processor version, and D's policy, and passes the caller's positions.
- **`resolve`:** when the window has observations, it is called exactly once, with exactly the model's observations. Each is an `Observation` with an `int` instant and an `int` value. Whether `resolve` is called when there are none is not pinned.
- **The span of a failed record** (*settles*, after the implementer's review). Every record that is not a usable revision record, failed records included, is placed by its `last_revision`'s span, as R7 says. This is the rule all four derive units share; `derive-sleep-summary@1` Decision 2 also places such records by their last revision. The Terms now say so, and the model follows it. The fixture: a failed record whose older outcome spans D and whose last revision spans D + 1. It has no entry on D, where the summary is `missing`, and is `failed` on D + 1. A failed record whose older outcome is a Quarantine or an Unmodeled outcome is placed the same way. Not pinned: a usable revision record whose last revision differs from its current revision; such a record is placed by its current revision.
- **The ends of the calendar:** `evidence_window` clips at 0001-01-01 and 9999-12-31, and `derive_heart_rate_summary` derives dates at both ends.
- **`evidence_window`'s checks** (*settles*): it refuses a `local_date` that is not a `date` (a `datetime` included), an `evidence` that is not iterable, an element that is not a `RecordEvidence`, and a field outside its domain. Not pinned: whether it refuses repeated records, records outside the window, or pending records.
- **Overlapping policies:** two policies that both meet the window and share any date also share a date inside the window, so a check made only inside the window and the text agree. No test needs a policy pair that overlaps only outside it.
- **Failures** (*settles*, as in `duplicate-observation-contract@1` R12):
  - no `__cause__` and no `__context__`, checked in a normal call, while the caller handles a `ValueError`, and while it handles a `JSONDecodeError`;
  - the suite checks 21 kinds of refused call among marker arguments: 17 input-invalid, one processor-unsupported, one evidence-pending, and two invariant-violated through the stand-ins;
  - it checks five kinds of `evidence_window` refusal the same way, walker included, in all three caller contexts. They are a `datetime` date, record identity 0, an origin given as bytes, an element that is not a `RecordEvidence`, and evidence that is not iterable;
  - markers sit in record, selection, outcome, and policy identities, and in the kind, origin, policy identity, installation, sample instant, and processor version;
  - the failure's own attributes, `vars(failure)`, and its arguments are walked as structure with the same walker. This holds for both operations and for the wrapped upstream refusals, so an input kept in an ordinary attribute is caught even when its `repr` hides it. The failure's traceback is not an attribute, so the caller's own frames are not walked;
  - the walker is that suite's, unchanged, with its itertools residual. Strings that the unit's own constants may share with the input by interning are not counted as input objects: the outcome and selection kinds, `"none"`, `"health-connect"`, and the processor version. The processor version argument counts only in the processor-unsupported case, where it carries a marker.
- **Representations:** the suite checks that no kind of source system, origin, sample instant, or body text appears in a value's `repr`, and that a failure's `repr` is exactly its class and name.
- **Scope map:** the R1 test requires the row to say "without interpolation", "exact aggregate sum", "usable sample count", "minimum, and maximum", and "selection-unresolved" (Decisions 11 and 14). It bans no other wording.
- **R13:**
  - the window has two origins, each with 120 hourly series, one sample per second from D − 2 to D + 2: 864,000 samples, all built through the published processor;
  - every 97th sample repeats the instant and value before it, a group inside the series, and every eleventh series has one tie;
  - policies select origin A on D − 2, D, and D + 2, and B on D − 1 and D + 1. So 432,000 samples are resolved, and every body is read and checked;
  - the limit is 240 s of wall time for one call, in the test process. Where the platform has `SIGALRM`, a timer stops a call that runs past it;
  - a reference implementation took 9.9 to 16.8 s on the drafting machine (Apple M2, shared with other work), so the limit is about 14 times its slowest run. Building the window (about 22 s) and the model (about 6 s) are outside the limit;
  - "linear work apart from sorting" is not checked directly. A quadratic resolution fails the limit.
- **The purity test** is `duplicate-observation-contract@1`'s, unchanged, with these differences:
  - it preloads `summary_contract`, `duplicate_observation_contract`, `interpret_heart_rate`, and `interpret_source_projection`;
  - it builds its scenarios through the published processor before the calls begin. They use explicit offsets only, so building them reads no time-zone data;
  - it runs every scenario twice and checks both runs. The scenarios are 16 valid windows and seven refusals, plus one invariant-violated call through a refusing `resolve` stand-in.

**Passability.** A throwaway reference implementation, kept outside the repository, passes all 64 tests. Each of 64 incorrect implementations fails at least one test. The full suite was also run on 17 of them, without stopping at the first failure, to confirm that the tests aimed at each rule kill it. One more passes, as expected: it lazily imports `email.utils` during a call, as a correct implementation may. Sol's two mutants from the review also fail: a wrong sum, and an `evidence_window` that keeps its input in the raising frame. The second fails all 15 of the `evidence_window` failure checks.

Two candidate mutants were found to be equivalent and were replaced:
- a manifest built in input order, which `build_summary` sorts;
- a `datetime` accepted by the derivation's own check, which the positions check through `build_summary` still refuses as input-invalid.

The 64 are:
- **Operator decisions:**
  - a tied sample withholding only itself, with the record left `contributing` (Decision 2);
  - an Unmodeled outcome read as `quarantined`, or reported with a condition (Decision 7);
  - a combining policy admitting every origin it lists, or left unnamed in the header (Decision 14).
- **Shared conventions:**
  - pending evidence refused as input-invalid, left out, or pending only when placed on D;
  - a refusal of the positions reported as a defect; a defect reported as input-invalid; no positions check before deriving;
  - `resolve` imported by name, so the stand-in is bypassed;
  - every record counting as an available origin, or only records with a sample that day;
  - a failed job using its earlier revision; the outcome's kind ranked before the failed job;
  - records without a usable revision attributed only when their last revision has a sample on D.
- **This unit's rules:**
  - an undated sample counted on its record's first date, unallocatable only on dates with dated samples, or left out of `resolve` (Decisions 3 and 9);
  - a group across dates counted on its earliest date, or by each date (Decision 8);
  - a mean stored in the body (Decision 11);
  - a window of one date either side, `resolve` called per date, or a window not clipped at the calendar's ends (Decision 10);
  - each member of a group counted; extremes taken over withheld samples too; a time-weighted sum;
  - a tie anywhere in the window withholding the record on D; a group counting only when every member record contributes; a record attributed only by a sample dated D;
  - `duplicate-grouped` reported for a group inside one record;
  - an excluded record given an entry;
  - with no policy, the first usable record's origin winning;
  - a sample's date taken from its UTC instant;
  - samples dated outside the window left out of `resolve`, always included, judged only by admission on window dates, admitted under a combining policy's listed origins, or always included when no policy covers their date;
  - a failed record placed by its older revision outcome.
- **Reading and validation:**
  - no canonical-form check; a sample date outside its span accepted; a fraction not padded to nanoseconds; bodies of excluded records not read;
  - positions read twice from a one-shot iterator; records outside the window accepted; an unsupported processor reported as input-invalid; `evidence_window` accepting a `datetime`.
- **Failures:** a caller's exception kept as context; `raise ... from None` inside the handler; the input kept in the raising frame in a lambda default, a list iterator, or a generator; the inner refusal kept; `evidence_window` keeping its arguments, or its loop variable, in the raising frame; the input kept in an ordinary attribute of the failure.
- **Purity and input:**
  - a clock read on the refusal path behind a broad boundary;
  - `os.environb.get`, `os.getenv`, and `os.stat` during a call;
  - the input list sorted in place.

**Implementer review resolutions.** Sol's read-only review of the pack at b4ee017 made two blocking findings and one should-fix. None needed a new Operator decision: the first two clarify Decisions 7–10 within their intent, and the approver confirms them at Gate B.
1. **The window boundary in R8 (blocking).** The two readings left open gave different manifests and conditions on D. Sol's fixture showed it: an undated sample against a sample dated D + 4.
   - This review's resolution resolved every sample dated outside the window. Gate B round 1 replaced it with the Operator's rule (below).
   - Sol's fixture stays in `test_window_observations_are_resolved_together`, with the same result, since no policy covers D + 4 there.
   - The generated windows produce such collisions.
   - Sol's alternate implementation, which leaves such samples out, fails.
2. **The placement of a failed record (blocking).** The Terms and R7 disagreed for a failed record whose older outcome spans other dates than its last revision. Resolved (*settles*, above): every record that is not a usable revision record is placed by its `last_revision`, as R7 says and as the four derive units share. The Terms and the model now say so. The fixture, in `test_other_records_are_placed_by_their_last_revision`, gives `missing` on D and `failed` on D + 1. A mutant placed by the older outcome fails.
3. **`evidence_window` failures (should-fix).** Its refusals were checked only for their name, cause, context, and formatted text. They now go through the same checker as the derivation's, walker included, in all three caller contexts, over five kinds of refusal. Sol's helper-only leak mutant fails 15 checks. The check also caught the drafter's own reference, which kept its loop variable in the raising frame.

RED was re-run against the stub (6 pass, 58 fail with 586 entries, all the stub's `NotImplementedError`), and `tests/governance` passes.

**Gate B resolutions (round 1).** Astra objected at Gate B with two blocking findings and one low one:
1. **Samples dated outside the window (blocking; Operator, 2026-11-28).**
   - The implementer-review resolution included every such sample, even from an origin a supplied policy excludes on the sample's date. Astra's open-ended single-origin counterexample showed an excluded origin adding `equal-time-conflict` to D. Astra escalated the choice, and the Operator decided it.
   - The rule: a sample takes part only when its record is admitted on the sample's own date. A supplied policy covering that date decides. With none, admission on at least one window date decides. Undated samples keep their rule, and an excluded origin never affects a summary. R8, the settles item above, the model, and the reference now follow it.
   - Six fixtures, Astra's among them, are in `test_window_observations_are_resolved_together`.
   - These mutants of the reference fail:
     - always including such samples;
     - leaving them out;
     - judging them only by admission on window dates;
     - letting a combining policy admit its listed origins;
     - always including a sample when no policy covers its date.
   - Astra's policy-respecting alternative fails only the case where no policy covers D + 4, where it differs from the Operator's rule.
2. **Failure attributes checked only through `repr` (blocking).** The failure checker now walks `vars(failure)` and `failure.args` structurally, for both operations and the wrapped upstream refusals, without walking the caller's frames. Two implementations now fail: Astra's `HiddenInput` mutant, and a mutant of the reference that keeps the input in an ordinary attribute while its frames and context stay clean.
3. **Fixture provenance (low).** The suite's docstring and "How the suite builds its inputs" now name the hand-written bodies swapped into processor-built revisions: R5's malformed bodies, and its accepted parser-domain and wide-span bodies.

Finding 4, that every record that is not a usable revision record is placed by its last revision, was accepted as it stands.

Astra's other evidence against the revised suite:
- Astra's independent implementation fails only `test_window_observations_are_resolved_together`, which is expected, since it follows the superseded rule. It passes every R14 check, so the attribute walk raises no false alarm.
- Each of Astra's 25 focused mutants fails its focused test. One, `settles_outside_window_omitted`, is aimed at the window test, which Astra's baseline also now fails. The rule it breaks is covered by the drafter's own mutant that leaves such samples out.

RED was re-run against the stub (6 pass, 58 fail with 586 entries, all the stub's `NotImplementedError`), the reference passes all 64 tests, and `tests/governance` passes.

The implementer reviews the pack read-only for tests that a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.

## Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read cannot be intercepted;
- the module imports `operational_store` only through `summary_contract`;
- linear work apart from sorting, beyond what R13's limit shows;
- no failure's traceback keeps input inside an object the walker cannot open, such as an itertools iterator.

Left to other units:
- reading the store, copying its facts into this unit's values, retrying pending evidence, reading the five-date window, and which dates to refresh: `refresh-summary-state` (Decisions 1, 4, and 10);
- an `unresolved` standing in `summary-contract@1` R5's wording that covers an Unmodeled outcome: a later `summary-contract` version (Decision 7);
- device priority in place of single-origin policies: bead activity_tracker_portal-5vh (Decision 14);
- the Data Watermark positions: `operational-store@6` R66, copied by `refresh-summary-state`;
- range sums, counts, minima, maxima, and the range mean: `compose-heart-rate-range`;
- showing the mean, and the Overview's recent Heart Rate range: the presentation units;
- Amendment exclusions: `record-amendment` and `operational-store@9`, which is to leave excluded records out of the summary-evidence read (`operational-store@6` Residuals). Until then nothing is excluded by Amendment;
- nothing further for the scope map: the wording above is applied.
