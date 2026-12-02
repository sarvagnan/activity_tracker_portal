"""compose-heart-rate-range@1: one Heart Rate range result as a pure calculation.

For one range-summary-contract@1 period and the daily Heart Rate Health Summaries the caller gives, the unit builds
the shared range result with `range_summary_contract.summarize_range`, refuses a day built by a derivation version it
cannot read, checks every day's body and body digest, and combines the daily exact sums, sample counts, minima,
maxima, and Duplicate Group counts into one sample population whose mean is the exact fraction of the summed sum and
count (packs/compose-heart-rate-range-1.spec.md).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from fractions import Fraction
from types import MappingProxyType
from typing import Any, NoReturn

from . import range_summary_contract, summary_contract
from .derive_heart_rate_summary import DERIVATION_VERSION, MEASURE, RECORD_TYPE

COMPOSITION_VERSION = "compose-heart-rate-range@1"
SUPPORTED_DERIVATION_VERSIONS: tuple[str, ...] = (DERIVATION_VERSION,)
FAILURES: tuple[str, ...] = (
    "heart-rate-range-input-invalid",
    "heart-rate-range-derivation-unsupported",
    "heart-rate-range-invariant-violated",
)

__all__ = [
    "COMPOSITION_VERSION",
    "FAILURES",
    "MEASURE",
    "RECORD_TYPE",
    "SUPPORTED_DERIVATION_VERSIONS",
    "HeartRateDay",
    "HeartRateRange",
    "HeartRateRangeFailure",
    "SamplePopulation",
    "compose_heart_rate_range",
]

# The Interface's dependencies: the shared range result and the Health Summary classes.
_DEPENDENCIES = (range_summary_contract, summary_contract)


class HeartRateRangeFailure(Exception):
    """A named failure raised instead of a range result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


# Representations show only the class name and, for HeartRateRange, the composition version, the measure, the
# record type, and two counts: never a date, instant, health value, record identity, or condition text (R10).


@dataclass(frozen=True, repr=False)
class SamplePopulation:
    """A sample population: exact integer counts and beats per minute, and the exact mean as a reduced fraction."""

    sample_count: int
    sum_beats_per_minute: int
    mean_beats_per_minute: Fraction
    minimum_beats_per_minute: int
    maximum_beats_per_minute: int
    duplicate_groups: int
    duplicate_group_members: int

    def __repr__(self) -> str:
        return "SamplePopulation(...)"


@dataclass(frozen=True, repr=False)
class HeartRateDay:
    """One given day: its date, primary state, conditions, and sample population, or None without a value."""

    local_date: date
    primary_state: str
    evidence_conditions: tuple[str, ...]
    publication_conditions: tuple[str, ...]
    population: SamplePopulation | None

    def __repr__(self) -> str:
        return "HeartRateDay(...)"


@dataclass(frozen=True, repr=False)
class HeartRateRange:
    """The shared range result unchanged, one entry per given day, and the range sample population or None."""

    composition_version: str
    range_summary: range_summary_contract.RangeSummary
    days: tuple[HeartRateDay, ...]
    population: SamplePopulation | None

    def __repr__(self) -> str:
        return (
            f"HeartRateRange(composition_version={self.composition_version!r}, measure={MEASURE!r}, "
            f"record_type={RECORD_TYPE!r}, date_count={self.range_summary.date_count!r}, "
            f"days={len(self.days)!r})"
        )


def compose_heart_rate_range(
    *,
    period: range_summary_contract.RangePeriod,
    days: Iterable[range_summary_contract.RangeDay],
) -> HeartRateRange:
    """Compose the Heart Rate range result for one period (R2-R11)."""
    trusted = False
    try:
        days = _prepare_inputs(period, days)
        trusted = True
        return _compose(period, days)
    except KeyboardInterrupt, SystemExit, GeneratorExit:
        raise
    except BaseException as exc:
        failure = FAILURES[2] if trusted else FAILURES[0]
        if trusted and type(exc) is _Refusal:
            failure = exc.args[0]
    # Discard every input-bearing frame and reference before creating a fresh
    # public failure, including when the caller already has an active handler.
    del period, days
    try:
        raise HeartRateRangeFailure(failure)
    except HeartRateRangeFailure as exc:
        exc.__cause__ = None
        exc.__context__ = None
        raise


class _Refusal(Exception):
    """A plain internal signal, trusted only when raised during calculation."""

    def __repr__(self) -> str:
        return "_Refusal(...)"


def _require(condition: bool, failure: str = FAILURES[0]) -> None:
    if not condition:
        raise _Refusal(failure)


def _string_tuple(value: Any) -> None:
    _require(type(value) is tuple)
    for item in value:
        _require(type(item) is str)


def _check_summary(summary: summary_contract.HealthSummary) -> None:
    """Check each field's exact type without comparing or hashing its content."""
    _require(type(summary) is summary_contract.HealthSummary)
    _require(type(summary.header_bytes) is bytes)
    _require(type(summary.evidence_bytes) is bytes)
    _require(summary.body_bytes is None or type(summary.body_bytes) is bytes)
    _require(type(summary.summary_sha256) is str)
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
    _string_tuple(header.fallback_timezone_identities)
    _string_tuple(header.evidence_conditions)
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


