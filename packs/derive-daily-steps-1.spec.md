# Draft acceptance pack — `derive-daily-steps@1`

**Status:** Draft for the Operator's Gate A review. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `derive-daily-steps` Governed Scope contract, version 1, in `governance/scopes/derive-daily-steps.1.json`. It is a leaf. It depends on the published `summary-contract@1` and `interpret-steps@1`. `compose-steps-range` and `refresh-summary-state` depend on it.

## What this unit does

A Steps record says "this many steps between this start and this end". Health Connect totals them with private rules: it picks between overlapping apps and splits intervals that cross midnight. ADR 0041 rules that out for the Portal. A daily total uses only intervals it can place without guessing, and says plainly what it could not use.

This unit is that calculation, for one local date. Its caller, `refresh-summary-state`, reads the day's evidence from `operational-store@6` and hands it in as plain facts. The unit:
1. finds the Source Selection Policy that covers the date, if any, and drops records from origins the policy does not admit (ADR 0026);
2. attributes each remaining record to the date when its interval lies on the date (R8);
3. gives each attributed record one `summary-contract@1` standing. A record with a current Steps revision **contributes** only when its interval lies within the date, its origin is selected, and it shares no time with another such interval. Otherwise it is **unresolved**. Records without a usable revision keep the standing their processing outcome gives them (R11);
4. reports `selection-unresolved` and `unallocatable-interval` where they apply;
5. adds the contributing counts exactly, and builds the summary through `summary_contract.build_summary`.

The result is a candidate Health Summary. Nothing is stored, merged, or split.

## What it does not do

- It does not read the store. The caller reads and pages the evidence, computes the watermark positions, and picks the target (ADR 0043).
- It does not build the header, manifest, coverage, primary state, or bytes. `summary-contract@1` does, from the facts this unit gives it.
- It does not interpret projections or compute endpoint local dates. `interpret-steps@1` and `interpret-source-projection@1` did that when they wrote each Canonical Revision.
- It does not split, apportion, or move an interval's count between dates (Decision 1).
- It does not deduplicate. Two identical intervals are an overlap, not one record (Decision 4; `duplicate-observation-contract@1` Decision 1).
- It does not apply Amendments. None exist before `operational-store@9`. When they do, the caller leaves excluded records out, as `summary-contract@1` R5 expects.
- It does not total ranges. `compose-steps-range` sums the daily bodies.
- It does not store, publish, retry, or attach publication conditions.

## Interface

The module `activity_tracker_portal.derive_daily_steps` provides frozen dataclasses, one function, one exception, and constants. It reads no clock, store, file, or network. It imports `summary_contract` and `interpret_steps`, and opens no store.

**Constants.**
- `DERIVATION_VERSION = "derive-daily-steps@1"`.
- `MEASURE = "daily-steps"` and `RECORD_TYPE = "steps"`.
- `PROCESSOR_VERSION`: `interpret_steps.PROCESSOR.processor_version`, which is `"interpret-steps@1"` (Decision 12).
- `FAILURES = ("daily-steps-input-invalid", "daily-steps-processor-unsupported", "daily-steps-evidence-unsettled", "daily-steps-total-out-of-range")`.

**Values.** They mirror the fields of `operational-store@6`'s `SummaryEvidenceItem`, `ProcessingOutcome`, and `SourceSelectionPolicyRecord`, so the caller copies one into the other field by field (Decision 9).
- `StepsRevision(outcome_id, selection_id, processor_version, policy_identity, header_bytes, body_bytes)`: one Canonical Revision, with its exact stored bytes. The byte fields are left out of `repr`.
- `StepsOutcome(outcome_id, kind, processor_version, policy_identity)`. `kind` is `"revision"`, `"unmodeled"`, `"policy-pending"`, or `"quarantine"`, as the store names them.
- `StepsEvidence(record_id, source_system_kind, origin, selection_id, selection_kind, outcome, job_failed, last_revision)`:
  - `selection_kind` is `"projection"` or `"conflict"`;
  - `outcome` is the latest outcome under the processor version for that selection, a `StepsOutcome`, or `None`;
  - `job_failed` is whether the last Processing Job for that selection failed;
  - `last_revision` is the record's highest-identity revision under the processor version, a `StepsRevision`. It places the record on dates.
