"""refresh-summary-state@1: request and execute daily summary refreshes (packs/refresh-summary-state-1.spec.md).

Requesting reads one page of evidence changes, or one new policy, and asks the
store to refresh every daily summary it affects. Executing derives one leased
summary from one store snapshot and commits it, a retry, or a failure.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from types import MappingProxyType, ModuleType
from typing import Any, Literal

from . import (
    derive_daily_steps,
    derive_heart_rate_summary,
    derive_sleep_summary,
    derive_weight_series,
)
from .operational_store import (
    EvidenceAcknowledgement,
    EvidenceChange,
    FailureKind,
    ProcessedPosition,
    ProcessingOutcome,
    RefreshLease,
    SourceSelectionPolicyRecord,
    StoredRevision,
    StoreRefusal,
    StoreView,
    SummaryEntry,
    SummaryEvidenceItem,
    SummaryKey,
    SummaryRefreshJob,
    SummaryTarget,
)
from .summary_contract import DeliveryPosition, HealthSummary

# Each summary-contract@1 measure maps to the published unit that derives it (R2).
DERIVATIONS: Mapping[str, ModuleType] = MappingProxyType(
    {
        "daily-steps": derive_daily_steps,
        "heart-rate-summary": derive_heart_rate_summary,
        "sleep-summary": derive_sleep_summary,
        "weight-series": derive_weight_series,
    }
)

_MEASURES = {module.RECORD_TYPE: measure for measure, module in DERIVATIONS.items()}

# The attempt bound of every requested job (Decision 5).
REFRESH_ATTEMPTS = 50

RequestSource = Literal["policy", "evidence", "none"]
Disposition = Literal[
    "summary-stored",
    "superseded",
    "retry-scheduled",
    "job-failed",
    "already-recorded",
    "lease-lost",
]


@dataclass(frozen=True)
class RetryPolicy:
    """Transient backoff: base_seconds doubled per attempt used, capped at max_seconds (Decision 5)."""

    base_seconds: int = 60
    max_seconds: int = 900

    def delay(self, attempt: int) -> timedelta:
        """min(base_seconds * 2 ** (attempt - 1), max_seconds) seconds, for attempt 1 and up."""
        return timedelta(seconds=min(self.base_seconds * 2 ** (attempt - 1), self.max_seconds))


@dataclass(frozen=True)
class RequestResult:
    """A health-data-free account of one request pass."""

    source: RequestSource
    changes: int
    keys: int
    more: bool


@dataclass(frozen=True)
class RefreshResult:
    """A health-data-free account of one execution."""

    job_id: int
    fence: int
    disposition: Disposition
    reason: str | None
    retry_at: datetime | None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _now(clock: Callable[[], datetime]) -> datetime:
    """Read the clock once, in UTC so that backoff is an elapsed duration in any timezone."""
    now = clock()
    if now.utcoffset() is None:
        raise StoreRefusal("timestamp-invalid")
    return now.astimezone(UTC)


# ---- Dates: a range is its inclusive first and last local dates ----

_Range = tuple[date, date]

# Every derivation starts from the evidence this many dates either side of its day (R7).
_WINDOW_DAYS = 2
# The store compares start and end dates as given, so it can miss a record that ends up to
# this many dates before it starts (R12).
_DATE_LINE_DAYS = 2
_PAGE_SIZE = 200


def _widen(dates: _Range, days: int) -> _Range:
    """The range with this many more dates on each side, within years 1 to 9999."""
    first, last = dates
    return (
        date.fromordinal(max(date.min.toordinal(), first.toordinal() - days)),
        date.fromordinal(min(date.max.toordinal(), last.toordinal() + days)),
    )


def _meets(one: _Range, other: _Range) -> bool:
    return one[0] <= other[1] and one[1] >= other[0]


def _merged(ranges: Iterable[_Range]) -> list[_Range]:
    """The same dates as disjoint ranges, so that no evidence is read twice."""
    merged: list[_Range] = []
    for first, last in sorted(ranges):
        if merged and first <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], last))
        else:
            merged.append((first, last))
    return merged


def _revision(outcome: ProcessingOutcome) -> StoredRevision:
    return outcome.revision  # ty: ignore[invalid-explicit-return]  # Callers pass outcomes of kind "revision", which always carry one.


def _end_date(revision: StoredRevision) -> date:
    return revision.end_local_date or revision.start_local_date


def _span(revision: StoredRevision) -> _Range:
    start, end = revision.start_local_date, _end_date(revision)
    return min(start, end), max(start, end)


def _policy_range(policy: SourceSelectionPolicyRecord) -> _Range:
    return policy.first_date or date.min, policy.last_date or date.max


# ---- Store reads shared by both operations ----


def _versions(view: StoreView, generation_id: int) -> dict[str, str]:
    """The generation's processor version for each record type it maps."""
    generation = view.processor_generation(generation_id)
    if generation is None:
        raise StoreRefusal("processor-generation-unknown")
    return dict(generation.manifest)


