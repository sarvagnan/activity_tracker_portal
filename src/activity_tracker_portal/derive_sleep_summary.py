"""derive-sleep-summary@1: one wake date's Sleep Sessions as one candidate Health Summary.

Every whole Sleep Session belongs to the local date of its end, as its Canonical
Revision attributed it. Same-class stage time is unioned inside and across the
date's sessions; gaps and unknown stages stay unclassified; a differently
classified overlap, or an overlap with a session of another wake date, makes
the sessions involved unresolved (packs/derive-sleep-summary-1.spec.md).

The implementation uses one sorted boundary sequence for interval unions,
conflict checks, and exact per-session and daily duration partitions.
"""

from __future__ import annotations  # noqa: I001  # Preserve the published module import order and import-time behavior.

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timezone
from functools import wraps
from inspect import signature
import hashlib

from zoneinfo import ZoneInfo

from . import summary_contract
from ._interpret_nested_time import parse_instant_ns

DERIVATION_VERSION = "derive-sleep-summary@1"
MEASURE = "sleep-summary"
RECORD_TYPE = "sleep-session"
SUPPORTED_PROCESSOR_VERSIONS: tuple[str, ...] = ("interpret-sleep-session@1",)
# Sleeping, light, deep, REM.
ASLEEP_CODES: tuple[int, ...] = (2, 4, 5, 6)
# Awake, out of bed, awake in bed.
AWAKE_CODES: tuple[int, ...] = (1, 3, 7)
# Unknown: its time is unclassified and never conflicts.
UNCLASSIFIED_CODES: tuple[int, ...] = (0,)
WINDOW_DAYS = 2
FAILURES: tuple[str, ...] = (
    "sleep-summary-input-invalid",
    "sleep-summary-processor-unsupported",
    "sleep-summary-evidence-pending",
    "sleep-summary-invariant-violated",
)

__all__ = [
    "ASLEEP_CODES",
    "AWAKE_CODES",
    "DERIVATION_VERSION",
    "FAILURES",
    "MEASURE",
    "RECORD_TYPE",
    "SUPPORTED_PROCESSOR_VERSIONS",
    "UNCLASSIFIED_CODES",
    "WINDOW_DAYS",
    "SelectionPolicy",
    "SleepEvidence",
    "SleepOutcome",
    "SleepSummaryFailure",
    "derive_sleep_summary",
    "evidence_window",
]


class SleepSummaryFailure(Exception):
    """A named failure raised instead of a result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


class _Refusal(Exception):
    """A module refusal; trusted only after caller input has been checked."""


# Representations show identities, kinds, and flags only: never bytes, an
# instant, a date, an origin, or a source-system kind (R15).


@dataclass(frozen=True)
class SleepOutcome:
    """One processing outcome as the store's summary-evidence read returns it."""

    outcome_id: int
    kind: str
    processor_version: str
    policy_identity: str
    header_bytes: bytes | None = field(repr=False)
    body_bytes: bytes | None = field(repr=False)


@dataclass(frozen=True)
class SleepEvidence:
    """The facts, not the standing, of one Sleep Session Source Record."""

    record_id: int
    source_system_kind: str = field(repr=False)
    origin: str = field(repr=False)
    selection_id: int
    selection_kind: str
    outcome: SleepOutcome | None
    job_failed: bool
    last_revision: SleepOutcome


@dataclass(frozen=True)
class SelectionPolicy:
    """One live Source Selection Policy for sleep-summary over inclusive local dates; None is an open end."""

    policy_id: int
    origins: tuple[tuple[str, str], ...] = field(repr=False)
    first_date: date | None = field(repr=False)
    last_date: date | None = field(repr=False)


