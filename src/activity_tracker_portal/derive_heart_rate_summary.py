"""derive-heart-rate-summary@1: one daily Heart Rate Health Summary as a pure calculation.

The caller passes the processing facts of every Heart Rate Source Record placed
within two dates of the summary's local date, the live Source Selection
Policies that meet those dates, and the Data Watermark positions. The unit
selects origins date by date, resolves equal-time samples through
duplicate-observation-contract@1, gives each attributed record one
summary-contract@1 standing, and returns the summary that summary-contract@1
builds (packs/derive-heart-rate-summary-1.spec.md).

"""

from __future__ import annotations  # noqa: I001  # Preserve the published module import order and import-time behavior.

from collections.abc import Iterable
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timezone
from functools import wraps
from inspect import signature
import re
from zoneinfo import ZoneInfo

from . import duplicate_observation_contract, summary_contract
from .interpret_heart_rate import BPM_MAX, BPM_MIN

DERIVATION_VERSION = "derive-heart-rate-summary@1"
MEASURE = "heart-rate-summary"
RECORD_TYPE = "heart-rate"
PROCESSOR_VERSIONS: tuple[str, ...] = ("interpret-heart-rate@1",)
WINDOW_DAYS = 2
OUTCOME_KINDS: tuple[str, ...] = ("revision", "policy-pending", "quarantine", "unmodeled")
SELECTION_KINDS: tuple[str, ...] = ("projection", "conflict")
FAILURES: tuple[str, ...] = (
    "heart-rate-summary-input-invalid",
    "heart-rate-summary-processor-unsupported",
    "heart-rate-summary-evidence-pending",
    "heart-rate-summary-invariant-violated",
)

__all__ = [
    "DERIVATION_VERSION",
    "FAILURES",
    "MEASURE",
    "OUTCOME_KINDS",
    "PROCESSOR_VERSIONS",
    "RECORD_TYPE",
    "SELECTION_KINDS",
    "WINDOW_DAYS",
    "HeartRateSummaryFailure",
    "Outcome",
    "RecordEvidence",
    "SelectionPolicy",
    "derive_heart_rate_summary",
    "evidence_window",
]

# The Interface's dependencies: the summary is built by summary_contract, samples
# are resolved by duplicate_observation_contract, and beats per minute are
# bounded by interpret_heart_rate.
_DEPENDENCIES = (duplicate_observation_contract, summary_contract, BPM_MIN, BPM_MAX)


