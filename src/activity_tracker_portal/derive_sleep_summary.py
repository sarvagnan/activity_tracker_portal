"""derive-sleep-summary@1: one wake date's Sleep Sessions as one candidate Health Summary.

Every whole Sleep Session belongs to the local date of its end, as its Canonical
Revision attributed it. Same-class stage time is unioned inside and across the
date's sessions; gaps and unknown stages stay unclassified; a differently
classified overlap, or an overlap with a session of another wake date, makes
the sessions involved unresolved (packs/derive-sleep-summary-1.spec.md).

This is the Interface stub of the executable acceptance pack: the constants,
values, and failure are real, and both operations raise NotImplementedError.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from . import summary_contract

DERIVATION_VERSION = "derive-sleep-summary@1"
MEASURE = "sleep-summary"
RECORD_TYPE = "sleep-session"
SUPPORTED_PROCESSOR_VERSIONS: tuple[str, ...] = ("interpret-sleep-session@1",)
# Sleeping, light, deep, REM.
ASLEEP_CODES: tuple[int, ...] = (2, 4, 5, 6)
# Awake, out of bed, awake in bed.
AWAKE_CODES: tuple[int, ...] = (1, 3, 7)
# Unknown: its time is unclassified and never conflicts.
UNCLASSIFIED_CODES: tuple[int, ...] = (0,)
WINDOW_DAYS = 2
FAILURES: tuple[str, ...] = (
    "sleep-summary-input-invalid",
    "sleep-summary-processor-unsupported",
    "sleep-summary-evidence-pending",
    "sleep-summary-invariant-violated",
)

__all__ = [
    "ASLEEP_CODES", "AWAKE_CODES", "DERIVATION_VERSION", "FAILURES", "MEASURE", "RECORD_TYPE",
    "SUPPORTED_PROCESSOR_VERSIONS", "UNCLASSIFIED_CODES", "WINDOW_DAYS",
    "SelectionPolicy", "SleepEvidence", "SleepOutcome", "SleepSummaryFailure", "derive_sleep_summary",
    "evidence_window",
]


class SleepSummaryFailure(Exception):
    """A named failure raised instead of a result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


# Representations show identities, kinds, and flags only: never bytes, an
# instant, a date, an origin, or a source-system kind (R15).

@dataclass(frozen=True)
class SleepOutcome:
    """One processing outcome as the store's summary-evidence read returns it."""

    outcome_id: int
    kind: str
    processor_version: str
    policy_identity: str
    header_bytes: bytes | None = field(repr=False)
    body_bytes: bytes | None = field(repr=False)


@dataclass(frozen=True)
class SleepEvidence:
    """The facts, not the standing, of one Sleep Session Source Record."""

    record_id: int
    source_system_kind: str = field(repr=False)
    origin: str = field(repr=False)
    selection_id: int
    selection_kind: str
    outcome: SleepOutcome | None
    job_failed: bool
    last_revision: SleepOutcome


@dataclass(frozen=True)
class SelectionPolicy:
    """One live Source Selection Policy for sleep-summary over inclusive local dates; None is an open end."""

    policy_id: int
    origins: tuple[tuple[str, str], ...] = field(repr=False)
    first_date: date | None = field(repr=False)
    last_date: date | None = field(repr=False)


def evidence_window(*, local_date: date, evidence: Iterable[SleepEvidence]) -> tuple[date, date]:
    """The inclusive local dates whose evidence and policies the caller must pass for `local_date` (R5)."""
    raise NotImplementedError("derive-sleep-summary@1")


def derive_sleep_summary(
    *,
    local_date: date,
    processor_version: str,
    evidence: Iterable[SleepEvidence],
    policies: Iterable[SelectionPolicy],
    positions: Iterable[summary_contract.DeliveryPosition],
) -> summary_contract.HealthSummary:
    """Derive the candidate Sleep Health Summary of one wake date (R4-R15)."""
    raise NotImplementedError("derive-sleep-summary@1")