# Only exact fact classes and built-in leaves may cross into calculation. In
# particular, a dataclass instance does not make its untyped fields trustworthy.
_FACT_FIELDS = tuple(
    (cls, tuple(item.name for item in fields(cls)))
    for cls in (
        SleepOutcome,
        SleepEvidence,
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
            _require(not isinstance(inputs[name], (str, bytes, bytearray)))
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
            raise SleepSummaryFailure(failure)
        except SleepSummaryFailure as exc:
            # Raising outside the input handler alone still chains a caller's
            # active handler/throw/__exit__ exception. Clear it before re-raise.
            exc.__context__ = None
            raise

    return checked


def _require(condition):
    if not condition:
        raise _Refusal(FAILURES[0])


def _positive(value):
    _require(type(value) is int and value > 0)


def _text(value):
    _require(isinstance(value, str) and bool(value))


@dataclass(frozen=True, repr=False)
class _Revision:
    start: int
    end: int
    start_date: date
    wake_date: date
    start_text: str
    end_text: str
    stages: tuple[tuple[int, int, int], ...]


def _read_revision(record_id, outcome):
    """Check stored bytes using the published canonical binary64 encoding."""
    header = summary_contract._load_object(outcome.header_bytes, binary64=True)
    body = summary_contract._load_object(outcome.body_bytes, binary64=True)
    _require(summary_contract._encode(header) == outcome.header_bytes)
    _require(summary_contract._encode(body) == outcome.body_bytes)
    _require(header["record_type"] == RECORD_TYPE)
    _require(header["record_id"] == summary_contract._decimal_text(record_id))
    _require(header["body_schema"]["record_type"] == RECORD_TYPE)
    body_version = header["body_schema"]["body_version"]
    # Binary64 decoding represents JSON numbers as floats; bool is not a number.
    _require(type(body_version) in (int, float) and body_version == 1)
    _require(header["body_sha256"] == hashlib.sha256(outcome.body_bytes).hexdigest())
    temporal = header["time"]
    _require(temporal["shape"] == "interval")
    start, end = temporal["start"], temporal["end"]
    start_text, end_text = start["instant"], end["instant"]
    # Stage validity and date attribution belong to the published processor.
    # Reading its instants preserves their exact nanoseconds and original text.
    stages = []
    for stage in body["stages"]:
        _require(type(stage["stage"]) in (int, float))
        stages.append(
            (
                parse_instant_ns(stage["start_time"]),
                parse_instant_ns(stage["end_time"]),
                int(stage["stage"]),
            )
        )
    return _Revision(
        parse_instant_ns(start_text),
        parse_instant_ns(end_text),
        date.fromisoformat(start["local_date"]),
        date.fromisoformat(end["local_date"]),
        start_text,
        end_text,
        tuple(stages),
    )


def _outcome(value, processor_version):
    _require(isinstance(value, SleepOutcome))
    _positive(value.outcome_id)
    _require(
        isinstance(value.kind, str)
        and value.kind in ("revision", "unmodeled", "policy-pending", "quarantine")
    )
    _text(value.processor_version)
    _text(value.policy_identity)
    if processor_version is not None:
        _require(value.processor_version == processor_version)
    if value.kind == "revision":
        _require(type(value.header_bytes) is bytes and type(value.body_bytes) is bytes)
    else:
        _require(value.header_bytes is None and value.body_bytes is None)


def _evidence(values, processor_version=None):
    _require(not isinstance(values, (str, bytes, bytearray)))
    records = {}
    for item in values:
        _require(isinstance(item, SleepEvidence))
        _positive(item.record_id)
        _positive(item.selection_id)
        _text(item.source_system_kind)
        _text(item.origin)
        _require(
            isinstance(item.selection_kind, str)
            and item.selection_kind in ("projection", "conflict")
        )
        _require(type(item.job_failed) is bool)
        _require(item.record_id not in records)
        _outcome(item.last_revision, processor_version)
        _require(item.last_revision.kind == "revision")
        last = _read_revision(item.record_id, item.last_revision)
        placing = last
        if item.outcome is not None:
            _outcome(item.outcome, processor_version)
            if item.outcome.kind == "revision":
                # The usual store shape shares the two objects. A separate
                # nonplacing last revision was checked above as well.
                placing = (
                    last
                    if item.outcome is item.last_revision
                    else _read_revision(item.record_id, item.outcome)
                )
        records[item.record_id] = (item, placing)
    return records


def _policies(values):
    _require(not isinstance(values, (str, bytes, bytearray)))
    ordered = []
    for policy in values:
        _require(isinstance(policy, SelectionPolicy))
        _positive(policy.policy_id)
        _require(type(policy.origins) is tuple and bool(policy.origins))
        for pair in policy.origins:
            _require(type(pair) is tuple and len(pair) == 2)
            _text(pair[0])
            _text(pair[1])
        origins = frozenset(policy.origins)
        _require(len(origins) == len(policy.origins))
        _require(policy.first_date is None or type(policy.first_date) is date)
        _require(policy.last_date is None or type(policy.last_date) is date)
        first = (policy.first_date or date.min).toordinal()
        last = (policy.last_date or date.max).toordinal()
        _require(first <= last)
        ordered.append((first, last, policy.policy_id, origins))
    ordered.sort(key=lambda row: row[0])
    for previous, current in zip(ordered, ordered[1:]):  # noqa: B905  # Preserve the published zip call and its default truncation behavior.
        _require(previous[1] < current[0])
    return [row[0] for row in ordered], ordered


def _policy(day, starts, policies):
    index = bisect_right(starts, day.toordinal()) - 1
    if index >= 0 and day.toordinal() <= policies[index][1]:
        return policies[index]
    return None


def _standing(item):
    if item.selection_kind == "conflict":
        return "in-conflict"
    if item.job_failed:
        return "failed"
    if item.outcome is None:
        return "pending"
    return {
        "revision": "contributing",
        "unmodeled": "unresolved",
        "policy-pending": "policy-pending",
        "quarantine": "quarantined",
    }[item.outcome.kind]


# Each event is (nanosecond, record identity, stage code, delta, interval end).
# Code -1 denotes a session boundary. Stage starts retain the end so overlap
# queries can scan the single sorted event sequence without another stage sort.
def _boundaries(records, eligible, pending):
    events = []
    for identity in eligible | pending:
        _, revision = records[identity]
        events.append((revision.start, identity, -1, 1, revision.end))
        events.append((revision.end, identity, -1, -1, revision.end))
        if identity in eligible:
            for start, end, code in revision.stages:
                events.append((start, identity, code, 1, end))
                events.append((end, identity, code, -1, end))
    events.sort()
    return events


def _union(events, identities, codes):
    """Union selected intervals in a linear pass over sorted boundaries."""
    result = []
    active = 0
    start = None
    for instant, identity, code, delta, _ in events:
        if identity not in identities or code not in codes:
            continue
        if active == 0:
            start = instant
        active += delta
        if active == 0 and start < instant:
            result.append((start, instant))
    return result


def _overlapping(events, identities, codes, intervals):
    """Find intervals meeting a union, with strict half-open comparisons."""
    result = set()
    cursor = 0
    for start, identity, code, delta, end in events:
        if delta != 1 or identity not in identities or code not in codes:
            continue
        while cursor < len(intervals) and intervals[cursor][1] <= start:
            cursor += 1
        if cursor == len(intervals):
            break
        if intervals[cursor][0] < end:
            result.add(identity)
    return result


def _figures(events):
    """Accumulate both exact duration partitions in one boundary sweep."""
    covered = asleep = awake = unstaged = mixed = 0
    stages = {}
    active_codes = {}
    active_sessions = 0
    previous = None
    for instant, _, code, delta, _ in events:
        if previous is not None and active_sessions:
            length = instant - previous
            covered += length
            if any(code in ASLEEP_CODES for code in active_codes):
                asleep += length
            elif any(code in AWAKE_CODES for code in active_codes):
                awake += length
            if not active_codes:
                unstaged += length
            elif len(active_codes) == 1:
                only = next(iter(active_codes))
                stages[only] = stages.get(only, 0) + length
            else:
                mixed += length
        if code == -1:
            active_sessions += delta
        else:
            count = active_codes.get(code, 0) + delta
            if count:
                active_codes[code] = count
            else:
                del active_codes[code]
        previous = instant
    return {
        "covered_ns": str(covered),
        "asleep_ns": str(asleep),
        "awake_ns": str(awake),
        "unclassified_ns": str(covered - asleep - awake),
        "unstaged_ns": str(unstaged),
        "mixed_stage_ns": str(mixed),
        "stage_ns": {str(code): str(length) for code, length in stages.items() if length},
    }


def _body(records, contributing, events):
    if not contributing:
        return None
    ordered = sorted(
        contributing,
        key=lambda identity: (records[identity][1].start, records[identity][1].end, identity),
    )
    per_session = {identity: [] for identity in contributing}
    all_events = []
    for event in events:
        if event[1] in contributing:
            per_session[event[1]].append(event)
            all_events.append(event)
    sessions = []
    overlapping = set()
    longest_end = None
    longest_id = None
    summed_duration = 0
    for identity in ordered:
        revision = records[identity][1]
        figures = _figures(per_session[identity])
        figures["duration_ns"] = figures.pop("covered_ns")
        figures.update(
            record_id=summary_contract._decimal_text(identity),
            start_time=revision.start_text,
            end_time=revision.end_text,
        )
        sessions.append(figures)
        summed_duration += revision.end - revision.start
        # The furthest prior end witnesses every overlap in start order; any
        # other prior session it hides has already been marked on its own turn.
        if longest_end is not None and revision.start < longest_end:
            overlapping.update((identity, longest_id))
        if longest_end is None or revision.end > longest_end:
            longest_end, longest_id = revision.end, identity
    totals = _figures(all_events)
    totals.update(
        session_count=len(ordered),
        overlapping_session_count=len(overlapping),
        overlap_ns=str(summed_duration - int(totals["covered_ns"])),
    )
    return summary_contract._encode({"sessions": sessions, "totals": totals})


@_failure_boundary
def evidence_window(*, local_date: date, evidence: Iterable[SleepEvidence]) -> tuple[date, date]:
    """The inclusive local dates whose evidence and policies the caller must pass for `local_date` (R5)."""
    _require(type(local_date) is date)
    records = _evidence(evidence)
    earliest = local_date.toordinal()
    for _, revision in records.values():
        if revision.wake_date == local_date:
            earliest = min(earliest, revision.start_date.toordinal())
    return (
        date.fromordinal(max(1, earliest - WINDOW_DAYS)),
        date.fromordinal(min(date.max.toordinal(), local_date.toordinal() + WINDOW_DAYS)),
    )


@_failure_boundary
def derive_sleep_summary(
    *,
    local_date: date,
    processor_version: str,
    evidence: Iterable[SleepEvidence],
    policies: Iterable[SelectionPolicy],
    positions: Iterable[summary_contract.DeliveryPosition],
) -> summary_contract.HealthSummary:
    """Derive the candidate Sleep Health Summary of one wake date (R4-R15)."""
    if processor_version not in SUPPORTED_PROCESSOR_VERSIONS:
        raise _Refusal(FAILURES[1])
    _require(type(local_date) is date)
    records = _evidence(evidence, processor_version)
    starts, policies = _policies(policies)
    _require(not isinstance(positions, (str, bytes, bytearray)))
    positions = tuple(positions)
    # Consume positions only once, then delegate their domain checks to the
    # published contract before pending evidence or any derived-value call.
    summary_contract.build_summary(
        measure=MEASURE,
        record_type=RECORD_TYPE,
        local_date=local_date,
        derivation_version=DERIVATION_VERSION,
        processor_version=processor_version,
        source_selection_policy=None,
        evidence=(),
        reported_conditions=(),
        positions=positions,
        body=None,
    )
    policy = _policy(local_date, starts, policies)
    standings = {}
    eligible = set()
    pending = set()
    target = set()
    for identity, (item, revision) in records.items():
        own_policy = _policy(revision.wake_date, starts, policies)
        if own_policy is not None and (item.source_system_kind, item.origin) not in own_policy[3]:
            continue
        standing = _standing(item)
        if revision.wake_date == local_date:
            standings[identity] = standing
            if standing == "pending":
                raise _Refusal(FAILURES[2])
            if standing == "contributing":
                target.add(identity)
        if standing == "contributing":
            eligible.add(identity)
        elif standing == "pending":
            pending.add(identity)
    events = _boundaries(records, eligible, pending)
    session_code = (-1,)
    target_union = _union(events, target, session_code)
    if _overlapping(events, pending, session_code, target_union):
        raise _Refusal(FAILURES[2])
    conditions = set()
    unresolved = set()
    origins = {
        (records[identity][0].source_system_kind, records[identity][0].origin)
        for identity in target
    }
    if policy is None and len(origins) > 1:
        conditions.add("selection-unresolved")
        unresolved.update(target)
    neighbours = _union(events, eligible - target, session_code)
    across_dates = _overlapping(events, target, session_code, neighbours)
    if across_dates:
        conditions.add("unallocatable-interval")
        unresolved.update(across_dates)
    asleep = _union(events, eligible, ASLEEP_CODES)
    awake = _union(events, eligible, AWAKE_CODES)
    conflicting = _overlapping(events, target, ASLEEP_CODES, awake) | _overlapping(
        events, target, AWAKE_CODES, asleep
    )
    if conflicting:
        conditions.add("classification-conflict")
        unresolved.update(conflicting)
    entries = []
    for identity, standing in standings.items():
        item = records[identity][0]
        if identity in unresolved:
            standing = "unresolved"
        outcome_id = version = policy_identity = None
        if standing == "failed":
            version = processor_version
        elif standing != "in-conflict":
            outcome_id = item.outcome.outcome_id
            version = item.outcome.processor_version
            policy_identity = item.outcome.policy_identity
        entries.append(
            summary_contract.EvidenceEntry(
                identity, item.selection_id, outcome_id, standing, version, policy_identity
            )
        )
    body = _body(records, target - unresolved, events)
    try:
        return summary_contract.build_summary(
            measure=MEASURE,
            record_type=RECORD_TYPE,
            local_date=local_date,
            derivation_version=DERIVATION_VERSION,
            processor_version=processor_version,
            source_selection_policy=policy[2] if policy is not None else None,
            evidence=entries,
            reported_conditions=conditions,
            positions=positions,
            body=body,
        )
    except summary_contract.SummaryContractFailure:
        raise _Refusal(FAILURES[3]) from None
