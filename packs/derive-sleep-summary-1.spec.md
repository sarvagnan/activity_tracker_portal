# Draft acceptance pack — `derive-sleep-summary@1`

**Status:** Draft approved by the Operator on 2026-11-28, including the decisions below as recommended except where noted; the executable pack adds the refinements its tests pin down. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `derive-sleep-summary` Governed Scope contract, version 1, in `governance/scopes/derive-sleep-summary.1.json`. It is a leaf. It depends on the published `summary-contract@1` and `interpret-sleep-session@1`. `compose-sleep-range` and `refresh-summary-state` depend on it.

## What this unit does

It turns the Sleep Sessions of one wake date into one candidate Health Summary. ADR 0041 sets the rules:
- a Sleep Session is indivisible and belongs to its wake date: the local date of its end, from the end's offset or a Fallback Timezone Policy;
- same-class stage overlaps, inside one session or across sessions, are unioned;
- time no stage covers stays unclassified;
- differently classified overlaps are unresolved;
- every session stays inspectable, and time is never counted twice.

This unit is those rules, as one pure function. `refresh-summary-state` reads the evidence from the store, hands it in, and stores what comes back (ADR 0043). The function:
1. places every Source Record on the wake date of its revision (R6);
2. applies that date's Source Selection Policy (R7);
3. gives every record placed on the date a `summary-contract@1` standing (R8–R11);
4. computes the day's exact durations from the contributing sessions (R9, R13);
5. builds the summary with `summary_contract.build_summary` (R12).

A day with no session ending on it is `missing`, never zero.

## What it does not do

- It reads no store, clock, or file. Choosing the evidence, the delivery positions, and the policy horizon is `refresh-summary-state`'s and `operational-store@6`'s.
- It does not decide which dates a change affects or request refreshes (Residuals).
- It does not define the header, manifest, primary-state rule, coverage, condition names, watermark, or encoding. `summary-contract@1` does. This unit adds no state or condition name.
- It does not interpret projections, check stage validity, or attribute local dates to instants. `interpret-sleep-session@1` and `interpret-source-projection@1` did that before the revision was stored.
- It does not use `duplicate-observation-contract`. Sessions follow their own overlap rule (ADR 0041).
- It does not compose ranges, render anything, or compute a sleep score, target, or medical judgment.

## Interface

The module `activity_tracker_portal.derive_sleep_summary` provides frozen dataclasses, two functions, one exception, and constants. It reads no clock, store, file, or network, and does not import `operational_store` itself.

**Constants.**
- `DERIVATION_VERSION = "derive-sleep-summary@1"`.
- `MEASURE = "sleep-summary"` and `RECORD_TYPE = "sleep-session"`, a pair in `summary_contract.MEASURES`.
- `SUPPORTED_PROCESSOR_VERSIONS = ("interpret-sleep-session@1",)` (Decision 14).
- `ASLEEP_CODES = (2, 4, 5, 6)`: sleeping, light, deep, REM.
- `AWAKE_CODES = (1, 3, 7)`: awake, out of bed, awake in bed.
- `UNCLASSIFIED_CODES = (0,)`: unknown (Decision 7).
- `WINDOW_DAYS = 2`: the evidence window reaches this many dates beyond the dates the day's sessions span (R5).
- `FAILURES = ("sleep-summary-input-invalid", "sleep-summary-processor-unsupported", "sleep-summary-evidence-pending", "sleep-summary-invariant-violated")`.

**Values.** These mirror what `operational-store@6`'s `summary_evidence` read returns, so `refresh-summary-state` copies fields one to one (Decision 10).
- `SleepOutcome(outcome_id, kind, processor_version, policy_identity, header_bytes, body_bytes)`:
  - `outcome_id`: a positive `int`;
  - `kind`: `"revision"`, `"unmodeled"`, `"policy-pending"`, or `"quarantine"`, as the store names outcome kinds;
  - `processor_version` and `policy_identity`: non-empty strings, copied from the outcome;
  - `header_bytes` and `body_bytes`: the stored Canonical Revision's exact bytes when `kind` is `"revision"`, and otherwise `None`. Both have `repr=False`.
- `SleepEvidence(record_id, source_system_kind, origin, selection_id, selection_kind, outcome, job_failed, last_revision)`:
  - `record_id` and `selection_id`: positive `int`s;
  - `source_system_kind` and `origin`: non-empty strings. Both have `repr=False`;
  - `selection_kind`: `"projection"` or `"conflict"`;
  - `outcome`: the latest outcome under the processor version for that selection, or `None`;
  - `job_failed`: whether the last job under the version for that selection failed;
  - `last_revision`: a `SleepOutcome` of kind `"revision"`, the record's last Canonical Revision under the version.
- `SelectionPolicy(policy_id, origins, first_date, last_date)`:
  - `policy_id`: a positive `int`;
  - `origins`: a non-empty tuple of distinct `(source_system_kind, origin)` string pairs, with `repr=False`;
  - `first_date` and `last_date`: inclusive `date`s, or `None` for an open end.

**Operations.** All four derive units share this call shape (reconciled across the four derive units at Gate A).
- `derive_sleep_summary(*, local_date, processor_version, evidence, policies, positions) -> summary_contract.HealthSummary`. `evidence` is any iterable of `SleepEvidence`, `policies` any iterable of `SelectionPolicy`, and `positions` any iterable of `summary_contract.DeliveryPosition`.
- `evidence_window(*, local_date, evidence) -> tuple[date, date]`: the inclusive first and last local dates whose evidence and policies the caller must pass for `local_date` (R5). It replaces the draft's `evidence_range` and the `evidence_first_date` and `evidence_last_date` arguments.
- `SleepSummaryFailure(failure)`: its `args` are exactly `(failure,)`, and it keeps the name as `failure`.

**How it uses `build_summary`.** It builds its result with one call to `summary_contract.build_summary`, with:
- `measure="sleep-summary"`, `record_type="sleep-session"`, `local_date`, `derivation_version=DERIVATION_VERSION`, and the `processor_version` argument;
- `source_selection_policy`: the identity of the policy whose dates contain `local_date`, or `None`;
- `evidence`: one `EvidenceEntry` per record placed on the date and admitted by the policy (R8);
- `reported_conditions`: the conditions of R10, R11, and R7 that apply;
- `positions`: the argument, unchanged;
- `body`: the R13 bytes when at least one session contributes, and otherwise `None`.

The `HealthSummary` it returns is the result. `summary-contract@1` computes the primary state, coverage, `source-conflict`, `inferred-attribution`, fallback identities, digests, and bytes.

**The body (Decision 11).** RFC 8785 canonical JSON, present only when a session contributes. Keys are shown in reading order here; the bytes sort them as RFC 8785 requires.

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

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `leaf`, and version 1. It depends on `summary-contract` and `interpret-sleep-session`, each at version 1, and nothing else. Its named failures are `sleep-summary-input-invalid`, an invariant refusal for faults in the caller's input; `sleep-summary-processor-unsupported`, a refusal; `sleep-summary-evidence-pending`, retryable; and `sleep-summary-invariant-violated`, an invariant refusal for a defect in this unit (Decision 13). Its inputs are named, in call order, `local_date`, `processor_version`, `sleep_evidence`, `source_selection_policies`, and `watermark_positions`, as in the other three derive units. It has no observable effects, and its effects declaration is empty. It does not contradict the scope-map row.

