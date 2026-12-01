"""compose-heart-rate-range@1: one Heart Rate range result as a pure calculation.

For one range-summary-contract@1 period and the daily Heart Rate Health Summaries the caller gives, the unit builds
the shared range result with `range_summary_contract.summarize_range`, refuses a day built by a derivation version it
cannot read, checks every day's body and body digest, and combines the daily exact sums, sample counts, minima,
maxima, and Duplicate Group counts into one sample population whose mean is the exact fraction of the summed sum and
count (packs/compose-heart-rate-range-1.spec.md).

Interface stub: the constants, values, and failure are real; the operation is not implemented yet.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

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
    raise NotImplementedError("compose-heart-rate-range@1")