- `SelectionPolicy(policy_id, measure, record_type, origins, first_date, last_date)`. `origins` is a tuple of `(source_system_kind, origin)` pairs. Each date is a `date` or `None` for an open end.

Identities are positive `int`s, never `bool`. Strings are non-empty `str`.

**Operation.**
- `derive_daily_steps(*, local_date, processor_version, evidence, policies, positions) -> summary_contract.HealthSummary`. `evidence` is any iterable of `StepsEvidence`, `policies` of `SelectionPolicy`, and `positions` of `summary_contract.DeliveryPosition`.
- `DailyStepsFailure(failure)`: its `args` are exactly `(failure,)`.

**How it uses `build_summary`.** It calls it once, with `measure="daily-steps"`, `record_type="steps"`, the date, `derivation_version=DERIVATION_VERSION`, the processor version, the applicable policy's identity or `None`, one `EvidenceEntry` per attributed record, the reported conditions, the caller's positions unchanged, and the body bytes or `None`. `build_summary` computes the primary state, coverage, `source-conflict`, `inferred-attribution`, and every digest.

**Derivation version.** `derive-daily-steps@1`, written into every summary header. Any change to attribution, standings, conditions, or the body needs a new version.

**Body, version 1.** RFC 8785 canonical JSON, present exactly when at least one record contributes (Decision 10):

```json
{"steps":8412}
```

`steps` is the exact sum of the contributing records' counts, a JSON integer in the canonical unit `count`. It has no fraction, rounding, or display formatting. There is no other key.

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `leaf`, and version 1. It depends on `summary-contract` and `interpret-steps`, each at version 1, and nothing else. Its named failures are `daily-steps-input-invalid`, an invariant refusal, and `daily-steps-processor-unsupported`, `daily-steps-evidence-unsettled`, and `daily-steps-total-out-of-range`, which are refusals. It has no observable effects, and its effects declaration is empty. It does not contradict the scope-map row.

