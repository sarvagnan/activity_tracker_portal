"""derive-daily-steps@1: one candidate daily Steps Health Summary for one local date.

The caller hands in the date's Steps evidence as plain facts. Only intervals
from selected origins that lie within the date and share no time with another
such interval contribute, and their exact integer total is the body. Every
attributed record keeps one summary-contract@1 standing, and the summary is
built through summary_contract.build_summary
(packs/derive-daily-steps-1.spec.md).

Intervals are compared as integer nanoseconds. Summary construction and its
canonical encoding remain owned by the published summary contract.
"""

from __future__ import annotations  # noqa: I001  # Preserve the published module import order and import-time behavior.

from collections.abc import Callable, Iterable, Mapping  # noqa: F401  # Preserve the existing module attribute available to callers.
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timezone

from functools import wraps
import hashlib
from inspect import signature
import json
import re
from typing import Any

from zoneinfo import ZoneInfo

from . import interpret_steps, summary_contract

DERIVATION_VERSION = "derive-daily-steps@1"
MEASURE = "daily-steps"
RECORD_TYPE = "steps"
PROCESSOR_VERSION: str = interpret_steps.PROCESSOR.processor_version
WINDOW_DAYS = 0
FAILURES: tuple[str, ...] = (
    "daily-steps-input-invalid",
    "daily-steps-processor-unsupported",
    "daily-steps-evidence-pending",
    "daily-steps-invariant-violated",
    "daily-steps-total-out-of-range",
)

__all__ = [
    "DERIVATION_VERSION",
    "FAILURES",
    "MEASURE",
    "PROCESSOR_VERSION",
    "RECORD_TYPE",
    "WINDOW_DAYS",
    "DailyStepsFailure",
    "SelectionPolicy",
    "StepsEvidence",
    "StepsOutcome",
    "StepsRevision",
    "derive_daily_steps",
    "evidence_window",
]


class DailyStepsFailure(Exception):
    """A named failure raised instead of a result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


class _Refusal(Exception):
    """A module refusal; trusted only after caller input has been checked."""


# Representations show identities, kinds, versions, and flags only: never bytes,
# a count, an instant, an offset, a date, a source-system kind, or an origin (R15).


@dataclass(frozen=True)
class StepsRevision:
    """One Canonical Revision under the processor version, with its exact stored bytes."""

    outcome_id: int
    selection_id: int
    processor_version: str
    policy_identity: str
    header_bytes: bytes = field(repr=False)
    body_bytes: bytes = field(repr=False)


@dataclass(frozen=True)
class StepsOutcome:
    """The latest outcome under the processor version for a record's latest selection."""

    outcome_id: int
    kind: str
    processor_version: str
    policy_identity: str


@dataclass(frozen=True)
class StepsEvidence:
    """One Steps Source Record as the store's summary-evidence read returns it: facts, not standings."""

    record_id: int
    source_system_kind: str = field(repr=False)
    origin: str = field(repr=False)
    selection_id: int
    selection_kind: str
    outcome: StepsOutcome | None
    job_failed: bool
    last_revision: StepsRevision


@dataclass(frozen=True)
class SelectionPolicy:
    """One Source Selection Policy over inclusive local dates; a None date is an open end."""

    policy_id: int
    measure: str
    record_type: str
    origins: tuple[tuple[str, str], ...] = field(repr=False)
    first_date: date | None = field(repr=False)
    last_date: date | None = field(repr=False)


