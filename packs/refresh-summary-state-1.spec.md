# Draft acceptance pack — `refresh-summary-state@1`

**Status:** Draft approved by the Operator on 2026-12-22, including the 13 decisions below as recommended; the executable pack adds the refinements its tests pin down (see "Refinements since Gate A"). Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** Claude Fable, as a separate agent from the drafter and implementer.

This unit carries the `refresh-summary-state` Governed Scope contract, version 1, in `governance/scopes/refresh-summary-state.1.json`. It is an integration. It depends on the published `operational-store@6`, `summary-contract@1`, `derive-daily-steps@1`, `derive-heart-rate-summary@1`, `derive-sleep-summary@1`, and `derive-weight-series@1`.

## What this unit does

Phase 5 has every piece of a daily summary except the one that joins them:
- `operational-store@6` lists evidence changes, queues and leases Summary Refresh Jobs, and stores candidate summaries;
- the four derive units each turn one day's evidence into one summary, or raise a named failure;
- nothing yet decides which days a change affects, or runs a derivation for a leased job.

This unit does those two things:
1. **Request.** It reads a page of evidence changes, or one new policy, works out which days it affects, and asks the store to refresh them. The request and the store's bookmark move in one transaction.
2. **Execute.** For one leased job it reads the day's evidence in one read view, calls the measure's derive unit, and commits exactly one result under the lease's fence: a candidate summary, a retry, or a failed job.

## What it does not do

- It publishes nothing. Every stored summary is a candidate. Publication, Cutover Targets, Candidate Builds, and keeping a prior result after a Source Conflict arrive with `operational-store@7` and `refresh-summary-state@2` (Decision 11).
- It does not decide standings, states, conditions, or values. The derive units and `summary-contract@1` do.
- It does not own queues, leases, tokens, the attempt bound, or storage. `operational-store@6` does.
- It does not register or choose a Processor Generation. The caller passes one.
- It does not process records, compose ranges, offer a manual retry, or show anything.
- It does not schedule itself. The `portal-worker` does (Decision 12).

## Callers and trust boundary

Its only caller is the `portal-worker`. Its data comes from the Portal's own Operational Store. Both are trusted, so this pack asks for no defence against hostile objects, forged types, or arguments that run code (delivery flow, Trust boundaries). It does test malformed configuration that a real caller could pass, and that health data stays out of results and logs.

## Terms

- **Measure:** one of the four pairs in `summary_contract.MEASURES`, with the derive unit that calculates it.
- **Key:** the store's `SummaryKey`: a measure, record type, and local date.
- **Span** of a Canonical Revision: every date from the earlier to the later of its start and end local dates. An instant's span is its one date.
- **Reading a range of dates:** the store compares a record's start and end dates as given, so it can miss a record that crosses the date line backwards (R12), by up to two dates. Every read of evidence for a range therefore asks the store for two more dates on each side, within years 1 to 9999, follows `next_after` until it is `None`, and keeps the records whose last revision's span meets the range.
- **Version:** the generation's processor version for the measure's record type.

## Interface

The module `activity_tracker_portal.refresh_summary_state` provides:

**Constants.**
- `DERIVATIONS`: a read-only mapping from each measure to its derive module.
- `REFRESH_ATTEMPTS = 50`: the attempt bound for each requested job (Decision 5).

**Retry.** `RetryPolicy(base_seconds=60, max_seconds=900)`, a frozen dataclass. `delay(attempt)` is a `timedelta` of `min(base_seconds × 2^(attempt − 1), max_seconds)` seconds, for attempt 1 and up.

**Results.** Frozen dataclasses with no health data.
- `RequestResult(source, changes, keys, more)`:
  - `source` is `"policy"`, `"evidence"`, or `"none"`;
  - `changes` counts the evidence changes acknowledged, and `keys` the summaries requested;
  - `more` is whether another pass may find work now: true after a policy pass, and after an evidence pass that read a full page of `limit` changes.
