"""compose-steps-range@1: the exact Steps total of a range of daily Steps Health Summaries.

Given a range-summary-contract@1 period and the daily Steps summaries the caller read for it, it checks every input's
exact type, lets range-summary-contract@1 check and count the days, refuses any day built by a derivation version it
cannot read, reads each valued day's derive-daily-steps@1 body strictly, and returns one entry per given day beside the
unchanged RangeSummary and the exact integer total (packs/compose-steps-range-1.spec.md).

Failures discard input-bearing frames before exposing a fresh named exception.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from types import MappingProxyType
from typing import Any

from . import derive_daily_steps, range_summary_contract, summary_contract

COMPOSITION_VERSION = "compose-steps-range@1"
MEASURE: str = derive_daily_steps.MEASURE
RECORD_TYPE: str = derive_daily_steps.RECORD_TYPE
SUPPORTED_DERIVATION_VERSIONS: tuple[str, ...] = (derive_daily_steps.DERIVATION_VERSION,)
DAILY_STEPS_MAX = 9007199254740991
FAILURES: tuple[str, ...] = (
    "steps-range-input-invalid",
    "steps-range-derivation-unsupported",
    "steps-range-invariant-violated",
)

__all__ = [
    "COMPOSITION_VERSION",
    "DAILY_STEPS_MAX",
    "FAILURES",
    "MEASURE",
    "RECORD_TYPE",
    "SUPPORTED_DERIVATION_VERSIONS",
    "StepsDay",
    "StepsRange",
    "StepsRangeFailure",
    "compose_steps_range",
]


class StepsRangeFailure(Exception):
    """A named failure raised instead of a result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


class _Refusal(Exception):
    """This module's private refusal; its name is trusted only after the input checks, from this module's code."""


# Representations show no date, instant, step total, record identity, or condition text (R12).


@dataclass(frozen=True)
class StepsDay:
    """One given day: its local date, primary state, evidence and publication conditions, and step total."""

    local_date: date
    primary_state: str
    evidence_conditions: tuple[str, ...]
    publication_conditions: tuple[str, ...]
    steps: int | None

    def __repr__(self) -> str:
        return "StepsDay()"


@dataclass(frozen=True)
class StepsRange:
    """The unchanged RangeSummary, one entry per given day, and the exact total of the valued days."""

    composition_version: str
    range_summary: range_summary_contract.RangeSummary
    days: tuple[StepsDay, ...]
    total_steps: int | None

    def __repr__(self) -> str:
        return (
            f"StepsRange(composition_version={self.composition_version!r}, measure={MEASURE!r}, "
            f"record_type={RECORD_TYPE!r}, date_count={self.range_summary.date_count}, "
            f"given_days={len(self.days)}, valued_days={len(self.range_summary.valued_dates)}, "
            f"absent_dates={len(self.range_summary.absent_dates)})"
        )


def _require(condition: bool, failure: str = FAILURES[0]) -> None:
    if not condition:
        raise _Refusal(failure)


def _check_summary(summary: Any) -> None:
    """Check every reachable field before any comparison can dispatch to caller code."""
    _require(type(summary) is summary_contract.HealthSummary)
    header = summary.header
    _require(type(header) is summary_contract.SummaryHeader)
    for text in (
        header.contract_version,
        header.derivation_version,
        header.measure,
        header.record_type,
        header.processor_version,
        header.primary_state,
    ):
        _require(type(text) is str)
    _require(type(header.local_date) is date)
    _require(header.source_selection_policy is None or type(header.source_selection_policy) is int)
    for names in (header.fallback_timezone_identities, header.evidence_conditions):
        _require(type(names) is tuple)
        _require(all(type(name) is str for name in names))
    coverage = header.coverage
    _require(type(coverage) is summary_contract.Coverage)
    for count in (
        coverage.contributing,
        coverage.unresolved,
        coverage.in_conflict,
        coverage.policy_pending,
        coverage.failed,
        coverage.quarantined,
    ):
        _require(type(count) is int)
    watermark = header.watermark
    _require(type(watermark) is summary_contract.DataWatermark)
    _require(type(watermark.positions) is tuple)
    _require(type(watermark.evidence_set_sha256) is str)
    for position in watermark.positions:
        _require(type(position) is summary_contract.DeliveryPosition)
        _require(type(position.installation_id) is str)
        _require(type(position.sequence) is int)
        for instant in (position.receipt_time, position.processed_at):
            _require(type(instant) is datetime)
            _require(instant.tzinfo is UTC)
    _require(header.body_sha256 is None or type(header.body_sha256) is str)
    _require(type(summary.header_bytes) is bytes)
    _require(type(summary.evidence_bytes) is bytes)
    _require(summary.body_bytes is None or type(summary.body_bytes) is bytes)
    _require(type(summary.summary_sha256) is str)


