"""compose-sleep-range@1: the wake-date Sleep summaries of one range period, composed without counting time twice.

It checks the caller's input, hands the days to `range_summary_contract.summarize_range` and carries its result
unchanged, refuses any day of a derivation version it does not read, reads each valued day's
`derive-sleep-summary@1` body strictly, withholds every date whose sessions collide with a session of another date,
and gives one entry per given day and the exact range total (packs/compose-sleep-range-1.spec.md).

Interface stub: the constants, values, and failure are real; the operation is not implemented yet.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from . import derive_sleep_summary as _derive_sleep_summary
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


def compose_sleep_range(*, period: RangePeriod, days: Iterable[RangeDay]) -> SleepRange:
    """Compose the daily Sleep summaries given for the period (R5-R11)."""
    raise NotImplementedError("compose-sleep-range@1")