def _evidence(
    view: StoreView, measure: str, target: SummaryTarget, dates: _Range
) -> Iterator[SummaryEvidenceItem]:
    """Every record whose last revision's span meets the range, page by page."""
    first, last = _widen(dates, _DATE_LINE_DAYS)
    after: int | None = 0
    while after is not None:
        page = view.summary_evidence(
            measure, DERIVATIONS[measure].RECORD_TYPE, first, last, target, after, _PAGE_SIZE
        )
        for item in page.items:
            if _meets(_span(_revision(item.last_revision)), dates):
                yield item
        after = page.next_after


# ---- Requesting ----


def _policy_horizon(view: StoreView) -> int:
    policies = (*view.fallback_timezone_policies(), *view.source_selection_policies())
    return max((policy.policy_id for policy in policies), default=0)


def _affected_dates(
    view: StoreView, measure: str, target: SummaryTarget, revisions: Iterable[StoredRevision]
) -> set[date]:
    """The dates whose summary of the measure these revisions can change (R4)."""
    reach = DERIVATIONS[measure].WINDOW_DAYS
    if measure != derive_sleep_summary.MEASURE:
        dates = set()
        for revision in revisions:
            first, last = _widen(_span(revision), reach)
            dates.update(map(date.fromordinal, range(first.toordinal(), last.toordinal() + 1)))
        return dates
    wake_dates = set()
    ranges = []
    for revision in revisions:
        wake_dates.add(_end_date(revision))
        ranges.append(_widen(_span(revision), reach))
    for neighbourhood in _merged(ranges):
        for item in _evidence(view, measure, target, neighbourhood):
            wake_dates.add(_end_date(_revision(item.last_revision)))
    return wake_dates


def _keys(measure: str, dates: Iterable[date]) -> tuple[SummaryKey, ...]:
    record_type = DERIVATIONS[measure].RECORD_TYPE
    return tuple(SummaryKey(measure, record_type, day) for day in sorted(dates))


def _policy_keys(view: StoreView, policy_id: int, target: SummaryTarget) -> tuple[SummaryKey, ...]:
    """The summaries that a policy, and every policy it replaced, covers or covered (R6)."""
    policy = view.policy(policy_id)
    if not isinstance(policy, SourceSelectionPolicyRecord):
        return ()
    ranges = []
    chain = [policy]
    while chain:
        member = chain.pop()
        ranges.append(_policy_range(member))
        chain.extend(view.policy(replaced) for replaced in member.supersedes)  # ty: ignore[invalid-argument-type]  # A Source Selection Policy supersedes only recorded policies of its own kind.
    revisions = (
        _revision(item.last_revision)
        for covered in _merged(ranges)
        for item in _evidence(view, policy.measure, target, covered)
    )
    return _keys(policy.measure, _affected_dates(view, policy.measure, target, revisions))