Proposed tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_is_empty`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Pure, deterministic, order-independent

- Both operations read only their arguments. They read no clock, store, file, network, environment, or timezone database, write nothing, and log nothing.
- Any permutation of `evidence` or `policies` gives a summary with identical bytes, whatever the process, `TZ`, locale, or hash seed.
- They do not change their input. All dataclasses are frozen.

Proposed tests: `test_result_ignores_input_order`, `test_same_input_gives_identical_bytes`, `test_result_ignores_host_timezone_locale_and_hash_seed`, `test_derivation_reads_no_clock_or_io`, `test_input_is_not_mutated`, `test_values_are_frozen`.

### R3 — Constants

- The constants hold exactly the values in the Interface, in that order.
- The three code tuples are disjoint, and together they are exactly the codes `interpret-sleep-session@1` declares, 0 to 7.

Proposed tests: `test_constants_are_exact`, `test_stage_classes_cover_every_declared_code`.

### R4 — Input validation

A `processor_version` not in `SUPPORTED_PROCESSOR_VERSIONS` is `sleep-summary-processor-unsupported`, a refusal (reconciled across the four derive units at Gate A; Decision 14).

Each of these is `sleep-summary-input-invalid`, and nothing is returned:
- an argument of the wrong kind: `local_date` that is not a `date` or is a `datetime`; an element that is not a `SleepEvidence`, `SelectionPolicy`, or `DeliveryPosition`; a bare value where an iterable is expected;
- a field outside its Interface domain, including a `bool` identity;
- an outcome or last revision under a processor version other than the argument;
- an outcome whose bytes do not match its kind, or a `last_revision` that is not a revision;
- revision bytes this unit cannot read as an `interpret-sleep-session@1` Canonical Revision of that record: not strict canonical JSON, another record type or record identity, not an interval, a body whose digest differs from the header's `body_sha256`, or a body that is not the Interface's body version 1;
- two items with the same `record_id`;
- two policies whose dates share a day;
- positions that `summary-contract@1` R9 refuses (R15).

Proposed tests: `test_each_field_domain_is_checked`, `test_repeated_record_is_refused`, `test_revision_bytes_are_checked`, `test_processor_version_must_be_supported_and_consistent`, `test_overlapping_live_policies_are_refused`, `test_non_evidence_is_refused`, `test_refused_positions_are_input_invalid`.

### R5 — Evidence window

A session that overlaps one of the day's sessions can be placed up to two dates away, because two offsets can be up to 36 hours apart. So the caller must supply more than the day itself (Decision 9). The window is published through `evidence_window` and `WINDOW_DAYS`, named alike in all four derive units (reconciled across the four derive units at Gate A).
- `evidence_window(*, local_date, evidence)` looks at the records placed on `local_date` (R6). Let `a` be the earliest start local date of their placing revisions, or `local_date` when there are none or when `local_date` is earlier. It returns `(a − WINDOW_DAYS, local_date + WINDOW_DAYS)`, clamped to 0001-01-01 and 9999-12-31. Its arguments are checked as R4 checks them.
- Every record placed on `local_date` has a session span that meets `local_date` itself. So the caller reads the evidence for `local_date`, calls `evidence_window` with that read, and, when the window is wider, reads the window. A second call with the wider read gives the same window.
  - The store's day read matches a revision's start and end local dates as given, without reordering them. It can miss a record whose start local date follows its end local date. Such a record cannot move the window's earliest start, and the window's read returns it (clarified at Gate B).
- The caller then passes every record the store's summary-evidence read returns for the window, and every live policy that meets it. It may pass a wider read. `derive_sleep_summary` cannot tell when a record is missing, so this is `refresh-summary-state`'s to get right (Residuals).

Proposed tests: `test_evidence_window_covers_two_dates_around_the_days_sessions`, `test_evidence_window_is_clamped_at_the_calendar_edges`, `test_evidence_window_is_stable_under_a_wider_read`.

### R6 — Wake-date attribution

- A record's **placing revision** is its outcome's revision when the outcome is a Canonical Revision, and otherwise its `last_revision` (Decision 2).
- A record is placed on the `local_date` of its placing revision's end endpoint (`time.end.local_date`). That date came from the end's own offset, or from a Fallback Timezone Policy, when `interpret-source-projection@1` built the revision. This unit does not recompute it.
- A session is never split. A session from 22:00 to 06:30 belongs wholly to the date of 06:30, and its evening time counts there.
- Records placed on other dates have no entry, and add nothing to the body. They matter only through R11.
- `inferred-attribution` follows the revision's policy identity, which `summary-contract@1` computes. A session whose start was inferred but whose end was experienced is still flagged (Decision 1).

Proposed tests: `test_session_belongs_to_its_end_local_date`, `test_session_crossing_midnight_is_not_split`, `test_inferred_end_date_uses_the_fallback_policy_date`, `test_inferred_attribution_follows_the_revision_policy_identity`, `test_record_without_a_revision_is_placed_by_its_last_revision`, `test_sessions_of_other_dates_do_not_contribute`.

### R7 — Source Selection

- The **policy of a date** is the given policy whose inclusive dates contain it. At most one exists (R4).
- A record placed on a date whose policy does not list its `(source_system_kind, origin)` is excluded. It has no entry and takes no part in R10 or R11 (`summary-contract@1` R5).
- A policy that lists several origins is an explicit combination (ADR 0026). Their sessions are treated as one set under R10. Unlike Heart Rate and Weight, Sleep keeps combination policies (Operator, 2026-11-28).
- A record has a **usable current revision** when its latest selection is a projection, its latest outcome is a Canonical Revision, and its last Processing Job did not fail. Such a record placed on `local_date` is one of the day's **eligible sessions** (R8).
- Without a policy for `local_date`, the day's eligible sessions from two or more origins are all `unresolved`, with `selection-unresolved` (Decision 6). From one origin, they may contribute. Only the origins of eligible sessions count (reconciled across the four derive units at Gate A): a quarantined, failed, Policy-Pending, Unmodeled, or in-conflict record from a second origin does not make the day's sessions unresolved.
- The header names the policy of `local_date`, or `null`.

Proposed tests: `test_single_origin_contributes_without_a_policy`, `test_several_origins_without_a_policy_are_unresolved`, `test_policy_excludes_unlisted_origins`, `test_policy_combination_admits_listed_origins`, `test_origin_count_ignores_records_without_a_usable_revision`, `test_policy_is_chosen_by_the_wake_date`, `test_header_names_the_applied_policy`.

### R8 — Standings from the evidence facts

Each admitted record placed on `local_date` gets exactly one standing, by the first rule that applies (reconciled across the four derive units at Gate A):
1. Its latest selection is a Source Conflict: `in-conflict`, with no outcome identity, processor version, or policy identity.
2. Its last Processing Job failed: `failed`, with the processor version only, even when an older outcome exists (Decision 4).
3. Its latest outcome is a Quarantine: `quarantined`; a Policy-Pending: `policy-pending`; an Unmodeled: `unresolved` (Operator, 2026-11-28; Decision 5). Each carries the outcome's identity, processor version, and policy identity.
4. Its latest outcome is a Canonical Revision: `contributing`, or `unresolved` by this unit's rules, with the revision's identity, processor version, and policy identity. Here the rules are R7, R10, and R11, and the session is **eligible**.

**Pending evidence** (reconciled across the four derive units at Gate A). A record whose latest selection is a projection, with no outcome and no failed job, is still being processed and gets no standing. The derivation raises `sleep-summary-evidence-pending`, whose contract outcome is `retryable`, and returns nothing: `refresh-summary-state` retries rather than treating it as a defect (Decision 3). For Sleep this applies to the admitted records placed on `local_date`, and also to a record placed on another date, and admitted by that date's policy, whose `last_revision` overlaps an eligible session of `local_date`, because its outcome could change R11.

Proposed tests: `test_source_conflict_is_in_conflict`, `test_failed_job_is_failed_even_with_an_outcome`, `test_policy_pending_and_quarantine_keep_their_standing`, `test_unsettled_record_is_evidence_pending`, `test_unmodeled_outcome_is_unresolved`, `test_entries_carry_the_outcome_facts`.

### R9 — Stage classes

- Codes in `ASLEEP_CODES` are the **asleep** class. Codes in `AWAKE_CODES` are the **awake or out-of-bed** class (Decision 7).
- Code 0, unknown, has no class. Time it covers is unclassified, like time no stage covers.
- Intervals are half-open, from start to end, at exact nanoseconds. Stages and sessions that only touch do not overlap.
- A session with no stages is entirely unclassified time.

Proposed tests: `test_asleep_and_awake_codes_are_classified`, `test_unknown_stage_and_gaps_are_unclassified`, `test_session_without_stages_is_all_unclassified`.

### R10 — Overlaps on one wake date

Consider the eligible sessions of `local_date` that the policy admits, together.
- **Same class.** Where stages of one class overlap, inside one session or across sessions, the time is counted once. Nothing becomes unresolved.
- **Different classes.** An eligible session is `unresolved` when one of its asleep stages overlaps an awake or out-of-bed stage, of the same session or of another of these sessions, or the reverse. Every session involved becomes unresolved, whole, and the day reports `classification-conflict` (Decision 8). No class is chosen.
- **Unclassified time never conflicts.** A code-0 stage or a gap overlapping a classified stage is not a conflict. The classified stage gives that time its class.

Proposed tests: `test_same_class_internal_overlap_is_unioned`, `test_same_class_cross_session_overlap_is_unioned`, `test_different_class_overlap_makes_every_involved_session_unresolved`, `test_unclassified_time_never_conflicts`, `test_touching_intervals_do_not_overlap`.

### R11 — Overlaps across wake dates

An eligible session of `local_date` that overlaps an eligible session of another wake date is `unresolved`, and the day reports `unallocatable-interval` (Decision 9).
- Here "eligible" means: a Canonical Revision outcome, no Source Conflict, no failed job, and an origin the policy of its own wake date admits, or no policy there. Being unresolved under R7 or R10 does not stop a session from being eligible here.
- The rule is symmetric, so the other date reaches the same answer. The overlapped time contributes to neither date, and a range never counts it twice.
- A session whose class also differs reports `classification-conflict` as well.

Proposed tests: `test_overlap_across_wake_dates_is_unresolved_on_both_dates`, `test_ineligible_neighbour_does_not_affect_the_day`, `test_cross_date_overlap_never_double_counts_in_a_range`.

### R12 — Primary state and the summary

- "Has a value" means at least one session contributes. A contributing session always has a positive duration, because `interpret-sleep-session@1` quarantines empty sessions.
- So, through `summary-contract@1` R4: no record placed on the date is `missing`; only contributing sessions is `measured`; contributing and other standings is `partial`; no contributing session takes the first of `failed`, `quarantined`, `policy-pending`, `unresolved` by its counts.
- Reported conditions are exactly those R7, R10, and R11 found, each once. An Unmodeled record is `unresolved` with no reported condition. `source-conflict` and `inferred-attribution` are left to `summary-contract@1`.
- `positions` pass to `build_summary` unchanged. The summary decodes with `summary_contract.decode_summary` to an equal value.

Proposed tests: `test_no_session_is_missing`, `test_only_contributors_is_measured`, `test_contributor_and_non_contributor_is_partial`, `test_no_contributor_takes_the_no_value_state`, `test_reported_conditions_are_exact`, `test_summary_decodes_with_summary_contract`, `test_positions_pass_through`.

### R13 — The body

The body is the RFC 8785 bytes of the Interface layout, and passes `summary-contract@1` R11.
- `sessions` lists the contributing sessions only, ordered by start instant, then end instant, then record identity, as numbers. Each has its `record_id` as a decimal string and its revision header's exact `start_time` and `end_time` text. Unresolved and other records are in the manifest, not the body.
- Every duration is a whole number of nanoseconds, written as a decimal string with no sign and no leading zero (Decision 11). Counts are JSON integers.
- For a set of sessions (one session, or all contributing sessions for `totals`), let C(t) be the set of stage codes covering instant t:
  - `covered_ns`: the length of the union of the sessions; for one session, `duration_ns`, its end minus its start;
  - `unstaged_ns`: covered time where C(t) is empty;
  - `stage_ns`: for each code, the time where C(t) is exactly that code. Codes with no such time are omitted;
  - `mixed_stage_ns`: the time where C(t) has two or more codes (Decision 12);
  - `asleep_ns`: the time where C(t) has an asleep code; `awake_ns`: an awake code; `unclassified_ns`: neither.
- These hold exactly: `asleep_ns + awake_ns + unclassified_ns` and `unstaged_ns + mixed_stage_ns + Σ stage_ns` each equal the covered time.
- In `totals`: `session_count` is the number of contributing sessions; `overlapping_session_count` the number that overlap another contributing session; `overlap_ns` is the sum of their durations minus `covered_ns`.
- Nothing is rounded, scaled, or converted to minutes. Any length is exact, including a session of more than 2^53 nanoseconds.

Proposed tests: `test_body_bytes_match_the_model`, `test_body_lists_only_contributing_sessions_in_order`, `test_durations_are_exact_nanoseconds`, `test_per_session_figures_partition_the_session`, `test_day_totals_partition_the_covered_time`, `test_stage_breakdown_separates_mixed_and_unstaged_time`, `test_long_sessions_stay_exact`.

### R14 — Scale

A session has no stage-count limit (`interpret-sleep-session@1` R6). The derivation sorts stage boundaries once and is otherwise linear. The suite derives a day of 200 sessions holding 100,000 stages in total, with overlaps, within a generous limit that the executable pack sets.

Proposed tests: `test_large_day_is_derived`.

### R15 — Health-data-free failures and representations

- Every failure is a `SleepSummaryFailure` whose `args` are exactly `(failure,)`, with no `__cause__` and no `__context__`. No frame of its traceback after the caller's own holds an input object, and its locals carry no marker.
- **Upstream failures** (reconciled across the four derive units at Gate A; Decision 13). No `SummaryContractFailure` reaches the caller. The derivation checks the caller's positions as `summary-contract@1` R9 requires before it derives anything, for example by building the date's `missing` summary from them, and a refusal of them, like any other fault in the caller's input, is `sleep-summary-input-invalid`. A refusal raised by `summary_contract` after that check comes from values this unit built, so it is a defect in the unit and is `sleep-summary-invariant-violated`. Either is raised from a frame that holds no input, with no `__cause__` or `__context__`.
- The suite provokes the second by replacing `summary_contract.build_summary` with a refusing stand-in for one call, so the unit calls it through its module.
- The `repr` of every value type shows identities, kinds, and flags only: no bytes, instant, date, origin, or source-system kind.

Proposed tests: `test_failures_carry_only_their_name`, `test_reprs_carry_no_times_values_or_origins`, `test_upstream_defect_is_invariant_violated`.

## Decisions for the Operator

Each item is a recommendation for the Operator to approve or change.

1. **The wake date is the revision's end local date, as already attributed.**
   - **Recommended:** use `time.end.local_date` from the Canonical Revision header. It came from the end's own offset or, without one, from a Fallback Timezone Policy (ADR 0025, 0041). `inferred-attribution` is then whatever `summary-contract@1` computes from the revision's policy identity.
   - Consequence: `interpret-source-projection@1` makes a session Policy-Pending when either end lacks an offset and a policy, and records a policy identity when either end was inferred (its Decision 4, which the Operator chose for every type). So a session whose end was experienced but whose start was inferred is flagged `inferred-attribution`, although its wake date is not inferred. The flag is cautious, not wrong.
   - Alternative: recompute the date from the end offset in this unit. That needs a second date rule here, and `summary-contract@1` would still compute the flag from the identity.
   - Alternative: attribute by start date, or split at midnight. Both contradict ADR 0041.

2. **Records without a current revision are placed by their last revision.** A Policy-Pending, quarantined, failed, or in-conflict record has no current revision. `summary-contract@1` Decision 6 lets a derive unit place one "by the record's last revision". The store's evidence read already places records that way.
   - **Recommended:** place it on its last revision's wake date, with its standing. The day then shows it as `partial` or with no value, rather than looking clean.
   - Alternative: leave these records out of daily summaries. They would be counted per record type in `operational-store@9`. A day could then read `measured` while one of its sessions is quarantined.
   - Consequence of the recommendation: if a record's times changed in the projection that failed, it shows on its old date until it is processed again.

3. **A record whose processing has not finished stops the derivation.** The evidence read can return a record whose latest selection has no outcome yet and no failed job.
   - **Recommended:** raise `sleep-summary-evidence-pending`, which is retryable. The refresh runs again once processing ends, and the store's evidence change requests that run anyway.
   - Alternative: leave the record out. The candidate would silently miss a session.
   - Alternative: use its last revision. That presents superseded evidence as current.
   - Alternative: count it as `failed`. Nothing has failed.

4. **A failed latest job makes the record `failed`, even when an older outcome exists.** After a policy change, reprocessing can fail while an earlier outcome remains.
   - **Recommended:** `failed`. The Portal could not produce the current interpretation, so the older one is not used.
   - Alternative: use the older outcome. The day could read `measured` from a superseded interpretation.

5. **An Unmodeled outcome.** A Sleep Session projection of a schema version the processor does not support becomes Unmodeled (`interpret-source-projection@1` R6). `summary-contract@1` has no standing for it.
   - **Settled (Operator, 2026-11-28):** the record is `unresolved`, with the outcome's identity, processor version, and policy identity, and no reported condition, as in all four derive units. It is valid, but this derivation cannot use it until a newer processor reads it, and the day reads `partial` or has no value rather than failing to refresh. `sleep-summary-evidence-unmodeled` is withdrawn.
   - The draft's recommendation, not adopted: raise `sleep-summary-evidence-unmodeled`, a refusal. The refresh would fail visibly, the prior view would stay with `refresh-failed`, and a new processor version would fix it.
   - Alternative: count it as `quarantined`. The day stays usable, but the manifest calls the record quarantined when it is not.
   - Alternative: add an `unmodeled` standing in a `summary-contract@2` before this unit freezes. That is the cleanest, but adds a version first.
   - Alternative: leave the record out. It silently disappears from the day.
   - Consequences: `summary-contract@1` R5's wording for `unresolved` ("It has a revision, but ...") does not list this case. That is a residual for a later `summary-contract` version (Residuals).

6. **Several origins without a policy make every session of the day unresolved.** ADR 0026: "multiple overlap-capable origins … leave the aggregate unresolved until the Operator selects one or explicitly permits a combination."
   - **Recommended:** without a policy for the date, if the day's eligible sessions come from two or more origins, all are `unresolved`, with `selection-unresolved`. Origins are counted among the day's eligible sessions only, not the type's whole history.
   - Alternative: only sessions that overlap a session from another origin are unresolved. A phone nap and a watch night would then both contribute without a policy. That is less cautious than ADR 0026 reads.
   - Consequence: a second sleep app makes days unresolved until the Operator sets a policy, as for Steps.
   - Counting only the origins of eligible sessions, which have a usable current revision, is the rule all four derive units share (reconciled across the four derive units at Gate A). The Operator kept combination policies for Sleep on 2026-11-28, while Heart Rate and Weight accept only single-origin policies for now; a device-priority setting is planned (bead activity_tracker_portal-5vh).

7. **Stage classes.** ADR 0041 talks of "same-class" and "differently classified" stages, and of known asleep, awake or out-of-bed, and unclassified durations.
   - **Recommended:** two classes. Asleep: sleeping, light, deep, REM (2, 4, 5, 6). Awake or out-of-bed: awake, out of bed, awake in bed (1, 3, 7). Unknown (0) has no class: its time is unclassified and never conflicts.
   - Alternative: each stage code is its own class. Light overlapping deep, or awake overlapping awake-in-bed, would then be unresolved, so two devices that agree the Operator slept would conflict.
   - Alternative: out of bed as a third class. It would conflict with awake, though both mean awake.
   - Alternative: unknown as its own class. A device that writes unknown stages would conflict with every other device.

8. **A differently classified overlap makes every session involved unresolved, whole.**
   - **Recommended:** as R10. A standing covers a whole record, and `summary-contract@1` R7 needs an `unresolved` entry before `classification-conflict` can be reported. SDK 1.1.0 rejects overlapping stages inside one session (`interpret-sleep-session@1` Decision 3), so in practice this arises only between sessions, usually from two origins in a combination.
   - Alternative: keep the sessions contributing and move only the conflicting time into an unresolved duration in the body. `summary-contract@1` then cannot report the condition, and the day reads `measured` despite a conflict.
   - Alternative: ask for a `summary-contract@2` with a part-record standing first.
   - Consequence: one short conflict withholds two whole nights. The manifest shows both, and a single-origin policy ends it.

9. **An overlap across wake dates makes both sessions unresolved.** Two sessions can overlap but end on different dates, for example the same night written by two apps with different offsets. Unioning them would count the overlapped time on one date and not the other, which picks a date silently. Counting it on both double-counts it in a range.
   - **Recommended:** both are `unresolved`, with `unallocatable-interval` (R11). The caller reads the wider window of R5 so that both dates see the same pair.
   - Alternative: the overlapped time belongs to the earlier wake date only, and the later session contributes the rest. Nothing becomes unresolved, but this is an allocation rule ADR 0041 does not state, and a session's time is then split.
   - Alternative: ignore overlaps across dates. Each day is simpler, but a range can count the same time twice, which the scope-map row forbids.
   - Consequences: `summary-contract@1` reserved `unallocatable-interval` with Steps in mind; this reuses the name for Sleep without changing its meaning. `refresh-summary-state` must refresh the wake dates of overlapping sessions when one changes (Residuals). The scope-map row says cross-session overlaps are unioned; under this choice that holds only on one wake date, so the row is reworded (applied on approval; Residuals).

10. **The input mirrors the store's evidence read, in this unit's own types.**
    - **Recommended:** `SleepEvidence`, `SleepOutcome`, and `SelectionPolicy` repeat the fields of `operational-store@6`'s `SummaryEvidenceItem`, `ProcessingOutcome`, and `SourceSelectionPolicyRecord` that this unit needs, including the revision's exact bytes. This unit decodes the bytes itself, because it owns the Sleep body knowledge.
    - Alternative: take the store's own objects. That needs a Vouch dependency on `operational-store`, which the scope-map row does not list.
    - Alternative: `refresh-summary-state` decodes sessions and stages and hands in parsed values. Sleep body knowledge would then sit in the integration unit.
   - The call shape is the one all four derive units share, and the window comes from `evidence_window` rather than from `evidence_first_date` and `evidence_last_date` arguments (reconciled across the four derive units at Gate A). The unit can no longer refuse a narrower window than it needs; the caller must read the window `evidence_window` returns (R5).

11. **The body lists the contributing sessions and exact day totals, in nanoseconds, as decimal strings.**
    - **Recommended:** the R13 layout. `compose-sleep-range` needs known asleep, awake or out-of-bed, and unclassified durations, session counts, and overlap (scope map), and gets them exactly. A session list keeps each night inspectable and lets the Overview show the latest session. Durations are decimal strings, as `summary-contract@1` writes identities, because whole nanoseconds pass 2^53 at about 104 days and binary64 cannot hold every larger integer.
    - Alternative: durations as JSON integers. They read more naturally, but a total above about 104 days would not be exact, so this unit would need a cap and a rule for passing it.
    - Alternative: seconds or minutes. That rounds, which ADR 0025 rules out.
    - Alternative: totals only, with no session list. Smaller, but the body no longer shows which sessions made the day.

12. **The body also breaks time down by stage code.**
    - **Recommended:** `stage_ns` gives each code's time where it alone covers, `mixed_stage_ns` the time two or more codes cover, and `unstaged_ns` the time none does. Deep and REM time stay visible, and nothing is chosen where codes overlap.
    - Alternative: class totals only. Simpler, but light, deep, and REM are lost from the summary and must be read from revisions.

13. **Four failures.**
    - **Settled (reconciled across the four derive units at Gate A):** the convention all four derive units share: `sleep-summary-input-invalid` for faults in the caller's input, including positions that `summary-contract@1` R9 refuses; `sleep-summary-processor-unsupported`, a refusal (Decision 14); `sleep-summary-evidence-pending`, retryable (Decision 3); and `sleep-summary-invariant-violated` when `build_summary` refuses values this unit built. Each carries only its name and is raised from a frame that holds no input (R15).
    - The draft's recommendation, replaced: `sleep-summary-input-invalid` for malformed input including an unsupported processor; `sleep-summary-evidence-pending`; `sleep-summary-evidence-unmodeled`, which the Operator withdrew (Decision 5); and `sleep-summary-invariant-violated` for any `build_summary` refusal.
    - Alternative: let `SummaryContractFailure` pass through. Its traceback would run through this unit's frames, which hold the input.
    - Alternative: one failure name. `refresh-summary-state` could not tell a retry from a defect.

14. **Only `interpret-sleep-session@1` is supported.**
    - **Settled (reconciled across the four derive units at Gate A):** any other processor version is `sleep-summary-processor-unsupported`, a refusal, as in all four derive units. A new Sleep processor needs a new version of this unit, which governs how its body is read.
    - The draft's recommendation, replaced: the same rule, refused as `sleep-summary-input-invalid`. A processor upgrade would then look like a caller defect.
    - Alternative: accept any processor version whose body version is 1. A changed processor could then pass silently.

## Ground rules

- **Data.** Python only, standard library plus the published `summary_contract` and `interpret_source_projection`, and `interpret_sleep_session` to build revisions. Tests build Canonical Revisions through the published `interpret` with synthetic Sleep Session projections and synthetic Fallback Timezone Policies, then wrap their bytes in `SleepEvidence`. All identities, origins, instants, and policies are synthetic. No store is opened.
- **Model.** The suite has its own short model of R6–R13 over integer nanoseconds and compares every summary with it, including on generated days with many overlaps, touching stages, and sessions across midnight and across offsets.
- **Markers.** Synthetic markers in origins, titles, notes, and instants show that no failure or `repr` carries them.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - the published code, contracts, and packs of `summary-contract@1`, `interpret-sleep-session@1`, and `interpret-source-projection@1`, which their own bindings freeze;
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_derive_sleep_summary_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_derive_sleep_summary_1.py`: 69 tests, one per proposed name in R1–R15, grouped by requirement;
- the runner `tests/acceptance/run_derive_sleep_summary_1.sh`, which runs only this suite;
- no fixture files. The suite builds every Canonical Revision as it runs, with the published `interpret_source_projection.interpret` and `interpret_sleep_session.PROCESSOR`, from synthetic projection/v1 Sleep Session projections, so the header and body bytes are the ones the processor emits;
- the Interface stub `src/activity_tracker_portal/derive_sleep_summary.py`:
  - the real constants;
  - the real frozen dataclasses `SleepOutcome`, `SleepEvidence`, and `SelectionPolicy`, with the R15 representations: `SleepOutcome`'s `header_bytes` and `body_bytes`, `SleepEvidence`'s `source_system_kind` and `origin`, and `SelectionPolicy`'s `origins`, `first_date`, and `last_date` have `repr=False`;
  - the real `SleepSummaryFailure`, which also keeps its name as `failure`;
  - `evidence_window` and `derive_sleep_summary`, with the Interface's keyword-only signatures, each raising `NotImplementedError("derive-sleep-summary@1")`.

