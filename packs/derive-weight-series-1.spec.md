# Draft acceptance pack — `derive-weight-series@1`

**Status:** Draft approved by the Operator on 2026-11-28, including the decisions below as recommended except where noted; the executable pack adds the refinements its tests pin down. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `derive-weight-series` Governed Scope contract, version 1, in `governance/scopes/derive-weight-series.1.json`. It is a leaf. It depends on the published `summary-contract@1`, `duplicate-observation-contract@1`, and `interpret-weight@1`. `refresh-summary-state` and `compose-weight-range` depend on it.

## What this unit does

A Weight record is one weighing: an instant and a mass in grams (`interpret-weight@1`). ADR 0041 says Weight "preserves every selected-origin measurement", groups exact equal-time, equal-value measurements, makes "the latest point unresolved rather than invoking an arbitrary tie-break" when equal-time values differ, and never averages, interpolates, or judges a trend. ADR 0023 materializes "the selected latest-local-day Weight point".

This unit is that derivation for one local date, as one pure function. The caller, `refresh-summary-state`, hands it the Weight evidence the store placed near the date, the Source Selection Policies for those dates, and the watermark positions. It:
1. places each record on the local date of its revision;
2. admits the one origin the date's Source Selection Policy names, or the one origin present when no policy applies. A policy that combines origins leaves the date selection-unresolved for now (Decision 13);
3. resolves equal-time observations with `duplicate_observation_contract.resolve`;
4. gives every record on the date a `summary-contract@1` standing;
5. builds the body: every resolved point of the day, every unresolved instant, and the latest point;
6. returns the `HealthSummary` that `summary_contract.build_summary` builds from all of that.

It also decodes the body of a stored summary, for `compose-weight-range` and presentation.

## What it does not do

- It reads no store, clock, file, or network. The caller reads the evidence, policies, and positions in one snapshot (ADR 0043, 0044).
- It does not build the header, manifest, primary state, coverage, or watermark form. `summary-contract@1` does. This unit supplies the facts.
- It does not decide equality, grouping, or ties. `duplicate-observation-contract@1` does.
- It does not attribute a revision's local date. `interpret-source-projection@1` already did, from the experienced offset or a Fallback Timezone Policy (ADR 0025).
- It does not decide which dates an evidence change affects, retry, store, or publish. `refresh-summary-state` and the store do.
- It does not apply Amendments. Exclusions arrive with `operational-store@9`; the caller then leaves excluded records out of the evidence (Decision 7).
- It computes no range result, no range latest point, no average, interpolation, trend, BMI, change judgment, or display unit.
- It renders nothing.

## Interface

The module `activity_tracker_portal.derive_weight_series` provides frozen dataclasses, three functions, one exception, and constants. It imports `summary_contract`, `duplicate_observation_contract`, and `interpret_weight`. It reads no clock, store, file, or network. Like `summary_contract`, it loads `operational_store`'s module through `set_source_selection_policy` but never opens a store.

**Constants.**
- `DERIVATION_VERSION = "derive-weight-series@1"`.
- `MEASURE = "weight-series"` and `RECORD_TYPE = "weight"`: a pair in `summary_contract.MEASURES`.
- `PROCESSOR_VERSION = "interpret-weight@1"`: the only processor version this derivation reads, equal to `interpret_weight.PROCESSOR.processor_version` (Decision 11).
- `WINDOW_DAYS = 2`: the evidence covers the summary date and two dates either side (Decision 6).
- `FAILURES = ("weight-series-input-invalid", "weight-series-processor-unsupported", "weight-series-evidence-pending", "weight-series-invariant-violated")`.

**Input values.** These mirror `operational-store@6`'s `SummaryEvidenceItem` and `SourceSelectionPolicyRecord` field for field, so the caller copies them (Decision 7).
- `RevisionBytes(header_bytes, body_bytes)`: one Canonical Revision's exact bytes. Both fields have `repr=False`.
- `WeightOutcome(outcome_id, kind, processor_version, policy_identity, revision)`:
  - `kind` is `"revision"`, `"unmodeled"`, `"policy-pending"`, or `"quarantine"`, as the store names outcome kinds;
  - `revision` is a `RevisionBytes` exactly when `kind` is `"revision"`, and otherwise `None`.
- `WeightEvidence(record_id, source_system_kind, origin, selection_id, selection_kind, outcome, job_failed, last_revision)`:
  - `selection_kind` is `"projection"` or `"conflict"`;
  - `outcome` is the record's latest outcome for that selection, a `WeightOutcome`, or `None`;
  - `job_failed` is whether the last Processing Job for that selection failed;
  - `last_revision` is the record's last Canonical Revision under the processor version, a `WeightOutcome` of kind `"revision"`.
