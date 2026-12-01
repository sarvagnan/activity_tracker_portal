"""compose-steps-range@1: the exact Steps total of a range of daily Steps Health Summaries.

Given a range-summary-contract@1 period and the daily Steps summaries the caller read for it, it checks every input's
exact type, lets range-summary-contract@1 check and count the days, refuses any day built by a derivation version it
cannot read, reads each valued day's derive-daily-steps@1 body strictly, and returns one entry per given day beside the
unchanged RangeSummary and the exact integer total (packs/compose-steps-range-1.spec.md).

Interface stub: the operation is implemented after the pack is frozen.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from . import (  # noqa: F401 - summary_contract is a declared dependency the implementation uses
    derive_daily_steps,
    range_summary_contract,
    summary_contract,
)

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


def compose_steps_range(
    *,
    period: range_summary_contract.RangePeriod,
    days: Iterable[range_summary_contract.RangeDay],
) -> StepsRange:
    """Compose the Steps range for the period from the given daily summaries (R4-R14)."""
    raise NotImplementedError("compose-steps-range@1")