# Only exact fact classes and built-in leaves may cross into calculation. In
# particular, a dataclass instance does not make its untyped fields trustworthy.
_FACT_FIELDS = tuple(
    (cls, tuple(item.name for item in fields(cls)))
    for cls in (
        StepsRevision,
        StepsOutcome,
        StepsEvidence,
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
            inputs[name] = tuple(_items(inputs[name]))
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
            raise DailyStepsFailure(failure)
        except DailyStepsFailure as exc:
            # Raising outside the input handler alone still chains a caller's
            # active handler/throw/__exit__ exception. Clear it before re-raise.
            exc.__context__ = None
            raise

    return checked


def _require(condition: bool) -> None:
    if not condition:
        raise _Refusal(FAILURES[0])


def _identity(value: Any) -> None:
    _require(type(value) is int and value > 0)


def _text(value: Any) -> None:
    _require(isinstance(value, str) and bool(value))


def _items(value: Iterable[Any]) -> Iterable[Any]:
    _require(not isinstance(value, (str, bytes, Mapping)))
    return iter(value)


def _decimal_text(value: int) -> str:
    # Identities are unbounded positive integers, independent of the runtime's
    # optional integer-to-text digit limit.
    chunks = []
    while value >= 1_000_000_000:
        value, remainder = divmod(value, 1_000_000_000)
        chunks.append(f"{remainder:09d}")
    return str(value) + "".join(reversed(chunks))


_NS = 1_000_000_000
_DAY_NS = 86400 * _NS
_INSTANT = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]{1,9}))?Z"
)
_OFFSET = re.compile(r"([+-])([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?")


def _endpoint(endpoint: Any) -> tuple[int, int, bool]:
    """Read exactly the instant, applied offset and local date required by R6."""
    _require(isinstance(endpoint, dict))
    instant = endpoint["instant"]
    match = _INSTANT.fullmatch(instant) if isinstance(instant, str) else None
    _require(match is not None)
    year, month, day, hour, minute, second = map(int, match.groups()[:6])  # ty: ignore[missing-union-attribute]  # The preceding _require rejects a missing regular-expression match.
    value = datetime(year, month, day, hour, minute, second)
    fraction = int((match[7] or "").ljust(9, "0"))  # ty: ignore[not-subscriptable]  # The preceding _require rejects a missing regular-expression match.
    # An ordinal-based origin avoids float timestamps and range-edge UTC
    # conversions. Only differences/order matter, so no epoch subtraction.
    instant_ns = (value.toordinal() * 86400 + hour * 3600 + minute * 60 + second) * _NS + fraction
    offset = endpoint["applied_offset"]
    match = _OFFSET.fullmatch(offset) if isinstance(offset, str) else None
    _require(match is not None)
    hours, minutes, seconds = int(match[2]), int(match[3]), int(match[4] or "0")  # ty: ignore[not-subscriptable]  # The preceding _require rejects a missing regular-expression match.
    _require(
        hours <= 18 and minutes < 60 and seconds < 60 and (hours < 18 or minutes == seconds == 0)
    )
    shift = (hours * 3600 + minutes * 60 + seconds) * (-1 if match[1] == "-" else 1)  # ty: ignore[not-subscriptable]  # The preceding _require rejects a missing regular-expression match.
    ordinal, within_day = divmod(instant_ns + shift * _NS, _DAY_NS)
    local = endpoint["local_date"]
    _require(isinstance(local, str) and date.fromordinal(ordinal).isoformat() == local)
    return instant_ns, ordinal, within_day == 0


def _revision(item: StepsEvidence) -> tuple[int, int, int, int, int]:
    revision = item.last_revision
    _require(isinstance(revision, StepsRevision))
    _identity(revision.outcome_id)
    _identity(revision.selection_id)
    _text(revision.processor_version)
    _text(revision.policy_identity)
    _require(revision.processor_version == PROCESSOR_VERSION)
    _require(isinstance(revision.header_bytes, bytes) and bool(revision.header_bytes))
    _require(isinstance(revision.body_bytes, bytes) and bool(revision.body_bytes))
    header = json.loads(revision.header_bytes)
    body = json.loads(revision.body_bytes)
    _require(isinstance(header, dict) and isinstance(body, dict))
    _require(
        header["record_type"] == RECORD_TYPE
        and header["processor_version"] == revision.processor_version
        and header["policy_identity"] == revision.policy_identity
        and header["record_id"] == _decimal_text(item.record_id)
        and header["selection_id"] == _decimal_text(revision.selection_id)
        and header["source_system_kind"] == item.source_system_kind
        and header["origin"] == item.origin
        and header["body_sha256"] == hashlib.sha256(revision.body_bytes).hexdigest()
    )
    schema = header["body_schema"]
    _require(
        isinstance(schema, dict)
        and set(schema) == {"record_type", "body_version"}
        and schema["record_type"] == RECORD_TYPE
        and type(schema["body_version"]) is int
        and schema["body_version"] == 1
    )
    _require(
        set(body) == {"count"}
        and type(body["count"]) is int
        and interpret_steps.COUNT_MIN <= body["count"] <= interpret_steps.COUNT_MAX
    )
    time = header["time"]
    _require(isinstance(time, dict) and time["shape"] == "interval")
    start, start_day, _ = _endpoint(time["start"])
    end, end_day, midnight = _endpoint(time["end"])
    if midnight and end_day > start_day:
        end_day -= 1
    return start, end, min(start_day, end_day), max(start_day, end_day), body["count"]


