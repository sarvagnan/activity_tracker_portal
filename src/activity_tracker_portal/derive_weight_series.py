"""derive-weight-series@1: one local date's Weight Health Summary, as one pure function.

Each Weight record is placed on the local date of its Canonical Revision. The
date's Source Selection Policy, or the single available origin, admits records;
equal-time observations are resolved by duplicate-observation-contract@1; the
summary is built by summary-contract@1. The body is the day's resolved points,
its unresolved instants, and its latest point (packs/derive-weight-series-1.spec.md).

"""

from __future__ import annotations  # noqa: I001  # Preserve the published module import order and import-time behavior.

from collections.abc import Iterable
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from inspect import signature
import hashlib
import math
import re

from zoneinfo import ZoneInfo

from . import duplicate_observation_contract, interpret_weight, summary_contract

DERIVATION_VERSION = "derive-weight-series@1"
MEASURE = "weight-series"
RECORD_TYPE = "weight"
PROCESSOR_VERSION: str = interpret_weight.PROCESSOR.processor_version
WINDOW_DAYS = 2
FAILURES: tuple[str, ...] = (
    "weight-series-input-invalid",
    "weight-series-processor-unsupported",
    "weight-series-evidence-pending",
    "weight-series-invariant-violated",
)

__all__ = [
    "DERIVATION_VERSION",
    "FAILURES",
    "MEASURE",
    "PROCESSOR_VERSION",
    "RECORD_TYPE",
    "WINDOW_DAYS",
    "RevisionBytes",
    "SelectionPolicy",
    "WeightEvidence",
    "WeightOutcome",
    "WeightPoint",
    "WeightSeriesBody",
    "WeightSeriesFailure",
    "WeightTie",
    "decode_weight_series_body",
    "derive_weight_series",
    "evidence_window",
]


class WeightSeriesFailure(Exception):
    """A named failure raised instead of a result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


class _Refusal(Exception):
    """A module refusal; trusted only after caller input has been checked."""


# Representations show identities, kinds, and counts only: never an instant, a
# mass, an origin, a date, or bytes (R16).


@dataclass(frozen=True)
class RevisionBytes:
    """One Canonical Revision's exact header and body bytes."""

    header_bytes: bytes = field(repr=False)
    body_bytes: bytes = field(repr=False)


@dataclass(frozen=True)
class WeightOutcome:
    """One processing outcome; `revision` is present exactly for kind "revision"."""

    outcome_id: int
    kind: str
    processor_version: str
    policy_identity: str = field(repr=False)
    revision: RevisionBytes | None


@dataclass(frozen=True)
class WeightEvidence:
    """One Weight Source Record placed in the window, as operational-store@6's summary-evidence read lists it."""

    record_id: int
    source_system_kind: str = field(repr=False)
    origin: str = field(repr=False)
    selection_id: int
    selection_kind: str
    outcome: WeightOutcome | None
    job_failed: bool
    last_revision: WeightOutcome


@dataclass(frozen=True)
class SelectionPolicy:
    """One weight-series Source Selection Policy over inclusive local dates; a None bound is open."""

    policy_id: int
    first_date: date | None = field(repr=False)
    last_date: date | None = field(repr=False)
    origins: tuple[tuple[str, str], ...] = field(repr=False)


@dataclass(frozen=True)
class WeightPoint:
    """One resolved instant of the day, with the day's records at it, ascending."""

    instant_ns: int = field(repr=False)
    weight_grams: float = field(repr=False)
    record_ids: tuple[int, ...]


@dataclass(frozen=True)
class WeightTie:
    """One unresolved instant of the day, with the day's tied records, ascending. No value."""

    instant_ns: int = field(repr=False)
    record_ids: tuple[int, ...]


@dataclass(frozen=True)
class WeightSeriesBody:
    """The decoded body: the latest point or None, every resolved point, and every unresolved instant."""

    latest: WeightPoint | None
    points: tuple[WeightPoint, ...]
    ties: tuple[WeightTie, ...]