- `SelectionPolicy(policy_id, first_date, last_date, origins)`: inclusive local dates, each `None` when open; `origins` a tuple of `(source_system_kind, origin)` pairs.

**Body values.**
- `WeightPoint(instant_ns, weight_grams, record_ids)`: one resolved instant on the day. `record_ids` is the day's records at that instant, ascending. Two or more is a Duplicate Group.
- `WeightTie(instant_ns, record_ids)`: one unresolved instant on the day, with the day's tied records. No value.
- `WeightSeriesBody(latest, points, ties)`: `latest` is a `WeightPoint` or `None`.
- The `repr` of each shows record identities and counts only.

**Operations.** All four derive units share the call shape and the window helper (reconciled across the four derive units at Gate A).
- `derive_weight_series(*, local_date, processor_version, evidence, policies, positions) -> summary_contract.HealthSummary`. `evidence` and `policies` are any iterables; `positions` is a tuple of `summary_contract.DeliveryPosition`.
- `evidence_window(*, local_date, evidence) -> tuple[date, date]`: the inclusive first and last local dates whose evidence and policies the caller must pass for `local_date` (R4). For Weight it is `local_date` ± `WINDOW_DAYS`, clamped to 0001-01-01 and 9999-12-31.
- `decode_weight_series_body(summary) -> WeightSeriesBody | None`. It takes a `summary_contract.HealthSummary`, built or decoded, and returns `None` when the summary has no body.
- `WeightSeriesFailure(failure)`: its `args` are exactly `(failure,)`.

**Derivation version.** Every summary names `derive-weight-series@1` in its header's `derivation_version`. Any change to attribution, standings, or the body layout needs a new version.

**Body layout.** RFC 8785 canonical JSON, one object with exactly three keys:

```json
{"latest":{"instant":"2026-11-28T07:15:00.000000000Z","record_ids":["41","57"],"weight_grams":72500.5},
 "points":[{"instant":"2026-11-28T06:02:11.500000000Z","record_ids":["40"],"weight_grams":72610},
           {"instant":"2026-11-28T07:15:00.000000000Z","record_ids":["41","57"],"weight_grams":72500.5}],
 "ties":[]}
```

(Shown on several lines for reading; the bytes have no whitespace.)
- `instant`: the exact instant as UTC RFC 3339 text with nine fraction digits, `YYYY-MM-DDTHH:MM:SS.fffffffffZ`. Fixed width, so text order is time order. Members of a group may have written the instant with different fraction digits; this form is the same for all of them.
- `weight_grams`: the revision body's mass, exactly, as the RFC 8785 number of that binary64 value. `72610.0` is written `72610`. Readers take it as a float. No rounding.
- `record_ids`: decimal strings, ascending as numbers, as `summary-contract@1` writes identities.
- `points`: every resolved point of the day, ascending by instant.
- `ties`: every unresolved instant of the day, ascending, as `{"instant","record_ids"}`.
- `latest`: the point at the day's last observed instant, or `null` when that instant is a tie (R10).

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `leaf`, and version 1. It depends on `summary-contract`, `duplicate-observation-contract`, and `interpret-weight`, each at version 1, and nothing else. Its named failures are `weight-series-input-invalid`, an invariant refusal for faults in the caller's input; `weight-series-processor-unsupported`, a refusal; `weight-series-evidence-pending`, retryable; and `weight-series-invariant-violated`, an invariant refusal for a defect in this unit. Its inputs are named, in call order, `local_date`, `processor_version`, `weight_evidence`, `source_selection_policies`, and `watermark_positions`, as in the other three derive units. It has no observable effects, and its effects declaration is empty. It does not contradict the scope-map row.