Proposed tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_is_empty`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Pure, deterministic, and order-independent

- `derive_daily_steps` reads only its arguments. It reads no clock, store, file, network, environment, or host timezone database, writes nothing, and logs nothing.
- Any order of the same evidence and policies gives an equal summary with identical bytes, whatever the process, `TZ`, locale, or hash seed.
- It does not change its input. All dataclasses are frozen.

Proposed tests: `test_result_ignores_input_order`, `test_result_ignores_hash_seed_and_host_timezone`, `test_derive_reads_no_clock_or_io`, `test_input_is_not_mutated`, `test_values_are_frozen`.

### R3 — Constants

The constants hold exactly the values in the Interface. `PROCESSOR_VERSION` is the value `interpret_steps.PROCESSOR` publishes, and `MEASURE` and `RECORD_TYPE` are a pair listed in `summary_contract.MEASURES`.

Proposed tests: `test_constants_are_exact`.

### R4 — Input validation

Each of these is `daily-steps-input-invalid`, and nothing is returned:
- `local_date` that is not exactly a `date`; an element of the wrong type in any iterable; a bare string or mapping where an iterable is expected;
- a field outside its domain: an identity that is not a positive `int`, an empty or non-`str` string, an unknown `selection_kind` or outcome `kind`, `job_failed` that is not a `bool`, bytes that are not non-empty `bytes`;
- two evidence items with one `record_id`, or two policies with one `policy_id`;
- a policy for another measure or record type, a policy with `first_date` after `last_date`, or origins that are not a non-empty tuple of distinct pairs;
- two policies that both include the date;
- facts that contradict each other: a `conflict` selection with an outcome or a failed job; a `revision` outcome whose identity is not `last_revision`'s or whose selection is not the item's; a `last_revision` whose bytes disagree with its fields (R6).

Evidence whose last revision does not touch the date, and policies that do not include it, are ignored. So the caller may pass one read that covers several dates (Decision 9). An empty evidence input gives a `missing` summary.

Proposed tests: `test_each_field_domain_is_checked`, `test_repeated_record_or_policy_is_refused`, `test_contradictory_facts_are_refused`, `test_foreign_or_malformed_policy_is_refused`, `test_two_applicable_policies_are_refused`, `test_evidence_and_policies_off_the_date_are_ignored`, `test_empty_evidence_is_missing`.

### R5 — Supported processor version

- A `processor_version` other than `PROCESSOR_VERSION` is `daily-steps-processor-unsupported`. This version of the derivation reads only `interpret-steps@1` bodies (Decision 12).
- Every outcome and revision given must carry that same processor version, or the input is `daily-steps-input-invalid`.

Proposed tests: `test_only_interpret_steps_1_is_supported`, `test_mixed_processor_versions_are_refused`.

### R6 — Reading a Canonical Revision

The unit reads only what it needs from each revision's bytes, and checks it against the revision's fields:
- the header is a JSON object whose `record_type` is `steps`, `processor_version` and `policy_identity` equal the revision's, `body_schema` is `{"record_type": "steps", "body_version": 1}`, `record_id` and `selection_id` are the decimal text of the item's record and the revision's selection, `source_system_kind` and `origin` equal the item's, and `body_sha256` is the SHA-256 of the body bytes;
- `time` is an interval with a `start` and an `end`, each with an `instant`, an `applied_offset`, and a `local_date`. The instant is read exactly, to the nanosecond. Each `local_date` must be the date of its instant shifted by its applied offset;
- the body is exactly `{"count": n}`, with `n` an `int` from `interpret_steps.COUNT_MIN` to `COUNT_MAX`.

Any mismatch is `daily-steps-input-invalid`. The suite builds every revision through the published `interpret` with `interpret_steps.PROCESSOR`, so the bytes are real.

Proposed tests: `test_revisions_from_the_real_processor_are_read`, `test_revision_bytes_must_match_their_facts`, `test_count_is_read_exactly`.

### R7 — Source Selection

- **Policy.** The applicable policy is the one given whose dates include the date. Records whose origin it does not list are not attributed and have no entry (`summary-contract@1` R5). Its identity goes into the header; with none, the header's policy is `null`.
- **One origin, no policy.** When no policy applies and the date's records with a current revision (R11) all come from one origin, they may contribute (ADR 0026).
- **Several origins, no policy.** When no policy applies and those records come from two or more origins, every one of them is `unresolved`, and the summary reports `selection-unresolved` (Decision 3).
- **Combination.** A policy listing several origins admits all of them. Their intervals then follow the same rules as one origin's: those that share time are unresolved (R10), and the rest add up (Decision 6).
- Only records with a current revision count towards "several origins". A quarantined record from a second origin does not make the first origin's records unresolved.

Proposed tests: `test_single_origin_contributes_without_policy`, `test_several_origins_without_policy_are_unresolved`, `test_policy_excludes_other_origins`, `test_policy_combination_sums_disjoint_intervals`, `test_origin_count_ignores_records_without_revision`, `test_policy_identity_is_in_the_header`.

### R8 — Which dates a record is on

- A record is placed by its current revision when its outcome is a revision, and otherwise by `last_revision`.
- Its dates run from the start's `local_date` to the end's `local_date`, both inclusive. If an offset change puts the end's date before the start's, its dates run from the end's date to the start's.
- Intervals are half-open: the end instant is not part of the interval. So when the end falls exactly at local midnight, 00:00:00.000000000 under the end's applied offset, and the end's date is after the start's, the last date is the day before (Decision 2). An interval from 23:00 to 00:00 is on one date.
- A record is attributed to the summary's date exactly when the date is among its dates.
- Each endpoint uses its own applied offset, as `interpret-source-projection@1` wrote it. An inferred endpoint shows as `inferred-attribution`, which `build_summary` computes from the contributing entries.

Proposed tests: `test_record_is_placed_by_its_local_dates`, `test_interval_ending_at_local_midnight_stays_on_its_day`, `test_midnight_uses_the_end_offset`, `test_inferred_attribution_is_reported`.

### R9 — Intervals that cross a date boundary

- A record with a current revision whose dates span more than one date is `unresolved` on every date it touches, and the summary reports `unallocatable-interval` (ADR 0041; Decision 1).
- Its count is never split, apportioned, or attributed whole to one date, so no date's body includes any part of it.
- It is not a contributor, so it does not make an overlapping interval unresolved (R10). It still counts as an origin for R7.

Proposed tests: `test_day_crossing_interval_is_unresolved_on_every_date`, `test_day_crossing_interval_is_never_split`, `test_crossing_interval_does_not_block_overlapping_contributors`.

### R10 — Overlapping intervals

- Among records that would otherwise contribute, any record whose interval shares time with another's is `unresolved`, and the summary reports `unallocatable-interval` (Decisions 4 and 5).
- Instants compare exactly, in nanoseconds. Intervals that only touch, one ending at the instant the next starts, do not overlap.
- Two identical intervals, even from one origin with one count, both become unresolved. Neither is counted once.
- Every record in a chain of overlaps is unresolved: if A overlaps B and B overlaps C, all three are, even if A and C do not meet.

Proposed tests: `test_overlapping_intervals_are_unresolved`, `test_touching_intervals_do_not_overlap`, `test_identical_intervals_are_not_counted_once`, `test_every_record_in_an_overlap_chain_is_unresolved`.

### R11 — Standings from evidence facts

Each attributed record gets exactly one standing, by the first rule that applies (Decision 7):

| Facts | Standing | Entry fields |
|---|---|---|
| `selection_kind` is `conflict` | `in-conflict` | no outcome, version, or policy identity |
| `job_failed` is true | `failed` | the processor version only |
| no outcome, and the job did not fail | refused: `daily-steps-evidence-unsettled` (Decision 8) | — |
| outcome `quarantine` | `quarantined` | the outcome's |
| outcome `policy-pending` | `policy-pending` | the outcome's |
| outcome `unmodeled` | `unresolved` | the outcome's |
| outcome `revision` | `contributing` or `unresolved` by R7, R9, and R10 | the revision's |

The refusal applies only to records attributed to the date. Records that are excluded by the policy, or not on the date, are ignored whatever their state.

Proposed tests: `test_source_conflict_is_in_conflict`, `test_failed_job_is_failed_even_with_an_older_outcome`, `test_policy_pending_and_quarantine_keep_their_outcome`, `test_unmodeled_is_unresolved`, `test_unsettled_record_is_refused`, `test_records_without_revision_are_placed_by_last_revision`.

### R12 — State and value

- The day has a value exactly when at least one record contributes. Then the body is built, and `build_summary` gives `measured` or `partial`. Otherwise there is no body, and it gives `missing`, `failed`, `quarantined`, `policy-pending`, or `unresolved`.
- A Steps count is at least 1 (`interpret-steps@1` R4), so a day with a value always has a total of at least 1. A day with no Steps records is `missing`, never a measured 0.
- `selection-unresolved` is reported exactly when a record is unresolved by R7. `unallocatable-interval` is reported exactly when a record is unresolved by R9 or R10. No other reported condition is ever given.
- The result decodes through `summary_contract.decode_summary` to an equal summary.

Proposed tests: `test_value_exists_exactly_with_a_contributor`, `test_states_and_conditions_follow_the_rules`, `test_summary_decodes_to_an_equal_summary`.

### R13 — Body

- The body is the canonical bytes of `{"steps": n}`, where `n` is the exact integer sum of the contributing counts.
- It is present exactly when at least one record contributes.
- A sum above 2^53 − 1 cannot be written exactly under `summary-contract@1` R11, and is `daily-steps-total-out-of-range` (Decision 11).

Proposed tests: `test_body_is_the_exact_sum`, `test_body_is_canonical_and_absent_without_value`, `test_total_beyond_safe_integer_is_refused`.

### R14 — Watermark and summary-contract failures

- The caller's positions reach `build_summary` unchanged, so the header's watermark is exactly what `summary-contract@1` R9 builds from them.
- When `build_summary` refuses the positions, its `SummaryContractFailure` reaches the caller unchanged, with no `__cause__` or `__context__` added (Decision 13).

Proposed tests: `test_positions_reach_the_header_unchanged`, `test_summary_contract_failures_propagate_unchanged`.

### R15 — Health-data-free failures and representations

- Every failure of this unit is a `DailyStepsFailure` whose `args` are exactly `(failure,)`, with no `__cause__` and no `__context__`. No frame of its traceback holds an input value, a parsed revision, or a count in its locals.
- The `repr` of every value type shows identities, kinds, and flags only: no bytes, count, instant, offset, date, or origin.

Proposed tests: `test_failures_carry_only_their_name`, `test_reprs_carry_no_values_times_or_origins`.

### R16 — Scale

Some apps write a Steps record every minute, from several devices. The unit sorts once to find overlaps and is otherwise linear. The suite derives a day of 200,000 intervals, with overlaps and crossings, within a generous limit that the executable pack sets.

Proposed tests: `test_large_day_is_derived`.

## Decisions for the Operator

Each item is the drafter's recommendation for the Operator to approve or change.

1. **An interval that crosses midnight.** A walk from 23:50 to 00:10 has one step count for both days. Nothing in the record says how many steps fell on each side.
   - **Recommended:** the record is unresolved on every date it touches, with `unallocatable-interval`. Neither day counts any of its steps, and both days show `partial` (or `unresolved` if nothing else contributes). ADR 0041 names this case: Steps "become partial or unresolved for ... unallocatable day-crossing intervals".
   - Alternative: split the count in proportion to the time on each side. This is the "silent allocation" the scope-map row forbids, because steps are rarely spread evenly.
   - Alternative: give the whole count to the start date, or to the end date. Totals over a range stay right, but one day's total includes steps from another day without saying so.
   - Alternative: unresolved on the start date only. The record would then be invisible on the other date.
   - Consequences: apps that write long intervals, such as one record per sleep period or per hour, lose those intervals from both days. The days say so. Each date's coverage lists the record, so a range's summed coverage (`range-summary-contract@1`) counts it once per date it touches.

2. **An interval that ends exactly at midnight.** Many apps write hourly or 15-minute buckets. The last bucket of a day runs from 23:00 to 00:00, and its end's local date is the next day.
   - **Recommended:** intervals are half-open, so an end exactly at local midnight is not on the next day. The 23:00–00:00 bucket belongs to its own day and can contribute. Midnight is judged under the end's own applied offset, to the nanosecond.
   - Alternative: compare the start and end dates as written. Every day's last bucket then becomes unresolved on two days, so almost every day reads `partial`.
   - Consequences: none for ranges, because the interval holds no time on the next day. The store's evidence read still returns it for the next date, where this unit ignores it.

3. **Several origins on one day with no policy.** A phone and a watch both count steps. Without a policy, nobody has said which to trust.
   - **Recommended:** if the day's records with a current revision come from two or more origins and no policy covers the day, all of them are unresolved, with `selection-unresolved`. The day has no value until the Operator picks an origin or allows a combination. This is ADR 0026: "multiple overlap-capable origins or a newly encountered origin without an applicable rule leave the aggregate unresolved". It is judged per day, so other days with one origin still have values.
   - Alternative: only records whose intervals overlap across origins are unresolved, and the rest add up. The day keeps a value, but steps from two apps are summed without anyone choosing it. ADR 0026 says the Portal "will not silently sum origins".
   - Alternative: judge across all history, so any second origin ever seen makes every day unresolved. Days when only one app was installed would lose their values.
   - Alternative: also count origins of quarantined, failed, or Policy-Pending records. A second app with one broken record would then block the whole day.
   - Consequences: the day a new app starts writing Steps, that day becomes unresolved until the Operator acts. A single-origin policy prevents this in advance (`set-source-selection-policy@1` Decision 6).

4. **Overlapping intervals from selected origins.** One origin, or a permitted combination, can still write two records covering the same minutes, for example an app writing both per-minute records and a summary record.
   - **Recommended:** every record that shares any time with another would-be contributor is unresolved. Identical intervals are not counted once: `duplicate-observation-contract@1` Decision 1 kept Steps out of duplicate grouping. Touching intervals, where one ends as the next starts, do not overlap. A day-crossing record (Decision 1) never contributes, so it does not make others unresolved.
   - Alternative: count identical intervals with equal counts once. That is deduplication, which ADR 0041 and the scope-map row rule out for Steps.
   - Alternative: keep the containing or larger interval and drop the ones inside it. That is Health Connect's kind of private choice, and the opaque deduplication the row forbids.
   - Alternative: count everything. Overlapping steps are counted twice.
   - Consequences: an app that writes overlapping records makes its days `partial` or `unresolved`. The Operator sees it in the coverage and record detail. A combination of a phone and a watch will usually overlap heavily, so most of those days are partial.

5. **Which condition an overlap reports.** `summary-contract@1` has five reported conditions. None is named for overlapping Steps intervals.
   - **Recommended:** `unallocatable-interval`, the condition `summary-contract@1` reserved for Steps (its Decision 7). Overlapping steps cannot be placed on distinct time, just as crossing ones cannot be placed on one day. `selection-unresolved` stays for "several origins without a policy", which the Operator fixes by choosing a source.
   - Alternative: `selection-unresolved` for overlaps between origins, and `unallocatable-interval` for overlaps within one origin. Two names for one rule.
   - Alternative: no condition for overlaps. The standing still makes the day partial or unresolved, but a day with no value would show no reason at all.
   - Alternative: ask for a `summary-contract@2` that adds an `interval-overlap` condition first. Clearest, but this unit would wait for another contract version.
   - Consequences: under the recommendation, a reader cannot tell from the conditions alone whether a day has a crossing interval, an overlap, or both. Record detail shows which records are unresolved.

6. **Combining origins for Steps.** ADR 0041 says "Steps totals use one selected origin". `set-source-selection-policy@1` Decision 6, which the Operator approved, allows a combination for every measure, with "overlapping Steps become partial or unresolved".
   - **Recommended:** follow the published `set-source-selection-policy@1`. A combination admits its origins; their intervals that share no time add up, and overlapping ones are unresolved (R10).
   - Alternative: treat a combination as unresolved for Steps, so a Steps total always comes from one origin. That follows ADR 0041's wording, but makes the approved combination policy useless for Steps.
   - Consequences: a phone-and-watch combination counts the phone's steps while the watch was off, and the watch's while the phone was away, but never both at once.

7. **Turning store facts into standings.** The store returns facts, not standings (`operational-store@6` Decision 11). All four derive units must make the same mapping, so ranges count alike.
   - **Recommended:** the table in R11. A Source Conflict is `in-conflict`. A failed last job is `failed`, even if an older outcome exists, because the latest processing attempt failed and the older outcome may be out of date. Quarantine and Policy-Pending keep their outcome. An `unmodeled` outcome means a projection schema version that `interpret-steps@1` does not support. It is `unresolved`: the record is valid, but this derivation cannot use it until a newer processor reads it.
   - Alternative for a failed job: use the older outcome if one exists. The day may then count a revision under a superseded policy.
   - Alternative for `unmodeled`: `quarantined`, which wrongly says the data is unsafe; or leave the record out, which hides it.
   - Consequences: `summary-contract@1` R5 describes `unresolved` as having a revision the derivation cannot use; an `unmodeled` record has an outcome but no revision. Its entry is still valid there. The sibling derive units should adopt the same table; the parent should confirm before their Gate A.

8. **A record still being processed.** The latest selection has no outcome yet, and its job has not failed. Its new evidence is beyond the watermark (`operational-store@6` R66), and a newer refresh request will follow when processing finishes (Decision 5 there).
   - **Recommended:** refuse with `daily-steps-evidence-unsettled`. No candidate claims anything about the record. `refresh-summary-state` decides whether to wait, retry, or fail; the store already reruns a failed job when newer evidence arrives (`operational-store@6` R63).
   - Alternative: place it by its last revision and treat that revision as current. That counts a projection the source has since replaced.
   - Alternative: leave the record out. The day could read `measured` while one of its records is pending.
   - Consequences: during a processing backlog, refreshes of affected days fail until processing catches up. The prior candidate is untouched.

9. **What the caller hands in.**
   - **Recommended:** this unit's own frozen dataclasses, one field for each field of the store's evidence read, including each revision's exact header and body bytes. This unit reads the bytes it needs (R6). Evidence and policies that do not touch the date are ignored, so one read can feed several dates. The caller must pass every page of the read; this unit cannot tell when a record is missing.
   - Alternative: accept the store's `SummaryEvidenceItem` directly. Simpler for the caller, but this unit would depend on `operational-store`, which its row does not list.
   - Alternative: the caller decodes each revision into start, end, offsets, and count. The Steps body and header layout would then be read in `refresh-summary-state`, which should know nothing about Steps.
   - Alternative: refuse evidence that does not touch the date. Stricter, but the caller would have to split each read by date first.

10. **What the body holds.** `compose-steps-range` needs one number per day: the safe known steps (ADR 0041).
    - **Recommended:** `{"steps": n}`, the exact integer sum of contributing counts. Counts of each standing are already in the header's coverage.
    - Alternative: also count unresolved records by cause (crossing, overlap, origins). Easier to explain a partial day, but only days with a value have a body, so an `unresolved` day would still have no breakdown.
    - Alternative: list every contributing interval with its start, end, and count. Fully inspectable without the store, but hundreds of entries a day, copying data the Canonical Revisions already hold.
    - Alternative: also give the steps in unresolved intervals. A range could then add them by mistake, and a crossing interval would appear on two days.

11. **A total too large to write exactly.** `summary-contract@1` R11 allows only numbers that are exact in binary64, so integers up to 2^53 − 1 (about 9 quadrillion).
    - **Recommended:** refuse with `daily-steps-total-out-of-range`. A real day cannot reach it: each record holds at most 1,000,000 steps, so it needs billions of records in one day.
    - Alternative: write the total as decimal text. Always exact, but `compose-steps-range` must parse text for a case that cannot happen.

12. **Which processor versions this version reads.**
    - **Recommended:** `interpret-steps@1` only. A new Steps processor version means a new body version, so a new version of this unit must read it. Until then the caller gets `daily-steps-processor-unsupported`.
    - Alternative: read any processor version whose body has a `count`. A changed body meaning would pass unnoticed.

13. **Failures from `build_summary`.** Only the caller's watermark positions can make `build_summary` refuse a correct derivation.
    - **Recommended:** let `summary-contract@1`'s failure reach the caller unchanged. It already carries only its name.
    - Alternative: re-raise it as `daily-steps-input-invalid`. One failure type for the caller, but the name no longer says which contract refused.

14. **The scope-map row's states.** The row says "Candidate measured, partial, or unresolved daily Health Summary". `summary-contract@1`'s rule can also give `missing`, `failed`, `quarantined`, and `policy-pending`.
    - **Recommended:** the unit returns whatever state that rule gives, and the drafter rewords the row after approval (see "Proposed scope-map change").
    - Alternative: keep the row as written and treat the other states as covered by "Candidate ... Health Summary". The row then undersells what the unit returns.

## Proposed scope-map change

In the `derive-daily-steps` row, replace the outputs cell with:

> Candidate daily Health Summary in any summary-contract primary state, listing every attributed record's standing; only selected, single-day, non-overlapping intervals contribute to its exact Steps total, while day-crossing, overlapping, and unselected-origin intervals are unresolved rather than split, deduplicated, or summed.

The inputs cell may also say "Selected-origin Steps revisions, Source Selection Policies, and summary-contract inputs." The dependencies are unchanged.

## Ground rules

- **Data.** Python only, standard library plus the published `summary_contract`, `interpret_steps`, and `interpret_source_projection`. All identities, origins, instants, counts, and dates are synthetic. No store is opened.
- **Revisions.** Every revision the suite uses is built through the published `interpret` with `interpret_steps.PROCESSOR`, from hand-built Steps projections, with synthetic Fallback Timezone Policies where offsets are absent. Tests that need bad bytes change real bytes.
- **Model.** The suite has its own short reference model of R7–R13 and compares every summary's bytes with it, including on generated days with many origins, crossings, and overlaps.
- **Markers.** Distinctive counts and origin names show that no failure or `repr` carries them.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - the published code, contracts, and packs of `summary-contract@1`, `interpret-steps@1`, and `interpret-source-projection@1`, which their own bindings freeze;
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_derive_daily_steps_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_derive_daily_steps_1.py`: 55 tests, one per proposed name in R1–R16, grouped by requirement;
- the runner `tests/acceptance/run_derive_daily_steps_1.sh`, which runs only this suite;
- no fixture files;
- the Interface stub `src/activity_tracker_portal/derive_daily_steps.py`:
  - the real constants, with `PROCESSOR_VERSION` read from `interpret_steps.PROCESSOR`;
  - the real frozen dataclasses `StepsRevision`, `StepsOutcome`, `StepsEvidence`, and `SelectionPolicy`, with the R15 representations, and the real `DailyStepsFailure`;
  - `derive_daily_steps`, raising `NotImplementedError("derive-daily-steps@1")`.