# Only exact fact classes and built-in leaves may cross into calculation. In
# particular, a dataclass instance does not make its untyped fields trustworthy.
_FACT_FIELDS = tuple(
    (cls, tuple(item.name for item in fields(cls)))
    for cls in (
        RevisionBytes,
        WeightOutcome,
        WeightEvidence,
        SelectionPolicy,
        summary_contract.DeliveryPosition,
        summary_contract.HealthSummary,
        summary_contract.SummaryHeader,
        summary_contract.Coverage,
        summary_contract.DataWatermark,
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
    if "processor_version" in inputs:
        _require(type(inputs["processor_version"]) is str)
        if inputs["processor_version"] != PROCESSOR_VERSION:
            # The operation refuses this built-in string before touching any
            # other argument. R5 gives unsupported precedence over all evidence.
            return
    # Consume ALL caller iterables before checking any of the resulting facts.
    # A caller failure here is input-invalid regardless of its class or payload.
    for name in ("evidence", "policies", "positions"):
        if name in inputs:
            if name == "positions":
                _require(type(inputs[name]) is tuple)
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
            raise WeightSeriesFailure(failure)
        except WeightSeriesFailure as exc:
            # Raising outside the input handler alone still chains a caller's
            # active handler/throw/__exit__ exception. Clear it before re-raise.
            exc.__context__ = None
            raise

    return checked


def _require(condition):
    if not condition:
        raise _Refusal(FAILURES[0])


def _positive_identity(value):
    _require(type(value) is int and value > 0)


def _nonempty_text(value):
    _require(type(value) is str and bool(value))


_INSTANT = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]{3}|[0-9]{6}|[0-9]{9}))?Z"
)
_EPOCH = datetime(1970, 1, 1)
_SECOND_NS = 1_000_000_000


def _instant_ns(text, *, body=False):
    _require(type(text) is str)
    match = _INSTANT.fullmatch(text)
    _require(match is not None)
    year, month, day, hour, minute, second, fraction = match.groups()  # ty: ignore[missing-union-attribute]  # The preceding _require rejects a missing regular-expression match.
    _require(not body or fraction is not None and len(fraction) == 9)
    whole = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second))
    delta = whole - _EPOCH
    return (delta.days * 86400 + delta.seconds) * _SECOND_NS + int((fraction or "").ljust(9, "0"))


def _instant_text(value):
    seconds, fraction = divmod(value, _SECOND_NS)
    whole = _EPOCH + timedelta(seconds=seconds)
    return (
        f"{whole.year:04d}-{whole.month:02d}-{whole.day:02d}T"
        f"{whole.hour:02d}:{whole.minute:02d}:{whole.second:02d}.{fraction:09d}Z"
    )


def _window(local_date):
    _require(type(local_date) is date)
    ordinal = local_date.toordinal()
    return (
        date.fromordinal(max(1, ordinal - WINDOW_DAYS)),
        date.fromordinal(min(date.max.toordinal(), ordinal + WINDOW_DAYS)),
    )


def _outcome(outcome):
    _require(type(outcome) is WeightOutcome)
    _positive_identity(outcome.outcome_id)
    _require(outcome.kind in ("revision", "unmodeled", "policy-pending", "quarantine"))
    _require(outcome.processor_version == PROCESSOR_VERSION)
    _nonempty_text(outcome.policy_identity)
    if outcome.kind == "revision":
        _require(type(outcome.revision) is RevisionBytes)
    else:
        _require(outcome.revision is None)


def _revision(item, outcome, *, current):
    revision = outcome.revision
    # Use the summary contract's strict parser and binary64 interpretation.
    header = summary_contract._load_object(revision.header_bytes)
    body = summary_contract._load_object(revision.body_bytes, binary64=True)
    _require(header["record_type"] == RECORD_TYPE)
    schema = header["body_schema"]
    _require(
        type(schema) is dict
        and set(schema) == {"body_version", "record_type"}
        and type(schema["body_version"]) is int
        and schema["body_version"] == 1
        and schema["record_type"] == RECORD_TYPE
    )
    _require(header["record_id"] == summary_contract._decimal_text(item.record_id))
    # A noncurrent revision may legitimately belong to an older selection.
    _positive_identity(summary_contract._decimal_value(header["selection_id"]))
    if current:
        _require(header["selection_id"] == summary_contract._decimal_text(item.selection_id))
    _require(
        header["source_system_kind"] == item.source_system_kind
        and header["origin"] == item.origin
        and header["processor_version"] == outcome.processor_version
        and header["policy_identity"] == outcome.policy_identity
        and header["body_sha256"] == hashlib.sha256(revision.body_bytes).hexdigest()
    )
    time = header["time"]
    _require(type(time) is dict and time["shape"] == "instant")
    start = time["start"]
    _require(type(start) is dict)
    day_text = start["local_date"]
    _require(
        type(day_text) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day_text) is not None
    )
    day = date.fromisoformat(day_text)
    instant = _instant_ns(start["instant"])
    _require(set(body) == {"weight_grams"} and type(body["weight_grams"]) is float)
    _require(math.isfinite(body["weight_grams"]))
    return day, instant, body["weight_grams"]


def _validated_evidence(evidence, window):
    parsed = []
    seen = set()
    for item in evidence:
        _require(type(item) is WeightEvidence)
        _positive_identity(item.record_id)
        _positive_identity(item.selection_id)
        _nonempty_text(item.source_system_kind)
        _nonempty_text(item.origin)
        _require(
            item.record_id not in seen
            and item.selection_kind in ("projection", "conflict")
            and type(item.job_failed) is bool
        )
        seen.add(item.record_id)
        _outcome(item.last_revision)
        _require(item.last_revision.kind == "revision")
        if item.outcome is not None:
            _outcome(item.outcome)
        current = item.outcome is not None and item.outcome.kind == "revision"
        if current:
            _require(item.outcome == item.last_revision)
        day, instant, mass = _revision(item, item.last_revision, current=current)
        _require(window[0] <= day <= window[1])
        parsed.append((item, day, instant, mass))
    return parsed


