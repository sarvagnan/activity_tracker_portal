"""compose-weight-range@1: a local-date range of Weight Health Summaries, as one pure function.

Each given day gives one entry with its date, primary state, evidence conditions, publication conditions, and the
latest point derive-weight-series@1 decoded for it, or none; the range's latest entry is the last one with a point.
The range result itself is range-summary-contract@1's, unchanged (packs/compose-weight-range-1.spec.md).

This is the Interface stub: the constants, values, and failure are real, and the operation is not implemented.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from . import (  # noqa: F401 - the Interface imports summary_contract; the implementation uses it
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


def compose_weight_range(
    *,
    period: range_summary_contract.RangePeriod,
    days: Iterable[range_summary_contract.RangeDay],
) -> WeightRange:
    """Compose the Weight range for the period from the given day summaries (R4-R14)."""
    raise NotImplementedError("compose-weight-range@1")