**RED, against the stub.**
- 7 tests pass, because they read only the contract, the effects declaration, the scope map, the projection/v1 model, and the constants, or build the dataclasses directly: the three R1 tests, the two R3 tests, `test_values_are_frozen`, and `test_reprs_carry_no_times_values_or_origins`.
- The other 62 fail, with 368 failing entries, counting subtests:
  - 367 are the stub's `NotImplementedError`, including in `test_upstream_defect_is_invariant_violated`, because the stub never reaches `build_summary`;
  - one is the closing count of `test_cross_date_overlap_never_double_counts_in_a_range`, which requires more than 10 of its days to report `unallocatable-interval`. Every subtest before it raised the stub's `NotImplementedError`, so the count is 0.
- `tests/unit` (156 tests), `tests/governance` (112), and the bound runners of `summary-contract@1` (60) and `interpret-sleep-session@1` (27) still pass.

**How the suite checks results.**
- Each fixture is a set of facts: the session's and stages' instants in nanoseconds, the offsets or a fallback zone, the origin, and the evidence facts. The suite's model of R6–R13 computes from these:
  - every standing;
  - the reported conditions;
  - the body;
  - the header and manifest.
- The suite encodes the header, manifest, and body as RFC 8785 bytes with its own encoder. It compares those bytes, the body digest, the evidence-set digest, and `summary_sha256` with the unit's result.
- Wake dates come from the offset by integer arithmetic, or from the published `tzdata` through `zoneinfo` for a fallback zone. As each fixture is built, the suite checks that the processor attributed the same start and end dates and the same policy identity.
- The model also runs on generated histories:
  - 40 seeded histories, each derived on seven dates, so 280 derivations;
  - up to 28 sessions each, with overlaps, touching sessions, sessions across midnight and across offsets, every standing, and random policies;
  - in a quarter of the histories some records share origin A's string under a second source-system kind, `synthetic-kind`, and some generated policies list origin A under that kind;
  - the test requires more than 60 days with a body, more than 100 contributing sessions, and more than 10 days with each reported condition and each standing that does not contribute.

  R5, R11, and R13 use further seeds.