Proposed tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_is_empty`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Pure, deterministic, order-independent

- Both operations read only their arguments. They read no clock, store, file, network, environment, or timezone database, write nothing, and log nothing.
- Any order of `evidence` and `policies` gives identical bytes, whatever the process, `TZ`, locale, or hash seed.
- Inputs are not changed. All dataclasses are frozen.

Proposed tests: `test_result_ignores_input_order`, `test_result_ignores_hash_seed_and_host_timezone`, `test_operations_read_no_clock_or_io`, `test_input_is_not_mutated`, `test_values_are_frozen`.

### R3 — Constants

- The constants hold exactly the values in the Interface.
- `(MEASURE, RECORD_TYPE)` is listed in `summary_contract.MEASURES`, and `PROCESSOR_VERSION` equals `interpret_weight.PROCESSOR.processor_version`.

Proposed tests: `test_constants_are_exact`, `test_constants_match_published_units`.

### R4 — Input validation and the evidence window

Each of these is `weight-series-input-invalid`, and nothing is returned:
- a value outside its domain: an identity that is not a positive `int` (or is a `bool`), an empty or non-string kind or origin, an unknown `selection_kind` or outcome `kind`, a `revision` present for a non-revision outcome or missing for a revision, a `last_revision` that is not a revision, a `local_date` that is not a `date` or is a `datetime`;
- revision bytes that are not strict JSON objects, a header whose `record_type`, `body_schema`, `record_id`, `selection_id`, `source_system_kind`, `origin`, `processor_version`, or `policy_identity` disagrees with its item or outcome, a `body_sha256` that does not match the body, or a body that is not exactly `{"weight_grams": <number>}`;
- a header whose `time` is not an instant with a start `local_date`;
- an outcome of kind `"revision"` that is not the item's `last_revision` (Decision 7);
- two items for one record, or one policy identity twice;
- two policies that both apply to one date;
- a policy with no origins, a repeated origin, or a first date after its last;
- an item placed outside the window (R6);
- positions that `summary-contract@1` R9 refuses (R16).

**Evidence window** (reconciled across the four derive units at Gate A). `evidence_window(*, local_date, evidence)` returns `local_date` ± `WINDOW_DAYS`, clamped to the calendar. Its arguments are checked as above; the evidence does not change the result. The caller reads that window, then passes every record the store's summary-evidence read returns for it and every live policy that meets it (Decision 6). This unit refuses items placed outside the window, but cannot tell when one is missing.

Proposed tests: `test_each_field_domain_is_checked`, `test_revision_bytes_must_match_their_item`, `test_repeated_record_or_policy_is_refused`, `test_overlapping_policies_are_refused`, `test_item_outside_the_window_is_refused`, `test_revision_outcome_must_be_the_last_revision`, `test_refused_positions_are_input_invalid`, `test_evidence_window_is_exact`.

### R5 — Processor version and pending evidence

- A `processor_version` other than `PROCESSOR_VERSION` is `weight-series-processor-unsupported`, a refusal, whatever the evidence (Decision 11). Every outcome and revision must then carry `PROCESSOR_VERSION`, or the input is invalid (R4).
- **Pending evidence** (reconciled across the four derive units at Gate A). A record whose latest selection is a projection, with no outcome and no failed job, is still being processed and gets no standing. The derivation raises `weight-series-evidence-pending`, whose contract outcome is `retryable`, and returns nothing: `refresh-summary-state` retries rather than treating it as a defect (Decision 9). For Weight this applies to every item in the window, since any of them can change the summary date's resolution.

Proposed tests: `test_only_interpret_weight_1_is_supported`, `test_unsettled_record_is_evidence_pending`.

### R6 — Placing records on dates

- A record's date is the start `local_date` of its `last_revision`'s header. For a record with a current revision, that is its current revision (R4). The local date was attributed by `interpret-source-projection@1`, from the experienced offset or a Fallback Timezone Policy; this unit does not recompute it.
- The evidence must lie within the window, the summary date ± `WINDOW_DAYS`. One instant can carry local dates at most two days apart, because offsets lie within ±18 hours (Decision 6).
- The summary attributes only records placed on the summary date. Records on the other four dates take part only in equal-time resolution (R8).
- `inferred-attribution` then follows from the contributing records' policy identities, as `summary-contract@1` computes it.

Proposed tests: `test_record_belongs_to_its_revision_local_date`, `test_non_revision_records_are_placed_by_last_revision`, `test_neighbour_dates_are_not_attributed`, `test_inferred_attribution_reaches_the_header`.

### R7 — Source selection

A record has a **usable current revision** when its latest selection is a projection, its latest outcome is a Canonical Revision, and its last Processing Job did not fail.

For each date in the window, separately (Decision 5):
- **A single-origin policy applies.** At most one policy's dates include the date. Records whose origin it does not list are excluded: they are not attributed and have no manifest entry (`summary-contract@1` R5), and they take no part in resolution.
- **A combining policy applies.** A policy that lists two or more origins is not supported in this version (Operator, 2026-11-28; Decision 13). Records whose origin it does not list are excluded as above. No observation on that date is eligible, and on the summary date each record with a usable current revision whose origin it lists is `unresolved`, with `selection-unresolved`, just like several origins without a policy.
- **No policy applies, one origin.** When the date's records with a usable current revision come from one origin, that origin is admitted.
- **No policy applies, several origins.** When they come from two or more origins, no observation on that date is eligible. On the summary date, each such record is `unresolved` and the derivation reports `selection-unresolved`.
- Only the origins of records with a usable current revision count for this rule (reconciled across the four derive units at Gate A). Other records are attributed with their own standing (R9) unless a policy excludes their origin.
- The header's `source_selection_policy` is the identity of the policy that applies to the summary date, or `None`. A combining policy is still named, because it applies.

Proposed tests: `test_policy_admits_only_its_origins`, `test_excluded_records_are_not_attributed`, `test_single_origin_contributes_without_policy`, `test_several_origins_without_policy_are_unresolved`, `test_combining_policy_is_selection_unresolved`, `test_origin_count_ignores_records_without_a_usable_revision`, `test_each_date_uses_its_own_policy`, `test_header_names_the_applicable_policy`.

### R8 — Equal-time groups and ties

- The eligible observations are those of records, on any date in the window, that have a usable current revision and whose origin R7 admits on their date. Each is `Observation(record_id, 0, kind, origin, instant_ns, float(weight_grams))`: the instant from the header's exact text, the mass from the body.
- All eligible observations of the window go to one `resolve` call (`duplicate-observation-contract@1` Decision 10).
- Each observation counts on its own record's date (Decision 6). On the summary date:
  - a record in a contribution is `contributing`;
  - a record in a tie is `unresolved`, and the derivation reports `equal-time-conflict`;
  - a contribution with two or more of the day's records reports `duplicate-grouped`. A group whose other members lie on another date is, on this day, a point with fewer records.

Proposed tests: `test_equal_instant_and_value_contribute_once`, `test_group_of_two_records_reports_duplicate_grouped`, `test_tied_records_are_unresolved_with_equal_time_conflict`, `test_instant_shared_across_dates_is_resolved_once`, `test_ineligible_observations_take_no_part`.

### R9 — Standings

Each record on the summary date that R7 does not exclude gets exactly one standing, by the first rule that applies (Decision 8; reconciled across the four derive units at Gate A):
1. Its latest selection is a Source Conflict: `in-conflict`, with no outcome identity, processor version, or policy identity.
2. Its last Processing Job failed: `failed`, with the processor version only, even when an older outcome exists.
3. Its latest outcome is a Quarantine: `quarantined`; a Policy-Pending: `policy-pending`; an Unmodeled: `unresolved` (Operator, 2026-11-28). Each carries the outcome's identity, processor version, and policy identity. An Unmodeled record reports no condition and never moves `latest`.
4. Its latest outcome is a Canonical Revision: `contributing`, or `unresolved` by this unit's rules, with the revision's identity, processor version, and policy identity. Here the rules are R7 and R8.

A record with no outcome and no failed job gets no standing; R5 makes the derivation retryable instead.

Proposed tests: `test_source_conflict_is_in_conflict`, `test_failed_job_is_failed_even_with_an_outcome`, `test_policy_pending_and_quarantine_keep_their_outcome`, `test_unmodeled_outcome_is_unresolved`.

### R10 — The latest point

- The day's last observed instant is the greatest instant among the day's eligible observations, resolved or tied.
- When that instant is resolved, `latest` is its point. When it is tied, `latest` is `null`, and the day reads `partial` if an earlier point is resolved. No earlier point takes its place, and the earlier resolved points stay in the series (Operator, 2026-11-28; Decision 2).
- A tie at an earlier instant does not change `latest`, but its records are still `unresolved` (Decision 3).
- Records without a usable current revision, excluded records, and observations on other dates never move `latest`.

Proposed tests: `test_latest_is_the_last_resolved_instant`, `test_tie_at_the_last_instant_withholds_latest`, `test_earlier_tie_leaves_latest`, `test_latest_group_lists_its_records`, `test_other_records_do_not_move_latest`.

### R11 — Value and primary state

- The day has a value exactly when it has at least one resolved point (Decision 1). Then the body is built; otherwise there is none.
- The primary state is `summary-contract@1`'s rule over the standings and that answer. So:
  - only contributing records: `measured`;
  - a value and any other standing, including an earlier tie, a tied last instant, or a quarantined record: `partial`;
  - no attributed record: `missing`;
  - no resolved point: `failed`, `quarantined`, `policy-pending`, or `unresolved`, by its precedence.

Proposed tests: `test_resolved_points_only_are_measured`, `test_any_non_contributor_makes_partial`, `test_nothing_attributed_is_missing`, `test_no_resolved_point_has_no_value`, `test_state_matches_the_rule_on_generated_days`.

### R12 — Body layout

- The body bytes are exactly the layout in the Interface, in RFC 8785 form, within `summary-contract@1` R11.
- `weight_grams` is bit-identical to the revision body's mass. A group's members all carry that value (R8).
- The body has no origin, Source Identity, offset, local time, count, average, minimum, maximum, trend, or rounded value.

Proposed tests: `test_body_bytes_match_the_layout`, `test_masses_are_exact_canonical_numbers`, `test_instants_are_canonical_nanosecond_text`, `test_body_carries_no_origin_or_derived_measure`.

### R13 — Body decoder

- `decode_weight_series_body(summary)` returns the `WeightSeriesBody` the derivation encoded, or `None` for a summary without a body. Masses come back as `float`s, instants as integer nanoseconds.
- A summary whose `derivation_version` is not `DERIVATION_VERSION`, whose measure pair differs, or whose body breaks the layout (unknown keys, unsorted points or records, a `latest` that does not match R10 over `points` and `ties`) is `weight-series-input-invalid`.

Proposed tests: `test_decode_round_trips`, `test_decode_refuses_other_derivations_and_bad_bodies`.

### R14 — Built through `summary-contract@1`

- The result is what one call to `summary_contract.build_summary` returns for: `MEASURE`, `RECORD_TYPE`, the summary date, `DERIVATION_VERSION`, the processor version, the applied policy identity, one `EvidenceEntry` per attributed record, the reported conditions, the positions unchanged, and the body.
- `summary_contract.decode_summary` of its bytes gives an equal summary.
- Contributing entries name their current revision's outcome identity, which is what `operational-store@6` R62 links.

Proposed tests: `test_summary_is_built_through_summary_contract`, `test_manifest_lists_every_attributed_record`, `test_positions_pass_through_unchanged`.

### R15 — Recomputed from evidence alone

The result depends only on the arguments (ADR 0041; `duplicate-observation-contract@1` R9):
- removing one member of a two-record group leaves a single point;
- removing one tied value resolves that instant;
- a retracted, corrected, or excluded record simply stops being passed;
- calls share no state.

Proposed tests: `test_removing_a_group_member_reverses_the_group`, `test_removing_a_tied_value_resolves_the_instant`, `test_repeated_calls_share_no_state`.

### R16 — Health-data-free failures and representations

- Every failure is a `WeightSeriesFailure` whose `args` are exactly `(failure,)`, with no `__cause__` and no `__context__`. No frame of its traceback after the caller's holds an input object or a marker.
- **Upstream failures** (reconciled across the four derive units at Gate A; Decision 12). No `SummaryContractFailure` or `DuplicateObservationFailure` reaches the caller. The derivation checks the caller's positions as `summary-contract@1` R9 requires before it derives anything, for example by building the date's `missing` summary from them, and a refusal of them, like any other fault in the caller's input, is `weight-series-input-invalid`. A refusal raised by `summary_contract` or `duplicate_observation_contract` after that check comes from values this unit built, so it is a defect in the unit and is `weight-series-invariant-violated`. Either is raised from a frame that holds no input, with no `__cause__` or `__context__`. The decoder's refusals are `weight-series-input-invalid` (R13).
- The suite provokes the second by replacing `summary_contract.build_summary`, and separately `duplicate_observation_contract.resolve`, with a refusing stand-in for one call, so the unit calls them through their modules.
- The `repr` of every value shows identities and counts only: no instant, mass, origin, date, or bytes.

Proposed tests: `test_failures_carry_only_their_name`, `test_upstream_defect_is_invariant_violated`, `test_reprs_carry_no_values_instants_or_origins`.

## Decisions for the Operator

Each item is a recommendation for the Operator to approve or change.

1. **What a Weight day's value is.**
   - **Recommended:** the day's series of resolved points. The day has a value when at least one weighing on it is resolved. Every record in a resolved point is `contributing`, and the body carries all the points plus the latest one.
   - Alternative: only the latest point is the value. Records weighed earlier in the day then contribute to nothing.
   - Consequences: the recommendation matches ADR 0041 ("preserves every selected-origin measurement") and the scope map's "versioned point series", and lets the store link every weighing the body shows, so deleting any of them rebuilds the day. Under the alternative, `summary-contract@1` has no standing for an earlier weighing: it is neither contributing nor unresolved. It would have to be called `contributing` anyway, or left out of the manifest, which hides evidence.

2. **The latest point when the day's last weighing is an equal-time disagreement.** Example: at 07:15 the scale app says 72.5 kg and the phone app says 72.4 kg; an earlier 06:02 weighing is resolved.
   - **Settled (Operator, 2026-11-28):** as recommended. When the day's last instant is a tie, the day has no latest point (`latest` is `null`) and reads `partial`; earlier resolved points stay in the series.
   - **Recommended:** no latest point for the day (`latest` is `null`). The day is `partial` with `equal-time-conflict`, and the 06:02 point stays in the series.
   - Alternative: the latest point falls back to the last resolved weighing, here 06:02.
   - Alternative: the whole day has no value and is `unresolved`.
   - Consequences: the recommendation follows ADR 0041's "make the latest point unresolved". A chart of daily latest points shows a gap that day. The first alternative always plots something when it can, and ADR 0041's "plot the latest resolved measurement for each local day" can be read that way; but it shows a reading that is older than a disputed later one as the day's latest, and only the `partial` state warns of it. The second alternative withholds the resolved 06:02 weighing, and `summary-contract@1` R5 has no honest standing for it.
   - ADR 0041's two sentences support both of the first two readings; the Operator chose the first. `compose-weight-range` reads `latest` as given.

3. **A disagreement earlier in the day.** Example: the 06:02 weighing is tied, and 07:15 is resolved.
   - **Recommended:** the tied records are `unresolved`, so the day is `partial` with `equal-time-conflict`; `latest` is still 07:15.
   - Alternative: an earlier tie does not affect the day's state, only its body.
   - Consequences: the recommendation is what `summary-contract@1` R4 and R5 and `duplicate-observation-contract@1` Decision 7 ("for Weight ... tied records are `unresolved`") already require: every attributed record needs a standing, and a tied record cannot be `contributing`. The alternative needs a `summary-contract@2`, or leaves tied records out of the manifest. A day reads `measured` only when every weighing on it is usable.

4. **What the body holds.**
   - **Recommended:** every resolved point (instant, exact grams, the day's records), every tied instant with its tied records but no values, and the latest point.
   - Alternative: only the latest point and counts of points and ties.
   - Alternative: also the tied values, class by class.
   - Consequences: `compose-weight-range` needs only `latest`; the series serves the detail view and keeps groups inspectable from the summary alone. A day has a few weighings, so the body stays small. The first alternative is smaller, but the series must then be rebuilt from revisions to be shown. The second puts disputed values into a summary for no reader that needs them; the manifest already names the tied records, whose revisions hold the values.

5. **Source selection when no policy applies.**
   - **Recommended:** decided per date. If the date's records with a usable current revision come from one origin, it is admitted. If they come from two or more, every one of them is `unresolved`, the day reports `selection-unresolved`, and it has no value until the Operator sets a policy.
   - Alternative: decided over every origin ever seen for Weight. Once a second app has ever written Weight, every day without a policy is unresolved.
   - Alternative: Weight combines all origins automatically, because it has no sum to double-count; exact duplicates group and disagreements tie.
   - Consequences: the recommendation is ADR 0026's rule ("multiple overlap-capable origins ... leave the aggregate unresolved") applied to what the day can see. A day with weighings from both a scale app and a phone app is unresolved until the Operator picks one or allows both. The first alternative is stricter and needs a known-origins input the store's evidence read does not return. The second avoids that prompt but mixes two apps' readings into one latest point without the Operator's say, which ADR 0026 rules out.
   - The four derive units now read this the same way: only the origins of records with a usable current revision placed on the date count (reconciled across the four derive units at Gate A). A policy that combines origins is a separate question (Decision 13).

6. **Instants that fall on two local dates.** Two apps can record one weighing with different offsets, for example at 23:30 UTC with `+00:00` and `+01:00`: one record is on the 28th and the other on the 29th.
   - **Recommended:** the caller passes the evidence of the summary date and two dates either side, and this unit resolves all of it in one call, as `duplicate-observation-contract@1` Decision 10 recommended. Each record counts on its own date. So a disagreement is unresolved on both dates, and an agreement is a point on both, each with its own record.
   - Alternative: resolve each date's records alone.
   - Alternative: a group or tie belongs to one date only, such as its earliest member's.
   - Consequences: under the recommendation no cross-midnight disagreement is hidden, and both days are consistent with their own records' attribution (ADR 0025). Because one day's result depends on its neighbours, an evidence change on one date must refresh up to two dates either side; `refresh-summary-state` owns that. The first alternative is simpler but shows each app's value on its own day as if resolved. The second moves a record's weighing to a date its own offset does not give it.
   - The window is published through `WINDOW_DAYS` and `evidence_window`, named alike in all four derive units (reconciled across the four derive units at Gate A).

7. **The input: copied store facts, with revision bytes.**
   - **Recommended:** this unit defines its own input values, which mirror `operational-store@6`'s `SummaryEvidenceItem` and policy record field for field, including the store's four outcome kinds. A revision arrives as its exact header and body bytes, from which this unit reads the instant, local date, policy identity, and mass, and checks them against the item. A current revision must be the item's last revision. Amendment-excluded records are left out by the caller once Amendments exist.
   - Alternative: take the store's own dataclasses. That adds `operational-store` as a dependency the scope map does not list.
   - Alternative: the caller extracts the instant, date, and mass and passes plain numbers. That puts Weight-specific parsing in `refresh-summary-state`, which runs all four derivations.
   - Consequences: the caller's mapping is a copy, which `refresh-summary-state`'s pack tests. Checking the bytes against the item catches a mis-copied record. Requiring the current revision to be the last revision keeps one placement per record; the store returns them equal unless a revision of an older selection is recorded after the current one's, which the approver checks against `operational-store@6` (Residuals).

8. **Standings, in order: conflict, failed job, outcome.**
   - **Recommended:** a Source Conflict is `in-conflict`; otherwise a failed last job is `failed`, even if an older outcome exists; otherwise the outcome's kind decides (R9).
   - R9's wording is the same in all four derive units (reconciled across the four derive units at Gate A). An Unmodeled outcome, which the draft's input values did not admit, so that it was refused as `weight-series-input-invalid`, is `unresolved` (Operator, 2026-11-28).
   - Alternative: an existing outcome wins over a later failed job.
   - Consequences: under the recommendation, a reprocessing that failed (for example after a new timezone policy) withholds the record's older reading rather than presenting it as current. The alternative keeps the older reading, which may be under a superseded policy. An Unmodeled record makes the day `partial` or `unresolved`; `summary-contract@1` R5's wording for `unresolved` does not list this case, a residual for a later `summary-contract` version (Residuals).

9. **A record still being processed.**
   - **Settled (reconciled across the four derive units at Gate A):** any unsettled record in the window raises `weight-series-evidence-pending`, whose contract outcome is `retryable`. `refresh-summary-state` retries rather than treating it as a defect; the outcome that settles the record is itself an evidence change that requests a refresh. All four derive units name this failure `<prefix>-evidence-pending`.
   - The draft's recommendation, replaced by the settled name and outcome: refuse the derivation with `weight-evidence-unsettled`, a refusal.
   - Alternative: the same refusal as any malformed input, `weight-series-input-invalid`.
   - Alternative: leave the record out, or use its last revision.
   - Consequences: `summary-contract@1` has no "processing" standing, so a summary cannot honestly include such a record. A separate name lets the caller tell waiting from a defect. Leaving it out reports a day as complete without it; its last revision may be a superseded projection.

10. **Body decoder here.**
    - **Recommended:** this unit decodes its own body, so `compose-weight-range` and presentation read it through one checked function.
    - Alternative: each reader parses the JSON. The layout would then be parsed in several places, unchecked.

11. **Only `interpret-weight@1` is read.**
    - **Recommended:** any other processor version is a refusal. A future Weight body needs a new version of this unit.
    - Its name is `weight-series-processor-unsupported`, the draft's `weight-processor-unsupported` renamed to the unit's one prefix, as in all four derive units (reconciled across the four derive units at Gate A).
    - Alternative: accept any version whose body has `weight_grams`.
    - Consequences: the recommendation never reads a body layout it was not tested against. Under it, a generation that maps Weight to a new processor must also carry a matching derivation.

12. **Four failures, all translated.**
    - **Settled (reconciled across the four derive units at Gate A):** the convention all four derive units share: `weight-series-input-invalid` for faults in the caller's input, including positions that `summary-contract@1` R9 refuses and bodies the decoder refuses; `weight-series-processor-unsupported`, a refusal; `weight-series-evidence-pending`, retryable; and `weight-series-invariant-violated` when `summary_contract` or `duplicate_observation_contract` refuses values this unit built. Each is raised from a frame that holds no input (R16).
    - The draft's recommendation, replaced: three failures, `weight-series-input-invalid` for any malformed input and any upstream refusal, `weight-evidence-unsettled`, and `weight-processor-unsupported`, each translated in the same way.
    - Alternative: let `SummaryContractFailure` and `DuplicateObservationFailure` pass through.
    - Consequences: passed-through failures would carry this unit's frames, which hold the evidence, in their tracebacks, the leak both earlier units' reviews closed. Groups and ties are outcomes, never failures.

13. **Policies that combine origins.** `set-source-selection-policy@1` lets a policy list several origins for any measure. For Weight, a combination mixes two apps' weighings into one series and one latest point.
    - **Settled (Operator, 2026-11-28):** this version accepts only single-origin policies. A policy that covers a date with two or more origins makes every record there with a usable current revision whose origin it lists `unresolved`, with `selection-unresolved`, just like several origins without a policy; records of unlisted origins stay excluded, and no observation on that date is eligible (R7). The Operator wants a device-priority setting later, such as scale first, then phone (bead activity_tracker_portal-5vh).
    - **Recommended:** the draft had no separate decision; it admitted every origin a policy lists, as an explicit combination (ADR 0026), as `derive-daily-steps` and `derive-sleep-summary` still do.
    - Alternative: refuse a combining policy as `weight-series-input-invalid`. The refresh would fail rather than show the day as unresolved.
    - Consequences: with only single-origin selection, no two origins are admitted on one date, so a tie on a single date comes only from one origin writing two values at one instant. Two origins can still meet in a tie across dates, when neighbouring dates select different single origins and an instant falls on both; Decision 6 governs that case. The rule applies even on a date where only one of the policy's origins wrote, because it is the policy, not the day's evidence, that is not yet supported.

## Ground rules

- **Data.** Python only, standard library plus the published `summary_contract`, `duplicate_observation_contract`, `interpret_weight`, and `interpret_source_projection`. Revisions are built by the published `interpret_source_projection.interpret` with `interpret_weight.PROCESSOR` from synthetic Weight projections, so the bytes are real. Identities, origins, instants, masses, and positions are synthetic. No store is opened.
- **Model.** The suite has its own short reference model of R6–R12 and compares whole results with it, including on seeded generated windows with shared instants across dates, policies, and every standing.
- **Markers.** Synthetic marker masses, instants, and origins show that no failure or `repr` carries them.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - the published code, contracts, and packs of the three dependencies and of `interpret-source-projection@1`, which their own bindings freeze;
  - `projection/v1/`, which `project-source-record@1`'s binding freezes;
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_derive_weight_series_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_derive_weight_series_1.py`: 66 tests, one per proposed name in R1–R16, grouped by requirement;
- the runner `tests/acceptance/run_derive_weight_series_1.sh`, which runs only this suite;
- no fixture files; projections are built in the suite;
- the Interface stub `src/activity_tracker_portal/derive_weight_series.py`:
  - the real constants, with `PROCESSOR_VERSION` taken from `interpret_weight.PROCESSOR`;
  - the real frozen dataclasses `RevisionBytes`, `WeightOutcome`, `WeightEvidence`, `SelectionPolicy`, `WeightPoint`, `WeightTie`, and `WeightSeriesBody`, with the R16 representations;
  - the real `WeightSeriesFailure`, which also keeps its name as `failure`;
  - `derive_weight_series`, `evidence_window`, and `decode_weight_series_body`, each raising `NotImplementedError("derive-weight-series@1")`.