def _validated_policies(policies, window):
    # The window has at most five dates, so each policy is visited a constant
    # number of times regardless of the evidence or policy count.
    by_date = {}
    seen = set()
    days = tuple(
        date.fromordinal(n) for n in range(window[0].toordinal(), window[1].toordinal() + 1)
    )
    for policy in policies:
        _require(type(policy) is SelectionPolicy)
        _positive_identity(policy.policy_id)
        _require(policy.policy_id not in seen)
        seen.add(policy.policy_id)
        _require(policy.first_date is None or type(policy.first_date) is date)
        _require(policy.last_date is None or type(policy.last_date) is date)
        first, last = policy.first_date or date.min, policy.last_date or date.max
        _require(first <= last and type(policy.origins) is tuple and bool(policy.origins))
        origins = set()
        for origin in policy.origins:
            _require(type(origin) is tuple and len(origin) == 2)
            _nonempty_text(origin[0])
            _nonempty_text(origin[1])
            _require(origin not in origins)
            origins.add(origin)
        for day in days:
            if first <= day <= last:
                _require(day not in by_date)
                by_date[day] = (policy.policy_id, frozenset(origins))
    return by_date


def _usable(item):
    return (
        item.selection_kind == "projection"
        and not item.job_failed
        and item.outcome is not None
        and item.outcome.kind == "revision"
    )


def _point_json(point):
    return {
        "instant": _instant_text(point.instant_ns),
        "weight_grams": point.weight_grams,
        "record_ids": [summary_contract._decimal_text(n) for n in point.record_ids],
    }


def _derive(local_date, parsed, by_date, positions):
    available = {}
    for item, day, _, _ in parsed:
        if _usable(item):
            available.setdefault(day, set()).add((item.source_system_kind, item.origin))
    observations = []
    attributed = []
    eligible_today = set()
    conditions = set()
    for item, day, instant, mass in parsed:
        policy = by_date.get(day)
        origin = (item.source_system_kind, item.origin)
        if policy is not None and origin not in policy[1]:
            continue
        admitted = len(policy[1]) == 1 if policy is not None else len(available.get(day, ())) == 1
        usable = _usable(item)
        if usable and admitted:
            observations.append(
                duplicate_observation_contract.Observation(
                    item.record_id, 0, item.source_system_kind, item.origin, instant, mass
                )
            )
            if day == local_date:
                eligible_today.add(item.record_id)
        if day == local_date:
            attributed.append(item)
            if usable and not admitted:
                conditions.add("selection-unresolved")

    resolution = duplicate_observation_contract.resolve(observations)
    # The resolver, rather than this unit, decides every group and tie. Only
    # membership on this local date is projected from that single result.
    points = []
    ties = []
    contributing = set()
    for contribution in resolution.contributions:
        ids = tuple(n for n in contribution.record_ids if n in eligible_today)
        if ids:
            points.append(WeightPoint(contribution.instant_ns, float(contribution.value), ids))
            contributing.update(ids)
            if len(ids) >= 2:
                conditions.add("duplicate-grouped")
    for tie in resolution.ties:
        ids = tuple(n for n in tie.record_ids if n in eligible_today)
        if ids:
            ties.append(WeightTie(tie.instant_ns, ids))
            conditions.add("equal-time-conflict")
    entries = []
    for item in attributed:
        if item.selection_kind == "conflict":
            standing, outcome_id, version, identity = "in-conflict", None, None, None
        elif item.job_failed:
            standing, outcome_id, version, identity = "failed", None, PROCESSOR_VERSION, None
        else:
            outcome = item.outcome
            standing = {
                "quarantine": "quarantined",
                "policy-pending": "policy-pending",
                "unmodeled": "unresolved",
                "revision": "unresolved",
            }[outcome.kind]
            if item.record_id in contributing:
                standing = "contributing"
            outcome_id, version, identity = (
                outcome.outcome_id,
                outcome.processor_version,
                outcome.policy_identity,
            )
        entries.append(
            summary_contract.EvidenceEntry(
                item.record_id, item.selection_id, outcome_id, standing, version, identity
            )
        )
    body = None
    if points:
        latest = points[-1] if not ties or points[-1].instant_ns > ties[-1].instant_ns else None
        body = summary_contract._encode(
            {
                "latest": _point_json(latest) if latest is not None else None,
                "points": [_point_json(point) for point in points],
                "ties": [
                    {
                        "instant": _instant_text(tie.instant_ns),
                        "record_ids": [summary_contract._decimal_text(n) for n in tie.record_ids],
                    }
                    for tie in ties
                ],
            }
        )
    return summary_contract.build_summary(
        measure=MEASURE,
        record_type=RECORD_TYPE,
        local_date=local_date,
        derivation_version=DERIVATION_VERSION,
        processor_version=PROCESSOR_VERSION,
        source_selection_policy=by_date[local_date][0] if local_date in by_date else None,
        evidence=entries,
        reported_conditions=conditions,
        positions=positions,
        body=body,
    )