- The Interface's body example is reproduced byte for byte.
- The three projection/v1 positive Sleep Session vectors are derived.
- A record of the second kind has a revision the published processor built, with its header's `source_system_kind` set to that kind and re-encoded as RFC 8785, as in the sibling Weight pack.

**Refinements the tests pin beyond the approved text.** These are the drafter's choices, for the approver to confirm or escalate. No test needed a change to approved semantics.
- **Unsupported processor first** (*settles*): an unsupported `processor_version` is `sleep-summary-processor-unsupported` before the evidence is read. That holds whether the evidence is empty, recorded under that version, recorded under another version, or holds a pending record. Not pinned: an unsupported version together with malformed evidence, policies, positions, or `local_date`, and a `processor_version` that is not a `str`.
- **Input faults before pending** (*settles*): any fault that is `sleep-summary-input-invalid`, including refused positions, wins over `sleep-summary-evidence-pending`. Retrying cannot fix the input.
- **Version consistency covers every item**: an outcome or last revision under another processor version is refused even when its record is placed on another date.
- **Origins** (*settles*): an origin is the `(source_system_kind, origin)` pair, as in the sibling Weight pack. That holds both when a policy lists origins and when a date's eligible sessions are counted under R7:
  - a policy that lists origin A only under another kind does not admit a Health Connect record from origin A, so the day is `missing`;
  - two eligible sessions with one origin string under two kinds are two origins. Without a policy, the day is `selection-unresolved`;
  - a pending or eligible neighbour of another date is matched by its own date's policy in the same way.

  Not pinned: a header whose `source_system_kind` differs from the evidence's.
