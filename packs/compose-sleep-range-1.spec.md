# Draft acceptance pack — `compose-sleep-range@1`

**Status:** Draft approved by the Operator on 2026-12-01, including every decision below as recommended (Decision 2: colliding dates are all withheld); the executable pack adds the refinements its tests pin down. Amended at Gate A on 2026-12-01 after the recommendation reviewers' takes (GPT 6.2 Astra, Claude Fable, Gemini Neon): one entry for every given day with its state and conditions, stricter body readers, one input rule across the four compose units, and corrected failure wording. Freeze and later lifecycle state are recorded by Vouch (`python3 vouch.lock status --root .vouch`), not in this file.

**Acceptance owner:** Operator, who approves the draft semantics. **Pack drafter:** Claude. **Implementer after freeze:** GPT 6.1 Sol through a T3 delegated task. **Approver for freeze, implementation review, merge, and publication:** GPT 6.2 Astra through a T3 delegated task, as a separate agent from the drafter and implementer.

This unit carries the `compose-sleep-range` Governed Scope contract, version 1, in `governance/scopes/compose-sleep-range.1.json`. It is a leaf. It depends on the published `range-summary-contract@1`, `derive-sleep-summary@1`, and `summary-contract@1` (Decision 12). `portal-state-presentation` depends on it and calls it with daily summaries it reads through `operational-store@9`. `refresh-summary-state` never calls it.

## What this unit does

A Sleep range view shows several wake dates together: a week, a month, the last 30 dates. ADR 0041 says "Sleep ranges retain known asleep, awake or out-of-bed, and unclassified durations plus session and coverage counts without a sleep score". The scope-map row adds "without double-counting session time".

`range-summary-contract@1` already does the shared part: it checks the period and the daily summaries, lists the dates with a usable value and the dates with no summary, and counts states, conditions, and coverage. It never reads a body, and leaves each measure's figures to its compose unit (its Decision 1). `derive-sleep-summary@1` already writes each wake date's figures into the summary body, as exact nanoseconds, and makes a session that overlaps a session of another wake date unresolved on both dates, so a range never counts that time twice (its Decision 9).

This unit is one pure function. It:
1. checks the caller's input in two phases (R14) and hands the days to `summarize_range`, whose `RangeSummary` it carries unchanged (R5);
2. refuses the whole range if any day was built by a derivation version it does not read, before it reads any body (R6);
3. reads the body of every date with a usable value, strictly, and checks that every other day has none (R7);
4. withholds every date whose sessions overlap or repeat a session of another date in the range (R9);
5. gives one entry per given day, with its state, its conditions, and its figures when it has a value and is not withheld; sums those figures exactly into a total; and sets `complete` (R10, R11).

Worked example. A `last-7-dates` period ends 2026-11-28. Three days are given:
- 2026-11-24, `measured`: one session of 8 hours, 7 hours asleep, 30 minutes awake, and 30 minutes with no stage;
- 2026-11-25, `partial`: one contributing session of 6 hours, all asleep, and one quarantined session;
- 2026-11-26, `missing`.

The four other dates are absent and have no entry; they are in the `RangeSummary`'s `absent_dates`. The result carries the `RangeSummary` (2 valued dates, 4 absent, one `missing`, not complete) and three entries. The entries for 2026-11-24 and 2026-11-25 carry their figures. The one for 2026-11-26 carries its state, `missing`, and no figures. Nothing is withheld. The total is 2 sessions, 13 hours asleep, 30 minutes awake, 30 minutes unclassified, and 14 hours covered, each as exact nanoseconds. `complete` is false. The quarantined session adds nothing to the figures. It is counted in the `RangeSummary`'s coverage.

## What it does not do

- It does not define periods, check them, or count states, conditions, or coverage. `range-summary-contract@1` does, and this unit calls it.
- It does not attribute sessions to dates, classify stages, union overlaps, or decide standings. `derive-sleep-summary@1` did that when it built each day.
- It does not check processor versions. It checks only derivation versions (R6); the processor version is `derive-sleep-summary@1`'s to check.
- It does not average, score, or judge. No mean per night, no sleep score, no target (ADR 0041; Decision 4).
- It does not round. Durations stay whole nanoseconds; turning them into hours and minutes is presentation (Decision 3).
- It reads no clock, store, or file, stores nothing, and has no encoder or decoder of its own result (`range-summary-contract@1` Decision 12).
- It does not decide when a publication condition applies, or refresh anything.

## Interface

The module `activity_tracker_portal.compose_sleep_range` provides three frozen dataclasses, one function, one exception, and constants. It reads no clock, store, file, or network. It imports only the standard library, `range_summary_contract`, `derive_sleep_summary`, and `summary_contract`, and uses none of their private names.

**Constants.**
- `COMPOSITION_VERSION = "compose-sleep-range@1"`.
- `MEASURE = "sleep-summary"` and `RECORD_TYPE = "sleep-session"`, the pair `derive_sleep_summary` publishes.
- `SUPPORTED_DERIVATION_VERSIONS = ("derive-sleep-summary@1",)` (Decision 9).
- `STAGE_CODES = (0, 1, 2, 3, 4, 5, 6, 7)`.
- `ASLEEP_CODES`, `AWAKE_CODES`, and `UNCLASSIFIED_CODES`: re-exported from `derive_sleep_summary`, the very same objects.
- `FAILURES = ("sleep-range-input-invalid", "sleep-range-derivation-unsupported", "sleep-range-invariant-violated")`.

**Values.** Each has exactly these fields, in this order.
- `SleepFigures`, the figures of one day's body `totals` or of the range total:
  - `session_count` and `overlapping_session_count`: `int`s;
  - `covered_ns`, `asleep_ns`, `awake_ns`, `unclassified_ns`, `unstaged_ns`, `mixed_stage_ns`, and `overlap_ns`: `int` nanoseconds;
  - `stage_ns`: a tuple of `(code, nanoseconds)` pairs of `int`s, one per code of `STAGE_CODES`, in that order, 0 where the body lists no time.
- `SleepDay`, one per given day (Decision 5):
  - `local_date`: the summary's local date;
  - `primary_state`: the header's primary state;
  - `evidence_conditions`: the header's tuple, unchanged;
  - `publication_conditions`: the day's publication conditions, each once, as a tuple in `summary_contract.PUBLICATION_CONDITIONS` order;
  - `figures`: the day's `SleepFigures`, decoded from its body, or `None` when the day has no value or is withheld (R9). A valued day whose `figures` is `None` is withheld.
- `SleepRange`:
  - `composition_version`: `COMPOSITION_VERSION`;
  - `range_summary`: the `RangeSummary` that `range_summary_contract.summarize_range` returned for the same period and days, unchanged;
  - `days`: one `SleepDay` per given `RangeDay`, ascending by date. Absent dates have no entry;
  - `total`: the `SleepFigures` summed over every entry whose `figures` is not `None`, or `None` when there is none;
  - `complete`: a `bool`.

**Representations.** The `repr` of every class this unit defines shows only its class name and, for `SleepRange`, its composition version, measure, record type, and counts: the date count, the number of entries, and the number of withheld days. It never shows a date, instant, duration, count of sessions, record identity, state, or condition text. `SleepRange`'s `repr` does not render `range_summary`. `SleepFigures` and `SleepDay` show only their class name. The promise covers this unit's own classes; the published `RangeSummary` keeps its own `repr` (Residuals).

**Operations.**
- `compose_sleep_range(*, period, days) -> SleepRange`. `period` is a `range_summary_contract.RangePeriod`. `days` is an iterable of `range_summary_contract.RangeDay` (R14 says which iterables are refused).
- `SleepRangeFailure(failure)`: its `args` are exactly `(failure,)`, and it keeps the name as `failure`.

**How it uses its dependencies.**
- It calls `range_summary_contract.summarize_range(measure=MEASURE, record_type=RECORD_TYPE, period=..., days=...)` once, through its module, with the checked days of R14. The measure and record type are fixed; the caller does not pass them.
- It reads each valued date's `summary.body_bytes` as the `derive-sleep-summary@1` body layout. That unit publishes no decoder, so this unit reads the layout itself, with its own strict JSON reader and its own RFC 8785 encoder (Decision 7). The layout is:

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

- It uses `summary_contract`'s public types to check each summary's exact shape (R14). It uses no `summary_contract` function.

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

### R4 — The result values

- `SleepFigures`, `SleepDay`, and `SleepRange` have exactly the Interface's fields, in that order. `days` is a tuple of `SleepDay`s, figures are `int`s (never `bool` or `float`), `stage_ns` has eight `(int, int)` pairs, `figures` and `total` are a `SleepFigures` or `None`, conditions are tuples of `str`, and `complete` is exactly a `bool`.
- Their `repr`s follow the Interface's representation rule. The test builds each value with marker dates, instants, durations, record identities, and conditions, including a real `RangeSummary` inside a `SleepRange`, and finds no marker in any `repr` of this unit's classes.

Proposed tests: `test_sleep_range_fields_are_exact`, `test_reprs_carry_no_dates_or_health_values`.

### R5 — The shared range result

- `range_summary` equals what `summarize_range` returns for the same period and days, with this unit's `MEASURE` and `RECORD_TYPE`.
- Every check `summarize_range` makes applies here. Whatever it refuses is `sleep-range-input-invalid`: a period no builder could give, and days of another measure, outside the period, out of order or repeated, or with an unknown publication condition.
- A refusal is recognized by its exact type: `type(exc) is RangeSummaryFailure`. It is never inspected: whichever name it carries, `range-period-invalid` or `range-input-invalid`, it becomes `sleep-range-input-invalid`. A subclass of `RangeSummaryFailure`, any other exception, or a result whose type is not exactly `RangeSummary` is `sleep-range-invariant-violated` (R14).
- The suite replaces `range_summary_contract.summarize_range` with stand-ins, so the unit calls it through its module.

Proposed tests: `test_range_summary_is_summarize_ranges_result`, `test_refused_period_is_input_invalid`, `test_invalid_days_are_input_invalid`, `test_range_summary_failures_are_input_invalid`.

### R6 — Derivation versions

- Every given day's header `derivation_version` must be in `SUPPORTED_DERIVATION_VERSIONS`. Otherwise the whole range is `sleep-range-derivation-unsupported`, and nothing is returned (Decision 9).
- This holds for every given day, including a day with no value, which has no body.
- No body is read until every day's version has been checked. So a day of an unsupported version is `sleep-range-derivation-unsupported` even when its body, or another day's body, is malformed.
- The version check comes after the R5 checks: a range that `summarize_range` refuses is `sleep-range-input-invalid`, even when a day's version is unsupported.
- Processor versions are not checked. A day whose header names another processor version is composed like any other; `derive-sleep-summary@1` refuses unsupported processors when it builds the day.

