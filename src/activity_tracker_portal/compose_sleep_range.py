"""compose-sleep-range@1: the wake-date Sleep summaries of one range period, composed without counting time twice.

It checks the caller's input, hands the days to `range_summary_contract.summarize_range` and carries its result
unchanged, refuses any day of a derivation version it does not read, reads each valued day's
`derive-sleep-summary@1` body strictly, withholds every date whose sessions collide with a session of another date,
and gives one entry per given day and the exact range total (packs/compose-sleep-range-1.spec.md).

The input boundary detaches caller containers before range checks and body decoding.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from types import MappingProxyType
from typing import Any

from . import derive_sleep_summary as _derive_sleep_summary
from . import range_summary_contract, summary_contract
from .range_summary_contract import RangeDay, RangePeriod, RangeSummary

COMPOSITION_VERSION = "compose-sleep-range@1"
MEASURE = "sleep-summary"
RECORD_TYPE = "sleep-session"
SUPPORTED_DERIVATION_VERSIONS: tuple[str, ...] = ("derive-sleep-summary@1",)
STAGE_CODES: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6, 7)
ASLEEP_CODES = _derive_sleep_summary.ASLEEP_CODES
AWAKE_CODES = _derive_sleep_summary.AWAKE_CODES
UNCLASSIFIED_CODES = _derive_sleep_summary.UNCLASSIFIED_CODES
FAILURES: tuple[str, ...] = (
    "sleep-range-input-invalid",
    "sleep-range-derivation-unsupported",
    "sleep-range-invariant-violated",
)

__all__ = [
    "ASLEEP_CODES",
    "AWAKE_CODES",
    "COMPOSITION_VERSION",
    "FAILURES",
    "MEASURE",
    "RECORD_TYPE",
    "STAGE_CODES",
    "SUPPORTED_DERIVATION_VERSIONS",
    "UNCLASSIFIED_CODES",
    "SleepDay",
    "SleepFigures",
    "SleepRange",
    "SleepRangeFailure",
    "compose_sleep_range",
]


class SleepRangeFailure(Exception):
    """A named failure raised instead of a result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


# Representations show the class name and, for a range, its versions and counts: never a date, instant,
# duration, session count, record identity, state, or condition (Interface, Representations).


@dataclass(frozen=True, repr=False)
class SleepFigures:
    """The figures of one day's body totals, or of the range total, in exact integer nanoseconds."""

    session_count: int
    overlapping_session_count: int
    covered_ns: int
    asleep_ns: int
    awake_ns: int
    unclassified_ns: int
    unstaged_ns: int
    mixed_stage_ns: int
    overlap_ns: int
    stage_ns: tuple[tuple[int, int], ...]

    def __repr__(self) -> str:
        return "SleepFigures()"


@dataclass(frozen=True, repr=False)
class SleepDay:
    """One given day: its date, state, conditions, and figures, which are None without a value or when withheld."""

    local_date: date
    primary_state: str
    evidence_conditions: tuple[str, ...]
    publication_conditions: tuple[str, ...]
    figures: SleepFigures | None

    def __repr__(self) -> str:
        return "SleepDay()"


@dataclass(frozen=True, repr=False)
class SleepRange:
    """The composed Sleep range: the shared range result, one entry per given day, and the exact total."""

    composition_version: str
    range_summary: RangeSummary
    days: tuple[SleepDay, ...]
    total: SleepFigures | None
    complete: bool

    def __repr__(self) -> str:
        date_count = getattr(self.range_summary, "date_count", None)
        days = self.days if type(self.days) is tuple else ()
        withheld = sum(
            1
            for day in days
            if type(day) is SleepDay
            and day.figures is None
            and day.primary_state in ("measured", "partial")
        )
        return (
            f"SleepRange(composition_version={COMPOSITION_VERSION!r}, measure={MEASURE!r}, "
            f"record_type={RECORD_TYPE!r}, date_count={date_count if type(date_count) is int else '?'}, "
            f"entries={len(days)}, withheld={withheld})"
        )


class _Refusal(Exception):
    """A plain internal signal, trusted only outside caller and dependency calls."""


def _require(condition: bool, failure: str = FAILURES[0]) -> None:
    if not condition:
        raise _Refusal(failure)


def _text_tuple(value: Any) -> None:
    _require(type(value) is tuple)
    _require(all(type(item) is str for item in value))