- **Revision bytes** (*settles*). R4 reads every supplied revision, not only the one that places the record. That covers a record's outcome revision, and its `last_revision` whether or not it places the record. For any of them, each of these is `sleep-summary-input-invalid`, in both operations:
  - the header or body is not strict RFC 8785: spaces, reordered keys, an escaped character, a trailing newline, a duplicate key, bytes that are not UTF-8, not JSON, or not an object;
  - the header's `record_type` or its `body_schema.record_type` is not `sleep-session`;
  - its `record_id` is not the record's identity in the decimal form the processor writes. `"01"` is refused for record 1;
  - `time.shape` is not `interval`, or `time.end` is missing;
  - the body digest differs from `body_sha256`, the body is not JSON or not canonical, or `body_schema.body_version` is not 1;
  - a number is spelled other than as RFC 8785 writes it, although it parses to the same value: `1.0`, `1e0`, or `1E0` for 1, or `2.00` for 2 in the header, or a stage code `4.0` or `4e0` in the body. A body fault comes with a header whose digest matches the changed body, so the digest check cannot mask it.

  The field-domain faults of R4 are refused in a non-placing `last_revision` too. The published store gives a record whose outcome is a revision that same revision as its last revision; the suite separates them with an earlier, valid last revision of the same record, which is accepted.

  Not pinned:
  - a header whose processor version, origin, selection, or policy identity differs from the evidence fields;
  - stage validity, and stage codes outside 0–7.