def _prepare(period: Any, days: Any) -> tuple[range_summary_contract.RangeDay, ...]:
    """Read the iterable once and detach publication conditions after exact-type checks."""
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
    """Classify upstream exceptions by exact type, without reading their payloads."""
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
    # An upstream _Refusal must not be mistaken for one raised by our checks.
    raise _Refusal(failure)


def _read_steps(body: bytes | None, digest: str | None) -> int:
    """Parse the one-key object grammar, then require our canonical encoding to match."""
    if body is None or digest is None:
        raise _Refusal(FAILURES[0])
    _require(hashlib.sha256(body).hexdigest() == digest)
    # Bound the token before slicing or converting it, including maliciously long bodies.
    _require(11 <= len(body) <= 26)
    _require(body.startswith(b'{"steps":') and body.endswith(b"}"))
    digits = body[9:-1]
    _require(1 <= len(digits) <= 16)
    _require(digits[0] != ord("0") and all(ord("0") <= digit <= ord("9") for digit in digits))
    steps = int(digits)
    _require(1 <= steps <= DAILY_STEPS_MAX)
    _require(b'{"steps":' + str(steps).encode("ascii") + b"}" == body)
    return steps


def _compose(
    period: range_summary_contract.RangePeriod,
    days: tuple[range_summary_contract.RangeDay, ...],
) -> StepsRange:
    range_summary = _range_result(period, days)
    for day in days:
        _require(
            day.summary.header.derivation_version in SUPPORTED_DERIVATION_VERSIONS, FAILURES[1]
        )
    entries = []
    total: int | None = None
    for day in days:
        summary = day.summary
        header = summary.header
        steps = None
        if header.primary_state in ("measured", "partial"):
            steps = _read_steps(summary.body_bytes, header.body_sha256)
            total = (total if total is not None else 0) + steps
        else:
            _require(summary.body_bytes is None and header.body_sha256 is None)
        entries.append(
            StepsDay(
                header.local_date,
                header.primary_state,
                header.evidence_conditions,
                tuple(
                    name
                    for name in summary_contract.PUBLICATION_CONDITIONS
                    if name in day.publication_conditions
                ),
                steps,
            )
        )
    return StepsRange(COMPOSITION_VERSION, range_summary, tuple(entries), total)


def compose_steps_range(
    *,
    period: range_summary_contract.RangePeriod,
    days: Iterable[range_summary_contract.RangeDay],
) -> StepsRange:
    """Compose the Steps range for the period from the given daily summaries (R4-R14)."""
    trusted = False
    checked_days = None
    try:
        checked_days = _prepare(period, days)
        trusted = True
        return _compose(period, checked_days)
    except KeyboardInterrupt, SystemExit, GeneratorExit:
        raise
    except BaseException as exc:
        failure = FAILURES[0] if not trusted else FAILURES[2]
        if trusted and type(exc) is _Refusal:
            failure = exc.args[0]
    # The new failure retains only this boundary frame, with no caller inputs or worker traceback.
    del period, days, checked_days
    try:
        raise StepsRangeFailure(failure)
    except StepsRangeFailure as exc:
        # A caller's active handler, generator.throw or __exit__ can still supply a context here.
        exc.__context__ = None
        raise