**RED, against the stub.**
- 7 tests are expected to pass, because they read only the contract, the effects declaration, the scope map, and the constants, or build the dataclasses directly: the three R1 tests, both R3 tests, `test_values_are_frozen`, and `test_reprs_carry_no_values_instants_or_origins`.
- The other 59 fail, and every failure is the stub's `NotImplementedError`, including `test_upstream_defect_is_invariant_violated`, because the stub never reaches `build_summary` or `resolve`. The executable pack records the exact count of failing entries, counting subtests.
- `tests/unit`, `tests/governance`, and the bound runners of the three dependencies still pass.

**What the executable pack must settle and record.**
- The purity test is `duplicate-observation-contract@1`'s, unchanged in method: a subprocess with an audit hook; `os.stat`, `lstat`, `fstat`, and `access` wrapped directly; file-system and environment reads allowed only while `_find_and_load` or `_load` is on the stack; clock guards that record each read; `os.environ` and `os.environb` guarded; no log record or stderr output. It preloads the four published modules and runs every scenario twice, including refusal paths.
- The traceback check is `duplicate-observation-contract@1`'s walker, applied to every frame after the caller's, in a normal call and while the caller handles another exception.
- Generated windows: at least 60 seeded windows of up to 40 records over five dates, with shared and adjacent instants, every standing, and policies that start and end inside the window.