**RED, against the stub.**
- 6 tests pass, because they read only the contract, the effects declaration, the scope map, and the constants, or build the dataclasses directly: the three R1 tests, `test_constants_are_exact`, `test_values_are_frozen`, and `test_reprs_carry_no_values_times_or_origins`.
- The other 49 fail. Every failure is the stub's `NotImplementedError`, including the refusal tests, which expect a `DailyStepsFailure`.
- `tests/unit`, `tests/governance`, and the bound runners of `summary-contract@1` and `interpret-steps@1` still pass.

**Purity test.** As in `summary-contract@1` R2, with its Gate B lessons: a subprocess with audit hooks and wrapped `stat`, `lstat`, `fstat`, and `access`; file-system activity allowed only while the import system's import routine is on the stack, with no path exemption and no warm-up; Python-level clock guards; and no environment read, log record, or stderr write. Importing the unit may import `operational_store` through `summary_contract` (its Decision 16), but no store is opened.

**Failure hygiene.** As in `summary-contract@1` R14 and `duplicate-observation-contract@1` R12: each failure is raised outside any `except` block, so it has no `__context__`. The test walks every traceback frame and checks that no local holds a marker count, origin, instant text, or input bytes.

The implementer reviews the pack read-only for tests that a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.

## Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read cannot be intercepted;
- the module opens no store, and reads revision bytes only as R6 describes;
- the overlap search sorts once and is otherwise linear.

Flags for other units and the parent:
- **Records the store cannot place.** `operational-store@6`'s evidence read returns a record only when its start date is on or before the range's last date and its end date on or after its first. With experienced offsets, a westward jump across the date line can give an end date before the start date. Such a record then appears in no daily summary at all. This unit treats one it is given as crossing every date between the two. Whether the store or `refresh-summary-state` should surface it belongs to them.
- **Standings table.** Decision 7 should be the same in `derive-heart-rate-summary`, `derive-sleep-summary`, and `derive-weight-series`.
- **Unsettled evidence.** Decision 8 assumes `refresh-summary-state` handles `daily-steps-evidence-unsettled` without making the summary look failed for long. Its pack should say how.
- **Coverage across ranges.** A crossing record is listed on each date it touches, so summed range coverage counts it more than once (Decision 1).
- **No measured zero.** Steps never produces a measured 0 (R12). Presentation should not expect one.

Left to other units:
- reading and paging evidence, the watermark positions, the target, Amendment exclusions, storing, and publishing: `refresh-summary-state` and the store;
- range totals: `compose-steps-range`;
- after approval, the scope-map row wording (Decision 14).