@_failure_boundary
def derive_weight_series(
    *,
    local_date: date,
    processor_version: str,
    evidence: Iterable[WeightEvidence],
    policies: Iterable[SelectionPolicy],
    positions: tuple[summary_contract.DeliveryPosition, ...],
) -> summary_contract.HealthSummary:
    """Derive the weight-series Health Summary for one local date (R4-R16)."""
    if processor_version != PROCESSOR_VERSION:
        raise _Refusal(FAILURES[1])
    window = _window(local_date)
    parsed = _validated_evidence(evidence, window)
    by_date = _validated_policies(policies, window)
    _require(type(positions) is tuple)
    # Validate caller-owned watermark facts before deriving any observations.
    summary_contract.build_summary(
        measure=MEASURE,
        record_type=RECORD_TYPE,
        local_date=local_date,
        derivation_version=DERIVATION_VERSION,
        processor_version=PROCESSOR_VERSION,
        source_selection_policy=None,
        evidence=(),
        reported_conditions=(),
        positions=positions,
        body=None,
    )
    if any(
        item.selection_kind == "projection" and item.outcome is None and not item.job_failed
        for item, _, _, _ in parsed
    ):
        raise _Refusal(FAILURES[2])
    try:
        return _derive(local_date, parsed, by_date, positions)
    except Exception:
        raise _Refusal(FAILURES[3])  # noqa: B904  # Preserve implicit chaining inside the existing public failure boundary.


@_failure_boundary
def evidence_window(*, local_date: date, evidence: Iterable[WeightEvidence]) -> tuple[date, date]:
    """Validate the evidence and return the clamped, inclusive five-date window."""
    window = _window(local_date)
    _validated_evidence(evidence, window)
    return window


def _decode_ids(value):
    _require(type(value) is list and bool(value))
    ids = tuple(summary_contract._decimal_value(n) for n in value)
    _require(all(a < b for a, b in zip(ids, ids[1:])))  # noqa: B905  # Preserve the published zip call and its default truncation behavior.
    return ids


def _decode_point(value):
    _require(type(value) is dict and set(value) == {"instant", "record_ids", "weight_grams"})
    _require(type(value["weight_grams"]) is float and math.isfinite(value["weight_grams"]))
    return WeightPoint(
        _instant_ns(value["instant"], body=True),
        value["weight_grams"],
        _decode_ids(value["record_ids"]),
    )


@_failure_boundary
def decode_weight_series_body(summary: summary_contract.HealthSummary) -> WeightSeriesBody | None:
    """Decode this derivation's checked body, or None when no value exists."""
    _require(type(summary) is summary_contract.HealthSummary)
    header = summary.header
    _require(
        header.derivation_version == DERIVATION_VERSION
        and header.measure == MEASURE
        and header.record_type == RECORD_TYPE
    )
    if summary.body_bytes is None:
        return None
    body = summary_contract._load_object(summary.body_bytes, binary64=True)
    _require(summary_contract._encode(body) == summary.body_bytes)
    _require(set(body) == {"latest", "points", "ties"})
    _require(type(body["points"]) is list and bool(body["points"]) and type(body["ties"]) is list)
    points = tuple(_decode_point(point) for point in body["points"])
    ties = []
    for value in body["ties"]:
        _require(type(value) is dict and set(value) == {"instant", "record_ids"})
        ties.append(
            WeightTie(_instant_ns(value["instant"], body=True), _decode_ids(value["record_ids"]))
        )
    _require(all(a.instant_ns < b.instant_ns for a, b in zip(points, points[1:])))  # noqa: B905  # Preserve the published zip call and its default truncation behavior.
    _require(all(a.instant_ns < b.instant_ns for a, b in zip(ties, ties[1:])))  # noqa: B905  # Preserve the published zip call and its default truncation behavior.
    _require(
        not {point.instant_ns for point in points}.intersection(tie.instant_ns for tie in ties)
    )
    latest = _decode_point(body["latest"]) if body["latest"] is not None else None
    expected = points[-1] if not ties or points[-1].instant_ns > ties[-1].instant_ns else None
    _require(latest == expected)
    return WeightSeriesBody(latest, points, tuple(ties))