def _evidence(
    evidence: Iterable[StepsEvidence],
) -> list[tuple[StepsEvidence, tuple[int, int, int, int, int]]]:
    result = []
    seen = set()
    for item in _items(evidence):
        _require(isinstance(item, StepsEvidence))
        _identity(item.record_id)
        _identity(item.selection_id)
        _text(item.source_system_kind)
        _text(item.origin)
        _require(item.record_id not in seen)
        seen.add(item.record_id)
        _require(
            item.selection_kind in ("projection", "conflict") and type(item.job_failed) is bool
        )
        _require(
            item.selection_kind != "conflict" or (item.outcome is None and not item.job_failed)
        )
        interval = _revision(item)
        outcome = item.outcome
        if outcome is not None:
            _require(isinstance(outcome, StepsOutcome))
            _identity(outcome.outcome_id)
            _text(outcome.processor_version)
            _text(outcome.policy_identity)
            _require(outcome.processor_version == PROCESSOR_VERSION)
            _require(outcome.kind in ("revision", "quarantine", "policy-pending", "unmodeled"))
            if outcome.kind == "revision":
                revision = item.last_revision
                _require(
                    outcome.outcome_id == revision.outcome_id
                    and item.selection_id == revision.selection_id
                    and outcome.policy_identity == revision.policy_identity
                )
        result.append((item, interval))
    return result


def _policy(local_date: date, policies: Iterable[SelectionPolicy]) -> SelectionPolicy | None:
    applicable = None
    seen = set()
    for policy in _items(policies):
        _require(isinstance(policy, SelectionPolicy))
        _identity(policy.policy_id)
        _require(policy.policy_id not in seen)
        seen.add(policy.policy_id)
        _require(policy.measure == MEASURE and policy.record_type == RECORD_TYPE)
        _require(policy.first_date is None or type(policy.first_date) is date)
        _require(policy.last_date is None or type(policy.last_date) is date)
        _require(
            policy.first_date is None
            or policy.last_date is None
            or policy.first_date <= policy.last_date
        )
        _require(isinstance(policy.origins, tuple) and bool(policy.origins))
        origins = set()
        for origin in policy.origins:
            _require(isinstance(origin, tuple) and len(origin) == 2)
            _text(origin[0])
            _text(origin[1])
            _require(origin not in origins)
            origins.add(origin)
        if (policy.first_date is None or policy.first_date <= local_date) and (
            policy.last_date is None or policy.last_date >= local_date
        ):
            _require(applicable is None)
            applicable = policy
    return applicable


def _entry(item: StepsEvidence, standing: str) -> summary_contract.EvidenceEntry:
    if standing == "in-conflict":
        return summary_contract.EvidenceEntry(
            item.record_id, item.selection_id, None, standing, None, None
        )
    if standing == "failed":
        return summary_contract.EvidenceEntry(
            item.record_id, item.selection_id, None, standing, PROCESSOR_VERSION, None
        )
    outcome = item.outcome
    return summary_contract.EvidenceEntry(
        item.record_id,
        item.selection_id,
        outcome.outcome_id,  # ty: ignore[missing-union-attribute]  # Validated record kind and failure state guarantee an outcome in this branch.
        standing,
        outcome.processor_version,  # ty: ignore[missing-union-attribute]  # Validated record kind and failure state guarantee an outcome in this branch.
        outcome.policy_identity,  # ty: ignore[missing-union-attribute]  # Validated record kind and failure state guarantee an outcome in this branch.
    )