- **Domains** (*settles*):
  - identities are positive `int`s of any size, never `bool`;
  - bytes are exactly `bytes`. A `str` or a `bytearray` is refused, and so is a non-revision outcome with any bytes, even `b""`;
  - `job_failed` is exactly a `bool`, and `selection_kind` and `kind` are exactly the Interface's strings;
  - `local_date`, `first_date`, and `last_date` are `date` and never `datetime`;
  - a policy's `origins` is a non-empty `tuple` of distinct 2-tuples of non-empty `str`. A list is refused;
  - a policy whose `first_date` follows its `last_date` is refused.
- **Value types** (*settles*): an element of `evidence`, `policies`, or `positions`, and a record's `outcome` or `last_revision`, must be the Interface's own type. Each of these is refused when it is the only fault, alone or in place of a valid item:
  - a `SimpleNamespace`, a named tuple, or a `dict` with the same fields;
  - a plain tuple of them.

  The same fields in the real type are accepted.
- **Arguments** (*settles*):
  - `None`, an `int`, `bytes`, or a bare value object where an iterable is expected is `sleep-summary-input-invalid`, for each of `evidence`, `policies`, and `positions`;
  - any iterable is accepted for each, including a one-shot iterator, a generator, a `frozenset`, and a `dict`, read by its keys;
  - one-shot positions give the same bytes as the same positions in a list.
- **Overlapping policies** are refused wherever the shared day lies, even far from `local_date`, and so is the same policy given twice. Adjacent policies are accepted.
- **`evidence_window`** (*settles*):
  - it counts every record placed on `local_date`, whatever its standing. It has no policies argument, so it also counts records the date's policy would exclude;
  - it never raises `sleep-summary-evidence-pending`;
  - it checks the evidence as R4 does, except against a processor version, which it does not take;
  - it returns a `tuple` of two `date`s.

  The R5 test also shows that deriving from the window's read gives the same summary as deriving from the whole history. Its simulated read is `operational-store@6`'s summary-evidence query exactly: a record whose last revision's start local date is on or before the range's last date, and whose end local date is on or after its first. A reversed span is not normalized.
