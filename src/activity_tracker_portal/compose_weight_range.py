"""compose-weight-range@1: a local-date range of Weight Health Summaries, as one pure function.

Each given day gives one entry with its date, primary state, evidence conditions, publication conditions, and the
latest point derive-weight-series@1 decoded for it, or none; the range's latest entry is the last one with a point.
The range result itself is range-summary-contract@1's, unchanged (packs/compose-weight-range-1.spec.md).

"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from types import MappingProxyType
from typing import Any

from . import (
    derive_weight_series,
    range_summary_contract,
    summary_contract,
)

COMPOSITION_VERSION = "compose-weight-range@1"
MEASURE: str = derive_weight_series.MEASURE
RECORD_TYPE: str = derive_weight_series.RECORD_TYPE
SUPPORTED_DERIVATION_VERSIONS: tuple[str, ...] = (derive_weight_series.DERIVATION_VERSION,)
FAILURES: tuple[str, ...] = (
    "weight-range-input-invalid",
    "weight-range-derivation-unsupported",
    "weight-range-invariant-violated",
)

__all__ = [
    "COMPOSITION_VERSION",
    "FAILURES",
    "MEASURE",
    "RECORD_TYPE",
    "SUPPORTED_DERIVATION_VERSIONS",
    "WeightDay",
    "WeightRange",
    "WeightRangeFailure",
    "compose_weight_range",
]


class WeightRangeFailure(Exception):
    """A named failure raised instead of a result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


# Representations show only the class name, constants, and counts: never a date, an instant, a mass, a record
# identity, a state, or condition text, not even through a field's own repr (R13).


@dataclass(frozen=True, repr=False)
class WeightDay:
    """One given day: its date, state, conditions, and its latest point, or None (R8, R9)."""

    local_date: date
    primary_state: str
    evidence_conditions: tuple[str, ...]
    publication_conditions: tuple[str, ...]
    point: derive_weight_series.WeightPoint | None

    def __repr__(self) -> str:
        return (
            f"WeightDay(composition_version={COMPOSITION_VERSION!r}, measure={MEASURE!r}, "
            f"record_type={RECORD_TYPE!r}, point_count={0 if self.point is None else 1})"
        )


@dataclass(frozen=True, repr=False)
class WeightRange:
    """The range result, one entry per given day, and the last entry with a point (R8-R10)."""

    composition_version: str
    range_summary: range_summary_contract.RangeSummary
    days: tuple[WeightDay, ...]
    latest: WeightDay | None

    def __repr__(self) -> str:
        return (
            f"WeightRange(composition_version={COMPOSITION_VERSION!r}, measure={MEASURE!r}, "
            f"record_type={RECORD_TYPE!r}, date_count={self.range_summary.date_count}, "
            f"day_count={len(self.days)}, "
            f"point_count={sum(1 for day in self.days if day.point is not None)})"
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
    """Check every opaque summary field before any values enter calculation."""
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


def _prepare(period: Any, days: Any) -> tuple[range_summary_contract.RangeDay, ...]:
    """Copy once and check exact types without comparing, hashing, or ordering facts."""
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
    prepared = []
    for day in copied:
        _require(type(day) is range_summary_contract.RangeDay)
        _check_summary(day.summary)
        conditions = day.publication_conditions
        kind = type(conditions)
        _require(kind is list or kind is tuple or kind is set or kind is frozenset)
        _require(all(type(name) is str for name in conditions))
        prepared.append(range_summary_contract.RangeDay(day.summary, tuple(conditions)))
    return tuple(prepared)


def _range_result(
    period: range_summary_contract.RangePeriod,
    days: tuple[range_summary_contract.RangeDay, ...],
) -> range_summary_contract.RangeSummary:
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
        _require(type(result) is range_summary_contract.RangeSummary, FAILURES[2])
        return result
    # Never trust a private refusal (or any payload) supplied by a dependency.
    raise _Refusal(failure)


def _point(summary: summary_contract.HealthSummary) -> derive_weight_series.WeightPoint | None:
    header = summary.header
    if header.primary_state not in ("measured", "partial"):
        _require(summary.body_bytes is None and header.body_sha256 is None)
        return None
    if summary.body_bytes is None:
        raise _Refusal(FAILURES[0])
    _require(hashlib.sha256(summary.body_bytes).hexdigest() == header.body_sha256)
    try:
        body = derive_weight_series.decode_weight_series_body(summary)
    except KeyboardInterrupt, SystemExit, GeneratorExit:
        raise
    except BaseException as exc:
        failure = (
            FAILURES[0] if type(exc) is derive_weight_series.WeightSeriesFailure else FAILURES[2]
        )
    else:
        _require(type(body) is derive_weight_series.WeightSeriesBody, FAILURES[2])
        _require(
            body.latest is None or type(body.latest) is derive_weight_series.WeightPoint,
            FAILURES[2],
        )
        _require(body.latest is not None or header.primary_state == "partial")
        return body.latest
    raise _Refusal(failure)


def _compose(
    period: range_summary_contract.RangePeriod,
    days: tuple[range_summary_contract.RangeDay, ...],
) -> WeightRange:
    result = _range_result(period, days)
    for day in days:
        _require(
            day.summary.header.derivation_version in SUPPORTED_DERIVATION_VERSIONS,
            FAILURES[1],
        )
    entries = []
    latest = None
    for day in days:
        header = day.summary.header
        entry = WeightDay(
            header.local_date,
            header.primary_state,
            header.evidence_conditions,
            tuple(
                name
                for name in summary_contract.PUBLICATION_CONDITIONS
                if name in day.publication_conditions
            ),
            _point(day.summary),
        )
        entries.append(entry)
        if entry.point is not None:
            latest = entry
    return WeightRange(COMPOSITION_VERSION, result, tuple(entries), latest)


def compose_weight_range(
    *,
    period: range_summary_contract.RangePeriod,
    days: Iterable[range_summary_contract.RangeDay],
) -> WeightRange:
    """Compose the Weight range for the period from the given day summaries (R4-R14)."""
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
    # Only constants and phase state survive in the outward traceback frame.
    del period, days, prepared
    try:
        raise WeightRangeFailure(failure)
    except WeightRangeFailure as exc:
        # A caller may already be in a handler, generator.throw, or __exit__.
        exc.__context__ = None
        raise