def _prepare_inputs(
    period: range_summary_contract.RangePeriod,
    days: Iterable[range_summary_contract.RangeDay],
) -> tuple[range_summary_contract.RangeDay, ...]:
    _require(days is not None)
    # Read the actual MRO without invoking metaclass hooks or the ABC cache's class hashing.
    for base in type.__dict__["__mro__"].__get__(type(days)):
        _require(
            base is not str
            and base is not bytes
            and base is not bytearray
            and base is not Mapping
            and base is not dict
            and base is not MappingProxyType
            and base is not range_summary_contract.RangeDay
        )
    # ABC checks hash and compare the class. Use them only when neither can invoke caller code.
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
    _require(type(period) is range_summary_contract.RangePeriod)
    _require(type(period.kind) is str)
    _require(type(period.first_date) is date)
    _require(type(period.last_date) is date)
    for day in copied:
        _require(type(day) is range_summary_contract.RangeDay)
        _check_summary(day.summary)
        conditions = day.publication_conditions
        _require(any(type(conditions) is kind for kind in (list, tuple, set, frozenset)))
        for condition in conditions:
            _require(type(condition) is str)
    # Constructors see only checked facts. Preserve each caller's summary object.
    return tuple(
        range_summary_contract.RangeDay(day.summary, tuple(day.publication_conditions))
        for day in copied
    )


_BODY_FIELDS = (
    "duplicate_group_members",
    "duplicate_groups",
    "maximum_beats_per_minute",
    "minimum_beats_per_minute",
    "sample_count",
    "sum_beats_per_minute",
)


def _integer_token(token: str) -> int:
    # Bound token length before int(), including inputs past Python's digit limit.
    _require(len(token) <= 16 and token.isascii() and token.isdecimal())
    value = int(token)
    _require(value <= 2**53 - 1)
    return value


def _reject_number(token: str) -> NoReturn:
    raise _Refusal(FAILURES[0])


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for name, value in pairs:
        _require(name not in result)
        result[name] = value
    return result


def _read_population(body: bytes) -> SamplePopulation:
    try:
        parsed = json.loads(
            body.decode("utf-8"),
            parse_int=_integer_token,
            parse_float=_reject_number,
            parse_constant=_reject_number,
            object_pairs_hook=_unique_object,
        )
    except UnicodeDecodeError, json.JSONDecodeError, RecursionError:
        # Decoder faults are known body refusals, not unexpected calculation faults.
        raise _Refusal(FAILURES[0]) from None
    _require(type(parsed) is dict and set(parsed) == set(_BODY_FIELDS))
    _require(all(type(value) is int for value in parsed.values()))
    # On this restricted domain (fixed ASCII keys and unsigned safe integers),
    # sorted keys, decimal integers and no whitespace are precisely RFC 8785.
    canonical = json.dumps(parsed, sort_keys=True, separators=(",", ":")).encode("utf-8")
    _require(canonical == body)
    count = parsed["sample_count"]
    total = parsed["sum_beats_per_minute"]
    minimum = parsed["minimum_beats_per_minute"]
    maximum = parsed["maximum_beats_per_minute"]
    groups = parsed["duplicate_groups"]
    members = parsed["duplicate_group_members"]
    _require(count >= 1 and 1 <= minimum <= maximum <= 300)
    if count == 1:
        _require(minimum == maximum == total)
    else:
        _require(
            minimum + maximum + (count - 2) * minimum
            <= total
            <= minimum + maximum + (count - 2) * maximum
        )
    _require(groups <= count)
    _require(members == 0 if groups == 0 else members >= 2 * groups)
    return SamplePopulation(count, total, Fraction(total, count), minimum, maximum, groups, members)


def _combine(populations: list[SamplePopulation]) -> SamplePopulation | None:
    if not populations:
        return None
    count = sum(item.sample_count for item in populations)
    total = sum(item.sum_beats_per_minute for item in populations)
    return SamplePopulation(
        count,
        total,
        Fraction(total, count),
        min(item.minimum_beats_per_minute for item in populations),
        max(item.maximum_beats_per_minute for item in populations),
        sum(item.duplicate_groups for item in populations),
        sum(item.duplicate_group_members for item in populations),
    )


def _compose(
    period: range_summary_contract.RangePeriod,
    days: tuple[range_summary_contract.RangeDay, ...],
) -> HeartRateRange:
    # Isolate this dependency call: even an exact private refusal from a stand-in
    # is unexpected here, and no exception payload from the dependency is read.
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
        raise _Refusal(failure) from None
    _require(type(result) is range_summary_contract.RangeSummary, FAILURES[2])
    for day in days:
        _require(
            day.summary.header.derivation_version in SUPPORTED_DERIVATION_VERSIONS, FAILURES[1]
        )
    valued = set(result.valued_dates)
    entries = []
    populations = []
    for day in days:
        header = day.summary.header
        body = day.summary.body_bytes
        population = None
        if header.local_date in valued:
            if body is None:
                raise _Refusal(FAILURES[0])
            _require(hashlib.sha256(body).hexdigest() == header.body_sha256)
            population = _read_population(body)
            populations.append(population)
        else:
            _require(body is None and header.body_sha256 is None)
        entries.append(
            HeartRateDay(
                header.local_date,
                header.primary_state,
                header.evidence_conditions,
                tuple(
                    condition
                    for condition in summary_contract.PUBLICATION_CONDITIONS
                    if condition in day.publication_conditions
                ),
                population,
            )
        )
    return HeartRateRange(COMPOSITION_VERSION, result, tuple(entries), _combine(populations))