- **Conditions accumulate** (*settles*): R7, R10, and R11 apply independently. A day can report `selection-unresolved` and `classification-conflict` together. Under R11, a session of `local_date` reports `classification-conflict` when one of its asleep stages overlaps an awake or out-of-bed stage of the overlapping session of the other date, or the reverse.
- **Pending neighbours**: a pending record of another date stops the derivation only when:
  - its last revision overlaps an eligible session of `local_date`, not merely touches it;
  - its own date's policy admits it.
- **Ineligible neighbours**: a neighbour that is in conflict, failed (including with an older revision), quarantined, Policy-Pending, Unmodeled, or excluded by its own date's policy never affects the day.
- **Body** (*settles*):
  - `stage_ns` keys are the codes as decimal strings, and codes with no time are omitted;
  - two identical stages of one code count as that code, not as mixed;
  - sessions sort by start, end, and record identity as numbers;
  - `start_time` and `end_time` keep the header's text and fraction width.
- **Placement with a separate last revision**: a record whose outcome is a revision is placed by that revision even when its `last_revision` is a different revision on another date, as R6 says. This input does not arise from the published store.
- **Header**: the header names the policy of `local_date` even on a `missing` day.
- **Representations** (*settles*): R15 says no `repr` shows a date, so `SelectionPolicy`'s `first_date` and `last_date` have `repr=False` as well as `origins`. The Interface named only `origins`.
- **Failures** (*settles*): as in `duplicate-observation-contract@1`, `__context__` is `None` as well as `__cause__`. The suite checks 33 failure cases among marker evidence: 31 are `sleep-summary-input-invalid`, 13 of them through `evidence_window`; one is `sleep-summary-processor-unsupported`; and one is `sleep-summary-evidence-pending`. Each is checked three ways: in a normal call, while the caller handles a `ValueError`, and while it handles a `JSONDecodeError`. The markers are in record identities, origins, titles, notes, Source Identities, instants, and the local date. The failure's own `args` and attributes (`vars(failure)`) are walked structurally for input objects, like the traceback's frame locals, as well as checked through their `repr`. Each wrong-type case replaces a record rather than adding a copy of one, so a repeated identity cannot be what refuses it.
- **The upstream stand-in**: `test_upstream_defect_is_invariant_violated` replaces `summary_contract.build_summary` with a stand-in that refuses once, with `summary-state-inconsistent` or `summary-input-invalid`. It refuses the first call that carries evidence, reported conditions, or a body, and passes every other call to the real function. So an implementation may check the positions by building the date's `missing` summary, as R15 suggests, or by any means that does not call `build_summary` with derived values. It runs on a `measured`, an `unresolved`, and a `quarantined` day.
- **R14**:
  - the day is 200 sessions of 500 stages, 100,000 in all, from two origins under a combination policy;
  - each session overlaps the next four, with mixed-stage, unstaged, and unknown time, and no class conflict;
  - the limit is 60 s of wall time for one call, in the test process, and where the platform has `SIGALRM` a timer stops a call that runs past it;
  - the reference implementation took 1.1 to 1.3 s on the drafting machine (Apple M2), so the limit is about 46 times its slowest run. The implementer's independent implementation took 6.1 s there under concurrent load, about a tenth of the limit.
- **Scope map**: the R1 test requires the row to say "wake date" in its purpose. Its outputs must include "same-wake-date cross-session overlaps unioned", "overlaps across wake dates unresolved", "gaps unclassified", "differently classified overlap unresolved", and "time never double-counted". It bans no other wording.

**Implementer review resolutions.** Sol's read-only review of the pack at b4ee017 found no test that a correct implementation could not pass; Sol's independent implementation passed all 69. It made two should-fix findings and one note, and each is resolved:
1. **Source-system kind (should-fix).** Every fixture used `health-connect`, so policy membership matched by the origin string alone, ignoring the kind, passed every test. Origins are now settled as `(source_system_kind, origin)` pairs (see "Origins" above). Fixtures with one origin string under two kinds cover:
   - policy admission, including a combination over both kinds;
   - the no-policy origin count;
   - the origin count with an ineligible record of the other kind;
   - a pending neighbour and an eligible neighbour excluded by their own date's policy.

   The generated histories and policies use the second kind too. The model carries each record's kind. Sol's mutant fails, and so does one that counts R7's origins by origin string.
2. **Non-placing `last_revision` (should-fix).** A `last_revision` that does not place its record was never read, and the drafter had left its bytes unpinned. This is now settled the other way, under R4's wording: every supplied revision's bytes are validated (see "Revision bytes" above). The revision-bytes test applies its byte faults, now 25, to three revisions in both operations:
   - the placing outcome;
   - a placing last revision;
   - a separate, earlier last revision of a record whose outcome is a revision.

   The field-domain test adds that last revision. Sol's mutant fails. Sol's further diagnostic, placement always by `last_revision`, now fails too, because R6's placement by the outcome's revision is tested with that separate last revision.
3. **R5's simulated read (note).** The test widened a reversed local-date span, where the start date follows the end date, before matching it to the range; the published query does not. The simulation now matches `operational-store@6` exactly. A fixture that starts at +14:00 on the next date and ends at −12:00 on the wake date shows three things:
   - the store's read of the wake date alone misses it;
   - it cannot widen the window, because its start date is later;
   - the window's read returns it.

   R5's sentence "Every record placed on `local_date` meets `local_date` itself" holds for the session's span, not for that query. It was qualified at Gate B (below).

Nothing else in the suite changed, and no test needed a change to approved semantics.

**Gate B resolutions (round 1).** Astra objected at 4b3b4f9 with two medium findings, one low clarification, and, from the sibling Heart Rate review, one more check. Astra accepted every refinement above and found the binding complete. Each item is resolved without changing approved semantics:
1. **Wrong-type evidence masked by a duplicate (medium).** The non-evidence cases appended a wrong-type copy of a record already present. So an implementation that accepted any object with the right fields still refused them, because the identity repeated. Each wrong-type case now replaces its record, alone or among the others, so its type is the only fault. A real `SleepEvidence` built from the same fields is the accepted control. The same applies to the marker failure cases, a duck-typed `outcome` and `last_revision`, and duck-typed policies and positions (see "Value types" above). Astra's mutant fails, and so does one that accepts a duck-typed outcome.
2. **Alternate numeric spellings (medium).** The byte faults had no number spelled other than RFC 8785 writes it. So a validator that re-encoded with a float-keeping parser accepted `"body_version":1.0`. The faults now include `1.0`, `1e0`, `1E0`, and `2.00` in the header, and a stage code `4.0` or `4e0` in the body with the header digest updated. Each applies to the placing outcome, a placing last revision, and a non-placing last revision, in both operations. Astra's mutant fails. This enforces R4's strict canonical bytes; it adds no stage validity to this unit.
3. **R5's day-read sentence (low).** Qualified in place: a record's session span meets `local_date`, while the store's day read matches the revision's local dates as given and can miss a reversed span, which cannot move the window's start and is returned by the window's read. The meaning is unchanged.
4. **Failure attributes.** R15's check walked the traceback's frame locals structurally but looked at the failure's own attributes only through `repr`. So a failure carrying the input in a closure held by a hidden attribute passed. The check now walks `failure.args` and `vars(failure)` with the same walker. That mutant fails.