def _affects_days(view: StoreView, change: EvidenceChange, versions: Mapping[str, str]) -> bool:
    if change.record_type not in _MEASURES:
        return False
    if change.kind != "selection":
        return change.processor_version == versions[change.record_type]
    # A selected projection affects its days when it is processed, or when a later
    # selection overtakes it; either is a later change (Decision 4).
    record = view.source_record(change.record_id)
    return any(
        selection.selection_id == change.change_id and selection.outcome != "projection"
        for selection in record.selections  # ty: ignore[missing-union-attribute]  # A change always names a recorded Source Record.
    )


def _changed_keys(
    view: StoreView,
    changes: Iterable[EvidenceChange],
    versions: Mapping[str, str],
    target: SummaryTarget,
) -> tuple[SummaryKey, ...]:
    """The summaries the changes affect, through every revision their records have had (R4)."""
    records: dict[str, set[int]] = {}
    for change in changes:
        if _affects_days(view, change, versions):
            records.setdefault(_MEASURES[change.record_type], set()).add(change.record_id)
    keys: list[SummaryKey] = []
    for measure in sorted(records):
        version = versions[DERIVATIONS[measure].RECORD_TYPE]
        revisions = (
            outcome.revision
            for record_id in records[measure]
            for outcome in view.processing_outcomes(record_id)
            if outcome.processor_version == version and outcome.revision is not None
        )
        keys.extend(_keys(measure, _affected_dates(view, measure, target, revisions)))
    return tuple(keys)


# `store` and `writer` are Any: callers pass the store itself or the worker's serializing proxy.
def request_refreshes(
    store: Any,
    generation_id: int,
    clock: Callable[[], datetime],
    *,
    limit: int = 500,
    max_attempts: int = REFRESH_ATTEMPTS,
) -> RequestResult:
    """Request every summary that the next policy or page of evidence changes affects (R3-R6)."""
    with store.read() as view:
        versions = _versions(view, generation_id)
        if any(record_type not in versions for record_type in _MEASURES):
            raise StoreRefusal("summary-target-invalid")
        target = SummaryTarget(generation_id, _policy_horizon(view))
        policy_id = next(iter(view.policies_awaiting_refresh()), None)
        if policy_id is not None:
            keys = _policy_keys(view, policy_id, target)
        else:
            found = view.evidence_changes(limit)
            if not found.changes:
                return RequestResult("none", 0, 0, False)
            keys = _changed_keys(view, found.changes, versions, target)

    if policy_id is not None:
        store.request_summary_refresh(keys, target, max_attempts, _now(clock), policy_id=policy_id)
        return RequestResult("policy", 0, len(keys), True)
    changed: dict[str, list[int]] = {"outcome": [], "selection": [], "failed-job": []}
    for change in found.changes:
        changed[change.kind].append(change.change_id)
    acknowledge = EvidenceAcknowledgement(
        max(changed["outcome"], default=found.bookmark.outcomes_through),
        max(changed["selection"], default=found.bookmark.selections_through),
        tuple(changed["failed-job"]),
    )
    store.request_summary_refresh(keys, target, max_attempts, _now(clock), acknowledge=acknowledge)
    count = len(found.changes)
    return RequestResult("evidence", count, len(keys), count == limit)


# ---- Copying the store's facts into each derive unit's own types (R7) ----


def _steps_outcome(outcome: ProcessingOutcome) -> derive_daily_steps.StepsOutcome:
    return derive_daily_steps.StepsOutcome(
        outcome_id=outcome.outcome_id,
        kind=outcome.kind,
        processor_version=outcome.processor_version,
        policy_identity=outcome.policy_identity,
    )