- `RefreshResult(job_id, fence, disposition, reason, retry_at)`. `disposition` is:
  - `"summary-stored"`: the candidate was stored, or an identical one already was;
  - `"superseded"`: newer evidence arrived during the lease, so nothing was stored and the store queued the job again;
  - `"retry-scheduled"`: the attempt failed and the job will run again at `retry_at`;
  - `"job-failed"`: the job failed, with the failure the store recorded as its `reason`, which is `retries-exhausted` when attempts ran out;
  - `"already-recorded"`: this lease's result was committed earlier;
  - `"lease-lost"`: a later claim holds the job, and nothing was written.

  `reason` and `retry_at` are `None` where they do not apply.

**Operations.**
- `request_refreshes(store, generation_id, clock, *, limit=500, max_attempts=REFRESH_ATTEMPTS) -> RequestResult`: one bounded pass.
- `execute_summary_refresh(store, lease, clock, *, retry=RetryPolicy()) -> RefreshResult`.
- `make_refresh_requester(writer, generation_id, *, clock=<UTC wall clock>) -> Callable[[], RequestResult]` and `make_refresh_handler(writer, *, clock=<UTC wall clock>) -> Callable[[RefreshLease], RefreshResult]`: the same operations run through `writer.run`, for the worker.

**Failures.** The unit defines no exception of its own. When nothing can be written, it raises the store's `StoreRefusal` or `StoreRetryable`: the store's own, passed through unchanged, or a `StoreRefusal` under one of the contract's named failures where the unit finds the problem first.

## Requirements

### R1 — Governed Scope contract

The contract has the shared shape, kind `integration`, and version 1. Its dependencies are the six above. Its named failures and effects are those in the contract file, and the effects match the effects declaration. It does not contradict the scope-map row.

Tests: `test_contract_shape_and_dependencies`, `test_effects_declaration_matches_contract`, `test_scope_map_row_does_not_contradict_contract`.

### R2 — Every measure has its derive unit

`DERIVATIONS` holds exactly the measures of `summary_contract.MEASURES`. Each module's `MEASURE` and `RECORD_TYPE` match its key and pair. The mapping cannot be changed.

Tests: `test_each_measure_has_its_derive_unit`.

### R3 — One target

- Every request uses one target: the caller's generation and the highest policy identity recorded so far, of either kind, or 0 for none (Decision 2).
- The policies, the changes, and the evidence used to choose keys are read in one read view.
- A generation that is not registered is `processor-generation-unknown`. One that does not map all four record types is `summary-target-invalid`. Neither writes anything, and both are refused whether or not work is waiting.

Tests: `test_requests_use_the_newest_policy_horizon`, `test_unusable_generation_is_refused`.

### R4 — Days a change affects

`request_refreshes` takes up to `limit` evidence changes. These changes affect no day:
- one of a record type with no measure;
- an outcome or failed job under a processor version other than the generation's (Decision 13);
- a selection of a projection. Either it is processed, and its outcome or failed job is a later change, or a retraction or Source Conflict overtakes it, and that selection is a later change (Decision 4).

Every other change affects days through all of its record's Canonical Revisions under the version, old and new, so a corrected record refreshes the day it left as well as the day it joined. For each revision:

| Measure | Days affected (Decision 3) |
|---|---|
| Steps | each date of the span |
| Heart Rate, Weight | each date from two before the span to two after it |
| Sleep | the revision's end date, and the end date of the last revision of every record in the range from two dates before the span to two after it |

Dates outside years 1 to 9999 are dropped. A record with no revision under the version has no day, and affects none.

Tests: `test_steps_change_refreshes_its_dates`, `test_heart_rate_and_weight_refresh_two_dates_either_side`, `test_sleep_change_refreshes_overlapping_wake_dates`, `test_corrected_record_refreshes_old_and_new_dates`, `test_retraction_and_conflict_refresh_their_dates`, `test_failed_job_refreshes_its_dates`, `test_changes_that_affect_no_day`, `test_dates_outside_the_calendar_are_dropped`.