Each of these four mutants passed the suite at 4b3b4f9 and now fails.

**Purity and failure tests.** As in `summary-contract@1` and `duplicate-observation-contract@1`, and copied from the latter:
- a subprocess with an audit hook;
- `os.stat`, `os.lstat`, `os.fstat`, and `os.access` wrapped directly, with a reentrancy flag;
- file-system activity and environment reads allowed only while `_find_and_load` or `_load` in `<frozen importlib._bootstrap>` is on the stack;
- the only write allowed is a `.pyc` written by the loader;
- clock guards that record each read before they raise;
- no environment read through `os.environ` or `os.environb`, no log record, and no stderr output.

It preloads `summary_contract` and `interpret_sleep_session`. It builds the scenario's revisions with the published processor before the watched calls begin. It then runs every scenario twice, checks both runs, and checks that their results are equal. The scenarios include five refused calls: input-invalid evidence, input-invalid policies, refused positions, an unsupported processor, and a pending record. The traceback walker is the one in `duplicate-observation-contract@1`. It checks every frame after the caller's, and it cannot open itertools iterators.

**Passability.**
- A throwaway reference implementation, kept outside the repository, passes all 69 tests.
- Each of 78 incorrect implementations fails at least one test:
  - **Operator decisions:**
    - an Unmodeled outcome counted as quarantined, refused, or treated as eligible;
    - a combination policy admitting only its first origin.
  - **Shared conventions:**
    - a pending record refused as input-invalid, skipped, checked before validation, or reported by `evidence_window`;
    - positions not checked before the derivation, so their refusal became invariant-violated;
    - a `SummaryContractFailure` let through, or reported as input-invalid;
    - an unsupported processor reported as input-invalid;
    - origins counted over every placed record;
    - failed ranked before in-conflict, or an older outcome ranked before a failed job;
    - a pending record of another date ignored, or checked without its date's policy;
    - a pending record excluded by the day's policy still stopping the derivation.
  - **Wake dates and windows:**
    - placement by start date, or by the end's UTC date;
    - policy admission by start date;
    - a window computed from every record, without the start dates, one date wide, or unclamped.
  - **Classes and overlaps:**
    - out of bed as its own class, unknown as asleep, or each code as its own class;
    - same-class time summed instead of unioned;
    - a classification conflict that unresolves one session only, or ignores a conflict inside one session;
    - R10 skipped when R7 applies;
    - stages excluded by the policy used in the conflict check;
    - touching intervals treated as overlapping.
  - **Across wake dates:**
    - cross-date overlaps ignored, or allocated to the earlier date;
    - neighbours taken without their date's policy, or with a failed job;
    - no `classification-conflict` for a cross-date pair.
  - **Body:**
    - durations as JSON numbers;
    - mixed time given to the lowest code;
    - zero-time codes kept;
    - `overlap_ns` always 0;
    - every session counted as overlapping;
    - sessions sorted by record text;
    - a body `record_id` taken from the outcome identity.
  - **Identities:** an entry taking the last revision's outcome identity; the header without its policy.
  - **From the implementer review:**
    - policy membership matched by the origin string alone, ignoring the source-system kind;
    - R7's origins counted by origin string alone;
    - a non-placing `last_revision` not read;
    - placement always by `last_revision`.
  - **From Gate B, round 1:**
    - evidence accepted by its fields, not its type;
    - an outcome accepted by its fields, not its type;
    - a revision number spelled `1.0` accepted, by a parser that keeps floats and an encoder that writes them back as `repr` does;
    - a failure that carries the input in a hidden attribute, through a closure.
  - **Validation:**
    - a `datetime` `local_date` accepted;
    - the header's record identity not checked;
    - a non-`bool` `job_failed` accepted;
    - overlapping policies accepted;
    - processor-version consistency not checked.
  - **Failures and reprs:**
    - raising `from None`, which leaves `__context__` set;
    - keeping a caller's exception as context;
    - keeping the input, in the raising frame, in a closure, a tuple iterator, or a generator, or keeping `evidence_window`'s input there;
    - a `repr` that shows an origin or a policy date.
  - **Purity and state:**
    - a clock read on the refusal path, with and without a boundary that turns every exception into the refusal;
    - `os.environb.get(b"HOME")`, or `os.getenv` on the refusal path;
    - `time.localtime`;
    - logging;
    - `os.stat` on the module's own file;
    - a result cache shared between calls;
    - a quadratic sweep, which fails R14's limit.
- Two more pass, as expected:
  - one keeps the input in an `itertools.chain` in the raising frame. The walker cannot open it, so this is a residual;
  - one lazily imports `email.utils` and `xml.dom.minidom` during a call, as a correct implementation may.

The implementer reviews the pack read-only for tests that a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.

## Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read cannot be intercepted;
- the module does not import `operational_store` itself. It may reach it through `summary_contract`, as `summary-contract@1` Decision 16 allows;
- the boundary sweep is linear after one sort. R14's time limit catches only a grossly slower one;
- no failure's traceback keeps input inside an object the walker cannot open, such as an itertools iterator.

Left to other units:
- reading the evidence for the window `evidence_window` returns, passing every record and policy in it, converting store values into this unit's types, and passing delivery positions and the policy horizon's live policies: `refresh-summary-state`. This unit cannot tell when a record is missing (R5);
- which wake dates a changed record affects. Under Decision 9, a change to one session affects its own wake date and the wake dates of every session it overlaps, which may lie several dates away for a long session: `refresh-summary-state`;
- retrying after `sleep-summary-evidence-pending`: `refresh-summary-state`;
- an `unresolved` standing in `summary-contract@1` R5's wording that covers an Unmodeled outcome: a later `summary-contract` version (Decision 5);
- whether a Source Conflict keeps the prior published summary: `refresh-summary-state` (`summary-contract@1` Decision 5);
- range sums, counts, and overlap counts: `compose-sleep-range`;
- showing session times in local time: presentation, from the revisions, since the body keeps exact instant text only;
- Amendment exclusions: `record-amendment` and `operational-store@9`. Until then no exclusion exists, and this unit does not change when they arrive, because the caller passes only admitted evidence;
- nothing further for the scope map: after approval on 2026-11-28 the row's outputs read "same-class internal and same-wake-date cross-session overlaps unioned; overlaps across wake dates unresolved" in place of "same-class internal and cross-session overlaps unioned" (Decision 9).
