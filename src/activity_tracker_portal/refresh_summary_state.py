"""refresh-summary-state@1: request and execute daily summary refreshes (packs/refresh-summary-state-1.spec.md).

Requesting reads one page of evidence changes, or one new policy, and asks the
store to refresh every daily summary it affects. Executing derives one leased
summary from one store snapshot and commits it, a retry, or a failure.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType, ModuleType
from typing import Any, Literal

from . import (
    derive_daily_steps,
    derive_heart_rate_summary,
    derive_sleep_summary,
    derive_weight_series,
)
from .operational_store import RefreshLease

_NOT_IMPLEMENTED = "refresh-summary-state@1"

# Each summary-contract@1 measure maps to the published unit that derives it (R2).
DERIVATIONS: Mapping[str, ModuleType] = MappingProxyType(
    {
        "daily-steps": derive_daily_steps,
        "heart-rate-summary": derive_heart_rate_summary,
        "sleep-summary": derive_sleep_summary,
        "weight-series": derive_weight_series,
    }
)

# The attempt bound of every requested job (Decision 5).
REFRESH_ATTEMPTS = 50

RequestSource = Literal["policy", "evidence", "none"]
Disposition = Literal[
    "summary-stored",
    "superseded",
    "retry-scheduled",
    "job-failed",
    "already-recorded",
    "lease-lost",
]


@dataclass(frozen=True)
class RetryPolicy:
    """Transient backoff: base_seconds doubled per attempt used, capped at max_seconds (Decision 5)."""

    base_seconds: int = 60
    max_seconds: int = 900

    def delay(self, attempt: int) -> timedelta:
        """min(base_seconds * 2 ** (attempt - 1), max_seconds) seconds, for attempt 1 and up."""
        raise NotImplementedError(_NOT_IMPLEMENTED)


@dataclass(frozen=True)
class RequestResult:
    """A health-data-free account of one request pass."""

    source: RequestSource
    changes: int
    keys: int
    more: bool


@dataclass(frozen=True)
class RefreshResult:
    """A health-data-free account of one execution."""

    job_id: int
    fence: int
    disposition: Disposition
    reason: str | None
    retry_at: datetime | None


def _utc_now() -> datetime:
    return datetime.now(UTC)


# `store` and `writer` are Any: callers pass the store itself or the worker's serializing proxy.
def request_refreshes(
    store: Any,
    generation_id: int,
    clock: Callable[[], datetime],
    *,
    limit: int = 500,
    max_attempts: int = REFRESH_ATTEMPTS,
) -> RequestResult:
    """Request every summary that the next policy or page of evidence changes affects (R3-R6)."""
    raise NotImplementedError(_NOT_IMPLEMENTED)


def execute_summary_refresh(
    store: Any,
    lease: RefreshLease,
    clock: Callable[[], datetime],
    *,
    retry: RetryPolicy = RetryPolicy(),  # noqa: B008  # A frozen value; the published units use the same default form.
) -> RefreshResult:
    """Derive the leased summary and commit exactly one result under the lease's fence (R7-R12)."""
    raise NotImplementedError(_NOT_IMPLEMENTED)


def make_refresh_requester(
    writer: Any,
    generation_id: int,
    *,
    clock: Callable[[], datetime] = _utc_now,
) -> Callable[[], RequestResult]:
    """A worker callable that runs one request pass through writer.run with the defaults."""
    raise NotImplementedError(_NOT_IMPLEMENTED)


def make_refresh_handler(
    writer: Any,
    *,
    clock: Callable[[], datetime] = _utc_now,
) -> Callable[[RefreshLease], RefreshResult]:
    """A worker handler that runs execute_summary_refresh through writer.run with the defaults."""
    raise NotImplementedError(_NOT_IMPLEMENTED)