### R5 — A change is never lost

- One pass makes at most one write: a single `request_summary_refresh` that names every affected key once and acknowledges exactly the changes it read. With no affected key, it still acknowledges them.
- A crash before the write leaves the bookmark where it was, and the next pass finds the same changes. A crash after it repeats nothing.
- Repeated passes reach every change, whatever `limit` is. A pass with nothing to do reads no time, writes nothing, and returns `"none"`.
- When a pass uses a `limit` or `max_attempts` that the store does not accept, that is the store's `summary-request-invalid`.

Tests: `test_request_and_acknowledgement_are_one_write`, `test_crash_before_the_request_loses_no_change`, `test_each_pass_reads_one_snapshot`, `test_paging_reaches_every_change`, `test_idle_pass_writes_nothing`, `test_invalid_configuration_is_refused`.

### R6 — Policies

A pass takes the lowest live policy that has no refresh request yet, before any evidence change, and links it to one request (Decision 9).
- **Source Selection Policy.** Its dates, and those of every policy it supersedes, directly or through other policies, form its ranges. The whole chain counts because a policy that was replaced before any pass saw it never got a request of its own. The pass reads the evidence of its measure and record type for each range, and requests every day R4's table gives for the last revision of each record.
- **Fallback Timezone Policy.** It is linked with no key. The store has already queued the reprocessing it causes, and each new outcome is a change that R4 handles. Residuals names one exception.
- A policy that affects no stored evidence is linked with no key. A day with no evidence keeps its candidate, which may name an earlier policy or none (Decision 9).

Tests: `test_selection_policy_refreshes_the_days_it_covers`, `test_superseding_policy_refreshes_the_old_range`, `test_policy_replaced_before_a_pass_is_not_forgotten`, `test_selection_policy_finds_date_line_records`, `test_policy_reads_every_page`, `test_fallback_policy_is_linked_without_keys`, `test_each_policy_is_requested_once`.

### R7 — The evidence a derivation gets

In one read view, `execute_summary_refresh` reads the job, the generation, the processed positions, and the evidence:
1. It reads every page of evidence for the range from two dates before the key's date to two after it.
2. It calls the derive unit's `evidence_window` with that. If the window reaches further, it reads the evidence for the wider window instead.
3. It passes the derive unit the records whose span meets that window, each once, copied field by field with bytes untouched. Heart Rate's `first_date` and `last_date` are the ends of the revision's span. The store's positions are copied, value for value, into `summary-contract@1`'s `DeliveryPosition`.
4. It passes each Source Selection Policy once. Sleep gets every policy live at the target's horizon, because a session that overlaps the day's sleep is admitted by the policy of its own end date, which can lie outside the window. The other measures get the policies live at that horizon that meet the window. A policy recorded after the job's target is not passed, and does not hide one it supersedes.

The result is the same as deriving from the record type's whole history, given every live policy.

Tests: `test_each_measure_derives_from_real_evidence`, `test_every_kind_of_evidence_reaches_the_derivation`, `test_policy_identity_of_an_outcome_reaches_the_derivation`, `test_evidence_is_read_in_pages`, `test_policies_are_passed_once_across_pages`, `test_long_sleep_session_widens_the_window`, `test_overlapping_session_uses_its_own_policy`, `test_policies_are_those_live_at_the_target_horizon`, `test_pending_date_line_record_is_seen_at_the_window_edge`, `test_window_read_equals_whole_history`, `test_first_and_last_calendar_dates_are_stored`, `test_evidence_comes_from_one_snapshot`.

### R8 — What is stored

