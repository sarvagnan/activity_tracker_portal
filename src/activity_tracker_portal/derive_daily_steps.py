"""derive-daily-steps@1: one candidate daily Steps Health Summary for one local date.

The caller hands in the date's Steps evidence as plain facts. Only intervals
from selected origins that lie within the date and share no time with another
such interval contribute, and their exact integer total is the body. Every
attributed record keeps one summary-contract@1 standing, and the summary is
built through summary_contract.build_summary
(packs/derive-daily-steps-1.spec.md).

This is the Interface stub of the executable acceptance pack: the constants,
values, and failure are real, and both operations raise NotImplementedError.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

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
    "DERIVATION_VERSION", "FAILURES", "MEASURE", "PROCESSOR_VERSION", "RECORD_TYPE", "WINDOW_DAYS",
    "DailyStepsFailure", "SelectionPolicy", "StepsEvidence", "StepsOutcome", "StepsRevision",
    "derive_daily_steps", "evidence_window",
]


class DailyStepsFailure(Exception):
    """A named failure raised instead of a result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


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


def derive_daily_steps(
    *,
    local_date: date,
    processor_version: str,
    evidence: Iterable[StepsEvidence],
    policies: Iterable[SelectionPolicy],
    positions: Iterable[summary_contract.DeliveryPosition],
) -> summary_contract.HealthSummary:
    """Derive the candidate daily Steps Health Summary for one local date (R4-R14)."""
    raise NotImplementedError("derive-daily-steps@1")


def evidence_window(*, local_date: date, evidence: Iterable[StepsEvidence]) -> tuple[date, date]:
    """The inclusive local dates whose evidence and policies the caller must pass for a date (R4)."""
    raise NotImplementedError("derive-daily-steps@1")