The implementer reviews the pack read-only for tests a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.

## Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging; a C-level clock read cannot be intercepted;
- the module never opens a store;
- no failure's traceback keeps input inside an object the walker cannot open;
- against `operational-store@6`: a record whose current outcome is a revision is returned with that revision as its last revision (Decision 7).

Left to other units:
- reading the evidence for the window `evidence_window` returns, the summary date ± 2 dates, the policies live at the horizon, and the positions in one snapshot; mapping store items to this unit's inputs; retrying after `weight-series-evidence-pending`: `refresh-summary-state`;
- an `unresolved` standing in `summary-contract@1` R5's wording that covers an Unmodeled outcome: a later `summary-contract` version (Decision 8);
- device priority in place of single-origin policies: bead activity_tracker_portal-5vh (Decision 13);
- refreshing up to two dates either side of a changed Weight record (Decision 6): `refresh-summary-state`;
- leaving Amendment-excluded records out of the evidence: `refresh-summary-state` with `operational-store@9`;
- the range's daily points and latest point, and what a `null` daily latest means in a range: `compose-weight-range`;
- per-type counts of Weight evidence no date can place: `operational-store@9` and presentation (`summary-contract@1` Decision 6).

**Scope-map change, applied after approval on 2026-11-28.** The row's inputs read "Selected-origin Weight revisions, duplicate-observation-contract result, and summary-contract inputs". Under Decisions 5–7 this unit receives every placed record and applies the policy and the duplicate rule itself. They now read: "Weight evidence placed within two local dates of the summary date, the Source Selection Policies for those dates, and summary-contract inputs." The outputs add that a tied last instant leaves no latest point (Decision 2) and that a policy combining origins leaves the day selection-unresolved for now (Decision 13). The dependencies are unchanged.
