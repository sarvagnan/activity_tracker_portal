"""derive-weight-series@1: one local date's Weight Health Summary, as one pure function.

Each Weight record is placed on the local date of its Canonical Revision. The
date's Source Selection Policy, or the single available origin, admits records;
equal-time observations are resolved by duplicate-observation-contract@1; the
summary is built by summary-contract@1. The body is the day's resolved points,
its unresolved instants, and its latest point (packs/derive-weight-series-1.spec.md).

Interface stub: the constants, values, and failure are real; the operations are
not implemented yet.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from . import duplicate_observation_contract, interpret_weight, summary_contract  # noqa: F401

DERIVATION_VERSION = "derive-weight-series@1"
MEASURE = "weight-series"
RECORD_TYPE = "weight"
PROCESSOR_VERSION: str = interpret_weight.PROCESSOR.processor_version
WINDOW_DAYS = 2
FAILURES: tuple[str, ...] = (
    "weight-series-input-invalid",
    "weight-series-processor-unsupported",
    "weight-series-evidence-pending",
    "weight-series-invariant-violated",
)

__all__ = [
    "DERIVATION_VERSION", "FAILURES", "MEASURE", "PROCESSOR_VERSION", "RECORD_TYPE", "WINDOW_DAYS",
    "RevisionBytes", "SelectionPolicy", "WeightEvidence", "WeightOutcome", "WeightPoint", "WeightSeriesBody",
    "WeightSeriesFailure", "WeightTie", "decode_weight_series_body", "derive_weight_series", "evidence_window",
]

class WeightSeriesFailure(Exception):
    """A named failure raised instead of a result; it carries only the failure name."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


# Representations show identities, kinds, and counts only: never an instant, a
# mass, an origin, a date, or bytes (R16).

@dataclass(frozen=True)
class RevisionBytes:
    """One Canonical Revision's exact header and body bytes."""

    header_bytes: bytes = field(repr=False)
    body_bytes: bytes = field(repr=False)


@dataclass(frozen=True)
class WeightOutcome:
    """One processing outcome; `revision` is present exactly for kind "revision"."""

    outcome_id: int
    kind: str
    processor_version: str
    policy_identity: str = field(repr=False)
    revision: RevisionBytes | None


@dataclass(frozen=True)
class WeightEvidence:
    """One Weight Source Record placed in the window, as operational-store@6's summary-evidence read lists it."""

    record_id: int
    source_system_kind: str = field(repr=False)
    origin: str = field(repr=False)
    selection_id: int
    selection_kind: str
    outcome: WeightOutcome | None
    job_failed: bool
    last_revision: WeightOutcome


@dataclass(frozen=True)
class SelectionPolicy:
    """One weight-series Source Selection Policy over inclusive local dates; a None bound is open."""

    policy_id: int
    first_date: date | None = field(repr=False)
    last_date: date | None = field(repr=False)
    origins: tuple[tuple[str, str], ...] = field(repr=False)


@dataclass(frozen=True)
class WeightPoint:
    """One resolved instant of the day, with the day's records at it, ascending."""

    instant_ns: int = field(repr=False)
    weight_grams: float = field(repr=False)
    record_ids: tuple[int, ...]


@dataclass(frozen=True)
class WeightTie:
    """One unresolved instant of the day, with the day's tied records, ascending. No value."""

    instant_ns: int = field(repr=False)
    record_ids: tuple[int, ...]


@dataclass(frozen=True)
class WeightSeriesBody:
    """The decoded body: the latest point or None, every resolved point, and every unresolved instant."""

    latest: WeightPoint | None
    points: tuple[WeightPoint, ...]
    ties: tuple[WeightTie, ...]


def derive_weight_series(
    *,
    local_date: date,
    processor_version: str,
    evidence: Iterable[WeightEvidence],
    policies: Iterable[SelectionPolicy],
    positions: tuple[summary_contract.DeliveryPosition, ...],
) -> summary_contract.HealthSummary:
    """Derive the weight-series Health Summary for one local date (R4-R16)."""
    raise NotImplementedError("derive-weight-series@1")


def evidence_window(*, local_date: date, evidence: Iterable[WeightEvidence]) -> tuple[date, date]:
    """The inclusive local dates whose evidence and policies the caller must pass for `local_date` (R4)."""
    raise NotImplementedError("derive-weight-series@1")


def decode_weight_series_body(summary: summary_contract.HealthSummary) -> WeightSeriesBody | None:
    """Decode a derive-weight-series@1 summary's body, or None when it has none (R13)."""
    raise NotImplementedError("derive-weight-series@1")