def _check_summary(summary: Any) -> None:
    """Check opaque public fields before comparing, hashing, or ordering any facts."""
    _require(type(summary) is summary_contract.HealthSummary)
    header = summary.header
    _require(type(header) is summary_contract.SummaryHeader)
    for name in (
        "contract_version",
        "derivation_version",
        "measure",
        "record_type",
        "processor_version",
        "primary_state",
    ):
        _require(type(getattr(header, name)) is str)
    _require(type(header.local_date) is date)
    _require(header.source_selection_policy is None or type(header.source_selection_policy) is int)
    _require(header.body_sha256 is None or type(header.body_sha256) is str)
    _text_tuple(header.fallback_timezone_identities)
    _text_tuple(header.evidence_conditions)
    coverage = header.coverage
    _require(type(coverage) is summary_contract.Coverage)
    for name in (
        "contributing",
        "unresolved",
        "in_conflict",
        "policy_pending",
        "failed",
        "quarantined",
    ):
        _require(type(getattr(coverage, name)) is int)
    watermark = header.watermark
    _require(type(watermark) is summary_contract.DataWatermark)
    _require(type(watermark.evidence_set_sha256) is str)
    _require(type(watermark.positions) is tuple)
    for position in watermark.positions:
        _require(type(position) is summary_contract.DeliveryPosition)
        _require(type(position.installation_id) is str)
        _require(type(position.sequence) is int)
        for instant in (position.receipt_time, position.processed_at):
            _require(type(instant) is datetime)
            _require(instant.tzinfo is UTC)
    _require(type(summary.header_bytes) is bytes)
    _require(type(summary.evidence_bytes) is bytes)
    _require(summary.body_bytes is None or type(summary.body_bytes) is bytes)
    _require(type(summary.summary_sha256) is str)


def _prepare(period: Any, days: Any) -> tuple[RangeDay, ...]:
    _require(days is not None)
    # The built-in descriptor bypasses caller metaclasses, including class hashes
    # used by the Mapping ABC's cache. Nominal forbidden classes need no ABC call.
    for base in type.__dict__["__mro__"].__get__(type(days)):
        _require(
            base is not str
            and base is not bytes
            and base is not bytearray
            and base is not Mapping
            and base is not dict
            and base is not MappingProxyType
            and base is not RangeDay
        )
    safe_metaclass = True
    for name, expected in (("__hash__", type.__hash__), ("__eq__", type.__eq__)):
        for base in type.__dict__["__mro__"].__get__(type(type(days))):
            namespace = type.__dict__["__dict__"].__get__(base)
            if name in namespace:
                safe_metaclass = safe_metaclass and namespace[name] is expected
                break
    if safe_metaclass:
        _require(not issubclass(type(days), Mapping))
    copied = tuple(days)
    _require(type(period) is RangePeriod)
    _require(type(period.kind) is str)
    _require(type(period.first_date) is date)
    _require(type(period.last_date) is date)
    prepared = []
    for day in copied:
        _require(type(day) is RangeDay)
        _check_summary(day.summary)
        conditions = day.publication_conditions
        kind = type(conditions)
        _require(kind is list or kind is tuple or kind is set or kind is frozenset)
        _require(all(type(name) is str for name in conditions))
        prepared.append(RangeDay(day.summary, tuple(conditions)))
    return tuple(prepared)


def _range_result(period: RangePeriod, days: tuple[RangeDay, ...]) -> RangeSummary:
    try:
        result = range_summary_contract.summarize_range(
            measure=MEASURE, record_type=RECORD_TYPE, period=period, days=days
        )
    except KeyboardInterrupt, SystemExit, GeneratorExit:
        raise
    except BaseException as exc:
        failure = (
            FAILURES[0] if type(exc) is range_summary_contract.RangeSummaryFailure else FAILURES[2]
        )
    else:
        _require(type(result) is RangeSummary, FAILURES[2])
        return result
    # A dependency cannot forge a trusted private refusal or supply its payload.
    raise _Refusal(failure)


_NATURAL = re.compile(r"(?:0|[1-9][0-9]*)\Z")
_INSTANT = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})"
    r"(?:\.([0-9]{3}|[0-9]{6}|[0-9]{9}))?Z\Z"
)
_DURATIONS = ("asleep_ns", "awake_ns", "unclassified_ns", "unstaged_ns", "mixed_stage_ns")
_SESSION_KEYS = frozenset(
    ("record_id", "start_time", "end_time", "duration_ns", "stage_ns", *_DURATIONS)
)
_TOTAL_KEYS = frozenset(
    (
        "session_count",
        "overlapping_session_count",
        "covered_ns",
        "overlap_ns",
        "stage_ns",
        *_DURATIONS,
    )
)


def _natural(value: Any) -> int:
    _require(type(value) is str and _NATURAL.fullmatch(value) is not None)
    # Each int conversion is prechecked ASCII and at most nine digits, independent
    # of Python's process-wide integer-string limit. Identities stay text instead.
    number = 0
    for offset in range(0, len(value), 9):
        chunk = value[offset : offset + 9]
        number = number * 10 ** len(chunk) + int(chunk)
    return number