def _steps_revision(outcome: ProcessingOutcome) -> derive_daily_steps.StepsRevision:
    revision = _revision(outcome)
    return derive_daily_steps.StepsRevision(
        outcome_id=outcome.outcome_id,
        selection_id=outcome.selection_id,
        processor_version=outcome.processor_version,
        policy_identity=outcome.policy_identity,
        header_bytes=revision.header_bytes,
        body_bytes=revision.body_bytes,
    )


def _heart_rate_outcome(outcome: ProcessingOutcome) -> derive_heart_rate_summary.Outcome:
    revision = outcome.revision
    first, last = (None, None) if revision is None else _span(revision)
    return derive_heart_rate_summary.Outcome(
        outcome_id=outcome.outcome_id,
        kind=outcome.kind,
        processor_version=outcome.processor_version,
        policy_identity=outcome.policy_identity,
        first_date=first,
        last_date=last,
        body_bytes=None if revision is None else revision.body_bytes,
    )


def _sleep_outcome(outcome: ProcessingOutcome) -> derive_sleep_summary.SleepOutcome:
    revision = outcome.revision
    return derive_sleep_summary.SleepOutcome(
        outcome_id=outcome.outcome_id,
        kind=outcome.kind,
        processor_version=outcome.processor_version,
        policy_identity=outcome.policy_identity,
        header_bytes=None if revision is None else revision.header_bytes,
        body_bytes=None if revision is None else revision.body_bytes,
    )


def _weight_outcome(outcome: ProcessingOutcome) -> derive_weight_series.WeightOutcome:
    revision = outcome.revision
    return derive_weight_series.WeightOutcome(
        outcome_id=outcome.outcome_id,
        kind=outcome.kind,
        processor_version=outcome.processor_version,
        policy_identity=outcome.policy_identity,
        revision=None
        if revision is None
        else derive_weight_series.RevisionBytes(revision.header_bytes, revision.body_bytes),
    )


# Each measure's evidence type, and what builds its current outcome and last revision.
_FACTS: Mapping[str, tuple[Callable[..., Any], Callable[..., Any], Callable[..., Any]]] = {
    "daily-steps": (derive_daily_steps.StepsEvidence, _steps_outcome, _steps_revision),
    "heart-rate-summary": (
        derive_heart_rate_summary.RecordEvidence,
        _heart_rate_outcome,
        _heart_rate_outcome,
    ),
    "sleep-summary": (derive_sleep_summary.SleepEvidence, _sleep_outcome, _sleep_outcome),
    "weight-series": (derive_weight_series.WeightEvidence, _weight_outcome, _weight_outcome),
}


def _record_facts(measure: str, items: Iterable[SummaryEvidenceItem]) -> tuple[Any, ...]:
    evidence, outcome, last_revision = _FACTS[measure]
    return tuple(
        evidence(
            record_id=item.record_id,
            source_system_kind=item.source_system_kind,
            origin=item.origin,
            selection_id=item.selection_id,
            selection_kind=item.selection_kind,
            outcome=None if item.outcome is None else outcome(item.outcome),
            job_failed=item.job_failed,
            last_revision=last_revision(item.last_revision),
        )
        for item in items
    )


def _policy_facts(policy: SourceSelectionPolicyRecord) -> Any:
    facts: dict[str, Any] = {
        "policy_id": policy.policy_id,
        "origins": tuple((origin.source_system_kind, origin.origin) for origin in policy.origins),
        "first_date": policy.first_date,
        "last_date": policy.last_date,
    }
    if policy.measure == derive_daily_steps.MEASURE:
        facts |= {"measure": policy.measure, "record_type": policy.record_type}
    return DERIVATIONS[policy.measure].SelectionPolicy(**facts)


# ---- Executing ----


@dataclass(frozen=True)
class _Failure:
    kind: FailureKind
    reason: str


# The kind of failure each refusal of a candidate becomes; the store raises any other (R10).
_REFUSED_CANDIDATE: Mapping[str, FailureKind] = {
    "summary-entry-invalid": "deterministic",
    "summary-contributor-invalid": "deterministic",
    "summary-watermark-invalid": "transient",
}


