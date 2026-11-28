"""derive-heart-rate-summary@1: one daily Heart Rate Health Summary as a pure calculation.

The caller passes the processing facts of every Heart Rate Source Record placed
within two dates of the summary's local date, the live Source Selection
Policies that meet those dates, and the Data Watermark positions. The unit
selects origins date by date, resolves equal-time samples through
duplicate-observation-contract@1, gives each attributed record one
summary-contract@1 standing, and returns the summary that summary-contract@1
builds (packs/derive-heart-rate-summary-1.spec.md).

This is the Interface stub of the executable acceptance pack: the constants,
values, and failure are real; the operations are not implemented yet.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from . import duplicate_observation_contract, summary_contract
from .interpret_heart_rate import BPM_MAX, BPM_MIN

DERIVATION_VERSION = "derive-heart-rate-summary@1"
MEASURE = "heart-rate-summary"
RECORD_TYPE = "heart-rate"
PROCESSOR_VERSIONS: tuple[str, ...] = ("interpret-heart-rate@1",)
WINDOW_DAYS = 2
OUTCOME_KINDS: tuple[str, ...] = ("revision", "policy-pending", "quarantine", "unmodeled")
SELECTION_KINDS: tuple[str, ...] = ("projection", "conflict")
FAILURES: tuple[str, ...] = (
    "heart-rate-summary-input-invalid",
    "heart-rate-summary-processor-unsupported",
    "heart-rate-summary-evidence-pending",
    "heart-rate-summary-invariant-violated",
)

__all__ = [
    "DERIVATION_VERSION", "FAILURES", "MEASURE", "OUTCOME_KINDS", "PROCESSOR_VERSIONS", "RECORD_TYPE",
    "SELECTION_KINDS", "WINDOW_DAYS",
    "HeartRateSummaryFailure", "Outcome", "RecordEvidence", "SelectionPolicy",
    "derive_heart_rate_summary", "evidence_window",
]

# The Interface's dependencies: the summary is built by summary_contract, samples
# are resolved by duplicate_observation_contract, and beats per minute are
# bounded by interpret_heart_rate.
_DEPENDENCIES = (duplicate_observation_contract, summary_contract, BPM_MIN, BPM_MAX)


class HeartRateSummaryFailure(Exception):
    """A named failure raised instead of a summary; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


# Representations show identities, kinds, flags, versions, policy identities,
# and dates only: never body bytes, an origin, or a source-system kind (R14).
# The values do not check their fields; the operations do (R4).

@dataclass(frozen=True)
class Outcome:
    """One processing outcome under the processor version, as the store returns it."""

    outcome_id: int
    kind: str
    processor_version: str
    policy_identity: str
    first_date: date | None
    last_date: date | None
    body_bytes: bytes | None = field(repr=False)


@dataclass(frozen=True)
class RecordEvidence:
    """One Heart Rate Source Record placed in the evidence window."""

    record_id: int
    selection_id: int
    source_system_kind: str = field(repr=False)
    origin: str = field(repr=False)
    selection_kind: str
    outcome: Outcome | None
    job_failed: bool
    last_revision: Outcome


@dataclass(frozen=True)
class SelectionPolicy:
    """One live Source Selection Policy; either date may be None for an open end."""

    policy_id: int
    origins: tuple[tuple[str, str], ...] = field(repr=False)
    first_date: date | None
    last_date: date | None


def derive_heart_rate_summary(
    *,
    local_date: date,
    processor_version: str,
    evidence: Iterable[RecordEvidence],
    policies: Iterable[SelectionPolicy],
    positions: Iterable[summary_contract.DeliveryPosition],
) -> summary_contract.HealthSummary:
    """Derive the daily Heart Rate Health Summary for one local date (R2-R14)."""
    raise NotImplementedError("derive-heart-rate-summary@1")


def evidence_window(*, local_date: date, evidence: Iterable[RecordEvidence]) -> tuple[date, date]:
    """The inclusive first and last local dates whose evidence and policies the caller must pass (R4)."""
    raise NotImplementedError("derive-heart-rate-summary@1")