def _reject_number(_value: str) -> Any:
    raise _Refusal(FAILURES[0])


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _json_body(body: bytes) -> Any:
    try:
        return json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_int=_natural,
            parse_float=_reject_number,
            parse_constant=_reject_number,
        )
    except UnicodeDecodeError, json.JSONDecodeError, RecursionError:
        # These parser failures are malformed input, not unexpected worker faults.
        raise _Refusal(FAILURES[0]) from None


def _canonical(value: Any) -> bytes:
    """Encode the checked body subset of RFC 8785, with ASCII keys and integer counts.

    All strings have already been checked as ASCII instants, decimal text, or
    fixed field names. The only JSON numbers are the two counts, checked against
    the resident session array and its overlapping-session set.
    Thus lexical key order is also UTF-16 order, and decimal integer spelling is
    ECMAScript spelling; json supplies the RFC string escaping and delimiters.
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def _instant(value: Any) -> int:
    _require(type(value) is str)
    match = _INSTANT.fullmatch(value)
    _require(match is not None)
    if match is None:
        raise _Refusal(FAILURES[0])
    year, month, day, hour, minute, second = (int(part) for part in match.groups()[:6])
    _require(1 <= year <= 9999 and 1 <= month <= 12)
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    lengths = (31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    _require(1 <= day <= lengths[month - 1])
    _require(hour < 24 and minute < 60 and second < 60)
    previous_year = year - 1
    ordinal = (
        365 * previous_year
        + previous_year // 4
        - previous_year // 100
        + previous_year // 400
        + sum(lengths[: month - 1])
        + day
        - 1
    )
    fraction = match.group(7) or ""
    return ((ordinal * 24 + hour) * 3600 + minute * 60 + second) * 10**9 + int(
        fraction.ljust(9, "0")
    )


def _figures(value: Any, *, session: bool) -> SleepFigures:
    _require(type(value) is dict)
    _require(value.keys() == (_SESSION_KEYS if session else _TOTAL_KEYS))
    covered = _natural(value["duration_ns" if session else "covered_ns"])
    asleep, awake, unclassified, unstaged, mixed = (_natural(value[name]) for name in _DURATIONS)
    stage = value["stage_ns"]
    _require(type(stage) is dict)
    _require(all(key in tuple(str(code) for code in STAGE_CODES) for key in stage))
    stages = tuple(
        (code, _natural(stage[str(code)]) if str(code) in stage else 0) for code in STAGE_CODES
    )
    _require(all(_natural(length) > 0 for length in stage.values()))
    _require(asleep + awake + unclassified == covered)
    _require(unstaged + mixed + sum(length for _, length in stages) == covered)
    _require(unclassified == unstaged + stages[0][1])
    _require(asleep >= sum(stages[code][1] for code in ASLEEP_CODES))
    _require(awake >= sum(stages[code][1] for code in AWAKE_CODES))
    count, overlapping, overlap = 1, 0, 0
    if not session:
        count, overlapping = value["session_count"], value["overlapping_session_count"]
        _require(type(count) is int and type(overlapping) is int)
        _require(0 <= overlapping <= count)
        overlap = _natural(value["overlap_ns"])
    return SleepFigures(
        count, overlapping, covered, asleep, awake, unclassified, unstaged, mixed, overlap, stages
    )


def _sum_figures(figures: list[SleepFigures]) -> SleepFigures | None:
    if not figures:
        return None
    return SleepFigures(
        sum(item.session_count for item in figures),
        sum(item.overlapping_session_count for item in figures),
        sum(item.covered_ns for item in figures),
        sum(item.asleep_ns for item in figures),
        sum(item.awake_ns for item in figures),
        sum(item.unclassified_ns for item in figures),
        sum(item.unstaged_ns for item in figures),
        sum(item.mixed_stage_ns for item in figures),
        sum(item.overlap_ns for item in figures),
        tuple((code, sum(item.stage_ns[code][1] for item in figures)) for code in STAGE_CODES),
    )


def _read_body(
    summary: summary_contract.HealthSummary,
) -> tuple[SleepFigures | None, list[tuple[int, int, str]]]:
    header = summary.header
    if header.primary_state not in ("measured", "partial"):
        _require(summary.body_bytes is None and header.body_sha256 is None)
        return None, []
    body_bytes = summary.body_bytes
    _require(body_bytes is not None)
    if body_bytes is None:
        raise _Refusal(FAILURES[0])
    _require(hashlib.sha256(body_bytes).hexdigest() == header.body_sha256)
    body = _json_body(body_bytes)
    _require(type(body) is dict and body.keys() == {"sessions", "totals"})
    sessions = body["sessions"]
    _require(type(sessions) is list and bool(sessions))
    totals = _figures(body["totals"], session=False)
    _require(totals.session_count == len(sessions) == header.coverage.contributing)
    intervals = []
    figures = []
    identities = set()
    previous = None
    longest_end = None
    longest_index = 0
    overlapping = set()
    covered = summed = 0
    for index, session in enumerate(sessions):
        item = _figures(session, session=True)
        identity = session["record_id"]
        _require(type(identity) is str and _NATURAL.fullmatch(identity) is not None)
        _require(identity != "0" and identity not in identities)
        identities.add(identity)
        start, end = _instant(session["start_time"]), _instant(session["end_time"])
        _require(start < end and item.covered_ns == end - start)
        ordering = (start, end, len(identity), identity)
        _require(previous is None or previous < ordering)
        previous = ordering
        intervals.append((start, end, identity))
        figures.append(item)
        summed += end - start
        if longest_end is not None and start < longest_end:
            overlapping.update((index, longest_index))
        if longest_end is None:
            covered += end - start
        elif end > longest_end:
            covered += end - max(start, longest_end)
        if longest_end is None or end > longest_end:
            longest_end, longest_index = end, index
    _require(totals.covered_ns == covered)
    _require(totals.overlap_ns == summed - covered)
    _require(totals.overlapping_session_count == len(overlapping))
    if not overlapping:
        _require(totals == _sum_figures(figures))
    _require(_canonical(body) == body_bytes)
    return totals, intervals


def _withheld(sessions: list[tuple[int, int, str, date]]) -> set[date]:
    """One sort and two linear sweeps find every cross-date half-open overlap.

    Forward, the two furthest ends on distinct dates detect a prior collision.
    Backward, the two earliest starts detect a later one. The second date keeps
    same-date sessions from hiding collisions; no date is removed after marking.
    """
    withheld = set()
    owners = {}
    for _, _, identity, local_date in sessions:
        if identity in owners and owners[identity] != local_date:
            withheld.update((owners[identity], local_date))
        else:
            owners[identity] = local_date
    sessions.sort()
    for backward in (False, True):
        extremes: list[tuple[int, date]] = []
        for start, end, _, local_date in reversed(sessions) if backward else sessions:
            if any(
                other_date != local_date and (instant < end if backward else instant > start)
                for instant, other_date in extremes
            ):
                withheld.add(local_date)
            values = dict((other_date, instant) for instant, other_date in extremes)
            instant = start if backward else end
            if local_date in values:
                instant = (
                    min(values[local_date], instant)
                    if backward
                    else max(values[local_date], instant)
                )
            values[local_date] = instant
            extremes = sorted(
                ((instant, day) for day, instant in values.items()), reverse=not backward
            )[:2]
    return withheld


def _compose(period: RangePeriod, days: tuple[RangeDay, ...]) -> SleepRange:
    result = _range_result(period, days)
    for day in days:
        _require(
            day.summary.header.derivation_version in SUPPORTED_DERIVATION_VERSIONS, FAILURES[1]
        )
    decoded = []
    sessions = []
    for day in days:
        figures, intervals = _read_body(day.summary)
        decoded.append(figures)
        sessions.extend((*interval, day.summary.header.local_date) for interval in intervals)
    withheld = _withheld(sessions)
    entries = tuple(
        SleepDay(
            day.summary.header.local_date,
            day.summary.header.primary_state,
            day.summary.header.evidence_conditions,
            tuple(
                name
                for name in summary_contract.PUBLICATION_CONDITIONS
                if name in day.publication_conditions
            ),
            None if day.summary.header.local_date in withheld else figures,
        )
        for day, figures in zip(days, decoded, strict=True)
    )
    total = _sum_figures([entry.figures for entry in entries if entry.figures is not None])
    return SleepRange(COMPOSITION_VERSION, result, entries, total, result.complete and not withheld)


def compose_sleep_range(*, period: RangePeriod, days: Iterable[RangeDay]) -> SleepRange:
    """Compose the daily Sleep summaries given for the period (R5-R11)."""
    trusted = False
    prepared = ()
    try:
        prepared = _prepare(period, days)
        trusted = True
        return _compose(period, prepared)
    except KeyboardInterrupt, SystemExit, GeneratorExit:
        raise
    except BaseException as exc:
        failure = FAILURES[2] if trusted else FAILURES[0]
        if trusted and type(exc) is _Refusal:
            failure = exc.args[0]
    del period, days, prepared
    try:
        raise SleepRangeFailure(failure)
    except SleepRangeFailure as exc:
        # Raising outside the handler still chains a caller's active exception.
        exc.__context__ = None
        raise