def _call(module: ModuleType, function: str, **facts: Any) -> Any:
    """The derive function's result, or the _Failure its exception stands for (R9, R10)."""
    # The handler ends here, so a later store failure cannot carry this exception as context.
    try:
        return getattr(module, function)(**facts)
    except Exception as error:
        reason: Any = getattr(error, "failure", None)
        if reason not in module.FAILURES:
            return _Failure("transient", "refresh-unexpected-failure")
        pending = reason.endswith("-evidence-pending")
        return _Failure("transient" if pending else "deterministic", reason)


def _policies_at(
    view: StoreView, measure: str, target: SummaryTarget
) -> list[SourceSelectionPolicyRecord]:
    """The measure's policies live at the target's horizon, whatever was recorded later."""
    horizon = target.policy_horizon
    return [
        policy
        for policy in view.source_selection_policies(measure, DERIVATIONS[measure].RECORD_TYPE)
        if policy.policy_id <= horizon
        and (policy.superseded_by is None or policy.superseded_by > horizon)
    ]


def _derivation_facts(view: StoreView, job: SummaryRefreshJob) -> dict[str, Any] | _Failure:
    """The derive function's arguments for the job, or why it cannot run (R7)."""
    measure, record_type, day = job.key.measure, job.key.record_type, job.key.local_date
    if _MEASURES.get(record_type) != measure:
        return _Failure("deterministic", "summary-measure-unknown")
    version = _versions(view, job.target.generation_id)[record_type]
    positions = view.processed_positions(record_type, version)
    if not positions:
        return _Failure("transient", "summary-position-pending")

    first_read = _widen((day, day), _WINDOW_DAYS)
    items = tuple(_evidence(view, measure, job.target, first_read))
    window = _call(
        DERIVATIONS[measure],
        "evidence_window",
        local_date=day,
        evidence=_record_facts(measure, items),
    )
    if isinstance(window, _Failure):
        return window
    if window[0] < first_read[0] or window[1] > first_read[1]:
        items = tuple(_evidence(view, measure, job.target, window))

    policies = _policies_at(view, measure, job.target)
    # A session that overlaps the day's sleep is admitted by the policy of its own end
    # date, which can lie outside the window, so Sleep gets every live policy.
    if measure != derive_sleep_summary.MEASURE:
        policies = [policy for policy in policies if _meets(_policy_range(policy), window)]
    return {
        "local_date": day,
        "processor_version": version,
        "evidence": _record_facts(
            measure,
            (item for item in items if _meets(_span(_revision(item.last_revision)), window)),
        ),
        "policies": tuple(_policy_facts(policy) for policy in policies),
        "positions": tuple(
            DeliveryPosition(
                position.installation_id,
                position.sequence,
                position.receipt_time,
                position.processed_at,
            )
            for position in positions
        ),
    }


def _summary_entry(summary: HealthSummary) -> SummaryEntry:
    """The derive unit's exact bytes, with the indexed fields that match them (R8)."""
    header = summary.header
    manifest = json.loads(summary.evidence_bytes)["evidence"]
    return SummaryEntry(
        header_bytes=summary.header_bytes,
        evidence_bytes=summary.evidence_bytes,
        body_bytes=summary.body_bytes,
        contract_version=header.contract_version,
        derivation_version=header.derivation_version,
        processor_version=header.processor_version,
        source_selection_policy=header.source_selection_policy,
        primary_state=header.primary_state,
        evidence_conditions=header.evidence_conditions,
        watermark=tuple(
            ProcessedPosition(
                position.installation_id,
                position.sequence,
                position.receipt_time,
                position.processed_at,
            )
            for position in header.watermark.positions
        ),
        contributors=tuple(
            sorted(
                int(entry["outcome_id"])
                for entry in manifest
                if entry["standing"] == "contributing"
            )
        ),
    )