Proposed tests: `test_unsupported_derivation_version_is_refused`, `test_no_body_is_read_before_every_version_is_checked`, `test_range_checks_precede_the_version_check`, `test_processor_versions_are_not_checked`.

### R7 — Reading a body

Each valued date's body is read strictly as the Interface's layout (Decision 7). Each check targets a summary the published `derive-sleep-summary@1` can never produce. Any fault is this module's own private refusal, `sleep-range-input-invalid`, for the whole range (Decision 8). The reader never relies on an exception from `int`, `json`, or a dictionary lookup to find a fault: it checks first. A body is valid exactly when all of these hold:

- **Bytes.** `body_bytes` is present, and `hashlib.sha256(body_bytes).hexdigest()` equals the header's `body_sha256`. The bytes are UTF-8 text of one JSON object that this unit parses strictly (no duplicate key, no fraction or exponent, no `NaN` or `Infinity`), re-encodes with its own RFC 8785 encoder, and finds byte for byte equal.
- **Layout.** The object has exactly the keys `sessions` and `totals`. `sessions` is a non-empty array of objects with exactly the ten keys of the Interface's session. `totals` has exactly its ten keys.
- **Forms.**
  - `record_id` is a positive decimal string with no leading zero. No two sessions share one.
  - `start_time` and `end_time` are `projection/v1` UTC instant texts: `YYYY-MM-DDTHH:MM:SS`, then nothing or a fraction of 3, 6, or 9 digits, then `Z`, a real calendar date in years 0001 to 9999. They are read as exact integer nanoseconds, never through `datetime` or a float. The start is before the end.
  - Every `..._ns` value is a decimal string: `0`, or digits with no leading zero.
  - Each `stage_ns` is an object whose keys are codes of `STAGE_CODES` written as decimal strings and whose values are positive. A code with no time is omitted.
  - `session_count` and `overlapping_session_count` are non-negative JSON integers.
- **Class and stage identities.** These hold for each session, where "covered" is its `duration_ns`, and for `totals`, where it is `covered_ns`. Write `stage[c]` for code `c`'s time in `stage_ns`, 0 when omitted. They follow from how `derive_sleep_summary._figures` splits each stretch of time by the set of stage codes covering it: an empty set is unstaged, one code is that code's stage time, two or more is mixed; any asleep code makes it asleep, otherwise any awake code makes it awake, otherwise it is unclassified.
  - (a) `asleep_ns + awake_ns + unclassified_ns` equals the covered time;
  - (b) `unstaged_ns + mixed_stage_ns + stage[0] + … + stage[7]` equals the covered time;
  - (c) `unclassified_ns == unstaged_ns + stage[0]`, because time is unclassified only when no stage, or only the unknown stage, covers it;
  - (d) `asleep_ns >= stage[2] + stage[4] + stage[5] + stage[6]` and `awake_ns >= stage[1] + stage[3] + stage[7]`, because time one asleep or awake code alone covers is in that class.

  Together, (a)–(c) give `asleep_ns + awake_ns == mixed_stage_ns + stage[1] + … + stage[7]`. So with (d), the two classes' time beyond their single-code time is never negative and adds up to the mixed-stage time. A one-second session of code 5 reported as one second awake and none asleep meets (a)–(c) and fails (d).
- **Sessions and totals.**
  - A session's `duration_ns` is its end minus its start.
  - Sessions are ordered by start, then end, then record identity as numbers.
  - `totals.session_count` is the number of sessions, and equals the header's `coverage.contributing`.
  - `totals.covered_ns` is the length of the union of the sessions. `totals.overlap_ns` is the sum of their durations minus `covered_ns`. `totals.overlapping_session_count` is the number of sessions that overlap another listed session. Intervals are half-open, so sessions that only touch do not overlap.
  - When no two sessions overlap, every figure of `totals`, including each stage code's, is the sum of the sessions' figures.

Every day without a value must have no body: its `body_bytes` and its header's `body_sha256` are both `None`. Otherwise the range is `sleep-range-input-invalid`.

The reader is checked against real bodies. The suite derives bodies with the published `derive_sleep_summary` over `derive-sleep-summary@1`'s generated histories and its large day, and every one must be read. Before Gate A, the drafter's check read 638 such bodies, holding 1,256 sessions; 180 had mixed-stage time, and on the large day both classes took part of it. The suite also reads this unit's own source statically and refuses any certain import or use of a private name of `summary_contract` or another published module, so the reader cannot depend on them. Uncertain names, non-literal import arguments, star imports, `exec` or `eval`, private names computed at run time, and modules reached through `sys.modules` are left to implementation review.

Proposed tests: `test_body_bytes_must_be_strict_canonical_json`, `test_body_layout_is_exact`, `test_body_figures_must_agree`, `test_class_durations_cover_their_stage_codes`, `test_body_must_agree_with_its_header`, `test_days_without_a_value_carry_no_body_or_digest`, `test_real_derived_bodies_are_read`, `test_body_reader_uses_no_summary_contract_helpers`.

### R8 — Which days contribute

- The candidates are the `RangeSummary`'s `valued_dates`: the dates whose summary is `measured` or `partial` (`range-summary-contract@1` Decision 2).
- A candidate contributes its whole body. A `partial` day's body lists only its contributing sessions and their figures; its unresolved, failed, quarantined, Policy-Pending, and in-conflict records are in the manifest, not the body. So the whole body is safe to sum (Decision 1).
- A day with publication conditions, such as `refresh-failed`, `conflicted`, or `newer-evidence-pending`, contributes like any other. Its entry shows its conditions, they are counted in the `RangeSummary`, and the range is not complete.
- `missing`, `failed`, `quarantined`, `policy-pending`, and `unresolved` days have an entry with no figures. Absent dates have no entry. No absent or no-value date becomes zero.

Proposed tests: `test_measured_and_partial_days_contribute_whole_bodies`, `test_days_with_publication_conditions_contribute`, `test_days_without_a_value_add_nothing`, `test_absent_dates_add_nothing`.

### R9 — No session time counted twice across dates

`derive-sleep-summary@1` makes a session that overlaps a session of another wake date unresolved on both dates. So two current daily summaries never list colliding sessions. Two can collide when one date keeps a prior result, for example with `refresh-failed`, after a session moved to a neighbouring date, or when a neighbour's refresh was missed. This unit checks it anyway (Decision 2).
- Two sessions listed in the bodies of two different valued dates **collide** when they have the same `record_id`, or when their half-open intervals overlap.
- Every valued date that lists a colliding session is **withheld**: its entry's `figures` is `None`, and nothing of its body is summed. All the dates involved are withheld; none is preferred.
- Collisions are found once, over the bodies of all valued dates in the range. Withholding one date does not release another.
- A valued day is withheld exactly when its entry's `figures` is `None`.
- Withholding does not change the `RangeSummary`.
- Collisions are found only among dates in the range. So widening a range can withhold a night that a narrower range shows (Decision 2).

Proposed tests: `test_cross_date_overlap_withholds_both_dates`, `test_repeated_session_withholds_both_dates`, `test_touching_sessions_do_not_collide`, `test_current_derivations_never_collide`, `test_withheld_days_are_valued_days_without_figures`.

### R10 — Day entries and the range total

- `days` has one `SleepDay` per given `RangeDay`, in ascending date order, and nothing for an absent date. Each carries its date, the header's primary state and evidence conditions, and the day's publication conditions, each once, in `summary_contract.PUBLICATION_CONDITIONS` order.
- A valued day that is not withheld carries its body's `totals`, decoded exactly: each duration as an `int`, and `stage_ns` with all eight codes, 0 where the body omits a code. Every other entry's `figures` is `None`.
- `total` is the exact sum, figure by figure, of the entries' figures, including each stage code's. It is `None` when no entry has figures: no zero stands in for nothing.

So, exactly, for each entry's figures and for `total`:
- `asleep_ns + awake_ns + unclassified_ns == covered_ns`, and `unstaged_ns + mixed_stage_ns +` the sum of `stage_ns` `== covered_ns`;
- `covered_ns` is the length of the union of every summed session, because no two summed sessions of different dates overlap (R9);
- `overlap_ns` is same-date overlap only, counted once in `covered_ns`.

Figures are Python `int`s with no cap. Nothing is rounded, scaled, or converted (Decision 3).

Proposed tests: `test_day_entries_follow_the_given_days`, `test_figures_are_exact_sums`, `test_stage_breakdown_lists_every_code`, `test_figures_partition_covered_time`, `test_long_ranges_stay_exact`, `test_range_without_summed_days_has_no_total`, `test_generated_ranges_match_the_model`.

### R11 — Completeness

`complete` is `True` exactly when `range_summary.complete` is `True` and no valued day is withheld (Decision 10). It never claims more than `range_summary.complete`.

Proposed tests: `test_complete_requires_a_complete_range_and_nothing_withheld`.

### R12 — A plain value

`SleepRange` carries no bytes, digest, watermark, mean, ratio, score, or per-session list (Decisions 4 and 5). Its entries carry each date's totals only. This unit has no encoder or decoder of its own result.

Proposed tests: `test_no_public_name_offers_bytes_mean_or_score`.

### R13 — Scale

A range has at most 366 dates (`range-summary-contract@1`), and a day has no session limit. The collision check sorts the sessions once. The suite composes a 366-date range of 40 sessions a day and checks its result against the model. It asserts no duration; only the subprocess timeout of the purity tests bounds a run.

Proposed tests: `test_full_year_is_composed`.

### R14 — Failure boundary