@_failure_boundary
def derive_daily_steps(
    *,
    local_date: date,
    processor_version: str,
    evidence: Iterable[StepsEvidence],
    policies: Iterable[SelectionPolicy],
    positions: Iterable[summary_contract.DeliveryPosition],
) -> summary_contract.HealthSummary:
    """Derive the candidate daily Steps Health Summary for one local date (R4-R14)."""
    _require(type(local_date) is date)
    _text(processor_version)
    if processor_version != PROCESSOR_VERSION:
        raise _Refusal(FAILURES[1])
    positions = tuple(_items(positions))
    # Ask the published owner to validate positions before any pending decision.
    try:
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
    except summary_contract.SummaryContractFailure:
        raise _Refusal(FAILURES[0])  # noqa: B904  # Preserve implicit chaining inside the existing public failure boundary.
    records = _evidence(evidence)
    policy = _policy(local_date, policies)
    admitted = set(policy.origins) if policy is not None else None
    day = local_date.toordinal()
    attributed = [
        (item, interval)
        for item, interval in records
        if interval[2] <= day <= interval[3]
        and (admitted is None or (item.source_system_kind, item.origin) in admitted)
    ]
    origins = {
        (item.source_system_kind, item.origin)
        for item, _ in attributed
        if item.selection_kind == "projection"
        and not item.job_failed
        and item.outcome is not None
        and item.outcome.kind == "revision"
    }
    selection_unresolved = policy is None and len(origins) > 1
    entries = []
    candidates = []
    conditions = set()
    for item, interval in attributed:
        if item.selection_kind == "conflict":
            entries.append(_entry(item, "in-conflict"))
        elif item.job_failed:
            entries.append(_entry(item, "failed"))
        elif item.outcome is None:
            raise _Refusal(FAILURES[2])
        elif item.outcome.kind != "revision":
            standing = {
                "quarantine": "quarantined",
                "policy-pending": "policy-pending",
                "unmodeled": "unresolved",
            }[item.outcome.kind]
            entries.append(_entry(item, standing))
        else:
            crossing = interval[2] != interval[3]
            if selection_unresolved:
                conditions.add("selection-unresolved")
            if crossing:
                conditions.add("unallocatable-interval")
            if crossing or selection_unresolved:
                entries.append(_entry(item, "unresolved"))
            else:
                candidates.append((interval[0], interval[1], item, interval[4]))
    # One sort, then a sweep of connected overlap components. Keeping the
    # component's furthest end catches nesting as well as overlap chains.
    candidates.sort(key=lambda candidate: (candidate[0], candidate[1]))
    total = 0
    component_start = 0
    while component_start < len(candidates):
        component_end = component_start + 1
        reach = candidates[component_start][1]
        while component_end < len(candidates) and candidates[component_end][0] < reach:
            reach = max(reach, candidates[component_end][1])
            component_end += 1
        overlapping = component_end - component_start > 1
        if overlapping:
            conditions.add("unallocatable-interval")
        for index in range(component_start, component_end):
            _, _, item, count = candidates[index]
            entries.append(_entry(item, "unresolved" if overlapping else "contributing"))
            if not overlapping:
                total += count
        component_start = component_end
    if total > 2**53 - 1:
        raise _Refusal(FAILURES[4])
    body = b'{"steps":' + str(total).encode("ascii") + b"}" if total else None
    try:
        return summary_contract.build_summary(
            measure=MEASURE,
            record_type=RECORD_TYPE,
            local_date=local_date,
            derivation_version=DERIVATION_VERSION,
            processor_version=processor_version,
            source_selection_policy=policy.policy_id if policy is not None else None,
            evidence=entries,
            reported_conditions=conditions,
            positions=positions,
            body=body,
        )
    except summary_contract.SummaryContractFailure:
        raise _Refusal(FAILURES[3])  # noqa: B904  # Preserve implicit chaining inside the existing public failure boundary.


@_failure_boundary
def evidence_window(*, local_date: date, evidence: Iterable[StepsEvidence]) -> tuple[date, date]:
    """Validate the supplied evidence and return the exact one-date Steps window."""
    _require(type(local_date) is date)
    _evidence(evidence)
    return local_date, local_date