def _result(
    lease: RefreshLease,
    disposition: Disposition,
    reason: str | None = None,
    retry_at: datetime | None = None,
) -> RefreshResult:
    return RefreshResult(lease.job_id, lease.fence, disposition, reason, retry_at)


def _settled(job: SummaryRefreshJob | None, lease: RefreshLease) -> RefreshResult | None:
    """What became of the lease according to the job's history, or None while it is held (R11)."""
    if job is None:
        raise StoreRefusal("summary-refresh-job-unknown")
    attempt = next((item for item in job.history if item.fence == lease.fence), None)
    if attempt is None or attempt.result == "lease-expired":
        return _result(lease, "lease-lost")
    return None if attempt.result is None else _result(lease, "already-recorded")


def _commit(
    store: Any,
    lease: RefreshLease,
    outcome: SummaryEntry | _Failure,
    attempts: int,
    now: datetime,
    retry: RetryPolicy,
) -> RefreshResult:
    """Commit the candidate, or the failure that it or its refusal stands for."""
    if isinstance(outcome, SummaryEntry):
        try:
            completion = store.complete_summary_refresh(
                job_id=lease.job_id, fence=lease.fence, entry=outcome, at=now
            )
        except StoreRefusal as error:
            if error.failure not in _REFUSED_CANDIDATE:
                raise
            outcome = _Failure(_REFUSED_CANDIDATE[error.failure], error.failure)
        else:
            return _result(lease, "superseded" if completion.requeued else "summary-stored")
    job = store.fail_summary_refresh(
        job_id=lease.job_id,
        fence=lease.fence,
        kind=outcome.kind,
        reason=outcome.reason,
        retry_at=now + retry.delay(attempts) if outcome.kind == "transient" else None,
        at=now,
    )
    if job.state == "queued":
        return _result(lease, "retry-scheduled", outcome.reason, job.not_before)
    return _result(lease, "job-failed", job.failure)


def execute_summary_refresh(
    store: Any,
    lease: RefreshLease,
    clock: Callable[[], datetime],
    *,
    retry: RetryPolicy = RetryPolicy(),  # noqa: B008  # A frozen value; the published units use the same default form.
) -> RefreshResult:
    """Derive the leased summary and commit exactly one result under the lease's fence (R7-R12)."""
    with store.read() as view:
        job = view.summary_refresh_job(lease.job_id)
        settled = _settled(job, lease)
        if settled is not None:
            return settled
        derived = _derivation_facts(view, job)
    if not isinstance(derived, _Failure):
        # Each derive unit names its function after its measure.
        function = "derive_" + job.key.measure.replace("-", "_")
        derived = _call(DERIVATIONS[job.key.measure], function, **derived)
    outcome = derived if isinstance(derived, _Failure) else _summary_entry(derived)
    try:
        return _commit(store, lease, outcome, job.attempts, _now(clock), retry)
    except StoreRefusal as error:
        if error.failure != "lease-not-held":
            raise

    # Another run closed this attempt, or a later claim took the job, after the read.
    with store.read() as view:
        settled = _settled(view.summary_refresh_job(lease.job_id), lease)
    return settled or _result(lease, "lease-lost")


def make_refresh_requester(
    writer: Any,
    generation_id: int,
    *,
    clock: Callable[[], datetime] = _utc_now,
) -> Callable[[], RequestResult]:
    """A worker callable that runs one request pass through writer.run with the defaults."""

    def request() -> RequestResult:
        return writer.run(lambda store: request_refreshes(store, generation_id, clock))

    return request


def make_refresh_handler(
    writer: Any,
    *,
    clock: Callable[[], datetime] = _utc_now,
) -> Callable[[RefreshLease], RefreshResult]:
    """A worker handler that runs execute_summary_refresh through writer.run with the defaults."""

    def handle(lease: RefreshLease) -> RefreshResult:
        return writer.run(lambda store: execute_summary_refresh(store, lease, clock))

    return handle