- The candidate is committed with one `complete_summary_refresh` under the lease's fence. The header, evidence, and body bytes are exactly the derive unit's. Each indexed field equals the header's, and the contributors are the outcomes the evidence manifest lists as `contributing`, ascending.
- `summary_contract.decode_summary` accepts the stored bytes, and gives the same values as the stored fields.
- If the store reports newer evidence, nothing is kept and the result is `"superseded"`.
- A summary whose only change is its watermark is stored as a new revision (Decision 10).

Tests: `test_stored_fields_match_the_decoded_bytes`, `test_contributors_are_the_contributing_outcomes`, `test_newer_evidence_supersedes_the_result`, `test_identical_result_is_not_stored_twice`.

### R9 — Evidence that is still being processed

Two cases are waiting, not faults (Decisions 5 and 6):
- the derive unit raises its `…-evidence-pending` failure;
- the store has no processed position for the record type yet, which is `summary-position-pending`. The derive unit is not called.

Each is a transient failure under that name, retried at the write time plus `retry.delay(attempts)`. When attempts run out, the store fails the job with `retries-exhausted`.

A record that settles is a new evidence change, so R4 requests its days again:
- a job still waiting is kept, with its retry time and used attempts, so the day can lag its evidence by up to `max_seconds`;
- a job that has failed is followed by a new one.

Tests: `test_pending_record_is_retried`, `test_missing_position_is_retried`, `test_exhausted_day_restarts_when_its_record_settles`, `test_backoff_doubles_and_is_capped`.

### R10 — Faults

- **Deterministic,** which fail the job under their own name (Decision 7):
  - any other failure a derive unit names: its `…-input-invalid`, `…-processor-unsupported`, or `…-invariant-violated`, and `daily-steps-total-out-of-range`;
  - `summary-measure-unknown`, when the key's measure and record type are not one of the four pairs;
  - `summary-entry-invalid` or `summary-contributor-invalid`, when the store refuses the candidate with that name.
- **Transient,** retried as in R9:
  - `summary-watermark-invalid`, because positions can change between the read and the write;
  - `refresh-unexpected-failure`, for any other exception from the derive unit's functions.
- `KeyboardInterrupt` and other exceptions outside `Exception` propagate and write nothing.
- If newer evidence arrived during the lease, the store queues the job again whatever the failure (`operational-store@6` R63), and the result is `"retry-scheduled"` with the time the store will next allow it: the write time after a deterministic failure.

Tests: `test_derive_failures_fail_the_job`, `test_unsupported_processor_version_fails_the_job`, `test_unknown_measure_fails_the_job`, `test_store_refusals_fail_the_job`, `test_moved_watermark_is_retried`, `test_unexpected_error_is_retried`, `test_interrupt_writes_nothing`, `test_failure_with_newer_evidence_runs_again`.

### R11 — Leases, repeats, and crashes

- Every write uses the lease's job and fence. The lease is never renewed. An expired lease that no one reclaimed still completes.
- One execution commits at most one write.
- Before reading evidence, and after a `lease-not-held` refusal, the unit resolves the lease from the job's history: a finished attempt is `"already-recorded"`, and a later claim or an expired attempt is `"lease-lost"`. Neither writes.
- A crash before the write leaves the lease to expire, and the next claim gives the same summary. If that was the last attempt, the store fails the job instead (`operational-store@6` R58). A crash after it needs no recovery.
- `store-busy` and `storage-reserve-exhausted` pass through, and nothing is written.

Tests: `test_reclaimed_lease_is_lost`, `test_repeat_is_already_recorded`, `test_unknown_job_is_refused`, `test_expired_but_held_lease_completes`, `test_crash_before_write_recovers_by_reclaim`, `test_one_write_per_execution`, `test_store_retryables_pass_through`.

### R12 — Records that cross the date line backwards