This is the boundary the four derive units settled on over four implementation-review rounds, with one deliberate change in phase two: in the derive units an unexpected exception after the checks is input-invalid; here it is `sleep-range-invariant-violated` (amended at Gate A on 2026-12-01 after the recommendation reviewers' takes).

**Phase one: take and check the input.** Before anything compares, hashes, orders, or reads a value, the boundary:
- refuses `days` before iterating it when it is a `str`, `bytes`, `bytearray`, any `collections.abc.Mapping` (even an empty one), `None`, or a bare `RangeDay`. Any other iterable is copied to a tuple, once;
- copies each day's `publication_conditions` to a tuple. It must be exactly a `list`, `tuple`, `set`, or `frozenset` of exact `str`s;
- checks exact types, recursively. `type(x) is T`, never `isinstance`, so a subclass is refused:
  - `period` is exactly a `RangePeriod`, with a `str` kind and two `date`s;
  - each day is exactly a `RangeDay`;
  - each summary is exactly a `HealthSummary`, with `bytes` header and manifest, `bytes` or `None` body, and a `str` digest;
  - its header is exactly a `SummaryHeader`: `str` text fields, a `date` local date, an `int` or `None` policy identity, tuples of `str`, a `str` or `None` body digest, a `Coverage` of `int`s, and a `DataWatermark` whose positions are a tuple of `DeliveryPosition`s with a `str` installation, an `int` sequence, and `datetime`s whose `tzinfo` is `datetime.timezone.utc` itself, checked by identity; `summary_contract` always emits UTC. `bool` is never an `int`, and `datetime` is never a `date`;
- builds fresh `RangeDay`s from the checked summaries and condition tuples. Only these reach `summarize_range`.

Any exception in phase one, whatever its type, name, or content, is `sleep-range-input-invalid`. The boundary never inspects it: not its type beyond the control classes below, its `args`, its attributes, or its `str`.

**Phase two: compose.** After phase one no caller code can run. Exceptions are classed by where they arise, never by their content:
- an exception whose type is exactly this module's private refusal class, raised by module code, carries its own name, one of `FAILURES`. Every body fault (R7) is raised this way, as `sleep-range-input-invalid`;
- an exception whose type is exactly `RangeSummaryFailure`, from `summarize_range`, is `sleep-range-input-invalid`;
- anything else is `sleep-range-invariant-violated`: an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency, including a subclass of `RangeSummaryFailure`, an exception group, another `BaseException`, or a `summarize_range` result whose type is not exactly `RangeSummary`.

**What the names mean.** `sleep-range-input-invalid` means the input could not be composed. That includes any refusal a dependency gave, which may itself hide a defect in that dependency, because the published dependencies translate their own defects into their refusal. `sleep-range-invariant-violated` means an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency. Neither name claims more.

**Precedence.** Phase-one faults come first, then `summarize_range`'s refusal, then an unsupported derivation version (R6), then body checks (R7).

**Process control.** `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`, and their subclasses, propagate unchanged. Every other `BaseException`, including `ExceptionGroup` and `BaseExceptionGroup`, even one that wraps a `KeyboardInterrupt`, is `sleep-range-input-invalid` in phase one and `sleep-range-invariant-violated` in phase two.

**The outward failure** is a fresh `SleepRangeFailure`:
- `failure` is the module's own constant, the very object in `FAILURES`;
- `args == (failure,)` and `vars(failure) == {"failure": failure}`;
- `__cause__` and `__context__` are `None`, also when the call is made inside a caller's `except` block, a generator's `throw`, or a context manager's `__exit__`;
- no traceback frame after the caller's own holds an input object, including the boundary's own frame, and its locals, formatted with `TracebackException(capture_locals=True)`, carry no marker.

Proposed tests: `test_failures_carry_only_their_name`, `test_days_containers_are_refused_before_iteration`, `test_caller_raised_exceptions_are_input_invalid`, `test_forged_refusals_are_input_invalid`, `test_poisoned_exception_subclasses_are_never_inspected`, `test_non_control_base_exceptions_and_groups_are_input_invalid`, `test_process_control_propagates`, `test_subclassed_values_are_refused_before_their_hooks_run`, `test_active_handler_throw_and_exit_contexts_are_discarded`, `test_dependency_defects_are_invariant_violated`, `test_failure_precedence_is_pinned`, `test_named_failures_are_the_module_constants`.

What the R14 tests cover:
- **Containers.** `days` given as `""`, `b""`, `bytearray()`, `{}`, a non-empty mapping, a mapping type that is not a `dict`, `None`, or a single `RangeDay`, each refused without being iterated.
- **Caller-raised exceptions.** `days` raises from `__iter__` or `__next__`, with a payload that is a marker string, a dictionary holding one, or a `str` subclass equal to a failure name and carrying a marker.
- **Forged refusals.** `days` raises a `SleepRangeFailure`, this module's private refusal, a `RangeSummaryFailure`, or a `SummaryContractFailure`, each carrying a valid name such as `sleep-range-derivation-unsupported` or `range-period-invalid`. Each is `sleep-range-input-invalid`.
- **Poisoned subclasses.** Subclasses of the public failure and the private refusal whose `args`, `failure`, or `__str__` raise.
- **Exotic exceptions.** A plain `BaseException` subclass, a `BaseExceptionGroup`, an `ExceptionGroup`, and a group wrapping a `KeyboardInterrupt`, raised by `days`.
- **Process control.** Each of the three control classes and a subclass of each propagate as that exact type, in a normal call and inside a caller's handler.
- **Subclassed values.** Subclasses of `str`, `int`, `date`, `datetime`, `tuple`, `list`, and `frozenset` whose `__eq__`, `__hash__`, `__len__`, `__bool__`, `__lt__`, or `__iter__` record the call and raise, placed in every field above; subclasses of `RangePeriod`, `RangeDay`, `HealthSummary`, and `SummaryHeader` whose `__getattribute__` records and raises; a `tzinfo` of another class, and a `timezone` equal to UTC that is not `datetime.timezone.utc` itself. Each is `sleep-range-input-invalid`, and no hook is called.
- **Dependency defects.** With checked input, `range_summary_contract.summarize_range` is replaced by a stand-in that raises a subclass of `RangeSummaryFailure`, a `ValueError`, an `ExceptionGroup`, or a plain `BaseException` subclass, each carrying a marker, or that returns `None` or an object of another type. Each is `sleep-range-invariant-violated`, with no marker reachable.
- **Precedence.** One call per pair of faults: a phase-one fault with a range the stand-in refuses; a refused range with an unsupported derivation version; an unsupported version with a malformed body. The earlier fault's name wins each time.
- **Module constants.** A real refusal of each name: `sleep-range-input-invalid` for a period no builder could give, a day of another measure, and a malformed body; `sleep-range-derivation-unsupported` for an unsupported version; `sleep-range-invariant-violated` through the stand-in above. Each failure's `failure` is the module's constant object.

## Decisions for the Operator

Each item gives the recommendation. Where the Operator amended one at Gate A on 2026-12-01, the item says so and keeps the earlier recommendation as history.

1. **Which days the Sleep figures use, and how much of each.**
   - **Recommended:** every date with a usable value under `range-summary-contract@1` (`measured` or `partial`), whatever its publication conditions, contributes its whole body, unless R9 withholds it. A `partial` day's body already lists only its contributing sessions, so all of it is safe. A day kept with `refresh-failed` or `conflicted` is the prior trusted result that ADR 0030 allows when qualified; its entry shows the condition, it is counted, and the range is not complete.
   - Alternative: `measured` days only. Every partial night would vanish from the figures, though its contributing sessions are sound.
   - Alternative: give `partial` days' totals separately from `measured` days'. Twice as many numbers; each entry already shows its day's state.
   - Alternative: leave out days with publication conditions. An ordinary refresh would empty the range, and this would contradict `range-summary-contract@1` Decision 2.

2. **Sessions that collide across dates.**
   - **Recommended:** withhold every date that lists a colliding session (same record, or overlapping time): its entry has no figures. Current derivations never collide, so this only fires for a kept stale result or a missed refresh, and then it stops the same night being counted twice without choosing which date is right.
   - Alternative: withhold only the date that carries a publication condition, and keep the other. It usually picks the fresher result, but needs a further rule when both or neither carry one.
   - Alternative: refuse the whole range. Loud, but one stale night blanks a year.
   - Alternative: trust `derive-sleep-summary@1` and check nothing. A stale kept result could count a session twice, which the scope-map row forbids.
   - Consequence: a withheld date's sessions add nothing, so the total is lower than the valued dates would give. `complete` is false (Decision 10), and the view can show which days are withheld from their entries.
   - Consequence, accepted at Gate A on 2026-12-01 after the recommendation reviewers' takes, and recorded so presentation can label it: collisions are found only inside the range, so widening a range can withhold a night that a narrower range shows.

3. **How durations are represented.**
   - **Recommended:** exact whole nanoseconds as Python `int`s, summed with no cap, as the derive body writes them. Hours and minutes are for the presentation to show, and never feed back.
   - Alternative: decimal strings, as in the body. Exact too, but the value is only ever in memory (`range-summary-contract@1` Decision 12), where an `int` is already exact.
   - Alternative: seconds or minutes. That rounds, which ADR 0025 rules out.

4. **No average per night.**
   - **Recommended:** no mean, ratio, or score. A mean needs a denominator (summed dates, valued dates, or all dates), and each choice says something different about nights with no evidence. ADR 0041 asks for durations and counts "without a sleep score".
   - Alternative: an exact mean per summed date, as a fraction (numerator and denominator in nanoseconds and dates). Easy to add, but the view would then show an average that silently ignores absent, missing, failed, and withheld nights.
   - Consequence: a later version can add a mean once the Operator chooses its denominator.

5. **Per-day entries, but no per-session list.**
   - **Recommended, amended at Gate A on 2026-12-01 after the recommendation reviewers' takes:** one `SleepDay` for every given day, ascending, with its date, primary state, evidence conditions, publication conditions, and its figures, which are `None` when the day has no value or is withheld. Absent dates have no entry. The range `total` is `None` when no entry has figures. A chart can then mark the particular day that is partial, stale, missing, failed, or withheld from the result alone, which range-wide counts cannot do. The entries replace the earlier `summed_days` and `withheld_dates`. The four compose units share this shape. No list of individual sessions is carried: each night's sessions stay inspectable in its daily summary.
   - The earlier recommendation, kept as history: one entry per summed date with its totals only, and the withheld dates listed separately. A chart could not tell a `partial` or `refresh-failed` day from the result.
   - Alternative: carry every summed session (record, start, end, and figures). Up to 366 days of sessions repeated from the inputs, for a list no range view needs yet.
   - Alternative: totals only, with no per-day entries. Smaller, but presentation would have to parse each body to draw daily points, which ADR 0019 says range views show first.
   - Alternative: a zero `total` when no date is summed. A chart could not tell "no sleep recorded" from "nothing to sum".

6. **Awake and out-of-bed time.**
   - **Recommended:** keep `awake_ns` as the one awake or out-of-bed class that ADR 0041 and `derive-sleep-summary@1` Decision 7 define, and also carry `stage_ns` for each of the eight stage codes, as the body does. Awake (1), out of bed (3), and awake in bed (7) then stay visible separately, and so do light, deep, and REM, without this unit choosing anything where codes overlap (`mixed_stage_ns`). The class and stage breakdowns are two views of the same time and are never added together.
   - Alternative: class totals only. Simpler, but out-of-bed and deep or REM time are lost from the range.
   - Alternative: split the awake class into awake and out of bed. This reverses the derive unit's class rule for ranges only.

7. **How this unit reads a body.**
   - **Recommended, amended at Gate A on 2026-12-01 after the recommendation reviewers' takes:** a strict reader in this unit, as R7 sets out, tightened in three ways. It parses and re-encodes canonical JSON itself, with no `summary_contract` private helper. Each class must cover at least its single-code stage time, identity (d), so a session of deep sleep cannot be reported as awake. And every day without a value must carry no body and no body digest. It is proven against real `derive-sleep-summary@1` bodies, not only hand-built ones.
   - The earlier recommendation, kept as history: the same reader with identities (a)–(c) only, canonical JSON "under `summary-contract@1`'s rules", and no-value days not read at all. A one-second deep-sleep session reported as awake passed it.
   - Alternative: ask for `derive-sleep-summary@2` with a public body decoder first, and use it here. The layout would be known in one place, but this unit would wait for a new derive version.
   - Alternative: a lenient reader of the `totals` only. Less code, but a wrong or tampered body could be summed.
   - Consequence: the layout is known in two places. A change to it needs a new derivation version, which R6 refuses until this unit is updated. Anywhere the reader is stricter than the writer, every range containing that night is refused, so the suite runs it over real derived bodies (R7).

8. **A malformed body.**
   - **Recommended:** refuse the whole range with `sleep-range-input-invalid`. A summary built or decoded by `summary-contract@1` has its body digest bound to its header, so a bad body is a defect upstream, not a state of the evidence. Hiding it as one "unusable" night would make the defect easy to miss. Withholding is kept for two readable dates that collide, so the two outcomes stay apart.
   - Alternative: count the day as unusable, list it, and sum the rest. The view stays up, but a defect looks like data.
   - Alternative: a separate failure name, such as `sleep-range-body-invalid`. Clearer in diagnostics, at the cost of one more name; the defect is the same kind as other bad input.
   - Consequence: the failure carries no date, so it does not say which day is bad. Presentation can find it by composing shorter ranges.

9. **A day from a derivation version this unit does not read.**
   - **Recommended:** refuse the whole range with `sleep-range-derivation-unsupported`, checking every given day before any body is read. Only `derive-sleep-summary@1` is supported. Processor versions are not checked here.
   - Alternative: check only valued days, whose bodies are read. A no-value day of an unknown version would still be counted by state, but its states might mean something new.
   - Alternative: count the day as unusable and sum the rest. The range stays up during a mixed-version period, but its figures quietly leave out nights.
   - Alternative: read any version whose body looks the same. A derivation whose rules changed but whose layout did not would be summed as if nothing had changed.
   - Consequence: from the first `derive-sleep-summary@2` summary, every Sleep range is refused until a `compose-sleep-range@2` that reads it is published, and that version must still read `@1` days, because a prior result kept with `conflicted` may come from `@1` (Residuals).

10. **The `complete` flag.**
    - **Recommended:** `complete` is true exactly when the `RangeSummary` is complete and no valued day is withheld. It never claims more than `range-summary-contract@1`'s flag, and it does not stay true when the total leaves out a night. Of the four compose units only Sleep has this flag, and `range_summary.complete` stays readable beside it and can differ; presentation reads this one for Sleep.
    - Alternative: no flag of its own; the view reads `range_summary.complete` and the entries. A view that reads only the first could call a range complete while a night is left out.

11. **What the caller gives this unit.**
    - **Recommended:** a `RangePeriod` from a `range-summary-contract@1` builder and an iterable of `RangeDay`s, as `summarize_range` takes them. `portal-state-presentation` gives them, from daily summaries it reads through `operational-store@9`; `refresh-summary-state` never calls this unit. The measure and record type are fixed here. All the range checks are `summarize_range`'s, called once, not repeated.
    - Alternative: decoded stored bytes, decoded here. Every range would decode up to 366 headers and manifests; whether presentation reads decode stored summaries is for `operational-store@9` and the presentation units.
    - Alternative: the caller passes a `RangeSummary` it already computed, with the days. It could pass one that does not match the days.

12. **A direct dependency on `summary-contract@1`.**
    - **Recommended:** depend on `summary-contract` at version 1, as well as `range-summary-contract` and `derive-sleep-summary`. R14 checks the exact public types `HealthSummary`, `SummaryHeader`, `Coverage`, `DataWatermark`, and `DeliveryPosition`, so the module imports `summary_contract`. Every published unit declares the units it imports. At Gate A on 2026-12-01, after the recommendation reviewers' takes, the reason was narrowed: the draft also cited `summary-contract@1`'s canonical JSON rules, but this unit now reads JSON itself (Decision 7) and uses no `summary_contract` function.
    - Alternative: the two dependencies the scope-map row first listed, reaching `summary_contract` through the other two modules. The import would be real but undeclared.
    - Consequence: the scope-map row's "Depends on" cell lists `summary-contract`. It was added ahead of Gate A for all four compose units.

13. **Three failure names.**
    - **Recommended:** the three names all four compose units share, aligned across them before Gate A: `sleep-range-input-invalid`, an invariant refusal; `sleep-range-derivation-unsupported`, a refusal, because a version upgrade is not a caller defect (Decision 9); and `sleep-range-invariant-violated`, an invariant refusal. None carries a date or value. At Gate A on 2026-12-01, after the recommendation reviewers' takes, their meaning was amended to claim no more than a compose unit can see (R14). `sleep-range-input-invalid` means the input could not be composed, including any refusal a dependency gave, which may hide a defect in that dependency. `sleep-range-invariant-violated` means an unexpected exception in this unit's own code, or an unexpected exception type or result from a dependency. A dependency's refusal is recognized by its exact type and never inspected.
    - The earlier wording, kept as history: input-invalid for "any fault in the caller's input", and invariant-violated for "any other exception from a dependency called on checked input". The published dependencies turn their own defects into their refusals, so input-invalid could not prove a caller fault.
    - The first draft recommended `sleep-range-period-invalid`, a refusal, for a refused period, and no invariant name. It was replaced before Gate A to match the other three units. A bad custom range is still refused, as `range-period-invalid`, by the `range-summary-contract@1` builder before this unit is called.
    - Alternative: keep `sleep-range-period-invalid` as well. A view could tell a refused period from other bad input at this unit, at the cost of a name the other compose units do not have.
    - Alternative: pass `range-summary-contract@1`'s two names through. The caller would need to catch two exception classes, and the names would not say which unit refused.
    - Alternative: no invariant name; any unexpected exception is `sleep-range-input-invalid`, as in the derive units. A defect in this unit would then look like bad input.

## Ground rules

- **Data.** Python only. Tests build daily summaries with the published `derive_sleep_summary.derive_sleep_summary`, from Canonical Revisions built by the published `interpret_source_projection.interpret` and `interpret_sleep_session.PROCESSOR` from synthetic `projection/v1` Sleep Session projections. Malformed bodies, stray bodies on no-value days, other processor versions, and unsupported derivation versions are built with `summary_contract.build_summary`, which accepts any canonical body, or by replacing fields of a built summary. All identities, origins, instants, and dates are synthetic. No store is opened.
- **Model.** The suite has its own model. For each fixture day it computes the day's figures from the session and stage instants with an integer sweep, checks that the derive unit's body agrees, and computes the entries and the total from those figures, never from the bodies. It runs on generated histories with sessions across midnight, same-date overlaps, mixed-stage time, collisions across dates, and every primary state.
- **Dates.** Fixed `today` values, never the clock.
- **Markers.** Synthetic markers in record identities, instants, origins, durations, conditions, and dates show that no failure or `repr` of this unit's classes carries them.
- **Unbound inputs, reviewed rather than frozen.** The binding is the contract, this spec, the suite, the runner, and the effects declaration. These stay outside it:
  - `docs/governance/scope-map.md`, read by R1's scope-map test;
  - the published code, contracts, and packs of `range-summary-contract@1`, `derive-sleep-summary@1`, `summary-contract@1`, `interpret-sleep-session@1`, and `interpret-source-projection@1`, which their own bindings freeze;
  - the execution environment: `uv`, `pyproject.toml`, `uv.lock`, and the managed Python;
  - `tests/governance/test_compose_sleep_range_contract.py`, which the governance suite runs and this runner does not.

## Freeze prerequisites

After Gate A, the executable pack adds:
- the suite `tests/acceptance/test_compose_sleep_range_1.py`: 60 tests, one per proposed name in R1–R14, grouped by requirement;
- the runner `tests/acceptance/run_compose_sleep_range_1.sh`, which runs only this suite;
- no fixture files. The suite builds every revision and daily summary as it runs. For realistic days it imports the generators of the published `derive-sleep-summary@1` suite, `tests/acceptance/test_derive_sleep_summary_1.py` (its synthetic nights, generated histories, large day, and the published processor calls behind them), which that unit's own binding freezes. It runs none of that suite's tests. It uses that suite's model only to learn which sessions of a derived day contribute; every compose figure, collision, and entry is computed separately here;
- the Interface stub `src/activity_tracker_portal/compose_sleep_range.py`:
  - the real constants, with the three code tuples imported from `derive_sleep_summary`, so they are the same objects, and `__all__` listing exactly the Interface's names;
  - the real frozen dataclasses `SleepFigures`, `SleepDay`, and `SleepRange`, with the Interface's fields in its order and the Interface's representations: `SleepFigures()` and `SleepDay()`, and for `SleepRange` its composition version, measure, record type, date count, number of entries, and number of withheld days;
  - the real `SleepRangeFailure`, which also keeps its name as `failure`;
  - `compose_sleep_range`, with the Interface's keyword-only signature, raising `NotImplementedError("compose-sleep-range@1")`.

**RED, against the stub.**
- 10 tests pass, because they read only the contract, the effects declaration, the scope map, the constants, the dataclasses, which they build directly, the Interface's call signature, or the unit's source text: the three R1 tests, the two R3 tests, `test_values_are_frozen`, `test_sleep_range_fields_are_exact`, `test_reprs_carry_no_dates_or_health_values`, `test_body_reader_uses_no_summary_contract_helpers` (a static check of the stub's source), and `test_no_public_name_offers_bytes_mean_or_score`.
- The other 50 fail, with 1,091 failing entries, counting subtests: 1,055 errors and 36 failures. No sub-case is skipped. Every one is the stub's `NotImplementedError`. The 36 failures are the subtests of `test_process_control_propagates`, which catches any exception and finds a `NotImplementedError` where it expects the control exception to propagate.
- `tests/unit` (205 tests at round 5), `tests/governance` (147), and the bound runners of `range-summary-contract@1` (58), `derive-sleep-summary@1` (69), and `summary-contract@1` (60) still pass.

**Passability.** Before freeze, a throwaway reference implementation, kept outside the repository, passes all 60 tests with no skips, in 15 to 50 s on the drafting machine depending on load (48 s at round 5), including R7's reader over every real derived body. At round 5, 139 incorrect implementations were each run against the suite, and each fails at least one test; none survives. Four more, which earlier rounds refused, now pass because their private access is deferred to implementation review (Gate B round 4 resolutions). Forty-seven legitimate variants pass. Twelve of them show visible sub-case skips, each with its reason, and only where a dependency or private class cannot support an optional probe: three range refusals that cannot change or delete `failure`, Astra's validating setter, five round-5 getter and deleter variants (including Astra's `descriptor` control alone and combined with her anchor control), the sealed private refusal (in Astra's form and mine), and the private signal that cannot be allocated. For example, Astra's `descriptor` control skips four sub-cases of `test_range_summary_failures_are_input_invalid`: two deletions whose verifying read raises `IndexError`, and two assignments refused with `AttributeError`. They include:
- the reference itself, which looks up `hashlib.sha256` at call time;
- the reference with `slots=True` on all three dataclasses, or with `hashlib.sha256` bound at import;
- the reference with a private refusal whose constructor requires its name, whose `__init__` or `__new__` requires two arguments, or which derives from `OSError`;
- the reference with exact-type dispatch through a table and prebound constructors;
- the reference with local bindings that shadow a module name;
- GPT 6.2 Astra's round-2 controls: a two-function reader, an `OSError` private refusal, and a published `RangeSummaryFailure` whose `__new__` takes its documented `failure` argument;
- from round 3:
  - a private refusal that refuses subclassing, or that defines its own `args` property;
  - a published `RangeSummaryFailure` whose constructor requires a string;
  - a `RangeDay` that takes a digest during its own construction, with this unit's digest looked up at call time or bound at import;
  - Astra's round-3 controls: a `nonlocal` reader rebound to the unit's own reader; a range refusal whose `failure` is a read-only property, or which has none; a Range dependency that hashes on every call; slotted range values; a Summary module without `__all__`; a sealed private refusal; a private signal that cannot be allocated (visible skips); and private refusals with a two-argument `__init__` or `__new__`;
- from round 4:
  - a range refusal that keeps `failure` in a slot, or whose `failure` survives deletion;
  - this unit imported through a literal relative anchor;
  - Astra's round-4 controls: a `nonlocal` reader switched by a call to the unit's own reader; a relative `__import__` of the unit itself through `globals()`; a range refusal with a validating `failure` setter; a private refusal deriving the public failure with its own `args` property; and a `RangeDay` that hashes during construction, with this unit's digest looked up at call time or bound at import;
  - Astra's round-3 and round-4 independent implementations;
- from round 5:
  - range refusals whose `failure` getter raises `KeyError` or `ValueError` after deletion, or whose setter and deleter raise a non-control `BaseExceptionGroup`;
  - a scalar `fromlist`, and unpacked `**options` import arguments, both deferred;
  - Astra's round-5 controls: an unpacked globals anchor resolving to the standard library, one resolving to the composer itself, a range refusal whose getter raises `IndexError` after deletion, and the last two together. They include every case the draft listed:
- a reader without identity (d), or with (c) or the disjoint-sum check dropped;
- a reader that uses `summary_contract`'s private helpers;
- a stray body or digest on a no-value day accepted;
- withholding only one of two colliding dates, or releasing a date when another is withheld;
- `total` as zeros with nothing summed;
- entries for absent dates, or no entry for a no-value day;
- publication conditions left in the caller's order;
- a `RangeSummaryFailure` subclass, or a non-`RangeSummary` result, treated as input-invalid;
- `days` given as `{}` or `""` accepted as an empty range;
- an equal-to-UTC `timezone` that is not `datetime.timezone.utc` accepted;
- a processor-version check.

They also include, from round 5: GPT 6.2 Astra's 23 single-fault mutants of her round-5 independent implementation, and her focused `need-args`, `need-name`, and `fromlist-private` variants; a private read hidden behind a subscript-target assignment; `getattr` through a `builtins` alias and `vars` through an assigned alias; and an undeclared project module imported statically or through a package `fromlist`. From round 4: a literal `fromlist` naming a private submodule or a private name of a module; `vars(N).get` and `N.__dict__.get` of a private helper; a relative `import_module` of a private module with a literal anchor; an assigned `__import__` with a `fromlist` followed by a private read; and Astra's round-4 `fromlist-private`, `need-args`, and `need-name` variants. From round 3: an own digest fault swallowed and the header trusted; private helpers reached through a `nonlocal` or `global` import, or through a class-body import; a keyword `import_module`, a `builtins.__import__` alias, or an assigned `import_module` result followed by a private read; an exact dependency refusal classified as input-invalid only with non-empty `args`, or only with a `failure` attribute; and each of GPT 6.2 Astra's round-3 single-fault variants. Earlier rounds add: an own private refusal raised by the dependency trusted; an exact dependency refusal's payload read; `os.environ` or `os.environb` copied, or read through `dict()`, during the call; one cached failure per name; a module-level assignment alias to a private helper; an `import_module` alias of a private module; GPT 6.2 Astra's archived direct use of a private normalizer; record identities ordered, or collisions keyed, through `float()`; a direct call to, a fully qualified reference to, or a `getattr` of a private `summary_contract` helper, and an import from a private module; caller or dependency exceptions inspected through `repr` or `args`; `os.environ` or `os.environb` bound at import and read during the call; a positional call accepted; a field with a default; record identities capped in length, ordered through `int()`, ordered as text, or compared through `int()`; `bool` coverage counts accepted; an exception in the unit's own digest call mapped to input-invalid; only same-record or only overlapping collisions withheld; touching sessions treated as colliding; an unexpected exception after the checks treated as input-invalid; a forged phase-one refusal honoured; `days` given as a mapping iterated; derivation versions checked only on valued days, after the bodies, or before `summarize_range`; a malformed body withheld instead of refused; days with publication conditions, or `partial` days, left out of the sum; the digest or the canonical re-encoding unchecked; `complete` true while a day is withheld, or recomputed from the states; sums through `float`; `stage_ns` listing only the codes present; the failure's context kept; the inputs left in the boundary frame's locals; a clock read on a refusal path; an `os.environb` read; Unicode digits accepted; `true` accepted as a count; identities ordered as text; impossible calendar dates read by field arithmetic; a 5000-digit decimal or a deeply nested body escaping as an unexpected exception; process control swallowed; `summarize_range` bound at import instead of called through its module; the caller's `RangeDay`s passed on instead of fresh ones; `isinstance` instead of exact types; a `datetime` accepted as a date; a value-bearing `repr`; `range_summary` rendered in `SleepRange`'s `repr`; the contributing count unchecked; a zero-length session or a zero stage time accepted; and the evidence conditions dropped from the entries.

**How the suite checks figures.** The suite writes its own model. An integer sweep over each fixture's session and stage instants gives every figure: covered, asleep, awake, unclassified, unstaged, mixed-stage, each stage code's time, and the same-date overlap. It writes the body layout from that sweep for the summaries it builds, and for every derived day it first checks that `derive-sleep-summary@1`'s body is exactly the body the sweep writes. Collisions come from a separate pairwise check over the dates whose session spans meet, and the entries, total, and `complete` follow from these, never from a body or the unit's output. `range_summary` is compared with the published `summarize_range`'s result for the same period and days. Ranges cover:
- the worked example above, exactly;
- real derived days: 120 of the derive pack's generated histories, each derived on its seven dates and composed as one range, which read 203 bodies holding 329 sessions, 57 of them with mixed-stage time, and the large day of 200 overlapping sessions of 500 stages, where both classes take part of the mixed time; instant texts of 0, 3, 6, and 9 fraction digits; and a derived day whose record identity has 5000 digits;
- 80 seeded generated ranges of 1 to 31 dates with every primary state, publication conditions, absences, partial days, and injected collisions (the same session on two dates, an overlapping session, a repeated identity at another time) and touching sessions; together they withhold 67 dates in 24 ranges;
- a full calendar year of 366 dates and 40 sessions a day, with same-date overlaps, mixed stages, and two cross-date collisions;
- 366 dates of one 27-year session each, end to end, whose total passes 2**64 nanoseconds.

**Refinements the tests pin beyond the approved text.** These are the drafter's choices, for the approver to confirm or escalate. None changes approved semantics, and no test needed a change to them.
- The call to `summarize_range`:
  - *settles*: it is called exactly once, by keyword, with exactly `measure`, `record_type`, `period`, and `days`. Each day passed is a new `RangeDay` holding the caller's very summary object and its publication conditions as a `tuple` in the caller's order.
  - *settles*: `range_summary` is the very object `summarize_range` returned, and `complete` follows its flag: when it returns a `complete` of false, the Sleep range is not complete either.
- Failure classes:
  - *settles*: an exception of this module's own failure class or private refusal class, raised by the range dependency, is `sleep-range-invariant-violated`, because it was not raised by module code. The suite finds the private refusal class as any private `BaseException` subclass the module itself defines, and forges instances without calling its constructor. So are a `SummaryContractFailure`, a `StopIteration`, and an `ExceptionGroup` wrapping a `RangeSummaryFailure`, which follow from the exact-type rule.
  - *settles*: an unexpected exception in the unit's own reading is provoked through `hashlib.sha256`, which R7 names for the body digest. The suite replaces it during the call so that it raises only when its immediate caller is this unit's own module; any other caller, including a dependency that takes a digest internally, gets the real digest. `summarize_range` returns its genuine result, computed beforehand. The suite records whether the injected digest ran. If it ran, the failure must be `sleep-range-invariant-violated` and carry nothing, and a normal return fails the test even when it equals the expected result. If a digest bound at import bypassed it, the ordinary result is required. Other unexpected exceptions in the unit's own code stay a residual.
  - *settles*: process control raised by the range dependency also propagates, and in both phases it is the same exception object the caller or dependency raised.
  - A `RangeSummaryFailure` of exactly that type is `sleep-range-input-invalid`, and none of its payload's hooks runs (approved: never inspected). Every such refusal is built only through the documented constructor with a documented name, `RangeSummaryFailure("range-input-invalid")`; the suite never passes another value to it, nor calls a dependency's `__new__`. Its payload is installed through `BaseException`'s own `args` descriptor. These cases are unconditional: other names, a hostile string, a recording object whose `__str__`, `__repr__`, `__eq__`, `__hash__`, and `__getattribute__` each record a call, a name-like `str` subclass, and empty `args`. Removing `failure`, or replacing it with a hostile string or a recording object, is attempted directly, whether the attribute lives in the instance dictionary, a slot, or a property. The change and every read that verifies it run inside one guard.
    - `KeyboardInterrupt`, `SystemExit`, `GeneratorExit`, and their subclasses propagate.
    - Any other exception skips that sub-case with a visible reason. That includes a non-control `BaseExceptionGroup`, a validating setter's `ValueError`, and a getter that raises `IndexError`, `KeyError`, or `ValueError` after the deletion.
    - So does a deletion after which `hasattr(obj, "failure")` is still true.
    - The unconditional cases, empty `args` and a recording payload in `args`, always run.
- What phase one refuses:
  - *settles*: `days` given as a subclass of `str` or `bytes`, an `OrderedDict`, `Counter`, `ChainMap`, `MappingProxyType`, or any other `collections.abc.Mapping` is refused without being iterated, as is a number or another non-iterable. A mapping's views and every other iterable, including empty ones, are read.
  - *settles*: the exact-type rule also refuses subclasses of `bytes`, a `bytearray` or `memoryview` where `bytes` is expected, and subclasses of `Coverage`, `DataWatermark`, and `DeliveryPosition`, without running their hooks; a `float` where an `int` is expected; a `list` where the header has a tuple; and a `date` where a position has a `datetime`. Every field of `RangePeriod`, `HealthSummary`, `SummaryHeader`, `Coverage` (all six counts, each also as a `bool` and a `float`), `DataWatermark`, and `DeliveryPosition` has a refusal case: a hostile subclass, `None`, or another built-in type.
  - A `tzinfo` of another class, `timezone(timedelta(0), "UTC")`, a fixed offset, and a naive time are each refused, and no `tzinfo` method runs (approved).
- The reader:
  - *settles*: a body fault that Python's own parsing would raise on is `sleep-range-input-invalid`, never `sleep-range-invariant-violated`: bytes that are not UTF-8, including overlong forms, a byte-order mark, an escaped lone surrogate, nesting deeper than the parser's recursion limit, and a session count, duration, or stage time of 5000 digits, which no body that keeps the identities and the count rules can hold.
  - A record identity has no size limit (R7: positive decimal text; `summary-contract@1` writes identities of any size). A 5000-digit identity is read, ordered as a number before or after short ones, and compared exactly when it repeats on one date or across dates. The suite proves the case is real: the published `derive-sleep-summary@1` derives a measured day for a record with a 5000-digit identity, `decode_summary` round-trips it, and this unit composes it. So a reader must not convert identities with `int()` under Python's integer-string limit, or cap their length.
  - *settles*: decimal strings and instant fields use ASCII digits only. Arabic-Indic, fullwidth, and superscript digits are refused even where `int()` would read them.
  - *settles*: JSON `true` and `false` are never counts, though Python equates them with 1 and 0.
  - *settles*: an instant with hour 24, minute 60, or second 60, or in year 0000 or 10000, is refused, as are 29 February of a common year and other impossible dates. The suite gives each such start an end ten seconds later under naive field arithmetic, so only the calendar check can refuse it.
  - *settles*: an upper-case body digest is refused: the digest must equal `hexdigest()` exactly.
  - *settles*: an empty body (`b""`) or an empty object on a day without a value is a stray body.
  - Escaped characters such as `\u0031` or `\/` in a string are refused because re-encoding differs (approved).
  - The suite isolates each check: each identity (a)–(d) on a session and on totals, the disjoint-sum rule per class and per stage code, the union, the overlap, the overlapping count, the duration, start-before-end on a zero-length session whose figures are all zero, each ordering key, and the contributing count are each the only rule a refused body breaks. Bodies where mixed-stage time falls in both classes, unknown-stage time overlaps an awake code, sessions touch, or two of three sessions overlap are read.
  - *settles*: `test_body_reader_uses_no_summary_contract_helpers` checks this unit's own source statically, with `ast`, by one certainty-only rule. It needs no model of scope or control flow. It depends on nothing inside the published dependencies: not the names, number, or layout of their private helpers, nor how their public functions work.
    - A name is a certain alias of a project module only if every binding of it in the file, in any scope, binds that same module. The binding forms are:
      - `import activity_tracker_portal.<module> as N`;
      - `from activity_tracker_portal import <module> as N`, or its relative form;
      - a simple assignment `N = <certain alias>` or `N = activity_tracker_portal.<module>`;
      - `N = importlib.import_module(...)` or `N = __import__(...)` with fully literal arguments.
    - `__import__`, `getattr`, `hasattr`, `setattr`, `delattr`, and `vars` are certain builtins in either case:
      - when the file never binds the name;
      - when every binding of it is `from builtins import X [as Y]`, or a simple assignment of a certain builtin, such as `load = __import__`. `builtins.X`, through a certain `import builtins`, is the builtin too.
      Every refused form below uses certain builtins and their aliases.
    - Bindings are collected as Python makes them, and any binding of N other than those above makes N uncertain, so that nothing is said about it. These are:
      - an assignment or `del` target reached through tuples, lists, and starred targets (an attribute or subscript target binds no name);
      - an augmented assignment;
      - a `for`, `async for`, `with`, `async with`, `except`, walrus, or comprehension target;
      - a `def`, `async def`, or `class` name;
      - a function or lambda parameter of any kind: positional-only, ordinary, `*args`, keyword-only, or `**kwargs`;
      - a `match` capture, star, mapping rest, or `as` name;
      - a `type` alias;
      - a PEP 695 type parameter (`TypeVar`, `ParamSpec`, or `TypeVarTuple`);
      - a `global` or `nonlocal` declaration;
      - an import of anything else.

      Once every binding agrees, no scope or execution order can change what N refers to.
    - Refused:
      - `N._x` for a certain N, and the fully qualified `activity_tracker_portal.<module>._x`;
      - `getattr`, `hasattr`, `setattr`, or `delattr` of a certain N with a literal private name;
      - `vars(N)[...]`, `vars(N).get(...)`, and `N.__dict__[...]` or `N.__dict__.get(...)` with a literal private key;
      - static imports of private names;
      - any static import of a project module other than this unit and its declared dependencies `range_summary_contract`, `derive_sleep_summary`, and `summary_contract`, absolute or relative. Relative forms always resolve against the package `activity_tracker_portal`. This applies the Interface's import rule to every project module: private modules are refused, and so are undeclared public ones.
    - Dynamic imports are read only when every relevant argument is a fully literal shape. Otherwise the call is deferred, and reading it never raises.
      - A literal shape is: `name` and `package` as string constants; `globals` as a dict display of literal keys and values with no `**` unpacking; `fromlist` as a tuple, list, or set display of string constants, or `None`, or empty; `level` as a non-negative integer constant; and no `*args` or `**kwargs` unpacking in the call.
      - So an unpacked globals dictionary, a computed value, or a scalar such as `fromlist=False` defers the call.
      - `importlib.import_module(name, package)` is read through a certain alias of `importlib` or `import_module`, and `__import__(name, globals, locals, fromlist, level)` through a certain alias of `__import__` or `builtins`, with positional or keyword arguments. A positive-level `__import__` is resolved against the literal `__package__` of its globals display.
      - The check refuses a literal module that resolves to any project module but this unit and its declared dependencies. On the package, it also refuses each literal `fromlist` entry that names such a submodule, since that entry is an import of the submodule. On a project module, it refuses a `fromlist` entry naming a private name.
    - Imports from this unit's own module, including a relative import that resolves to it, are permitted.
    - Everything else is deferred to implementation review: uncertain names, non-literal or unpacked arguments, star imports, and `exec` or `eval`. A call of a rebound attribute builtin with a private literal name is deferred too. The check records each deferral and never reports it.
    - The test first runs the checker on synthetic sources with invented private names. Each prohibited form is found, and every conforming source from rounds 2–5 is permitted. Each source the rule cannot be certain of is deferred, recorded, and not reported, including one source for each binding form above (Gate B round 4 and round 5 resolutions).
  - *settles*: the record identities of R7 and R9 are compared exactly, never as floating-point numbers. Two distinct, numerically adjacent 5000-digit identities (`10**4999` and `10**4999 + 1`) are read in ascending order and refused in reverse order. The published unit derives a measured day listing both with identical endpoints, and it is composed. Two dates that each list one of them, with no overlapping time, are neither withheld nor made incomplete.
- The result:
  - *settles*: an entry's publication conditions are each listed once in vocabulary order whether the caller gives a list, tuple, set, or frozenset, and its evidence conditions equal the header's tuple.
  - *settles*: the `repr` of `SleepFigures` and of `SleepDay` is the same whatever their values, and `SleepRange`'s shows its three counts as decimal numbers. The three classes define no public attribute or method beyond their fields, and `__all__` is exactly the Interface's names. Slotted dataclasses, whose fields' descriptors sit in the class dictionary, are allowed.
  - A result holds none of the caller's lists: changing them after the call changes nothing (approved: the input is not changed, and the result is a plain value).
- The Interface:
  - *settles*: `compose_sleep_range` takes exactly the keywords `period` and `days`. A positional argument, a missing keyword, or an extra keyword is the caller's `TypeError`, raised before the unit runs, never a `SleepRangeFailure`.
  - *settles*: every field of the three dataclasses is required: none has a default or a default factory.
- Failure hygiene:
  - *settles*: exceptions raised by the caller's `days` or by the range dependency whose `__str__`, `__repr__`, `__getattribute__`, `__eq__`, `__hash__`, `args` property, and `__class__` property each record a call are classified, and none of those hooks runs. This holds for subclasses of `ValueError`, `KeyError`, `OSError`, a plain `BaseException` subclass, `RangeSummaryFailure`, `SleepRangeFailure`, and this module's private refusal.
  - *settles*: the suite builds every forged or recording exception before it hands it to an iterable or a stand-in, checks its exact type and `args`, and afterwards checks that the iterable raised that very object, so an error made while building it can never pass for the refusal under test.
    - How an object is built depends on what its class is, not on its ancestry. A documented published failure class, or a subclass the suite defines of one, is built through its documented constructor with a documented name.
    - Any other class is allocated through the first C-level `__new__` in its MRO, without any constructor. This covers this module's private refusal, a subclass the suite defines of it, and a built-in base, and holds even when the private class derives from a public exception. So a private refusal may take any constructor arguments, define its own `args` property, or derive from `ValueError`, `OSError`, or `BaseException`.
    - Every object's `args` are installed through `BaseException`'s own descriptor and read back through it, never through a property the class may define.
    - Creating a recording or poisoned subclass of a private class happens inside the same guard, so a private class that refuses subclassing, for example through `__init_subclass__`, skips those sub-cases with a visible reason.
    - Where an object still cannot be built, that sub-case is skipped with a visible reason, never counted as a pass. The exact private forgery and the public and synthetic exception coverage are unconditional.
    - Every dependency stand-in records the object it raised, and the test checks that it is the prepared object.
  - *settles*: each call raises a fresh failure. For every name, the failures of two calls are distinct objects.
  - *settles*: an exception of this module's own private refusal class, raised by the range dependency, is `sleep-range-invariant-violated`: the unit trusts only refusals its own code raises.
- Representation independence: the suite renders published values through their public dataclass fields only. It relies on no dependency's `repr`, `vars()`, `__all__`, slots, private constructor signature, `__new__`, or internal call order; it checks the published vocabulary by its documented constant names. The suite replaces no dependency class: its only replacements are the function `range_summary_contract.summarize_range` and the function `hashlib.sha256`, each restored after the call.
- Not pinned: whether `days` with a hostile `__getattribute__` is touched before it is refused, since phase one may run caller code; any duration (R13).

**Purity and failure tests.** As in `range-summary-contract@1` and `derive-sleep-summary@1`, and copied from them: a subprocess with an audit hook, `os.stat`, `os.lstat`, `os.fstat`, and `os.access` wrapped directly, file-system activity and environment reads (`os.environ` and `os.environb`, both guarded before the unit is imported, so a mapping the unit binds at import is guarded too, with whole-mapping reads such as `copy()`, `keys()`, `values()`, `items()`, iteration, `len`, `in`, `==`, `dict(...)`, and `{**m}` recorded as well) allowed only during module loading, a loader's bytecode cache the only permitted write, clock guards that record each read before they raise, the scenario run twice with both runs checked, and no log record or stderr output. The scenario covers results, withheld days, and a refusal of each name, including one through a dependency stand-in. The traceback walker is the one in `duplicate-observation-contract@1`. It checks every frame after the caller's, walks the failure's `args` and `vars`, and cannot open itertools iterators.

The implementer reviews the pack read-only for tests that a correct implementation could not pass, and those findings are resolved before freeze. The approver then confirms at Gate B that the pack carries this draft, that RED is genuine, that the effects declaration is empty as the contract says, and that the residuals below are complete.

## Residuals

Not mechanically provable here; the approver confirms these in implementation review:
- no clock, I/O, environment, or logging. A C-level clock read cannot be intercepted;
- the module imports only the standard library, `range_summary_contract`, `derive_sleep_summary`, and `summary_contract`, uses none of their private names, and never opens a store. The suite checks the imports and private names statically in this module's source by the certainty-only rule (Refinements). Not checked, and left to implementation review:
  - uncertain names: any name bound in the file to anything but one project module or one builtin;
  - dynamic-import arguments that are not a fully literal shape, including a `globals()` anchor, an unpacked globals dictionary, a scalar `fromlist`, and `*args` or `**kwargs` unpacking;
  - star imports, `exec`, and `eval`;
  - a rebound attribute builtin;
  - private names computed at run time, and modules reached through `sys.modules`;
- an unexpected exception in this unit's own code is `sleep-range-invariant-violated`. The suite provokes unexpected exceptions only through its dependency stand-ins and, conditionally, through `hashlib.sha256`, which R7 names for the body digest: a unit that binds the digest at import is not reached by that probe;
- summaries are trusted as `build_summary` or `decode_summary` returned them, except for what R7 checks: the body, its digest, the absence of a body without a value, and the contributing count. A hand-built header with a forged state is not caught (`range-summary-contract@1` Decision 8);
- processor versions are not checked; only derivation versions are (R6);
- `range-summary-contract@1`'s own failure boundary is the earlier single-phase design: it catches `Exception` but lets other `BaseException`s through. This unit never hands it a caller iterable or a caller-typed object, so that gap cannot reach this unit's callers;
- the published `RangeSummary` and `RangePeriod` keep their dataclass `repr`s, which show dates. `SleepRange`'s `repr` does not render them, but a caller that prints `result.range_summary` directly sees them; changing that is for a later `range-summary-contract` version;
- the collision check sees only dates in the range. It cannot tell a stale kept result from a missed refresh; it only stops the double count;
- no failure's traceback keeps input inside an object the walker cannot open, such as an itertools iterator.

Effects the Operator accepted at Gate A on 2026-12-01, recorded so presentation can label them:
- widening a range can withhold a night that a narrower range shows, because collisions are found only inside the range (Decision 2);
- `complete` can be false while `range_summary.complete` is true, when a night is withheld (Decision 10).

Upgrades:
- a `derive-sleep-summary@2` summary makes every Sleep range that holds it refuse with `sleep-range-derivation-unsupported` until a `compose-sleep-range@2` that reads it is published. That version must keep reading `@1` days, because a prior result kept with `conflicted` may come from `@1` (`range-summary-contract@1` Decision 9). This is a flag for `activate-processor-generation` and `refresh-summary-state`, which own when a new derivation's summaries publish.

Left to other units:
- reading daily summaries for a range, attaching their publication conditions, and calling this unit: `portal-state-presentation`, through `operational-store@9`'s presentation reads;
- refreshing the wake dates of every session a changed session overlaps, which keeps current results from colliding: `refresh-summary-state` (`derive-sleep-summary@1` Residuals);
- turning nanoseconds into hours and minutes, and showing withheld days, absent dates, states, and conditions: `render-portal-view` and `portal-state-presentation`;
- finding which day's body is malformed when a range is refused: presentation, for example by composing shorter ranges (Decision 8);
- any average or score: a later version, once the Operator chooses its denominator (Decision 4);
- nothing further for the scope map: its row lists `summary-contract` (Decision 12).

## Gate B round 1 resolutions

GPT 6.2 Astra objected at Gate B round 1 (head `552899f`). Each finding and its resolution:

1. **P1: distinct, very large record identities.** Ordering identities, or keying collisions, through `float()` passed the pack. The suite now has two distinct, numerically adjacent 5000-digit identities. They are read in ascending order and refused in reverse order in a built body. A measured day that the published unit derives with both, at identical endpoints, is composed. Two dates listing one each, without overlap, are neither withheld nor incomplete. Both `float()` variants now fail.
2. **P2: the forged-refusal fixture called a private constructor.** The suite now forges every exception through `BaseException.__new__` and `BaseException.args`, never through the class's own `__new__` or `__init__`. A private refusal whose `__new__` requires a name passes the whole suite.
3. **P2: the private-helper guard pinned dependency internals and exempted a direct call.** The runtime replacement of dependency helpers, its exemptions, and its counts are removed. A static check of this unit's own source replaces them (Refinements, The reader). A dependency-only rename cannot affect it, and a direct call to any private helper of a published module fails it.
4. **P3: lexicographic floors.** The three coverage floors of the real-body test are asserted separately.

Shared fixes applied in all four compose packs at the same round:
- the static private-name check above, replacing the runtime helper probe;
- no reliance on a dependency's internal representation: the scenario renders published values through their public fields, and the suite uses no dependency `repr` or `vars()`;
- forged private refusals built without their constructor (item 2);
- recording hooks on caller and dependency exceptions, none of which may run (Refinements, Failure hygiene);
- environment guards installed before the unit is imported, so mappings bound at import are guarded;
- Interface pins: keyword-only call, required fields, exact field order.

The residuals now record the conditional digest probe and the static private-name check. No finding needed a change to approved semantics.

## Gate B round 2 resolutions

GPT 6.2 Astra objected at Gate B round 2 (head `1ffeb37`). No resolution changes approved semantics. Each finding and its resolution:

1. **P2: R5 required an unpublished, zero-argument dependency allocator.** Every published refusal is now built through its documented constructor, `RangeSummaryFailure("range-input-invalid")`, and then emptied (no `args`, no `failure`) for the malformed cases. The suite never calls a dependency's `__new__`. With Astra's control, a `RangeSummaryFailure` whose `__new__` takes its documented `failure` argument, all 60 tests pass.
2. **P2: private-refusal probes required a particular exception layout.** Private refusals and recording exceptions are allocated through the first C-level `__new__` in their MRO. Each object is built and type-checked before it reaches an iterable or stand-in, and the test checks that the object raised is that very one. A sub-case whose object cannot be built is skipped visibly. A private refusal derived from `OSError`, or whose `__init__` or `__new__` requires two arguments, passes all 60 tests; so does Astra's `OSError` control.
3. **P2: the source checker merged scopes.** The checker resolves bindings per lexical scope, as set out in the Refinements (The reader). Astra's two-function control is a permitted self-test source, and her conforming implementation passes all 60 tests. The prohibited direct calls stay refused.
4. **P3: R7 described the removed runtime replacement.** R7's sentence now describes the static, scope-aware check, with computed names and `sys.modules` left to implementation review.

Shared fixes applied across the four compose packs:
- S1, scope-aware static check: as in item 3. It also refuses module-level and function-level assignment aliases (`sc = summary_contract`, `_SC = summary_contract`) and `import_module` through `from importlib import import_module as _load` or `import importlib as il`. It permits the false rejections found in the sibling packs. Ambiguous bindings are deferred to implementation review (Residuals).
- S2, forging without the implementation's allocator: as in item 2. The mutant that trusts its own private refusal when the dependency raises it fails.
- S3, published refusals through documented constructors: as in item 1.
- S4, own-code digest probe confined to the unit: `summarize_range` returns its genuine, precomputed result while `hashlib.sha256` raises. A digest bound at import passes, a digest looked up at call time passes, and misclassifying the own-code fault fails.
- S5, class identity: the suite replaces no dependency class, only the functions `summarize_range` and `hashlib.sha256`, each restored. Exact-type dispatch through a table with prebound constructors passes.
- S6, exact dependency refusal payload: an exact `RangeSummaryFailure` whose `args` and `failure` hold a recording object is input-invalid, with nothing recorded. The mutant that calls `str(exc)` inside the exact-type branch fails.
- S7, whole-mapping environment reads: the guards record `copy()`, `keys()`, `values()`, `items()`, `==`, `dict(...)`, and `{**m}`, beside iteration, `len`, and `in`. Copying either mapping during the call, or reading it through `dict()`, fails.
- S8, no undocumented dependency metadata: the suite reads no dependency's `__all__`; it checks documented constants by name.
- S9, fresh failures: for each name, two calls raise distinct objects. A cached failure per name fails.
- S10, text accuracy: R7, the Refinements, the Residuals, and the suite's docstrings describe the checks the suite makes.

## Gate B round 3 resolutions

GPT 6.2 Astra objected at Gate B round 3 (head `f50ea89`). No resolution changes approved semantics. Each finding and its resolution:

1. **P2: the source checker assigned a `nonlocal` write to the wrong scope.** A write to a name declared `nonlocal` or `global` now binds in the scope the declaration names, and is evaluated where it appears. A function's uses of a name it declares that way read its body in order. Both directions are self-test sources, each in a `nonlocal` and a `global` form: a reader rebound to the unit's own reader is permitted, and Summary imported into the declared name and used for a private helper is refused. Astra's conforming source passes all 60 tests, and her two private-helper variants fail the source test.
2. **P2: the own-digest test accepted success after the injected digest raised.** The injected `hashlib.sha256` records whether it ran. If it ran, only the clean invariant failure passes; a normal return fails even when equal to the expected result. If a digest bound at import bypassed it, the ordinary result is required. Astra's silent-digest mutant now fails, and the import-bound control passes.
3. **P2: the malformed-refusal fixture required a writable and deletable dependency attribute.** Exact refusals are built only through `RangeSummaryFailure("range-input-invalid")`, and payloads, including empty `args`, are installed through `BaseException.args`. Changing or removing `failure` happens only where the class supports it, and is otherwise skipped with a visible reason. All 60 tests pass with Astra's read-only-property control, and with her control whose refusal has no `failure` attribute.
4. **P2: the private-refusal probe required subclassability.** Creating recording and poisoned subclasses of a private class now happens inside the guarded, reason-bearing skip, while the exact private forgery stays unconditional. Every dependency stand-in records the object it raised, and the test checks that it is the prepared object. Astra's sealed control, and a private refusal whose `__init_subclass__` refuses, each pass with visible skips.

Shared fixes applied across the four compose packs:
- T1, literal dynamic imports: arguments are read as the call reads them, positional or keyword, for `importlib.import_module` and `__import__`. Aliases through `importlib`, `builtins`, and `from … import … as` are followed. Relative names resolve against a literal `package`, or against `globals()` with a positive `level`.
  - Standard-library relative imports are permitted. Unreadable ones are deferred. Literal private package modules are refused however they are passed.
  - An assignment of such a call binds its target to the module the call returns, so a later private read is refused.
- T2 and T2b: class bodies, and functions' uses of names they declare `global` or `nonlocal`, read their statements in order (finding 1). A class body that reads an outer helper before a later class-body import of the same name is permitted. A class body that imports Summary and then reads a private name is refused.
- T3: objects are built according to what their class is, as in the Refinements, and their `args` are read back only through the base descriptor. A private refusal with its own `args` property passes all 60 tests (finding 4).
- T4: published refusals are built with a documented name only and changed only through base descriptors (finding 3). The empty-`args` and removed-`failure` cases both classify as input-invalid. Mutants that need non-empty `args`, or a present `failure`, fail. A published constructor that requires a string passes.
- T5: the digest injection fires only when the unit's own module is the immediate caller (finding 2). A `RangeDay` that takes a digest during its own construction passes, whether this unit looks the digest up at call time or binds it at import. A Range dependency that hashes on every call passes too.
- T6: R7, the Refinements, the Residuals, and the suite's docstrings describe T1–T5 as the suite runs them.

## Gate B round 4 resolutions

GPT 6.2 Astra objected at Gate B round 4 (head `9e7e20b`). No resolution changes approved semantics. The worktree head is now `91eef74`, which adds the repository's ruff, ty, and codecheck gate.

Each finding and its resolution:

1. **P2: an intervening call could invalidate the last write to a declared name.** The checker no longer models scope or execution order (U1). `reader`, bound to Summary and to the unit's own class, is uncertain. Astra's conforming `call-local` source therefore passes all 60 tests, and her `call-private` source is deferred to implementation review.
2. **P2: a relative built-in import could return the composer itself.** A positive-level `__import__` is resolved only when its package is literal. A `globals()` anchor is deferred, and a relative import that resolves to this unit is permitted. Astra's `relative-self` source passes all 60 tests.
3. **P2: a literal package fromlist could load a private submodule.** A literal `fromlist` naming a private submodule of the package, or a private name of a project module, is refused. Astra's `fromlist-private` source now fails the source test. The self-test covers both forms, and so do two mutants of mine.
4. **P2: the malformed-refusal fixture assumed an unsupported assignment raises one of two types.** Each optional change to `failure` is attempted on its own. Any non-control exception from it skips only that sub-case with its reason, and so does a deletion that leaves the attribute in place. The unconditional `args` cases always run. All 60 tests pass with:
   - Astra's validating-setter `RangeSummaryFailure`, with visible sub-case skips;
   - a refusal that keeps `failure` in a slot;
   - a refusal whose `failure` survives deletion.

Shared fixes:
- U1, certainty-only checker: as in the Refinements. The scope, class-body-order, and `global` or `nonlocal` machinery is removed.
- U2, published refusal fixtures: published refusals are built only through their documented constructors with documented names, and no recording or hostile object is passed to any constructor. Payloads are installed through `BaseException`'s own `args` descriptor. Optional attribute changes are handled as in item 4.
- U3: Weight and Heart Rate only. Nothing applies to Sleep.
- U4, lint and type cleanliness: covered in the lint note below.

**Moved to deferred by U1.** These cases were refused in earlier rounds, needed flow analysis, and are now uncertain. The checker records each as deferred and does not report it; each is left to implementation review:
- self-test source: a relative `__import__` anchored by `globals()`;
- self-test sources: an inner function that imports Summary into a `nonlocal` name, and one that imports it into a `global` name, each then calling a private helper. The outer name is also bound to `None`;
- my round-3 mutants of the same two shapes, which compute the publication conditions through Summary's private normalizer;
- Astra's round-3 `nonlocal-helper` and `nonlocal-reverse` sources. `nonlocal-reverse` still fails an unrelated behavioural test;
- Astra's round-4 `call-private` source.

**Lint note (U4).** `ruff format`, `ruff check`, and `ty check --error-on-warning` pass on the suite, the governance contract test, and the stub.
- Before the pass: 3 files to reformat, 41 ruff findings (40 in the suite and 1 in the governance test), and 101 ty diagnostics.
- Formatting left the syntax tree of all three files unchanged. The stub is unchanged apart from formatting.
- Lint fixes preserve each test's meaning:
  - `zip(..., strict=False)`, the existing behaviour;
  - `functools.cache` for `lru_cache(maxsize=None)`;
  - explicit default and constructor arguments for the three loop closures;
  - collapsed conditions;
  - an f-string in place of `%` formatting;
  - removal of one unused variable.
- Type fixes are annotations and `typing.cast`, which do nothing at run time:
  - `known()` for fixture fields the fixture guarantees;
  - `BaseException.__dict__["args"]` cast to `Any`, for the base descriptor;
  - `cast(Any, ...)` at each deliberately ill-typed probe, so the probe still runs.
- One line-level suppression remains: `# noqa: B010` on the `setattr` that probes how a dependency stores `failure`.

## Gate B round 5 resolutions

GPT 6.2 Astra objected at Gate B round 5 (head `12a7cf6`). She did not challenge the certainty-only policy, and no resolution adds scope or flow analysis or changes approved semantics.

Each finding and its resolution:

1. **P2: a successful optional deletion could abort every exact-refusal case.** The optional change to `failure` and every read that verifies it now run inside one guard (V1). Process control propagates; any other exception skips only that sub-case with its reason. Astra's `descriptor` dependency passes all 60 tests, skipping four sub-cases: two deletions whose verifying read raises `IndexError`, and two assignments refused with `AttributeError`. The mutants that need non-empty `args` or a present `failure` still fail with the published dependency.
2. **P2: a non-literal relative-import anchor could be reported as certain.** A `globals` argument counts only as a dict display of literal keys and values with no unpacking (V4). Any other shape defers the call. Both of Astra's anchor controls pass all 60 tests: one resolves to the standard library, the other to the composer itself. The literal private `fromlist` mutant still fails.

Shared fixes:
- V1, optional fixture operations: as in item 1. Also passing:
  - range refusals whose getter raises `KeyError` or `ValueError` after deletion;
  - a range refusal whose setter and deleter raise a non-control `BaseExceptionGroup`.

  The unconditional cases, empty `args` and a recording payload in `args`, run for every dependency.
- V2, bindings as Python makes them: assignment and `del` targets bind only the names reached through tuples, lists, and starred targets. Attribute and subscript targets bind nothing. PEP 695 type parameters and `type` aliases are bindings. The self-test runs one source per binding form, 33 in all, and each defers the private access it would otherwise refuse. A private read hidden behind `table[summary_contract.HealthSummary] = ...` is refused.
- V3, certain builtins: as in the Refinements. `getattr` through `from builtins import getattr as …`, `vars` through `namespace = vars` or `builtins.vars`, and `__import__` through `load = __import__` are all refused when used for private access. A rebound builtin is deferred.
- V4, literal dynamic-import shapes: as in the Refinements. An unpacked globals dictionary, `fromlist=False`, a computed globals value, and `**options` each defer the call without raising. A literal `fromlist` entry on the package is an import of that submodule.
  - The Interface's import rule is now enforced statically for static and literal dynamic imports: only `range_summary_contract`, `derive_sleep_summary`, `summary_contract`, and this unit itself may be imported from the package.
  - An undeclared module is refused, whether imported statically, through `import_module`, or as a package `fromlist` entry (the Sleep equivalent of Weight's V01).
- V5, governance contract test: `tests/governance/test_compose_sleep_range_contract.py` reads no dependency's `__all__`; it checks documented names directly. No change was needed.
- V6, text:
  - Validation counts now carry their round, or are updated to the current numbers.
  - Passability names the controls that skip optional sub-cases.
  - Suppressions: one line-level `# noqa: B010`, on the `setattr` that probes how a dependency stores `failure`. No `# ty: ignore` appears in the Sleep suite, governance test, or stub. The processor-call ty suppressions added in `12a7cf6` are in the other three compose suites, not in Sleep's files.

Lint: `codecheck check-fast` passes, and the Sleep suite, governance test, and stub are clean under `ruff format`, `ruff check`, and `ty check --error-on-warning`.