class HeartRateSummaryFailure(Exception):
    """A named failure raised instead of a summary; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


class _Refusal(Exception):
    """A module refusal; trusted only after caller input has been checked."""


# Representations show identities, kinds, flags, versions, policy identities,
# and dates only: never body bytes, an origin, or a source-system kind (R14).
# The values do not check their fields; the operations do (R4).


@dataclass(frozen=True)
class Outcome:
    """One processing outcome under the processor version, as the store returns it."""

    outcome_id: int
    kind: str
    processor_version: str
    policy_identity: str
    first_date: date | None
    last_date: date | None
    body_bytes: bytes | None = field(repr=False)


@dataclass(frozen=True)
class RecordEvidence:
    """One Heart Rate Source Record placed in the evidence window."""

    record_id: int
    selection_id: int
    source_system_kind: str = field(repr=False)
    origin: str = field(repr=False)
    selection_kind: str
    outcome: Outcome | None
    job_failed: bool
    last_revision: Outcome


@dataclass(frozen=True)
class SelectionPolicy:
    """One live Source Selection Policy; either date may be None for an open end."""

    policy_id: int
    origins: tuple[tuple[str, str], ...] = field(repr=False)
    first_date: date | None
    last_date: date | None


# All parsing and calculation happen below the public failure boundaries. On a
# refusal those frames are discarded before a new, input-free exception exists.
_INSTANT = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]{3}|[0-9]{6}|[0-9]{9}))?Z"
)
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_EPOCH_ORDINAL = date(1970, 1, 1).toordinal()


# Only exact fact classes and built-in leaves may cross into calculation. In
# particular, a dataclass instance does not make its untyped fields trustworthy.
_FACT_FIELDS = tuple(
    (cls, tuple(item.name for item in fields(cls)))
    for cls in (
        Outcome,
        RecordEvidence,
        SelectionPolicy,
        summary_contract.DeliveryPosition,
    )
)


def _input_facts(value):
    kind = type(value)
    if (
        value is None
        or kind is str
        or kind is int
        or kind is bool
        or kind is bytes
        or kind is float
        or kind is date
    ):
        return
    if kind is datetime:
        # Exact standard timezone implementations cannot dispatch to caller code.
        _require(
            type(value.tzinfo) is timezone or type(value.tzinfo) is ZoneInfo or value.tzinfo is None
        )
        return
    if kind is tuple:
        for item in value:
            _input_facts(item)
        return
    for cls, names in _FACT_FIELDS:
        if kind is cls:
            for name in names:
                _input_facts(getattr(value, name))
            return
    _require(False)


def _prepare_positions(positions):
    # Match summary-contract@1's UTC conversion while caller timezone hooks
    # are still untrusted. Only detached UTC timestamps enter calculation.
    result = []
    for position in positions:
        _require(type(position) is summary_contract.DeliveryPosition)
        times = []
        for value in (position.receipt_time, position.processed_at):
            _require(type(value) is datetime and value.utcoffset() is not None)
            times.append(value.astimezone(timezone.utc))  # noqa: UP017  # Preserve the published timezone binding and attribute lookup.
        result.append(
            summary_contract.DeliveryPosition(position.installation_id, position.sequence, *times)
        )
    return tuple(result)


def _prepare_inputs(inputs):
    # Consume ALL caller iterables before checking any of the resulting facts.
    # A caller failure here is input-invalid regardless of its class or payload.
    for name in ("evidence", "policies", "positions"):
        if name in inputs:
            inputs[name] = tuple(inputs[name])
    if "positions" in inputs:
        inputs["positions"] = _prepare_positions(inputs["positions"])
    for value in inputs.values():
        _input_facts(value)
    if "local_date" in inputs:
        _require(type(inputs["local_date"]) is date)
    if "processor_version" in inputs:
        _require(type(inputs["processor_version"]) is str)


def _failure_boundary(operation):
    """Classify by execution phase, then discard every input-bearing frame."""
    parameters = signature(operation)

    @wraps(operation)
    def checked(*args, **kwargs):
        inputs = parameters.bind(*args, **kwargs)
        trusted = False
        try:
            _prepare_inputs(inputs.arguments)
            trusted = True
            return operation(*inputs.args, **inputs.kwargs)
        except KeyboardInterrupt, SystemExit, GeneratorExit:
            raise
        except BaseException as exc:
            failure = FAILURES[0]
            # No caller code can run after preparation. Never inspect an
            # exception from that phase, even one claiming an internal name.
            if trusted and type(exc) is _Refusal:
                failure = exc.args[0]
        del args, kwargs, inputs
        try:
            raise HeartRateSummaryFailure(failure)
        except HeartRateSummaryFailure as exc:
            # Raising outside the input handler alone still chains a caller's
            # active handler/throw/__exit__ exception. Clear it before re-raise.
            exc.__context__ = None
            raise

    return checked


def _require(condition: bool, failure: str = FAILURES[0]) -> None:
    if not condition:
        raise _Refusal(failure)


def _positive(value: int) -> None:
    _require(type(value) is int and value > 0)


def _text(value: str) -> None:
    _require(isinstance(value, str) and bool(value))


def _outcome(value: Outcome, processor_version: str | None) -> None:
    _require(isinstance(value, Outcome))
    _positive(value.outcome_id)
    _require(value.kind in OUTCOME_KINDS)
    _text(value.processor_version)
    _text(value.policy_identity)
    if processor_version is not None:
        _require(value.processor_version == processor_version)
    if value.kind == "revision":
        _require(type(value.first_date) is date and type(value.last_date) is date)
        _require(value.first_date <= value.last_date and type(value.body_bytes) is bytes)  # ty: ignore[unsupported-operator]  # The preceding _require establishes exact date fields for a revision.
    else:
        _require(value.first_date is None and value.last_date is None and value.body_bytes is None)


def _records(
    evidence: Iterable[RecordEvidence], processor_version: str | None
) -> list[RecordEvidence]:
    records = list(evidence)
    identities = set()
    for record in records:
        _require(isinstance(record, RecordEvidence))
        _positive(record.record_id)
        _positive(record.selection_id)
        _require(record.record_id not in identities)
        identities.add(record.record_id)
        _text(record.source_system_kind)
        _text(record.origin)
        _require(record.selection_kind in SELECTION_KINDS and type(record.job_failed) is bool)
        _outcome(record.last_revision, processor_version)
        _require(record.last_revision.kind == "revision")
        if record.outcome is not None:
            _outcome(record.outcome, processor_version)
        if record.selection_kind == "conflict":
            _require(record.outcome is None and not record.job_failed)
    return records


def _window(local_date: date) -> tuple[date, date]:
    _require(type(local_date) is date)
    ordinal = local_date.toordinal()
    return (
        date.fromordinal(max(1, ordinal - WINDOW_DAYS)),
        date.fromordinal(min(date.max.toordinal(), ordinal + WINDOW_DAYS)),
    )


def _usable(record: RecordEvidence) -> bool:
    return (
        record.selection_kind == "projection"
        and not record.job_failed
        and record.outcome is not None
        and record.outcome.kind == "revision"
    )


def _span(record: RecordEvidence) -> Outcome:
    return record.outcome if _usable(record) else record.last_revision  # ty: ignore[invalid-explicit-return]  # Validated records provide a revision outcome or last revision for the span.


def _policies(
    policies: Iterable[SelectionPolicy], first: date, last: date
) -> list[SelectionPolicy]:
    result = list(policies)
    for policy in result:
        _require(isinstance(policy, SelectionPolicy))
        _positive(policy.policy_id)
        _require(type(policy.origins) is tuple and bool(policy.origins))
        seen = set()
        for origin in policy.origins:
            _require(type(origin) is tuple and len(origin) == 2)
            _text(origin[0])
            _text(origin[1])
            _require(origin not in seen)
            seen.add(origin)
        _require(policy.first_date is None or type(policy.first_date) is date)
        _require(policy.last_date is None or type(policy.last_date) is date)
        start, end = policy.first_date or date.min, policy.last_date or date.max
        _require(start <= end and start <= last and end >= first)
    result.sort(key=lambda policy: policy.first_date or date.min)
    for previous, following in zip(result, result[1:]):  # noqa: B905  # Preserve the published zip call and its default truncation behavior.
        _require((previous.last_date or date.max) < (following.first_date or date.min))
    return result


def _policy_on(policies: list[SelectionPolicy], day: date) -> SelectionPolicy | None:
    # Disjoint policies all meet the five-day window, so there are at most five.
    return next(
        (
            policy
            for policy in policies
            if (policy.first_date or date.min) <= day <= (policy.last_date or date.max)
        ),
        None,
    )


def _samples(outcome: Outcome) -> list[tuple[int, int, date | None]]:
    body = summary_contract._load_object(outcome.body_bytes)  # ty: ignore[invalid-argument-type]  # Revision validation establishes bytes before decoding sample data.
    _require(set(body) == {"samples"} and type(body["samples"]) is list)
    result = []
    for sample in body["samples"]:
        _require(
            type(sample) is dict
            and set(sample)
            in ({"time", "beats_per_minute"}, {"time", "beats_per_minute", "local_date"})
        )
        bpm = sample["beats_per_minute"]
        _require(type(bpm) is int and BPM_MIN <= bpm <= BPM_MAX)
        text = sample["time"]
        _require(type(text) is str)
        match = _INSTANT.fullmatch(text)
        _require(match is not None)
        instant_date = date.fromisoformat(match[1])  # ty: ignore[not-subscriptable]  # The preceding _require rejects a missing regular-expression match.
        hour, minute, second = int(match[2]), int(match[3]), int(match[4])  # ty: ignore[not-subscriptable]  # The preceding _require rejects a missing regular-expression match.
        _require(hour < 24 and minute < 60 and second < 60)
        instant = (
            (instant_date.toordinal() - _EPOCH_ORDINAL) * 86400 + hour * 3600 + minute * 60 + second
        ) * 1_000_000_000 + int((match[5] or "").ljust(9, "0"))  # ty: ignore[not-subscriptable]  # The preceding _require rejects a missing regular-expression match.
        day = None
        if "local_date" in sample:
            day_text = sample["local_date"]
            _require(type(day_text) is str and _DATE.fullmatch(day_text) is not None)
            day = date.fromisoformat(day_text)
            _require(outcome.first_date <= day <= outcome.last_date)  # ty: ignore[unsupported-operator]  # Revision validation establishes both exact date bounds.
        result.append((instant, bpm, day))
    # Use the dependency's RFC 8785 encoder, including its number rule.
    _require(summary_contract._encode(body) == outcome.body_bytes)
    return result


def _build(
    local_date: date,
    processor_version: str,
    policy_id: int | None,
    entries: Iterable[summary_contract.EvidenceEntry],
    conditions: Iterable[str],
    positions: tuple[summary_contract.DeliveryPosition, ...],
    body: bytes | None,
) -> summary_contract.HealthSummary:
    return summary_contract.build_summary(
        measure=MEASURE,
        record_type=RECORD_TYPE,
        local_date=local_date,
        derivation_version=DERIVATION_VERSION,
        processor_version=processor_version,
        source_selection_policy=policy_id,
        evidence=entries,
        reported_conditions=conditions,
        positions=positions,
        body=body,
    )


def _derive(
    local_date: date,
    processor_version: str,
    evidence: Iterable[RecordEvidence],
    policies: Iterable[SelectionPolicy],
    positions: Iterable[summary_contract.DeliveryPosition],
) -> summary_contract.HealthSummary:
    first, last = _window(local_date)
    _require(
        isinstance(processor_version, str) and processor_version in PROCESSOR_VERSIONS, FAILURES[1]
    )
    positions = tuple(positions)
    # Preflight only caller-supplied positions; later dependency refusals are defects.
    _build(local_date, processor_version, None, (), (), positions, None)
    records = _records(evidence, processor_version)
    policies = _policies(policies, first, last)
    by_id = {record.record_id: record for record in records}
    for record in records:
        span = _span(record)
        _require(span.first_date <= last and span.last_date >= first)  # ty: ignore[unsupported-operator]  # Validated revision spans have non-None dates; usable outcomes are present.
        if (
            record.selection_kind == "projection"
            and record.outcome is None
            and not record.job_failed
        ):
            raise _Refusal(FAILURES[2])

    days = [date.fromordinal(ordinal) for ordinal in range(first.toordinal(), last.toordinal() + 1)]
    available = {day: set() for day in days}
    for record in records:
        if _usable(record):
            for day in days:
                if record.outcome.first_date <= day <= record.outcome.last_date:  # ty: ignore[missing-union-attribute, unsupported-operator]  # Validated revision spans have non-None dates; usable outcomes are present.
                    available[day].add((record.source_system_kind, record.origin))
    applicable = {day: _policy_on(policies, day) for day in days}
    unresolved = {
        day: (len(applicable[day].origins) > 1 if applicable[day] else len(available[day]) > 1)  # ty: ignore[missing-union-attribute]  # The conditional branch already excludes a missing applicable policy.
        for day in days
    }
    admitted = {}
    for record in records:
        origin = (record.source_system_kind, record.origin)
        span = _span(record)
        admitted[record.record_id] = {
            day
            for day in days
            if span.first_date <= day <= span.last_date  # ty: ignore[unsupported-operator]  # Validated revision spans have non-None dates; usable outcomes are present.
            and not unresolved[day]
            and (applicable[day] is None or origin == applicable[day].origins[0])  # ty: ignore[missing-union-attribute]  # The conditional branch already excludes a missing applicable policy.
        }

    observations = []
    sample_dates = {}
    attributed = set()
    for record in records:
        if not _usable(record):
            continue
        samples = _samples(record.outcome)  # Even wholly excluded revisions are checked.  # ty: ignore[invalid-argument-type]  # _usable excludes missing or non-revision outcomes before sampling.
        record_days = admitted[record.record_id]
        dates = []
        for index, (instant, bpm, day) in enumerate(samples):
            dates.append(day)
            if day == local_date and local_date in record_days:
                attributed.add(record.record_id)
            if day is None:
                include = bool(record_days)
            elif first <= day <= last:
                include = day in record_days
            else:
                policy = _policy_on(policies, day)
                include = (
                    len(policy.origins) == 1
                    and (record.source_system_kind, record.origin) == policy.origins[0]
                    if policy
                    else bool(record_days)
                )
            if include:
                observations.append(
                    duplicate_observation_contract.Observation(
                        record.record_id,
                        index,
                        record.source_system_kind,
                        record.origin,
                        instant,
                        bpm,
                    )
                )
        sample_dates[record.record_id] = dates

    try:
        resolution = duplicate_observation_contract.resolve(observations)
    except duplicate_observation_contract.DuplicateObservationFailure:
        raise _Refusal(FAILURES[3])  # noqa: B904  # Preserve implicit chaining inside the existing public failure boundary.

    reasons: dict[int, set[str]] = {}
    placed_contributions = []
    # Consume the published resolution; never regroup observations here.
    for is_tie, resolutions in ((False, resolution.contributions), (True, resolution.ties)):
        for item in resolutions:
            members = (
                tuple(member for value_class in item.classes for member in value_class.members)  # ty: ignore[missing-union-attribute]  # is_tie records the preceding isinstance test for this exact resolution.
                if is_tie
                else item.members  # ty: ignore[missing-union-attribute]  # is_tie records the preceding isinstance test for this exact resolution.
            )
            dated = set()
            has_undated = False
            candidate = False
            member_records = set()
            for member in members:
                member_records.add(member.record_id)
                day = sample_dates[member.record_id][member.index]
                if day is None:
                    has_undated = True
                    span = by_id[member.record_id].outcome
                    candidate |= span.first_date <= local_date <= span.last_date  # ty: ignore[missing-union-attribute, unsupported-operator]  # Validated revision spans have non-None dates; usable outcomes are present.
                else:
                    dated.add(day)
                    candidate |= day == local_date
            placed = not has_undated and len(dated) == 1
            if placed:
                if local_date not in dated:
                    continue
                if not is_tie:
                    placed_contributions.append(item)
                    continue
                conditions = {"equal-time-conflict"}
            elif candidate:
                conditions = {"unallocatable-interval"}
                if is_tie:
                    conditions.add("equal-time-conflict")
            else:
                continue
            for record_id in member_records:
                if local_date in admitted[record_id]:
                    attributed.add(record_id)
                    reasons.setdefault(record_id, set()).update(conditions)

    entries = []
    contributing = set()
    conditions = set()
    policy = applicable[local_date]
    selected_origins = set(policy.origins) if policy else None
    for record in records:
        span = _span(record)
        if not span.first_date <= local_date <= span.last_date:  # ty: ignore[unsupported-operator]  # Validated revision spans have non-None dates; usable outcomes are present.
            continue
        if (
            selected_origins is not None
            and (record.source_system_kind, record.origin) not in selected_origins
        ):
            continue
        outcome = record.outcome
        outcome_id, version, identity = None, processor_version, None
        if record.selection_kind == "conflict":
            standing, version = "in-conflict", None
        elif record.job_failed:
            standing = "failed"
        else:
            outcome_id, identity = outcome.outcome_id, outcome.policy_identity  # ty: ignore[missing-union-attribute]  # Validated non-conflict, non-failed records have an outcome.
            if outcome.kind != "revision":  # ty: ignore[missing-union-attribute]  # Validated non-conflict, non-failed records have an outcome.
                standing = {
                    "quarantine": "quarantined",
                    "policy-pending": "policy-pending",
                    "unmodeled": "unresolved",
                }[outcome.kind]  # ty: ignore[missing-union-attribute]  # Validated non-conflict, non-failed records have an outcome.
            elif unresolved[local_date]:
                standing = "unresolved"
                conditions.add("selection-unresolved")
            elif record.record_id not in attributed:
                continue
            elif record.record_id in reasons:
                standing = "unresolved"
                conditions.update(reasons[record.record_id])
            else:
                standing = "contributing"
                contributing.add(record.record_id)
        entries.append(
            summary_contract.EvidenceEntry(
                record.record_id, record.selection_id, outcome_id, standing, version, identity
            )
        )

    count = total = groups = group_members = 0
    minimum, maximum = BPM_MAX, BPM_MIN
    for item in placed_contributions:
        contributors = {
            member.record_id
            for member in item.members  # ty: ignore[missing-union-attribute]  # Only Contribution instances are appended to placed_contributions.
            if member.record_id in contributing
        }
        if not contributors:
            continue
        count += 1
        total += item.value  # ty: ignore[missing-union-attribute]  # Only Contribution instances are appended to placed_contributions.
        minimum, maximum = min(minimum, item.value), max(maximum, item.value)  # ty: ignore[missing-union-attribute]  # Only Contribution instances are appended to placed_contributions.
        if item.is_group:  # ty: ignore[missing-union-attribute]  # Only Contribution instances are appended to placed_contributions.
            groups += 1
            group_members += len(item.members)  # ty: ignore[missing-union-attribute]  # Only Contribution instances are appended to placed_contributions.
            if len(contributors) >= 2:
                conditions.add("duplicate-grouped")
    body = None
    if count:
        values = {
            "duplicate_group_members": group_members,
            "duplicate_groups": groups,
            "maximum_beats_per_minute": maximum,
            "minimum_beats_per_minute": minimum,
            "sample_count": count,
            "sum_beats_per_minute": total,
        }
        _require(all(0 <= value < 2**53 for value in values.values()), FAILURES[3])
        body = summary_contract._encode(values)
    try:
        return _build(
            local_date,
            processor_version,
            policy.policy_id if policy else None,
            entries,
            conditions,
            positions,
            body,
        )
    except summary_contract.SummaryContractFailure:
        raise _Refusal(FAILURES[3])  # noqa: B904  # Preserve implicit chaining inside the existing public failure boundary.


@_failure_boundary
def derive_heart_rate_summary(
    *,
    local_date: date,
    processor_version: str,
    evidence: Iterable[RecordEvidence],
    policies: Iterable[SelectionPolicy],
    positions: Iterable[summary_contract.DeliveryPosition],
) -> summary_contract.HealthSummary:
    """Derive the daily Heart Rate Health Summary for one local date (R2-R14)."""
    return _derive(local_date, processor_version, evidence, policies, positions)


def _evidence_window(local_date: date, evidence: Iterable[RecordEvidence]) -> tuple[date, date]:
    window = _window(local_date)
    _records(evidence, None)
    return window


@_failure_boundary
def evidence_window(*, local_date: date, evidence: Iterable[RecordEvidence]) -> tuple[date, date]:
    """The inclusive first and last local dates whose evidence and policies the caller must pass (R4)."""
    return _evidence_window(local_date, evidence)