A record can end on an earlier local date than it starts, for example a night's sleep on an eastward crossing of the Pacific. `operational-store@6` accepts such a record, but its evidence read can miss it and it refuses any summary the record contributes to (Decision 8).
- The end date can be up to two dates before the start date. Every read finds these records, when choosing days (R4, R6) and when deriving them (R7).
- Steps and Heart Rate leave such a record unresolved on the days it touches, as their own rules say. The summary is stored.
- A Sleep day whose summary uses such a record fails with `summary-contributor-invalid`. No summary is stored without it, and other days still derive.

Tests: `test_widest_crossing_is_found_on_every_date`, `test_reversed_steps_interval_is_unresolved`, `test_reversed_heart_rate_record_is_unresolved`, `test_reversed_sleep_session_fails_only_its_own_day`.

### R13 — Time, health data, and scale

- Time comes only from `clock`, read once per call just before its write. A time without a timezone is `timestamp-invalid`, and nothing is written.
- Results, recorded reasons, and raised failures carry no value, date, origin, Source Identity, or stored bytes. The unit writes no logs.
- A Heart Rate day with one sample a minute from two devices across its five-date window refreshes within a generous limit that the executable pack sets.

Tests: `test_time_comes_only_from_the_clock`, `test_results_and_reasons_are_health_data_free`, `test_dense_heart_rate_day_refreshes`.

### R14 — The whole path

Through a real `PortalWriter` in the worker role, synthetic batches of all four measures are archived, indexed, reconciled, and processed by the published units. Request passes and leased executions then store one correct candidate per affected day. A correction, a retraction, and a new Source Selection Policy each update the days they affect, and no other day's values change.

Tests: `test_archived_batches_become_daily_summaries`, `test_later_changes_update_their_days`, `test_worker_callables_run_through_the_writer`.

## Decisions for the Operator

Each item is a recommendation for the Operator to approve or change.

1. **One unit requests refreshes and executes them.** Both need the same knowledge: how far each measure's evidence reaches.
   - **Recommended:** both here, as two separate operations.
   - Alternative: put requesting in the `portal-worker`. That is ungoverned code, and a missed day would show an old summary with no sign of it.
2. **There is one target: the caller's generation and the newest policy.** A new policy refreshes only the days it affects. Other days keep the candidate built before it, which the policy would not change.
   - **Recommended:** as above. Within one generation, a reader of one day takes the candidate with the highest policy horizon, then the newest.
   - Alternative: rebuild every day for every policy. All candidates then share one target, at the cost of rebuilding years of history for a one-day policy.
   - Consequence: when a newer policy requests a day again, a job still waiting for that day under an older policy keeps running. A reader takes the newer policy's result, but the old job uses time and may be counted as failed. The store has no way to cancel it.
   - Consequence: `operational-store@7` must decide whether its Candidate Builds reuse these candidates or rebuild them.
3. **Affected days are chosen a little too widely, never too narrowly.** An extra refresh costs one calculation. A missed one leaves a wrong day.
   - **Recommended:** the table in R4. It follows the reach each derive unit published, and uses every revision the record has had.
   - Alternative: compare the old and new results to find the exact days. That is more precise, and much more logic to get wrong.
4. **A new projection does not refresh its day until it is processed.** Until then the calculation could only answer "still processing".
   - **Recommended:** wait for the later change that R4 describes, which always comes.
   - Alternative: refresh at once. Every arriving record then causes a run that cannot succeed.
5. **Waiting for processing retries for about 11 hours, then shows as failed.** The delays are 1, 2, 4, and 8 minutes, then 15 minutes each, for 50 attempts.
   - **Recommended:** as above. A failed day restarts by itself when the record it waited for settles, so nothing stays stuck on a slow backlog. A day can lag its evidence by up to 15 minutes.
   - Consequence: a failed job stays in the store's failed count after a later job fixes the day. That count is history, and must not be shown as "days failing now".
   - Alternative: fail at once and rely on the restart. It is simpler, but ordinary waiting then looks like failure in the counts.
   - Alternative: `execute-processing-job@1`'s cap of one hour. A day could then lag an hour behind its evidence.
6. **A record type's first batch must finish before its days can be summarized.** `summary-contract@1` requires a processed position, and the store has none until every item in one batch of the type is settled.
   - **Recommended:** retry as in Decision 5. Only a type's first batch matters, because a position never goes away. The worker gives each processing job three attempts, so a batch normally settles long before 11 hours.
   - Risk: here the restart in Decision 5 does not apply, because the last item to settle may belong to another day. If the first batch takes over 11 hours, its early days stay failed until new evidence or a manual request.
   - Alternative: request every day of the type again when its first position appears. No day can then stay failed. It costs a full reread and a durable marker that the store does not have today.
   - Alternative: hold back all requests until the type has a position. Nothing can then stay failed, but one stuck batch would stop summaries of every type.
7. **Named failures are final, and unexpected ones retry.** The same evidence gives the same named failure, so repeating it is pointless. Newer evidence always gets a new run.
   - **Recommended:** as above, as in `execute-processing-job@1` Decisions 5 and 6. Unexpected errors share the one retry policy, so a real defect takes about 11 hours to show as failed.
   - Alternative: a separate, shorter bound for unexpected errors. It shows a defect sooner, and adds a second policy.
8. **A sleep day that uses a date-line record fails visibly until the store is fixed.** I confirmed on a temporary store that `operational-store@6` misses a record whose end date is before its start date, and refuses a summary it contributes to.
   - **Recommended:** find these records, and let the affected Sleep day fail with a clear reason. Steps and Heart Rate store the day with the record unresolved. `operational-store@7` corrects its two date checks before anything is published.
   - Alternative: leave the record out. The day then looks complete while missing a night's sleep.
   - Alternative: amend `operational-store@6` now. That reopens a published unit and its dependents.
9. **Each new policy gets its own request.** The dates of every policy it replaced, however far back, are included, because days they used to cover change when they go.
   - **Recommended:** as above, one policy per pass, before evidence changes.
   - Consequence: a day whose only records were deleted is not refreshed by a later policy. It is still correctly empty, but may name an earlier policy. Updating it needs a list of stored summaries that the store does not offer.
   - Consequence: a policy with no end dates reads that measure's whole history once. Policies are rare and set by hand.
10. **A summary is stored again when only its watermark moved.** The watermark is part of the summary's identity (`summary-contract@1` Decision 14), and the store compares whole entries.
    - **Recommended:** accept the extra revision. It happens only when a day was requested.
    - Consequence: stored summaries are never deleted. In a large import, one Heart Rate record requests at least five days, so refreshing too eagerly stores many copies. Decision 12 limits this.
    - Alternative: compare without the watermark. The store offers no way to finish a job without storing the result.
11. **Version 1 stops at candidates.** The scope-map row also covers publication, Candidate Builds, and keeping a prior result after a Source Conflict. Those need `operational-store@7`.
    - **Recommended:** as above, with `refresh-summary-state@2` for the rest, as the delivery flow already plans. The executable pack's change adds `summary-contract` to the row's dependencies, because this unit builds and decodes its values.
12. **The worker is wired separately.** A small enabling task makes the `portal-worker` register its generation, run request passes, and claim refresh jobs.
    - **Recommended:** the enabling task, after this unit publishes, with two requirements:
      - processing goes first while a backlog exists, so an import does not recalculate and store the same days for every record, but refreshes still get a regular turn;
      - a refresh lease lasts longer than R13's limit for a dense day, because this unit never renews it.
    - Alternative: change `worker.py` in this unit's branch. It is quicker, and mixes scheduling with summary rules in one review.
13. **Changes under another processor version are acknowledged and passed over.** The store has one bookmark for all generations. A second generation started later would not see changes already acknowledged.
    - **Recommended:** accept this. Only one generation runs until `activate-processor-generation`, which must rebuild its days anyway.
    - Alternative: leave those changes unacknowledged. The bookmark could then never move past the first one.

## Refinements since Gate A

The executable pack pins these details. None changes an approved decision.
- `more`, the `reason` of an exhausted job, and which failures the unit raises itself (Interface).
- An unusable generation is refused even when nothing waits (R3), and an idle pass reads no time (R5).
- Every read of a range follows the store's `next_after`, and allows for a crossing of two dates (Terms, R12).

## How the suite tests it

- **Stand-ins.** The suite replaces `derive_…` and `evidence_window` on the derive modules, to raise a chosen failure or record what was passed. The unit must therefore call them through the module at each call, and not keep its own reference to the function.
- **Delegating stores.** The suite passes a store that records the unit's writes, runs a step just before or after a write or a read, and may return smaller evidence pages than asked, with a correct `next_after`. The step may be another handle's commit, so it checks the snapshot rules in R5 and R7.
- **Expected values.** Expected days are literal dates. Expected summaries come from the published derive unit over the record type's whole history, converted by the suite itself, and from literal values.
- **Hand-written outcomes** stand for shapes no published processor gives: broken bytes, another processor version, the calendar's first and last dates, a quarantined or unmodeled correction, and an outcome that names a timezone policy.
- **Time limit.** The dense Heart Rate day must refresh within 30 seconds. The drafter's throwaway reference took about one second, including building the evidence.
- **Checked before freeze.** The reference passes all 72 tests. Against the stub, 68 fail, every one with the stub's `NotImplementedError`; the other four check the contract, effects, and scope-map files and the measure mapping. Of 108 altered references, the suite rejects 105. The other three behave the same as the reference.
- **Implementer's review before freeze.** GPT 6.1 Sol found nothing to fix. Its own throwaway implementation, written from this specification, passed all 69 tests the suite had then on the first attempt, and again in shuffled order. It noted two dependences on the machine, both kept: the 30-second limit above, and one test that brackets the default clock with real wall-clock readings.
- **First Gate B round.** Claude Fable objected that no test covered a failed job, a Source Conflict, or a correction without a revision as evidence, nor a job whose target is older than the newest policy, nor a superseded Sleep policy. The suite now covers each for every measure. No requirement changed.

## Predecessor and dependents

- `refresh-summary-state@2` supersedes this version once `operational-store@7` publishes. `operational-store@7` can be specified only after this unit and `execute-processing-job@2` publish.
- A read-only preview page would read these candidates. It is not part of this unit.

## Residuals

Known gaps this version leaves:
- **A silent recovery.** If a processing job fails after its selection already had an outcome, and a later retry succeeds with the same outcome, the store records no evidence change. The day would keep showing `failed`. I confirmed this on a temporary store. Nothing offers a manual retry today, but a later policy can queue one. The unit that adds manual retry must request the affected days, and `operational-store@7` should list the recovery as a change.
- **A timezone policy that is undone.** If a new Fallback Timezone Policy returns a record to a policy it was processed under before, the store reuses the old outcome, lists no change, and keeps serving the replaced one as evidence. The day stays wrong. I confirmed the store's part of this on a temporary store. It is rare, this unit cannot correct it, and `operational-store@7` should.
- **Changing generation.** Moving to a new generation does not request days whose records did not change. `activate-processor-generation` owns that rebuild.
- **Unprocessable first batch.** An item the store can never index leaves its type without a position, so that type's days fail after Decision 5's limit.

Not mechanically provable; the approver confirms these in implementation review:
- evidence, positions, and generation come from one read view;
- the changes, the policies, and the evidence that chooses keys come from one read view (R3);
- no store read or write happens outside `operational-store@6`'s published operations.

Left to other units:
- publication, Cutover Targets, Candidate Builds, and Source Conflict retention: `operational-store@7`, `refresh-summary-state@2`, and the completion units;
- Amendment exclusions: `operational-store@9`;
- showing summaries and failed refreshes: the presentation units.
